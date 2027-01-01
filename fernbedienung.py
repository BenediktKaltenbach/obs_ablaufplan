"""Handy-Bedienung im WLAN: ein zweiter Webserver (Port 8766, alle Netzwerkkarten), nur mit PIN.

- Das Bedienfeld fuer OBS bleibt auf 127.0.0.1:8765 und braucht keine PIN.
- Der zweite Server laeuft immer mit (Nutzer, 25.12.2026: kein Schalter). Fehlt eine PIN, wird beim
  ersten Start eine zufaellige vergeben. Er liefert dieselben Seiten, aber erst nach der PIN. Danach merkt sich das Handy die Anmeldung
  (Cookie, ein Jahr). Neue PIN oder „Alle abmelden“ meldet alle Handys ab.
- Schutz gegen Durchprobieren: nach 5 falschen PINs 60 s Sperre je Geraet, jede weitere Runde
  doppelt so lang (bis 1 h). Beenden und die Einstellungen der Handy-Bedienung gehen nur am
  Rechner selbst.
- QR-Codes (Adresse und WLAN) fuer das Dock: Paket segno. Fehlt es, zeigt das Dock nur Text.
- Monitor-Mix fuer die Band (monitor.html, Nutzer 01.01.2027): eigener QR-Code mit Schluessel statt PIN. Er
  oeffnet nur die Monitor-Seite und erlaubt nur Aux-Sends (kein Ablauf, kein Stream, keine ON-Tasten). Wer ihn
  hat, kann ihn weiterzeigen. „Neuer Band-Code“ macht alle alten ungueltig.
- Gespeichert in fernbedienung.json (nicht im Git): PIN, Anmeldungen, WLAN-Name und
  -Passwort (nur fuer den WLAN-QR-Code; das Passwort wird nie protokolliert).
"""

from __future__ import annotations

import json
import logging
import re
import secrets
import socket
import subprocess
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

log = logging.getLogger("liedfilter")

PORT = 8766
DATEI = Path(__file__).with_name("fernbedienung.json")
VERSUCHE = 5          # falsche PINs bis zur Sperre
SPERRE_S = 60         # erste Sperre, danach jeweils doppelt
SPERRE_MAX_S = 3600
NEU_VERSUCHEN_S = 30  # Port belegt: so oft neu versuchen


def _apk_version() -> dict:
    from panel import apk_version  # spaet: panel importiert dieses Modul
    return apk_version()


QR_PX = 150  # Anzeigegroesse der QR-Codes im Dock


def _qr_svg(text: str) -> str:
    try:
        import segno
    except ImportError:
        return ""
    q = segno.make(text, error="m", micro=False)
    svg = q.svg_inline(scale=4, dark="#000", light="#fff", border=3)
    # Immer gleich gross anzeigen, egal wie viele Punkte der Code hat (WLAN-Code ist dichter)
    w, h = q.symbol_size(scale=4, border=3)
    return svg.replace(f'<svg width="{w}" height="{h}"', f'<svg viewBox="0 0 {w} {h}" width="{QR_PX}" height="{QR_PX}"', 1)


def _wlan_text(name: str, passwort: str) -> str:
    def esc(s: str) -> str:
        return re.sub(r'([\\;,:"])', r"\\\1", s)
    if passwort:
        return f"WIFI:T:WPA;S:{esc(name)};P:{esc(passwort)};;"
    return f"WIFI:T:nopass;S:{esc(name)};;"


