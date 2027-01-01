"""Test der Handy-Bedienung (fernbedienung.py, panel.py) ueber echtes HTTP.

Der Handy-Server laeuft im Test nur auf 127.0.0.1 (keine Firewall-Abfrage); alles, was ueber ihn
kommt, gilt trotzdem als „vom Handy“.

Aufruf: .venv\\Scripts\\python.exe test_handy.py
"""

from __future__ import annotations

import http.client
import json
import socket
import sys
import tempfile
import time
from pathlib import Path

import ablauf as ab
import panel as pn
from fernbedienung import Fernbedienung, _wlan_text

fehler = 0


def pruefe(bedingung, text: str) -> None:
    global fehler
    print(("  ok    " if bedingung else "  FEHLER ") + text)
    fehler += not bedingung


def freier_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def anfrage(port, methode, pfad, daten=None, kopf=None):
    """(Status, Kopfzeilen, Text) ohne Weiterleitungen zu folgen."""
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    c.request(methode, pfad, body=daten, headers=kopf or {})
    r = c.getresponse()
    text = r.read().decode("utf-8", "replace")
    c.close()
    return r.status, dict(r.getheaders()), text


def befehl(port, b, cookie=None):
    kopf = {"X-Liedfilter": "1", "Content-Type": "application/json"}
    if cookie:
        kopf["Cookie"] = cookie
    return anfrage(port, "POST", "/befehl", json.dumps(b), kopf)[0]


def login(port, pin):
    return anfrage(port, "POST", "/login", f"pin={pin}", {"Content-Type": "application/x-www-form-urlencoded"})


