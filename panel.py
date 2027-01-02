"""Bedienfeld fuer OBS als kleine lokale Webseite.

Der Liedfilter liefert die Seite selbst aus (http://localhost:8765). In OBS wird
sie ueber dock.html eingebunden, das wartet, bis der Liedfilter laeuft
(siehe ANLEITUNG.md).

Nur auf 127.0.0.1 erreichbar. Befehle brauchen den Kopf "X-Liedfilter: 1" -
den kann eine fremde Webseite im Browser nicht mitschicken, ohne dass der
Server es per CORS erlaubt (tut er nicht). So kann keine Webseite, die zufaellig
auf dem Kirchenrechner offen ist, den Filter umschalten.

Der Port dient zugleich als Sperre: Ist er belegt, laeuft schon ein Liedfilter.

Handy-Bedienung (fernbedienung.py): Derselbe Handler laeuft dann zusaetzlich auf Port 8766 im
Netz. Dort gilt er erst nach der PIN (Cookie), und Beenden sowie die Einstellungen der
Handy-Bedienung sind gesperrt.
"""

from __future__ import annotations

import json
import os
import platform
import logging
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from sitzung import Sitzung

log = logging.getLogger("liedfilter")
SEITE = Path(__file__).with_name("panel.html")
ABLAUF_SEITE = Path(__file__).with_name("ablauf.html")
ASSISTENT_SEITE = Path(__file__).with_name("assistent.html")  # Fragen Schritt fuer Schritt (Pfarrer)
APP_SEITE = Path(__file__).with_name("app.html")  # Handy-App: Ablauf | Ton | SongBeamer
APP_DATEIEN = {"/app.webmanifest": (Path(__file__).with_name("app.webmanifest"), "application/manifest+json"),
               "/app-symbol.svg": (Path(__file__).with_name("app-symbol.svg"), "image/svg+xml")}
# Android-App: baut GitHub (.github/workflows/android.yml) nach apk/, kommt mit git pull hierher
APK = Path(__file__).parent / "apk" / "Regie.apk"
APK_VERSION = APK.with_name("version.json")


def apk_version() -> dict:
    """{"version": n, "datum": ...} der APK im Ordner, {} wenn keine da ist."""
    try:
        return json.loads(APK_VERSION.read_text(encoding="utf-8")) if APK.exists() else {}
    except (OSError, ValueError):
        return {}


class _Server(ThreadingHTTPServer):
    # Ohne das darf unter Windows ein zweiter Prozess denselben Port belegen
    # (SO_REUSEADDR) - dann liefen zwei Liedfilter gleichzeitig.
    allow_reuse_address = False

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class _Server6(_Server):
    address_family = socket.AF_INET6


class Panel:
    def __init__(self):
        self.sitzung: Sitzung | None = None   # None = Liedfilter laedt noch
        self.ablauf = None                    # Ablauf-Dock (ablauf.Ablauf)
        self.livebild = None                  # Live-Bild fuers Handy (livebild.LiveBild)
        self.mischer = None                   # Ton-Teil der App (mischer.Mischer)
        self.sbteil = None                    # SongBeamer-Teil der App (sbteil.SbTeil)
        self.obston = None                    # OBS-Audioquellen als Kanaele (obs_ton.ObsTon)
        self.abhoeren = None                  # Stream-Ton am Handy (abhoeren.Abhoeren)
        self.ende = threading.Event()         # Befehl "beenden" (z. B. vom OBS-Skript)
        self.server: ThreadingHTTPServer | None = None
        self.server6: ThreadingHTTPServer | None = None  # dieselben Seiten auf ::1
        self.einstellungen_gesehen = 0.0       # letzte Abfrage des sichtbaren Docks „Ablauf-Einstellungen“
        self.fern = None                       # Handy-Bedienung (fernbedienung.Fernbedienung)
        self.einst = None                      # Einstellungen (Programmfenster aendert den Probebetrieb)
        self.eigenstaendig = False             # nicht von OBS gestartet (Autostart): endet nicht mit OBS
        self.zuletzt_abgefragt = time.monotonic()  # letzte Abfrage von /ablauf/status (Starter)


