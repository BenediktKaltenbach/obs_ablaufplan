"""Bedienfeld fuer OBS als kleine lokale Webseite.

Der Liedfilter liefert die Seite selbst aus (http://localhost:8765). In OBS wird
sie ueber dock.html eingebunden, das wartet, bis der Liedfilter laeuft
(siehe ANLEITUNG.md).

Nur auf 127.0.0.1 erreichbar. Befehle brauchen den Kopf "X-Liedfilter: 1" -
den kann eine fremde Webseite im Browser nicht mitschicken, ohne dass der
Server es per CORS erlaubt (tut er nicht). So kann keine Webseite, die zufaellig
auf dem Kirchenrechner offen ist, den Filter umschalten.

Der Port dient zugleich als Sperre: Ist er belegt, laeuft schon ein Liedfilter.
"""

from __future__ import annotations

import json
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


class _Server(ThreadingHTTPServer):
    # Ohne das darf unter Windows ein zweiter Prozess denselben Port belegen
    # (SO_REUSEADDR) - dann liefen zwei Liedfilter gleichzeitig.
    allow_reuse_address = False

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class Panel:
    def __init__(self):
        self.sitzung: Sitzung | None = None   # None = Liedfilter laedt noch
        self.ablauf = None                    # Ablauf-Dock (ablauf.Ablauf)
        self.ende = threading.Event()         # Befehl "beenden" (z. B. vom OBS-Skript)
        self.server: ThreadingHTTPServer | None = None


def starte_panel(port: int, warten_s: float = 10) -> Panel | None:
    """None, wenn der Port belegt bleibt - dann laeuft schon ein Liedfilter."""
    panel = Panel()

    class Handler(BaseHTTPRequestHandler):
        def _antwort(self, code: int, daten: bytes = b"", art: str = "application/json") -> None:
            self.send_response(code)
            self.send_header("Content-Type", art)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(daten)))
            self.end_headers()
            self.wfile.write(daten)

        def do_GET(self):
            pfad = self.path.split("?", 1)[0]
            if pfad in ("/", "/index.html"):
                self._antwort(200, SEITE.read_bytes(), "text/html; charset=utf-8")
            elif pfad == "/status":
                stand = panel.sitzung.schnappschuss() if panel.sitzung else {"laedt": True}
                self._antwort(200, json.dumps(stand, ensure_ascii=False).encode())
            elif pfad in ("/ablauf", "/ablauf/"):
                self._antwort(200, ABLAUF_SEITE.read_bytes(), "text/html; charset=utf-8")
            elif pfad == "/ablauf/medien":  # Bildauswahl im Ablauf-Dock
                from urllib.parse import parse_qs, urlsplit
                q = parse_qs(urlsplit(self.path).query).get("q", [""])[0][:100]
                liste = panel.ablauf.medien_auswahl(q) if panel.ablauf else {"eintraege": [], "gesamt": 0}
                self._antwort(200, json.dumps(liste, ensure_ascii=False).encode())
            elif pfad == "/ablauf/status":
                stand = panel.ablauf.schnappschuss() if panel.ablauf else {"laedt": True}
                self._antwort(200, json.dumps(stand, ensure_ascii=False).encode())
            else:
                self._antwort(404)

        def do_POST(self):
            if self.path != "/befehl" or self.headers.get("X-Liedfilter") != "1":
                self._antwort(403)
                return
            try:
                laenge = int(self.headers.get("Content-Length", 0))
                befehl = json.loads(self.rfile.read(min(laenge, 10000)) or b"{}")
            except ValueError:
                self._antwort(400)
                return
            if not isinstance(befehl, dict):
                self._antwort(400)
                return
            if befehl.get("aktion") == "beenden":
                log.info("Beenden angefordert (Bedienfeld/OBS-Skript)")
                panel.ende.set()
            elif str(befehl.get("aktion", "")).startswith(("ablauf_", "mikro_")):  # Ablauf-Dock (mit Mikros)
                if panel.ablauf is not None:
                    panel.ablauf.befehl(befehl)  # aendert nur Zustand; OBS schaltet der Hauptfaden
            elif panel.sitzung is not None:
                panel.sitzung.befehle.put(befehl)
            self._antwort(204)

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
    threading.Thread(target=panel.server.serve_forever, name="panel", daemon=True).start()
    log.info("Bedienfeld: http://localhost:%d", port)
    return panel
