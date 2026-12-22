"""Abhoeren am Handy: den Ton, den OBS in den Stream schickt, live (ohne YouTube-Verzoegerung).

OBS gibt seinen Stream-Ton nicht ueber den WebSocket heraus. Weg: In OBS ist ein eigenes
Monitoring-Geraet eingestellt (Einstellungen -> Audio -> Monitoring-Geraet, z. B. ein virtuelles
Kabel oder ein unbenutzter Ausgang), und die Quellen des Streams stehen auf "Monitor und Ausgabe".
Dieses Modul nimmt das Geraet per WASAPI-Loopback auf und reicht den Ton roh an die Handys weiter
(PCM 16 bit, 48 kHz, Stereo; ca. 1,5 Mbit/s im WLAN, nicht ins Internet).

NIE das Monitoring-Geraet auf Lautsprecher im Raum legen - sonst hoert die Gemeinde den Stream-Ton
doppelt (Rueckkopplung). Deshalb muss das Geraet ausdruecklich eingestellt sein:
[ton] abhoeren_geraet = "CABLE Input" (Teil des Namens). Leer = aus.

Braucht das Paket ``soundcard`` (WASAPI-Loopback). Fehlt es, meldet die App das.
"""

from __future__ import annotations

import logging
import queue
import threading
import time

log = logging.getLogger("liedfilter")

RATE = 48000
KANAELE = 2
BLOCK = 960           # Bilder je Block (20 ms)
LEERLAUF_S = 2        # niemand hoert mehr zu -> Aufnahme beenden
PUFFER = 25           # Bloecke je Hoerer (0,5 s); wer nicht nachkommt, verliert die aeltesten


def _aufnahme_soundcard(geraet: str):
    """Bloecke (bytes, PCM 16 bit) vom Loopback des Geraets, dessen Name ``geraet`` enthaelt."""
    import numpy as np
    import soundcard as sc
    ziel = next((m for m in sc.all_microphones(include_loopback=True)
                 if m.isloopback and geraet.casefold() in m.name.casefold()), None)
    if ziel is None:
        raise RuntimeError(f"Ausgabegerät „{geraet}“ nicht gefunden")
    with ziel.recorder(samplerate=RATE, channels=KANAELE, blocksize=BLOCK) as rec:
        while True:
            daten = rec.record(numframes=BLOCK)  # float32, -1..1
            yield (np.clip(daten, -1, 1) * 32767).astype("<i2").tobytes()


class Abhoeren:
    def __init__(self, geraet: str = "", quelle=None):
        self.geraet = geraet.strip()
        self._quelle = quelle  # () -> Iterator[bytes]; fuer Tests, sonst soundcard
        self.lock = threading.Lock()
        self._hoerer: list[queue.Queue] = []
        self._faden: threading.Thread | None = None
        self.fehler = ""
        self.ende = threading.Event()

    def bereit(self) -> str:
        """Leer = kann losgehen, sonst der Grund (fuer die App)."""
        if self._quelle is not None:
            return ""
        if not self.geraet:
            return "Abhören ist nicht eingerichtet (am Rechner: [ton] abhoeren_geraet)."
        try:
            import soundcard  # noqa: F401
        except Exception:
            return "Für das Abhören fehlt am Rechner das Paket „soundcard“."
        return self.fehler

    def hoeren(self):
        """Generator: Tonbloecke fuer einen Hoerer, bis er aufhoert (Verbindung zu)."""
        q: queue.Queue = queue.Queue(maxsize=PUFFER)
        with self.lock:
            self._hoerer.append(q)
            if self._faden is None or not self._faden.is_alive():
                self.fehler = ""
                self._faden = threading.Thread(target=self._lauf, name="abhoeren", daemon=True)
                self._faden.start()
        try:
            while not self.ende.is_set():
                try:
                    block = q.get(timeout=2)
                except queue.Empty:
                    if self.fehler:
                        return
                    continue
                if block is None:
                    return
                yield block
        finally:
            with self.lock:
                if q in self._hoerer:
                    self._hoerer.remove(q)

    def _lauf(self) -> None:
        leer_seit = None
        try:
            quelle = self._quelle() if self._quelle is not None else _aufnahme_soundcard(self.geraet)
            log.info("Abhören: Aufnahme läuft")
            for block in quelle:
                with self.lock:
                    hoerer = list(self._hoerer)
                if not hoerer:
                    leer_seit = leer_seit or time.monotonic()
                    if time.monotonic() - leer_seit > LEERLAUF_S:
                        break
                    continue
                leer_seit = None
                for q in hoerer:
                    if q.full():
                        try:
                            q.get_nowait()  # zu langsam: aeltesten Block verwerfen
                        except queue.Empty:
                            pass
                    q.put_nowait(block)
                if self.ende.is_set():
                    break
        except Exception as fehler:
            self.fehler = str(fehler) or fehler.__class__.__name__
            log.warning("Abhören: %s", self.fehler)
        finally:
            with self.lock:
                for q in self._hoerer:
                    try:
                        q.put_nowait(None)
                    except queue.Full:
                        pass
            log.info("Abhören: Aufnahme beendet")