COOKIE = "lf_handy"
# Monitor-Mix fuer die Band (Nutzer, 01.01.2027): eigener QR-Code ohne PIN, darf nur diese Seiten und Aux-Sends
MONITOR_COOKIE = "lf_monitor"
MONITOR_PFADE = ("/monitor", "/monitor/", "/monitor/status", "/monitor/qr", "/ton/pegel")
MONITOR_BEFEHLE = ("ton_send", "ton_send_an")
GESCHUETZT_JSON = ("/status", "/ablauf/status", "/ablauf/medien", "/ablauf/lieder", "/ablauf/liedwahl", "/ablauf/zuordnung", "/ablauf/kamerabild", "/ablauf/medienbild", "/ablauf/livebild",
                   "/ton/status", "/ton/pegel", "/sb/status", "/sb/hintergrund", "/sb/folie", "/ton/abhoeren")  # ohne Anmeldung: 401 statt Login-Seite



def _update_stand() -> dict:
    """Fuers Programmfenster: letzter Update-Versuch und ob "Zur vorigen Version" geht."""
    try:
        import aktualisieren
        d = aktualisieren.lesen()
        u = d.get("letztes_update") or {}
        return {"zeit": d.get("zeit", ""), "neu": d.get("neu", []), "fehler": d.get("fehler", ""),
                "grund": d.get("grund", ""), "zurueck": bool(u.get("von")), "letztes": u.get("neu", []),
                "letztes_zeit": u.get("zeit", "")}
    except Exception:
        return {}

