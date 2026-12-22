"""Live-Bild fuer die Handy-Ansicht: das Programm-Bild von OBS mit wenigen Bildern pro Sekunde.

Eigener Faden mit eigener WebSocket-Verbindung, damit der Liedfilter (liest selbst ca. alle 200 ms
die Liedtexte mit) nicht langsamer wird. Laeuft nur, solange jemand das Bild abfragt: 5 s ohne
Abfrage -> Verbindung zu (OBS wartet beim Beenden auf jede offene WebSocket-Verbindung).
Mehrere Handys bekommen dasselbe Bild, OBS rechnet also nur einmal.

Daneben auf Wunsch die Vorschau (halbe Bildrate): im Studiomodus die Vorschau-Szene von OBS,
sonst die Szene des naechsten Punkts im Ablauf (`naechste`).

Der Stream hat Vorrang: Meldet OBS, dass der Stream nicht nachkommt (Ueberlastung der Ausgabe
oder uebersprungene Bilder), sinkt das Live-Bild fuer DROSSEL_S auf DROSSEL_FPS.
"""
from __future__ import annotations

import base64
import logging
import threading
import time

log = logging.getLogger("liedfilter")

LEERLAUF_S = 5.0    # so lange ohne Abfrage -> Faden endet, Verbindung zu
FRISCH_S = 3.0      # aelteres Bild wird nicht mehr ausgeliefert
MAX_FPS = 15        # mehr rechnet OBS nicht, egal was ein Handy wuenscht
WUNSCH_S = 2.0      # Wunsch-Bildrate eines Handys gilt so lange
STREAM_PRUEFEN_S = 2.0   # so oft fragt das Live-Bild OBS nach dem Zustand des Streams
UEBERLAST_AB = 0.05      # outputCongestion (0..1) ab hier: drosseln
DROSSEL_FPS = 1.0
DROSSEL_S = 30.0         # so lange nach der letzten Ueberlastung gedrosselt