def status(port, cookie=None):
    s, _, t = anfrage(port, "GET", "/ablauf/status", kopf={"Cookie": cookie} if cookie else {})
    return s, (json.loads(t) if s == 200 else None)


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        lokal, netz = freier_port(), freier_port()
        fern = Fernbedienung(tmp / "fern.json", netz, host="127.0.0.1")
        p = pn.starte_panel(lokal, fern=fern)
        p.ablauf = ab.Ablauf(tmp, tmp / "stand.json", {})

        print("1) Immer an, ohne Schalter")
        befehl(lokal, {"aktion": "fern_an", "wert": False})
        pruefe(fern.server is not None, "alter Ausschalt-Befehl (noch offene Seite) wirkt nicht")

        print("2) Beim ersten Start: PIN vergeben")
        h = status(lokal)[1]["handy"]
        pruefe(h["laeuft"] and len(h["pin"]) == 4 and h["pin"].isdigit(), f"läuft, PIN mit 4 Ziffern ({len(h['pin'])})")
        pruefe(h["qr"].startswith("<svg") and h["qr_paket"], "QR-Code der Adresse da")
        pin = h["pin"]

        print("3) Ohne Anmeldung")
        s, k, _ = anfrage(netz, "GET", "/ablauf")
        pruefe(s == 303 and k.get("Location") == "/login", "Seite → Anmeldung")
        pruefe(status(netz)[0] == 401, "Status: 401")
        pruefe(befehl(netz, {"aktion": "ablauf_automatik", "wert": False}) == 401, "Befehl: 401")
        s, _, t = anfrage(netz, "GET", "/login")
        pruefe(s == 200 and 'name="pin"' in t, "Anmeldeseite")

        print("4) Falsche PIN, Sperre")
        falsch = "0000" if pin != "0000" else "1111"
        s, k, t = login(netz, falsch)
        pruefe(s == 200 and "PIN falsch" in t and "Set-Cookie" not in k, "falsche PIN: kein Zugang")
        for _ in range(4):
            s, k, t = login(netz, falsch)
        pruefe("gesperrt" in t, "nach 5 Versuchen gesperrt")
        s, k, t = login(netz, pin)
        pruefe(s == 200 and "Set-Cookie" not in k and "wieder" in t, "auch die richtige PIN wartet die Sperre ab")

        print("5) Eigene PIN (hebt die Sperre auf), anmelden")
        befehl(lokal, {"aktion": "fern_pin", "pin": "2468"})
        s, k, _ = login(netz, "2468")
        cookie = k.get("Set-Cookie", "").split(";")[0]
        pruefe(s == 303 and cookie.startswith("lf_handy=") and "HttpOnly" in k.get("Set-Cookie", ""), "angemeldet, Cookie gesetzt")
        s, _, t = anfrage(netz, "GET", "/ablauf", kopf={"Cookie": cookie})
        pruefe(s == 200 and "<title>Ablauf</title>" in t, "Ablauf-Seite auf dem Handy")
        s, st = status(netz, cookie)
        pruefe(s == 200 and "handy" not in st, "Status ohne Handy-Einstellungen (PIN bleibt am Rechner)")
        vorher = p.ablauf.automatik
        befehl(netz, {"aktion": "ablauf_automatik", "wert": not vorher}, cookie)
        pruefe(p.ablauf.automatik is (not vorher), "Befehl vom Handy wirkt")
        print("5b) Android-App (APK) ohne Anmeldung, mit Version; QR nur wenn da")
        import panel as panel_modul

        alt = panel_modul.APK, panel_modul.APK_VERSION
        with tempfile.TemporaryDirectory() as td:
            panel_modul.APK = Path(td) / "Regie.apk"
            panel_modul.APK_VERSION = Path(td) / "version.json"
            s, _, _ = anfrage(netz, "GET", "/app.apk")
            pruefe(s == 404 and not fern.schnappschuss()["apk_qr"], "keine APK: 404, kein QR-Code")
            panel_modul.APK.write_bytes(b"PK-test")
            panel_modul.APK_VERSION.write_text('{"version": 7, "datum": "22.12.2026"}', encoding="utf-8")
            s, k, t = anfrage(netz, "GET", "/app.apk")
            pruefe(s == 200 and t == "PK-test" and "android" in k.get("Content-Type", ""), "APK ohne Anmeldung")
            s, _, t = anfrage(netz, "GET", "/app/apk-version")
            pruefe(s == 200 and json.loads(t)["version"] == 7, "Version abfragbar")
            fs = fern.schnappschuss()
            pruefe(fs["apk_qr"].startswith("<svg") and fs["apk_version"] == 7, "dritter QR-Code mit Version")
        panel_modul.APK, panel_modul.APK_VERSION = alt
        pruefe(befehl(netz, {"aktion": "beenden"}, cookie) == 403 and not p.ende.is_set(), "Beenden vom Handy: gesperrt")
        pruefe(befehl(netz, {"aktion": "fern_pin", "pin": "1357"}, cookie) == 403 and fern.pin == "2468",
               "Handy-Einstellungen vom Handy: gesperrt")

        print("6) Gemerkt (nach Neustart)")
        f2 = Fernbedienung(tmp / "fern.json", freier_port(), host="127.0.0.1")
        pruefe(f2.pin == "2468" and f2.angemeldet(cookie.split("=", 1)[1]), "PIN und Anmeldung")

        print("7) Neue PIN meldet ab")
        befehl(lokal, {"aktion": "fern_pin", "neu": True})
        pruefe(status(netz, cookie)[0] == 401, "altes Handy abgemeldet")
        pruefe(status(lokal)[1]["handy"]["pin"] != "2468", "neue PIN")
        s, k2, _ = login(netz, status(lokal)[1]["handy"]["pin"])
        cookie2 = k2.get("Set-Cookie", "").split(";")[0]

        print("8) WLAN-QR")
        h = status(lokal)[1]["handy"]
        pruefe(not h["wlan_qr"], "ohne gespeichertes WLAN kein Code")
        befehl(lokal, {"aktion": "fern_wlan", "name": "Kirche", "passwort": "geheim;1"})
        h = status(lokal)[1]["handy"]
        pruefe(h["wlan_qr"].startswith("<svg") and h["wlan_passwort"] and h["wlan_name"] == "Kirche", "WLAN-Code da")
        pruefe("geheim" not in json.dumps(h), "Passwort steht nicht im Status")
        pruefe(_wlan_text("a;b", "p:w") == "WIFI:T:WPA;S:a\\;b;P:p\\:w;;", "Sonderzeichen maskiert")

        print("8b) Port belegt: später von selbst neu versuchen")
        with socket.socket() as belegt:
            belegt.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            belegt.bind(("127.0.0.1", 0))
            belegt.listen()
            f3 = Fernbedienung(tmp / "fern3.json", belegt.getsockname()[1], host="127.0.0.1")
            f3.anwenden(fern.handler)
            pruefe(f3.server is None and f3.schnappschuss()["fehler"], "belegt: Meldung")
        f3._start_um -= 60
        pruefe(f3.schnappschuss()["laeuft"], "wieder frei: läuft")
        f3.stoppen()
        f3._start_um -= 60
        pruefe(not f3.schnappschuss()["laeuft"], "nach dem Beenden startet er nicht wieder")

        print("8c) Band-Code fuer den Monitor-Mix: ohne PIN, nur Aux-Sends (Nutzer, 01.01.2027)")
        import mischer as mischer_modul
        from types import SimpleNamespace

        class _Pult:
            aus, beobachter, mitleser = 1, [], []

            def __init__(self):
                self.lang = []

            def _sysex(self, d):
                self.lang.append(d)
                return True
        pult = _Pult()
        p.mischer = mischer_modul.Mischer(SimpleNamespace(pult=pult, verbunden=True, automatisch=False, soll=lambda: {},
                                                          kanaele=[{"name": "Gitarre", "kanal": "5"}, {"name": "Gesang", "kanal": "6"}]),
                                          tmp / "mischer.json")
        k = fern.monitor_schluessel
        pruefe(len(k) >= 10, "Band-Schlüssel beim ersten Start vergeben")
        s, kopf, _ = anfrage(netz, "GET", f"/monitor?k={k}")
        band = kopf.get("Set-Cookie", "").split(";")[0]
        pruefe(s == 303 and kopf.get("Location") == "/monitor" and band.startswith("lf_monitor="), "Code scannen: Cookie, Schlüssel weg aus der Adresse")
        s, _, t = anfrage(netz, "GET", "/monitor", kopf={"Cookie": band})
        pruefe(s == 200 and "<title>Monitor</title>" in t, "Monitor-Seite")
        s, _, t = anfrage(netz, "GET", "/monitor/status?aux=2", kopf={"Cookie": band})
        d = json.loads(t) if s == 200 else {}
        pruefe(s == 200 and d.get("aux") == 2 and [x["nr"] for x in d["kanaele"]] == [5, 6], "Status: Aux 2, nur Pult-Kanäle")
        _r = befehl(netz, {"aktion": "ton_send", "aux": 2, "kanal": 5, "wert": 700}, band)
        pruefe(_r in (200, 204)
               and p.mischer.sends.get((2, 5)) == 700, "Aux-Send setzen geht")
        pruefe(befehl(netz, {"aktion": "ton_setzen", "kanal": 5, "param": "on", "wert": 0}, band) == 401, "ON-Taste des Kanals: nein")
        pruefe(befehl(netz, {"aktion": "ablauf_weiter"}, band) == 401, "Ablauf: nein")
        pruefe(status(netz, band)[0] == 401 and anfrage(netz, "GET", "/app", kopf={"Cookie": band})[0] == 303, "Ablauf-Status und App: nein")
        s, _, t = anfrage(netz, "GET", "/monitor/qr", kopf={"Cookie": band})
        pruefe(s == 200 and "qr" in json.loads(t), "QR zum Weiterzeigen abrufbar")
        s, _, t = anfrage(netz, "GET", "/monitor?k=falsch")
        pruefe(s == 200 and "gilt nicht" in t, "falscher Code: Hinweis")
        s, _, _ = anfrage(netz, "GET", "/monitor/status")
        pruefe(s == 401, "ohne Code: 401")
        s, _, _ = anfrage(netz, "GET", "/monitor/status?aux=1", kopf={"Cookie": cookie2})
        pruefe(s == 200, "mit PIN angemeldet geht der Monitor auch")
        pruefe(befehl(netz, {"aktion": "fern_monitor_neu"}, band) == 401 and fern.monitor_schluessel == k, "neuer Code nicht vom Handy")
        befehl(lokal, {"aktion": "fern_monitor_neu"})
        pruefe(fern.monitor_schluessel != k and anfrage(netz, "GET", "/monitor/status", kopf={"Cookie": band})[0] == 401,
               "Neuer Band-Code: alter gilt nicht mehr")
        p.mischer = None

        print("9) Beenden des Plugins")
        fern.stoppen()
        time.sleep(0.2)
        try:
            anfrage(netz, "GET", "/login")
            pruefe(False, "Handy-Server aus")
        except OSError:
            pruefe(True, "Handy-Server aus")
        print("10) Eigenstaendig (Autostart): endet nicht mit OBS")
        p.eigenstaendig = True
        befehl(lokal, {"aktion": "beenden", "von": "obs"})
        pruefe(not p.ende.is_set(), "Beenden vom OBS-Skript: laeuft weiter")
        import obs_dock
        alt_laeuft = obs_dock.obs_laeuft
        obs_dock.obs_laeuft = lambda: True
        befehl(lokal, {"aktion": "obs_starten"})
        pruefe(p.ablauf.obs_start_text and "schon" in p.ablauf.obs_start_text[0], "OBS starten, wenn es schon laeuft: nichts")
        obs_dock.obs_laeuft = alt_laeuft
        p.ablauf.obs_zustand(False)
        st = status(lokal)[1]
        pruefe(st["obs_laeuft"] is False and "schon" in st["obs_start"], "Dock sieht: OBS zu, Rueckmeldung")
        p.eigenstaendig = False
        befehl(lokal, {"aktion": "beenden", "von": "obs"})
        pruefe(p.ende.is_set(), "mit OBS gestartet: Beenden vom OBS-Skript wirkt")
        p.server.shutdown()
        p.server.server_close()
    print("\nAlles in Ordnung" if not fehler else f"\n{fehler} FEHLER")
    return 1 if fehler else 0


if __name__ == "__main__":
    sys.exit(main())