def wlan_jetzt() -> str:
    """Name des WLANs, mit dem dieser Rechner gerade verbunden ist ("" = keins, z. B. Kabel)."""
    try:
        aus = subprocess.run(["netsh", "wlan", "show", "interfaces"], capture_output=True, timeout=5,
                             stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        text = aus.stdout.decode("oem", errors="replace") if aus.stdout else ""
    except (OSError, subprocess.SubprocessError, LookupError):
        return ""
    m = re.search(r"^\s*SSID\s*:\s*(.+?)\s*$", text, re.MULTILINE)
    return m.group(1) if m else ""


def lan_adressen() -> list[str]:
    """IPv4-Adressen dieses Rechners im Netz, die wahrscheinlichste zuerst."""
    adressen = []
    try:  # Adresse der Verbindung ins Netz (UDP-connect sendet nichts)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            adressen.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            adressen.append(info[4][0])
    except OSError:
        pass
    gut = []
    for a in adressen:
        if a not in gut and not a.startswith(("127.", "169.254.", "0.")):
            gut.append(a)
    return gut


class Fernbedienung:
    def __init__(self, datei: Path = DATEI, port: int = PORT, host: str = "0.0.0.0"):
        self.datei, self.port, self.host = datei, port, host
        self.lock = threading.Lock()
        self.pin = ""
        self.anmeldungen: dict[str, float] = {}   # Token -> Zeitpunkt der Anmeldung
        self.wlan_name = ""
        self.wlan_passwort = ""
        self.monitor_schluessel = ""
        self.fehler = ""
        self.handler = None                         # Handler-Klasse des Bedienfelds (panel.py)
        self.server: ThreadingHTTPServer | None = None
        self._beendet = False
        self._start_lock = threading.Lock()
        self._start_um = 0.0
        self._fehlversuche: dict[str, list] = {}    # IP -> [Anzahl, gesperrt bis]
        self._qr_cache: dict[str, str] = {}
        self._wlan_jetzt, self._wlan_um = "", 0.0
        self._laden()

    # --- Speichern -------------------------------------------------------------------------
    def _laden(self) -> None:
        try:
            d = json.loads(self.datei.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        self.pin = str(d.get("pin", ""))
        self.anmeldungen = {str(k): float(v) for k, v in (d.get("anmeldungen") or {}).items()}
        self.wlan_name = str(d.get("wlan_name", ""))
        self.wlan_passwort = str(d.get("wlan_passwort", ""))
        self.monitor_schluessel = str(d.get("monitor_schluessel", ""))

    def _speichern(self) -> None:
        daten = {"pin": self.pin, "anmeldungen": self.anmeldungen,
                 "wlan_name": self.wlan_name, "wlan_passwort": self.wlan_passwort,
                 "monitor_schluessel": self.monitor_schluessel}
        try:
            neu = self.datei.with_suffix(".tmp")
            neu.write_text(json.dumps(daten, ensure_ascii=False, indent=1), encoding="utf-8")
            neu.replace(self.datei)
        except OSError as fehler:
            log.warning("HANDY: nicht gespeichert: %s", fehler)

    # --- Anmelden --------------------------------------------------------------------------
    def anmelden(self, ip: str, pin: str) -> tuple[str | None, str]:
        """(Token, "") bei richtiger PIN, sonst (None, Meldung)."""
        jetzt = time.time()
        with self.lock:
            anzahl, bis = self._fehlversuche.get(ip, [0, 0.0])
            if jetzt < bis:
                return None, f"Zu viele falsche Versuche – in {int(bis - jetzt) + 1} s wieder."
            if self.pin and secrets.compare_digest(str(pin).strip(), self.pin):
                self._fehlversuche.pop(ip, None)
                token = secrets.token_urlsafe(24)
                self.anmeldungen[token] = jetzt
                self._speichern()
                log.info("HANDY: angemeldet (%s)", ip)
                return token, ""
            anzahl += 1
            meldung = "PIN falsch."
            if anzahl % VERSUCHE == 0:
                sperre = min(SPERRE_MAX_S, SPERRE_S * 2 ** (anzahl // VERSUCHE - 1))
                bis = jetzt + sperre
                meldung = f"PIN {anzahl}-mal falsch – {sperre} s gesperrt."
                log.warning("HANDY: %d falsche PINs von %s - %d s gesperrt", anzahl, ip, sperre)
            self._fehlversuche[ip] = [anzahl, bis]
            return None, meldung

    def angemeldet(self, token: str | None) -> bool:
        with self.lock:
            return bool(token) and token in self.anmeldungen

    def monitor_ok(self, schluessel: str | None) -> bool:
        """Schluessel des Band-QR-Codes (nur Monitor-Mix)."""
        with self.lock:
            return bool(schluessel) and bool(self.monitor_schluessel) and secrets.compare_digest(str(schluessel), self.monitor_schluessel)

    def monitor_adresse(self) -> str:
        adressen = lan_adressen() if self.server else []
        return f"http://{adressen[0]}:{self.port}/monitor?k={self.monitor_schluessel}" if adressen and self.monitor_schluessel else ""

    def monitor_qr(self) -> str:
        a = self.monitor_adresse()
        return self._qr(a) if a else ""

    # --- Server ----------------------------------------------------------------------------
    def _starten(self) -> None:
        with self._start_lock:
            self._starten_gesperrt()

    def _starten_gesperrt(self) -> None:
        if self.server is not None or self.handler is None or self._beendet:
            return
        self._start_um = time.monotonic()
        try:
            server = ThreadingHTTPServer((self.host, self.port), self.handler)
        except OSError as fehler:
            self.fehler = f"Port {self.port} nicht frei: {fehler}"
            log.warning("HANDY: %s", self.fehler)
            return
        server.daemon_threads = True
        server.fern = self  # der Handler erkennt daran den Handy-Server
        self.server, self.fehler = server, ""
        threading.Thread(target=server.serve_forever, name="handy", daemon=True).start()
        log.info("HANDY: Bedienung im Netz an (Port %d)", self.port)

    def stoppen(self) -> None:
        with self._start_lock:
            self._beendet = True
            server, self.server = self.server, None
        if server is not None:
            server.shutdown()
            server.server_close()
            log.info("HANDY: Bedienung im Netz aus")

    def anwenden(self, handler) -> None:
        """Beim Start des Bedienfelds: Server starten (immer an), noetigenfalls mit neuer PIN."""
        self.handler = handler
        if not self.pin or not self.monitor_schluessel:
            self.pin = self.pin or f"{secrets.randbelow(10000):04d}"
            self.monitor_schluessel = self.monitor_schluessel or secrets.token_urlsafe(9)
            self._speichern()
        self._starten()

    # --- Befehle aus dem Dock (nur am Rechner selbst) ------------------------------------
    def befehl(self, b: dict) -> None:
        a = b.get("aktion")
        if a == "fern_pin":
            pin = str(b.get("pin", "")).strip() if not b.get("neu") else f"{secrets.randbelow(10000):04d}"
            if re.fullmatch(r"\d{4,8}", pin):
                with self.lock:
                    self.pin, self.anmeldungen = pin, {}
                    self._fehlversuche.clear()
                self._speichern()
                log.info("HANDY: neue PIN, alle Handys abgemeldet")
        elif a == "fern_abmelden":
            with self.lock:
                self.anmeldungen = {}
            self._speichern()
            log.info("HANDY: alle Handys abgemeldet")
        elif a == "fern_monitor_neu":  # alle weitergegebenen Band-Codes ungueltig
            with self.lock:
                self.monitor_schluessel = secrets.token_urlsafe(9)
            self._speichern()
            log.info("HANDY: neuer Band-Code fuer den Monitor-Mix")
        elif a == "fern_wlan":
            self.wlan_name = str(b.get("name", "")).strip()[:64]
            if "passwort" in b:
                self.wlan_passwort = str(b.get("passwort", ""))[:128]
            self._speichern()

    # --- Anzeige im Dock --------------------------------------------------------------------
    def _qr(self, text: str) -> str:
        if text not in self._qr_cache:
            if len(self._qr_cache) > 20:
                self._qr_cache.clear()
            self._qr_cache[text] = _qr_svg(text)
        return self._qr_cache[text]

    def schnappschuss(self) -> dict:
        jetzt = time.monotonic()
        if jetzt - self._wlan_um > 30:
            self._wlan_jetzt, self._wlan_um = wlan_jetzt(), jetzt
        if self.server is None and jetzt - self._start_um > NEU_VERSUCHEN_S:
            self._starten()
        adressen = lan_adressen() if self.server else []
        adresse = f"http://{adressen[0]}:{self.port}/app" if adressen else ""  # App: Ablauf | Ton | SongBeamer
        wlan = self.wlan_name or self._wlan_jetzt
        return {
            "laeuft": self.server is not None, "fehler": self.fehler,
            "pin": self.pin, "adresse": adresse,
            "weitere": [f"http://{a}:{self.port}/app" for a in adressen[1:]],
            "qr": self._qr(adresse) if adresse else "",
            "angemeldet": len(self.anmeldungen),
            "wlan_name": wlan, "wlan_gespeichert": bool(self.wlan_name), "wlan_passwort": bool(self.wlan_passwort),
            # WLAN-Code erst, wenn gespeichert (sonst fehlte das Passwort)
            "wlan_qr": self._qr(_wlan_text(self.wlan_name, self.wlan_passwort)) if self.wlan_name else "",
            "qr_paket": bool(self._qr("x")),
            # Android-App (Huelle): zum ersten Installieren und fuer Updates dieselbe Adresse
            "apk_qr": self._qr(adresse.replace("/app", "/app.apk")) if adresse and _apk_version() else "",
            "apk_version": _apk_version().get("version"),
            # Monitor-Mix fuer die Band: eigene Reihe im Dock, ohne PIN, nur Aux-Sends
            "monitor_qr": self.monitor_qr(),
        }


LOGIN_SEITE = """<!DOCTYPE html>
<html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Ablauf – Anmelden</title>
<style>
 body { margin: 0; padding: 24px; background: #1b1c22; color: #e8e9ee; font: 16px/1.4 "Segoe UI", system-ui, sans-serif; }
 form { max-width: 320px; margin: 10vh auto; display: flex; flex-direction: column; gap: 12px; }
 h1 { font-size: 20px; margin: 0; }
 input { font: inherit; font-size: 28px; letter-spacing: .4em; text-align: center; padding: 10px; border-radius: 8px;
         border: 1px solid #363944; background: #262830; color: #e8e9ee; }
 button { font: inherit; padding: 12px; border-radius: 8px; border: 1px solid #4a8fe0; background: #1d3150; color: #cfe2fb; }
 .meldung { color: #ffb3b0; min-height: 1.4em; }
 .leise { color: #9a9eab; font-size: 13px; }
</style></head><body>
<form method="post" action="/login">
 <h1>Ablauf – Handy-Bedienung</h1>
 <input name="pin" type="password" inputmode="numeric" pattern="[0-9]*" autocomplete="off" autofocus placeholder="PIN" maxlength="8">
 <button>Anmelden</button>
 <div class="meldung">%MELDUNG%</div>
 <div class="leise">Die PIN steht in OBS im Ablauf-Dock unter „Handy“.</div>
</form></body></html>
"""
