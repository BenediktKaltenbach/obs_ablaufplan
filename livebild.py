"""Live-Bild fuer die Handy-Ansicht: das Programm-Bild von OBS mit wenigen Bildern pro Sekunde.

Eigener Faden mit eigener WebSocket-Verbindung, damit der Liedfilter (liest selbst ca. alle 200 ms
die Liedtexte mit) nicht langsamer wird. Laeuft nur, solange jemand das Bild abfragt: 5 s ohne
Abfrage -> Verbindung zu (OBS wartet beim Beenden auf jede offene WebSocket-Verbindung).
Mehrere Handys bekommen dasselbe Bild, OBS rechnet also nur einmal.
"""
from __future__ import annotations

import base64
import logging
import threading
import time

log = logging.getLogger("liedfilter")

LEERLAUF_S = 5.0    # so lange ohne Abfrage -> Faden endet, Verbindung zu
FRISCH_S = 3.0      # aelteres Bild wird nicht mehr ausgeliefert


class LiveBild:
    def __init__(self, verbinden, breite: int = 480, takt_s: float = 0.2, qualitaet: int = 60):
        self._verbinden = verbinden          # () -> obsws_python.ReqClient
        self.breite, self.takt_s, self.qualitaet = breite, takt_s, qualitaet
        self.lock = threading.Lock()
        self._bild: bytes | None = None
        self._zeit = 0.0
        self._gefragt = 0.0
        self._faden: threading.Thread | None = None
        self.ende = threading.Event()

    def bild(self, warten_s: float = 1.5) -> bytes | None:
        """Neuestes JPEG (HTTP-Faden). Startet den Faden bei Bedarf und wartet kurz aufs erste Bild."""
        with self.lock:
            self._gefragt = time.monotonic()
            if self._faden is None or not self._faden.is_alive():
                self._bild = None  # nach einer Pause kein altes Bild zeigen
                self._faden = threading.Thread(target=self._lauf, name="livebild", daemon=True)
                self._faden.start()
        bis = time.monotonic() + warten_s
        while True:
            with self.lock:
                if self._bild is not None and time.monotonic() - self._zeit < FRISCH_S:
                    return self._bild
            if time.monotonic() > bis or self.ende.is_set():
                return None
            time.sleep(0.05)

    def _lauf(self) -> None:
        client, szene, szene_um = None, "", 0.0
        try:
            while not self.ende.is_set():
                with self.lock:
                    if time.monotonic() - self._gefragt > LEERLAUF_S:
                        return
                t0 = time.monotonic()
                try:
                    if client is None:
                        client = self._verbinden()
                    if t0 - szene_um > 1.0:
                        a = client.send("GetCurrentProgramScene", raw=True) or {}
                        szene = a.get("currentProgramSceneName") or a.get("sceneName") or ""
                        szene_um = t0
                    a = client.send("GetSourceScreenshot", {"sourceName": szene, "imageFormat": "jpg",
                                                            "imageWidth": self.breite,
                                                            "imageCompressionQuality": self.qualitaet}, raw=True)
                    daten = base64.b64decode(a["imageData"].split(",", 1)[1])
                    with self.lock:
                        self._bild, self._zeit = daten, time.monotonic()
                except Exception as fehler:
                    log.debug("Live-Bild: %s", fehler)
                    self._schliessen(client)
                    client = None
                    self.ende.wait(2.0)
                    continue
                self.ende.wait(max(0.0, self.takt_s - (time.monotonic() - t0)))
        finally:
            self._schliessen(client)

    @staticmethod
    def _schliessen(client) -> None:
        if client is not None:
            try:
                client.disconnect()
            except Exception:
                pass