def starte_panel(port: int, warten_s: float = 10, fern=None) -> Panel | None:
    """None, wenn der Port belegt bleibt - dann laeuft schon ein Liedfilter.
    fern: Handy-Bedienung (fernbedienung.Fernbedienung) oder None."""
    panel = Panel()
    panel.fern = fern

    class Handler(BaseHTTPRequestHandler):
        def _antwort(self, code: int, daten: bytes = b"", art: str = "application/json",
                     kopf: dict | None = None) -> None:
            self.send_response(code)
            self.send_header("Content-Type", art)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(daten)))
            for k, v in (kopf or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(daten)

        # --- Handy-Bedienung ---------------------------------------------------------------
        def _handy(self):
            """Die Handy-Bedienung, wenn diese Anfrage ueber den Netz-Server kommt, sonst None."""
            return getattr(self.server, "fern", None)

        def _angemeldet(self) -> bool:
            from http.cookies import SimpleCookie
            try:
                c = SimpleCookie(self.headers.get("Cookie", ""))
            except Exception:
                return False
            return self._handy().angemeldet(c[COOKIE].value if COOKIE in c else None)

        def _nur_monitor(self) -> bool:
            """Mit dem Band-Code angemeldet (nur Monitor-Mix)."""
            from http.cookies import SimpleCookie
            try:
                c = SimpleCookie(self.headers.get("Cookie", ""))
            except Exception:
                return False
            return self._handy().monitor_ok(c[MONITOR_COOKIE].value if MONITOR_COOKIE in c else None)

        def _login_seite(self, meldung: str = "") -> None:
            from fernbedienung import LOGIN_SEITE
            from html import escape
            self._antwort(200, LOGIN_SEITE.replace("%MELDUNG%", escape(meldung)).encode("utf-8"), "text/html; charset=utf-8")

        def _login(self) -> None:
            from urllib.parse import parse_qs
            laenge = min(int(self.headers.get("Content-Length", 0) or 0), 1000)
            pin = parse_qs(self.rfile.read(laenge).decode("utf-8", "replace")).get("pin", [""])[0]
            token, meldung = self._handy().anmelden(self.client_address[0], pin)
            if not token:
                self._login_seite(meldung)
                return
            ziel = "/app" if "lf_ziel=app" in self.headers.get("Cookie", "") else "/ablauf"
            self._antwort(303, kopf={"Location": ziel,
                                     "Set-Cookie": f"{COOKIE}={token}; Path=/; Max-Age=31536000; HttpOnly; SameSite=Lax"})

        def _abhoeren(self) -> None:
            ab = panel.abhoeren
            grund = "Abhören ist hier nicht verfügbar." if ab is None else ab.bereit()
            if grund:
                self._antwort(503, json.dumps({"fehler": grund}, ensure_ascii=False).encode())
                return
            from abhoeren import KANAELE, RATE
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Rate", str(RATE))
            self.send_header("X-Kanaele", str(KANAELE))
            self.end_headers()  # HTTP/1.0 ohne Laenge: Ende = Verbindung zu
            try:
                for block in ab.hoeren():
                    self.wfile.write(block)
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionError, OSError):
                pass  # Handy hat aufgehoert

        def _app_datei(self, pfad: str) -> None:
            if pfad == "/app.apk":
                if not APK.exists():
                    self._antwort(404)
                    return
                self._antwort(200, APK.read_bytes(), "application/vnd.android.package-archive",
                              kopf={"Content-Disposition": 'attachment; filename="Regie.apk"'})
            elif pfad == "/app/apk-version":
                # "rechner": damit die Suche der App Namen statt nur Adressen zeigt (Kirchenrechner, Laptop)
                self._antwort(200, json.dumps({**apk_version(), "rechner": platform.node()}).encode())
            else:
                datei, art = APP_DATEIEN[pfad]
                self._antwort(200, datei.read_bytes(), art)

        def do_GET(self):
            pfad = self.path.split("?", 1)[0]
            if self._handy():
                if pfad == "/login":
                    self._login_seite()
                    return
                if pfad in ("/monitor", "/monitor/") and "k=" in self.path:  # Band-QR-Code: Schluessel ins Cookie
                    from urllib.parse import parse_qs, urlsplit
                    k = parse_qs(urlsplit(self.path).query).get("k", [""])[0]
                    if self._handy().monitor_ok(k):
                        self._antwort(303, kopf={"Location": "/monitor", "Set-Cookie":
                                                 f"{MONITOR_COOKIE}={k}; Path=/; Max-Age=31536000; HttpOnly; SameSite=Lax"})
                    else:
                        self._login_seite("Dieser Band-Code gilt nicht mehr – lass dir den neuen zeigen.")
                    return
                if not self._angemeldet() and not (pfad in MONITOR_PFADE and self._nur_monitor()):
                    if pfad in GESCHUETZT_JSON or pfad.startswith("/monitor/"):
                        self._antwort(401)
                    elif pfad in ("/app", "/app/"):  # nach der PIN zurueck in die App
                        self._antwort(303, kopf={"Location": "/login",
                                                 "Set-Cookie": "lf_ziel=app; Path=/; Max-Age=600; SameSite=Lax"})
                    elif pfad in APP_DATEIEN or pfad in ("/app.apk", "/app/apk-version"):
                        # Manifest/Symbol braucht der Browser ohne Anmeldung; die APK laedt der Browser (ohne Cookie der App)
                        self._app_datei(pfad)
                    else:
                        self._antwort(303, kopf={"Location": "/login"})
                    return
            if pfad in ("/", "/index.html"):
                self._antwort(200, SEITE.read_bytes(), "text/html; charset=utf-8")
            elif pfad == "/status":
                stand = panel.sitzung.schnappschuss() if panel.sitzung else {"laedt": True}
                self._antwort(200, json.dumps(stand, ensure_ascii=False).encode())
            elif pfad in ("/ablauf", "/ablauf/"):
                self._antwort(200, ABLAUF_SEITE.read_bytes(), "text/html; charset=utf-8")
            elif pfad in ("/app", "/app/"):  # Handy-App: Ablauf | Ton | SongBeamer
                self._antwort(200, APP_SEITE.read_bytes(), "text/html; charset=utf-8")
            elif pfad in ("/monitor", "/monitor/"):  # Monitor-Mix fuer die Band
                self._antwort(200, SEITE.with_name("monitor.html").read_bytes(), "text/html; charset=utf-8")
            elif pfad == "/monitor/status":
                from urllib.parse import parse_qs, urlsplit
                try:
                    aux = int(parse_qs(urlsplit(self.path).query).get("aux", ["1"])[0])
                except ValueError:
                    aux = 1
                if panel.mischer is None:
                    self._antwort(200, b'{"laedt": true}')
                    return
                relevant, namen = None, {}
                a = panel.ablauf
                if a is not None and a.punkte:
                    try:
                        relevant, namen = a.relevante_mikros(), dict(a.kanal_namen)
                    except Exception as fehler:
                        log.debug("Monitor: %s", fehler)
                stand = panel.mischer.monitor_stand(aux, relevant, namen)
                self._antwort(200, json.dumps(stand, ensure_ascii=False).encode())
            elif pfad == "/monitor/qr":  # zum Weiterzeigen an der Band
                f = panel.fern
                self._antwort(200, json.dumps({"qr": f.monitor_qr() if f else "", "adresse": f.monitor_adresse() if f else ""},
                                              ensure_ascii=False).encode())
            elif pfad in APP_DATEIEN or pfad in ("/app.apk", "/app/apk-version"):
                self._app_datei(pfad)
            elif pfad == "/sb/hintergrund":  # Hintergrund des laufenden Lieds (verkleinert)
                daten = panel.sbteil.hintergrund_jpeg() if panel.sbteil else None
                if daten:
                    self._antwort(200, daten, "image/jpeg")
                else:
                    self._antwort(404)
            elif pfad == "/sb/folie":  # Folie n der laufenden PowerPoint (SongBeamers Vorschaubild)
                from urllib.parse import parse_qs, urlsplit
                try:
                    n = int(parse_qs(urlsplit(self.path).query).get("n", ["0"])[0])
                except ValueError:
                    n = 0
                daten = panel.sbteil.folie_jpeg(n) if panel.sbteil else None
                if daten:
                    self._antwort(200, daten, "image/jpeg", {"Cache-Control": "max-age=300"})
                else:
                    self._antwort(404)
            elif pfad.startswith("/programm") and self._handy():  # Programmfenster: nur am Rechner selbst
                self._antwort(403)
            elif pfad in ("/programm", "/programm/"):
                self._antwort(200, SEITE.with_name("programm.html").read_bytes(), "text/html; charset=utf-8")
            elif pfad == "/programm/einstellungen":
                import einstellungen_schreiben
                from liedfilter import autostart_eingerichtet
                self._antwort(200, json.dumps({
                    "felder": einstellungen_schreiben.lesen(list(panel.ablauf.kameras) if panel.ablauf else []),
                    "autostart": autostart_eingerichtet(), "ordner": str(SEITE.parent),
                    "update": _update_stand()}, ensure_ascii=False).encode())
            elif pfad == "/ton/status":
                stand = panel.mischer.schnappschuss() if panel.mischer else {"laedt": True}
                if panel.ablauf is not None and not stand.get("laedt"):
                    try:  # „Nur Godi“: Mikros, die im geladenen Ablauf vorkommen (None = kein Ablauf)
                        stand["relevant"] = panel.ablauf.relevante_mikros() if panel.ablauf.punkte else None
                        m = panel.ablauf.mikros  # farbig: was der laufende Punkt an haben will
                        stand["jetzt"] = sorted(n for n, an in m.soll().items() if an) if m is not None else []
                        stand["naechste"] = sorted(set(panel.ablauf.naechste_mikros()) - set(stand["jetzt"])) if m is not None else []
                    except Exception:
                        stand["relevant"], stand["jetzt"], stand["naechste"] = None, [], []
                    stand["namen"] = dict(panel.ablauf.kanal_namen) if panel.ablauf.punkte else {}  # nur dieser Gottesdienst
                if panel.abhoeren is not None:
                    stand["abhoeren"] = panel.abhoeren.info()
                self._antwort(200, json.dumps(stand, ensure_ascii=False).encode())
            elif pfad == "/ton/pegel":  # Pegelanzeige, mehrmals je Sekunde (klein halten)
                stand = panel.mischer.pegel_stand() if panel.mischer else {"pegel": None}
                self._antwort(200, json.dumps(stand).encode())
            elif pfad == "/ton/abhoeren":  # Stream-Ton roh (PCM 16 bit) bis die App aufhoert
                self._abhoeren()
            elif pfad == "/sb/status":
                stand = panel.sbteil.schnappschuss() if panel.sbteil else {"laedt": True}
                if panel.sbteil and panel.ablauf is not None:
                    try:  # naechste Folie laut Ablauf (sanft markiert in der App)
                        stand["naechste"] = panel.ablauf.naechste_sb_seite()
                    except Exception as fehler:
                        log.debug("naechste Folie: %s", fehler)
                self._antwort(200, json.dumps(stand, ensure_ascii=False).encode())
            elif pfad in ("/assistent", "/assistent/"):
                self._antwort(200, ASSISTENT_SEITE.read_bytes(), "text/html; charset=utf-8")
            elif pfad == "/ablauf/medien":  # Bildauswahl im Ablauf-Dock
                from urllib.parse import parse_qs, urlsplit
                q = parse_qs(urlsplit(self.path).query).get("q", [""])[0][:100]
                liste = panel.ablauf.medien_auswahl(q) if panel.ablauf else {"eintraege": [], "gesamt": 0}
                self._antwort(200, json.dumps(liste, ensure_ascii=False).encode())
            elif pfad == "/ablauf/tagesplan":  # songbeamer_starten.py: mit welcher .col starten?
                if self._handy():
                    self._antwort(403)
                else:
                    plan = panel.ablauf.tagesplan() if panel.ablauf else {"col": "", "grund": "kein Ablauf"}
                    self._antwort(200, json.dumps(plan, ensure_ascii=False).encode())
            elif pfad == "/ablauf/medienbild":  # Vorschaubild in der Medien-Auswahl der App
                from urllib.parse import parse_qs, urlsplit
                q = parse_qs(urlsplit(self.path).query).get("pfad", [""])[0][:1000]
                daten = panel.ablauf.medien_bild(q) if panel.ablauf else None
                if daten:
                    self._antwort(200, daten, "image/jpeg")
                else:
                    self._antwort(404)
            elif pfad == "/ablauf/kamerabild":  # Standbild fuer "Nahaufnahme einstellen"
                from urllib.parse import parse_qs, urlsplit
                szene = parse_qs(urlsplit(self.path).query).get("szene", [""])[0][:200]
                bild = panel.ablauf.kamerabild(szene) if panel.ablauf else None
                if bild:
                    self._antwort(200, bild, "image/jpeg")
                else:
                    self._antwort(404)
            elif pfad == "/ablauf/livebild":  # Programm-Bild fuer die Handy-Ansicht
                from urllib.parse import parse_qs, urlsplit
                try:
                    fps = float(parse_qs(urlsplit(self.path).query).get("fps", ["0"])[0])
                except ValueError:
                    fps = 0.0
                from urllib.parse import quote
                vorschau = parse_qs(urlsplit(self.path).query).get("art", [""])[0] == "vorschau"
                lb = panel.livebild
                bild = lb.bild(fps=fps, vorschau=vorschau) if lb else None
                if bild:
                    self._antwort(200, bild, "image/jpeg",
                                  {"X-Live-Gedrosselt": "1" if lb.gedrosselt else "0",
                                   "X-Szene": quote(lb.szene_vorschau if vorschau else lb.szene_live)})
                elif vorschau and lb and lb.keine_vorschau:
                    self._antwort(204)  # es gibt gerade keine Vorschau (Handy sagt das an)
                else:
                    self._antwort(404)
            elif pfad == "/ablauf/lieder":  # Liedsuche am Starter / im Assistenten
                from urllib.parse import parse_qs, urlsplit
                q = parse_qs(urlsplit(self.path).query).get("q", [""])[0][:100]
                liste = panel.ablauf.lieder_suche(q) if panel.ablauf else {"eintraege": [], "gesamt": 0}
                self._antwort(200, json.dumps(liste, ensure_ascii=False).encode())
            elif pfad == "/ablauf/zuordnung":  # Uebersicht Ablauf <-> SongBeamer-Plan mit Linien
                liste = panel.ablauf.zuordnung_uebersicht() if panel.ablauf else {}
                self._antwort(200, json.dumps(liste, ensure_ascii=False).encode())
            elif pfad == "/ablauf/liedwahl":  # Liedpunkt: Lieder im SongBeamer-Plan + Vorschlaege mit Statistik
                from urllib.parse import parse_qs, urlsplit
                q = parse_qs(urlsplit(self.path).query)
                i = q.get("i", ["-1"])[0]
                liste = panel.ablauf.lied_wahl(int(i) if i.lstrip("-").isdigit() else -1, nur_plan=q.get("nur_plan") == ["1"]) if panel.ablauf else {}
                self._antwort(200, json.dumps(liste, ensure_ascii=False).encode())
            elif pfad == "/ablauf/status":
                panel.zuletzt_abgefragt = time.monotonic()  # Starter: Seite noch offen?
                if "sichtbar=1" in self.path:  # vom Dock „Ablauf-Einstellungen“, solange es zu sehen ist
                    panel.einstellungen_gesehen = time.monotonic()
                stand = panel.ablauf.schnappschuss() if panel.ablauf else {"laedt": True}
                if panel.ablauf:
                    stand = dict(stand, einstellungen_dock=time.monotonic() - panel.einstellungen_gesehen < 5)
                    if panel.fern is not None and not self._handy():  # Einstellungen nur am Rechner selbst
                        stand["handy"] = panel.fern.schnappschuss()
                self._antwort(200, json.dumps(stand, ensure_ascii=False).encode())
            else:
                self._antwort(404)

        def do_POST(self):
            if self._handy() and self.path == "/login":
                self._login()
                return
            if self.path == "/ablauf/scan":
                self._scan()
                return
            if self.path.startswith("/ablauf/medium_hochladen"):
                self._medium_hochladen()
                return
            if self.path.startswith("/ablauf/hochladen"):
                self._hochladen()
                return
            if self.path != "/befehl" or self.headers.get("X-Liedfilter") != "1":
                self._antwort(403)
                return
            nur_monitor = bool(self._handy()) and not self._angemeldet()
            if nur_monitor and not self._nur_monitor():
                self._antwort(401)
                return
            try:
                laenge = int(self.headers.get("Content-Length", 0))
                befehl = json.loads(self.rfile.read(min(laenge, 100000)) or b"{}")  # gescannter Ablauf: etwas Text
            except ValueError:
                self._antwort(400)
                return
            if not isinstance(befehl, dict):
                self._antwort(400)
                return
            aktion = str(befehl.get("aktion", ""))
            if nur_monitor and aktion not in MONITOR_BEFEHLE:
                self._antwort(401)  # Band-Code: nur Aux-Sends
                return
            if self._handy() and (aktion in ("beenden", "ablauf_col_ordner") or aktion.startswith(("fern_", "prog_"))):
                self._antwort(403)  # nur am Rechner selbst
                return
            if aktion.startswith(("ablauf_cue", "ablauf_weiter", "ablauf_zurueck", "ablauf_jetzt", "sb_")):
                log.info("BEDIENUNG (%s): %s", "Handy" if self._handy() else "PC", aktion)  # wer hat was gedrueckt?
            if aktion == "beenden" and befehl.get("von") == "obs" and panel.eigenstaendig:
                log.info("OBS endet - das Regie-Plugin laeuft weiter (eigenstaendig gestartet)")
            elif aktion == "beenden":
                log.info("Beenden angefordert (Bedienfeld/OBS-Skript)")
                panel.ende.set()
            elif aktion == "obs_starten":  # auch vom Handy: OBS war zu oder ist abgestuerzt
                from obs_dock import obs_starten
                text = obs_starten()
                if panel.ablauf is not None:
                    panel.ablauf.obs_start_text = (text, time.time())
            elif aktion == "sb_starten":  # auch vom Handy: SongBeamer war zu oder ist abgestuerzt
                from songbeamer_starten import jetzt_starten
                plan = panel.ablauf.tagesplan() if panel.ablauf else {"col": ""}
                log.info("SongBeamer starten: %s", plan.get("grund", ""))
                text = jetzt_starten(plan.get("col", ""))
                log.info("SongBeamer starten: %s", text)
                if panel.ablauf is not None:
                    panel.ablauf.sb_start_text = (text, time.time())
            elif aktion == "prog_setzen":  # Einstellungen im Programmfenster
                import einstellungen_schreiben
                try:
                    einstellungen_schreiben.setzen(str(befehl.get("name", "")), befehl.get("wert"), panel.ablauf, panel.einst)
                except (ValueError, OSError) as fehler:
                    self._antwort(400, json.dumps({"fehler": str(fehler)}, ensure_ascii=False).encode())
                    return
            elif aktion == "prog_zurueck":  # letztes Update zuruecknehmen; neu startet das Programmfenster
                import aktualisieren
                text = aktualisieren.zurueck()
                if text:
                    self._antwort(400, json.dumps({"fehler": text}, ensure_ascii=False).encode())
                    return
            elif aktion == "prog_protokoll":
                if panel.einst is not None and panel.einst.protokoll:
                    os.startfile(panel.einst.protokoll)
            elif aktion.startswith("fern_"):
                if panel.fern is not None:
                    panel.fern.befehl(befehl)
            elif aktion.startswith("ton_"):
                if panel.mischer is not None:
                    panel.mischer.befehl(befehl)
            elif aktion.startswith("sb_"):
                if aktion == "sb_hinzufuegen":  # nur Lieder aus der Liedsuche: Pfad zurueck auf diesen Rechner
                    datei = panel.ablauf.lied_datei(str(befehl.get("pfad", ""))) if panel.ablauf else None
                    befehl = {"aktion": aktion, "datei": str(datei) if datei else ""}
                elif aktion == "sb_medium":  # Bild/PowerPoint aus der Medien-Auswahl: zeigen oder anhaengen
                    datei = panel.ablauf.medien_datei(str(befehl.get("pfad", ""))) if panel.ablauf else None
                    befehl = {"aktion": aktion, "datei": str(datei) if datei else "", "zeigen": bool(befehl.get("zeigen"))}
                if panel.sbteil is not None:
                    panel.sbteil.befehl(befehl)
            elif str(befehl.get("aktion", "")).startswith(("ablauf_", "mikro_")):  # Ablauf-Dock (mit Mikros)
                if panel.ablauf is not None:
                    panel.ablauf.befehl(befehl)  # aendert nur Zustand; OBS schaltet der Hauptfaden
            elif panel.sitzung is not None:
                panel.sitzung.befehle.put(befehl)
            self._antwort(204)

        def _hochladen(self):
            """Ablauf als .docx hochladen (Rumpf = Datei, ?name=...) -> {"datei"} oder {"fehler"}."""
            from urllib.parse import parse_qs, urlsplit
            if self.headers.get("X-Liedfilter") != "1":
                self._antwort(403)
                return
            if self._handy() and not self._angemeldet():
                self._antwort(401)
                return
            if panel.ablauf is None:
                self._antwort(404)
                return
            try:
                laenge = int(self.headers.get("Content-Length", 0))
            except ValueError:
                laenge = 0
            if not 0 < laenge <= panel.ablauf.HOCHLADEN_MAX:
                self._antwort(413)
                return
            daten = self.rfile.read(laenge)
            name = (parse_qs(urlsplit(self.path).query).get("name") or [""])[0]
            try:
                erg = {"datei": panel.ablauf.hochladen(name, daten)}
            except (ValueError, OSError) as fehler:
                erg = {"fehler": str(fehler)}
            self._antwort(200, json.dumps(erg, ensure_ascii=False).encode())

        def _medium_hochladen(self):
            """Medium vom Handy (Rumpf = Datei, ?name=...) -> {"pfad"} oder {"fehler"}; danach wie aus der Suche."""
            from urllib.parse import parse_qs, urlsplit
            if self.headers.get("X-Liedfilter") != "1":
                self._antwort(403)
                return
            if self._handy() and not self._angemeldet():
                self._antwort(401)
                return
            if panel.ablauf is None:
                self._antwort(404)
                return
            try:
                laenge = int(self.headers.get("Content-Length", 0))
            except ValueError:
                laenge = 0
            if not 0 < laenge <= panel.ablauf.MEDIUM_MAX:
                self.close_connection = True
                self._antwort(413)
                return
            name = (parse_qs(urlsplit(self.path).query).get("name") or [""])[0]
            try:
                erg = {"pfad": str(panel.ablauf.medium_ablegen(name, self.rfile.read, laenge))}
            except (ValueError, OSError) as fehler:
                self.close_connection = True  # Rumpf evtl. nicht ganz gelesen
                erg = {"fehler": str(fehler)}
            self._antwort(200, json.dumps(erg, ensure_ascii=False).encode())

        def _scan(self):
            """Foto eines gedruckten Ablaufs (Rumpf = Bilddatei) -> {"zeilen": [...]} oder {"fehler"}.
            Geladen wird erst, wenn jemand die Zeilen im Dock prueft und bestaetigt."""
            import scan
            if self.headers.get("X-Liedfilter") != "1":
                self._antwort(403)
                return
            if self._handy() and not self._angemeldet():
                self._antwort(401)
                return
            try:
                laenge = int(self.headers.get("Content-Length", 0))
            except ValueError:
                laenge = 0
            if not 0 < laenge <= scan.MAX_BYTES:
                self._antwort(413)
                return
            daten = self.rfile.read(laenge)
            try:
                erg = {"zeilen": scan.erkennen(daten)}
            except ValueError as fehler:
                erg = {"fehler": str(fehler)}
            except Exception as fehler:
                log.warning("SCAN: Texterkennung fehlgeschlagen: %s", fehler)
                erg = {"fehler": f"Texterkennung nicht möglich ({fehler.__class__.__name__})"}
            self._antwort(200, json.dumps(erg, ensure_ascii=False).encode())

        def log_message(self, *args):  # keine Zeile pro Abfrage im Protokoll
            pass

    # Kurz warten, falls ein alter Liedfilter gerade beendet wird (OBS-Skript neu geladen)
    frist = time.monotonic() + warten_s
    while True:
        try:
            panel.server = _Server(("127.0.0.1", port), Handler)
            break
        except OSError:
            if time.monotonic() > frist:
                return None
            time.sleep(1)
    panel.server.daemon_threads = True
    # „localhost“ heisst zuerst ::1: Lauscht dort niemand, wartet mancher Browser (OBS-Dock, CEF 103) bei jeder
    # Verbindung bis zu 2 s, bevor er 127.0.0.1 nimmt - Knoepfe wirkten dann verzoegert (23.12.2026)
    try:
        panel.server6 = _Server6(("::1", port), Handler)
        panel.server6.daemon_threads = True
        threading.Thread(target=panel.server6.serve_forever, name="panel6", daemon=True).start()
    except OSError as fehler:
        log.debug("Bedienfeld auf ::1 nicht moeglich: %s", fehler)
    threading.Thread(target=panel.server.serve_forever, name="panel", daemon=True).start()
    log.info("Bedienfeld: http://localhost:%d", port)
    if fern is not None:
        try:
            fern.anwenden(Handler)
        except Exception as fehler:  # nie das Bedienfeld verhindern
            log.warning("HANDY: nicht gestartet: %s", fehler)
    return panel
