"""Abhoeren am Handy: den Ton, den OBS in den Stream schickt, live (ohne YouTube-Verzoegerung).

Zwei Wege:
1. Ohne Einrichtung ("eingang"): denselben Windows-Eingang mithoeren, den OBS als Tonquelle aufnimmt (am
   Kirchenrechner Focusrite = Pult-Ausgang zum Stream; Geraet und Quelle kennt ton.TonWaechter), mit Lautstaerke
   und Stumm der OBS-Quelle. Nicht dabei: OBS-Filter und Ton aus OBS selbst (Glocken, Videos).
2. "obs", nur wenn [ton] abhoeren_geraet gesetzt ist - die komplette OBS-Mischung:

OBS gibt seinen Stream-Ton nicht ueber den WebSocket heraus. Weg: In OBS ist ein eigenes
Monitoring-Geraet eingestellt (Einstellungen -> Audio -> Monitoring-Geraet, z. B. ein virtuelles
Kabel oder ein unbenutzter Ausgang), und die Quellen des Streams stehen auf "Monitor und Ausgabe".
Dieses Modul nimmt das Geraet per WASAPI-Loopback auf und reicht den Ton roh an die Handys weiter
(PCM 16 bit, 48 kHz, Stereo; ca. 1,5 Mbit/s im WLAN, nicht ins Internet).

NIE das Monitoring-Geraet auf Lautsprecher im Raum legen - sonst hoert die Gemeinde den Stream-Ton
doppelt (Rueckkopplung). Deshalb muss das Geraet ausdruecklich eingestellt sein:
[ton] abhoeren_geraet = "CABLE Input" (Teil des Namens). Leer = Weg 1. Am Kirchenrechner ist das
Monitoring-Geraet schon belegt (Glocken laufen darueber) - dort nicht umstellen.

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


def _aufnahme_eingang(geraet: str, lautstaerke):
    """Bloecke vom Windows-Eingang (winmm, neben OBS her). lautstaerke() -> Faktor 0..1."""
    import ctypes

    import numpy as np

    import ton
    nr = ton.geraet_finden(geraet)
    if nr is None:
        raise RuntimeError(f"Aufnahmegerät „{geraet}“ nicht gefunden")
    auf = ton.Aufnahme(nr, None, KANAELE, RATE, block_s=BLOCK / RATE, puffer=10)
    code = auf.oeffnen()
    if code:
        raise RuntimeError(f"Aufnahmegerät „{geraet or 'Standard'}“ lässt sich nicht öffnen (winmm {code})")
    try:
        if auf.rate != RATE:
            raise RuntimeError(f"Aufnahmegerät liefert {auf.rate} Hz statt {RATE} Hz")
        i, zuletzt = 0, time.monotonic()
        while True:  # der Reihe nach: Windows fuellt die Puffer im Kreis
            k = auf.koepfe[i]
            if not k.dwFlags & ton.WHDR_DONE:
                if time.monotonic() - zuletzt > 3:
                    raise RuntimeError("Vom Aufnahmegerät kommt kein Ton mehr")
                time.sleep(0.004)
                continue
            zuletzt = time.monotonic()
            daten = np.frombuffer(auf.puffer[i].raw[:k.dwBytesRecorded], dtype="<i2")
            if auf.kanaele == 1:
                daten = np.repeat(daten, KANAELE)
            k.dwBytesRecorded = 0
            k.dwFlags &= ~ton.WHDR_DONE
            ton._winmm.waveInAddBuffer(auf.h, ctypes.byref(k), ctypes.sizeof(k))
            i = (i + 1) % len(auf.koepfe)
            f = lautstaerke()
            yield (daten if f == 1 else np.clip(daten * f, -32768, 32767).astype("<i2")).tobytes()
    finally:
        auf.schliessen()


class Abhoeren:
    def __init__(self, geraet: str = "", quelle=None, waechter=None, obs=None):
        self.geraet = geraet.strip()
        self.waechter = waechter  # ton.TonWaechter: welche OBS-Quelle, welcher Windows-Eingang
        self.obs = obs            # obs_ton.ObsTon: Lautstaerke und stumm dieser Quelle
        self._obs_um = 0.0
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
            if self.waechter is None:
                return "Abhören ist nicht eingerichtet (am Rechner: [ton] abhoeren_geraet)."
            return "" if self._eingang() is not None else "Ich weiß noch nicht, welche Tonquelle OBS benutzt. Läuft OBS? Gleich noch einmal versuchen."
        try:
            import soundcard  # noqa: F401
        except Exception:
            return "Für das Abhören fehlt am Rechner das Paket „soundcard“."
        return self.fehler

    def _eingang(self) -> str | None:
        """Windows-Name des Eingangs ("" = Standard) oder None = noch unbekannt."""
        w = self.waechter
        if w is None:
            return None
        name = w.geraet_fest or w.geraet_name
        return name if name or w.quelle else None

    def _lautstaerke(self) -> float:
        """Regler und Stumm der OBS-Quelle; unbekannt = unveraendert."""
        quelle = self.waechter.quelle if self.waechter is not None else ""
        if self.obs is None or not quelle:
            return 1.0
        jetzt = time.monotonic()
        if jetzt - self._obs_um > 10:  # nur ab und zu: keine Dauerverbindung (OBS wartet beim Beenden darauf)
            self._obs_um = jetzt
            self.obs.anfragen(list(dict.fromkeys([*self.obs.gewuenscht, quelle])))
        st = self.obs.stand.get(quelle, {})
        if st.get("stumm"):
            return 0.0
        db = st.get("db", 0.0)
        return 0.0 if db <= -100 else 10 ** (db / 20)

    def info(self) -> dict:
        """Fuer die App: was man hoert."""
        if self.geraet or self._quelle is not None:
            return {"art": "obs", "quelle": ""}
        return {"art": "eingang", "quelle": self.waechter.quelle if self.waechter is not None else ""}

    def _starten(self):
        if self._quelle is not None:
            return self._quelle()
        if self.geraet:
            return _aufnahme_soundcard(self.geraet)
        return _aufnahme_eingang(self._eingang() or "", self._lautstaerke)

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
        quelle = None
        try:
            quelle = self._starten()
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
            if hasattr(quelle, "close"):
                quelle.close()  # Geraet gleich freigeben
            with self.lock:
                for q in self._hoerer:
                    try:
                        q.put_nowait(None)
                    except queue.Full:
                        pass
            log.info("Abhören: Aufnahme beendet")