class LiveBild:
    def __init__(self, verbinden, breite: int = 480, takt_s: float = 0.2, qualitaet: int = 60, naechste=None):
        self._verbinden = verbinden          # () -> obsws_python.ReqClient
        self._naechste = naechste            # () -> Szene des naechsten Punkts ("" = keine)
        self._vbild: bytes | None = None     # Vorschau
        self._vzeit = 0.0
        self._vgefragt = 0.0
        self.szene_live = ""
        self.szene_vorschau = ""
        self.keine_vorschau = False          # Vorschau gefragt, aber es gibt keine (Kameras von Hand, kein Studiomodus)
        self.breite, self.takt_s, self.qualitaet = breite, takt_s, qualitaet
        self.lock = threading.Lock()
        self._bild: bytes | None = None
        self._zeit = 0.0
        self._gefragt = 0.0
        self._faden: threading.Thread | None = None
        self.ende = threading.Event()
        self._wuensche: list[tuple[float, float]] = []  # (Zeit, Bilder/s) der letzten Abfragen
        self._gedrosselt_bis = 0.0
        self._uebersprungen: int | None = None  # outputSkippedFrames beim letzten Blick

    def bild(self, fps: float | None = None, warten_s: float = 1.5, vorschau: bool = False) -> bytes | None:
        """Neuestes JPEG (HTTP-Faden). Startet den Faden bei Bedarf und wartet kurz aufs erste Bild.
        `fps`: gewuenschte Bildrate dieses Handys; OBS rechnet mit der hoechsten der letzten 2 s."""
        with self.lock:
            self._gefragt = jetzt = time.monotonic()
            if vorschau:
                self._vgefragt = jetzt
            if fps:
                self._wuensche = [w for w in self._wuensche if jetzt - w[0] < WUNSCH_S][-50:]
                self._wuensche.append((jetzt, min(MAX_FPS, max(0.5, float(fps)))))
            if self._faden is None or not self._faden.is_alive():
                self._bild = self._vbild = None  # nach einer Pause kein altes Bild zeigen
                self._faden = threading.Thread(target=self._lauf, name="livebild", daemon=True)
                self._faden.start()
        bis = time.monotonic() + warten_s
        while True:
            with self.lock:
                b, z = (self._vbild, self._vzeit) if vorschau else (self._bild, self._zeit)
                if b is not None and time.monotonic() - z < FRISCH_S:
                    return b
            if time.monotonic() > bis or self.ende.is_set():
                return None
            time.sleep(0.05)

    def _lauf(self) -> None:
        client, szene, szene_um, stream_um = None, "", 0.0, 0.0
        vszene, runde, vorher_mit = "", 0, False
        try:
            while not self.ende.is_set():
                with self.lock:
                    if time.monotonic() - self._gefragt > LEERLAUF_S:
                        return
                t0 = time.monotonic()
                try:
                    if client is None:
                        client = self._verbinden()
                    if t0 - stream_um > STREAM_PRUEFEN_S:
                        stream_um = t0
                        self._stream_pruefen(client)
                    mit_vorschau = t0 - self._vgefragt < LEERLAUF_S
                    # Vorschau gerade eingeschaltet: Szenen sofort lesen, nicht erst in bis zu 1 s
                    if t0 - szene_um > 1.0 or (mit_vorschau and not vorher_mit):
                        a = client.send("GetCurrentProgramScene", raw=True) or {}
                        szene = a.get("currentProgramSceneName") or a.get("sceneName") or ""
                        vszene = self._vorschau_szene(client) if mit_vorschau else ""
                        szene_um = t0
                        self.szene_live, self.szene_vorschau = szene, vszene
                        self.keine_vorschau = mit_vorschau and not vszene
                    vorher_mit = mit_vorschau
                    daten = self._schuss(client, szene)
                    with self.lock:
                        self._bild, self._zeit = daten, time.monotonic()
                    runde += 1
                    # Vorschau mit halber Rate - aber sofort, wenn keine frische da ist (sonst wartet das Handy zu lange)
                    with self.lock:
                        v_alt = self._vbild is None or time.monotonic() - self._vzeit > FRISCH_S / 2
                    if mit_vorschau and vszene and (runde % 2 == 0 or v_alt):
                        daten = self._schuss(client, vszene)
                        with self.lock:
                            self._vbild, self._vzeit = daten, time.monotonic()
                    elif not vszene:
                        with self.lock:
                            self._vbild = None
                except Exception as fehler:
                    log.debug("Live-Bild: %s", fehler)
                    self._schliessen(client)
                    client = None
                    self.ende.wait(2.0)
                    continue
                self.ende.wait(max(0.0, self._takt() - (time.monotonic() - t0)))
        finally:
            self._schliessen(client)

    def _schuss(self, client, szene: str) -> bytes:
        a = client.send("GetSourceScreenshot", {"sourceName": szene, "imageFormat": "jpg",
                                                "imageWidth": self.breite,
                                                "imageCompressionQuality": self.qualitaet}, raw=True)
        return base64.b64decode(a["imageData"].split(",", 1)[1])

    def _vorschau_szene(self, client) -> str:
        """Studiomodus: die Vorschau von OBS. Sonst: Szene des naechsten Punkts (oder keine)."""
        try:
            if (client.send("GetStudioModeEnabled", raw=True) or {}).get("studioModeEnabled"):
                a = client.send("GetCurrentPreviewScene", raw=True) or {}
                return a.get("currentPreviewSceneName") or a.get("sceneName") or ""
        except Exception as fehler:
            log.debug("Live-Bild: Studiomodus nicht gelesen: %s", fehler)
        try:
            return (self._naechste() or "") if self._naechste else ""
        except Exception as fehler:
            log.debug("Live-Bild: naechste Szene nicht ermittelt: %s", fehler)
            return ""

    @property
    def gedrosselt(self) -> bool:
        return time.monotonic() < self._gedrosselt_bis

    def _stream_pruefen(self, client) -> None:
        """Kommt der Stream nicht nach? Dann hat er Vorrang: Live-Bild drosseln."""
        try:
            s = client.send("GetStreamStatus", raw=True) or {}
        except Exception as fehler:
            log.debug("Live-Bild: Stream-Zustand nicht gelesen: %s", fehler)
            return
        if not s.get("outputActive"):
            self._uebersprungen = None
            return
        ueberlast = float(s.get("outputCongestion") or 0.0)
        weg = s.get("outputSkippedFrames")
        neu_weg = weg is not None and self._uebersprungen is not None and weg > self._uebersprungen
        self._uebersprungen = weg
        if ueberlast >= UEBERLAST_AB or neu_weg:
            if not self.gedrosselt:
                log.info("Live-Bild gedrosselt: Stream kommt nicht nach (Ueberlastung %.0f %%%s)",
                         ueberlast * 100, ", Bilder uebersprungen" if neu_weg else "")
            self._gedrosselt_bis = time.monotonic() + DROSSEL_S

    def _takt(self) -> float:
        jetzt = time.monotonic()
        with self.lock:
            w = [f for z, f in self._wuensche if jetzt - z < WUNSCH_S]
        takt = 1.0 / max(w) if w else self.takt_s
        return max(takt, 1.0 / DROSSEL_FPS) if self.gedrosselt else takt

    @staticmethod
    def _schliessen(client) -> None:
        if client is not None:
            try:
                client.disconnect()
            except Exception:
                pass
