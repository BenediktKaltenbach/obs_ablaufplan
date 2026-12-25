"""Ton-Waechter: warnt live im Ablauf-Dock, wenn der Stream-Ton uebersteuert oder gepresst ist.

Uebersteuerung:
- Nimmt dasselbe Windows-Geraet auf wie die Audioquelle in OBS (gemeinsamer Modus, stoert OBS
  nicht) - ueber winmm (waveIn) per ctypes, ohne zusaetzliches Paket.
- Erkennt abgeschnittene Spitzen unabhaengig vom Pegel: Uebersteuert der Wandler am PC-Eingang,
  bleiben die Spitzen ueber viele Abtastwerte exakt gleich (flach). Das bleibt so, auch wenn
  Windows oder OBS danach leiser regeln - darum zeigt der OBS-Pegel dann nichts Auffaelliges.
  Ein Sinus (auch tiefer Bass) bleibt hoechstens wenige Werte auf demselben Wert.
- Grenzen: Verzerrung, die schon frueher im analogen Weg entsteht (Gain am Pult viel zu hoch,
  Ausgang des Pults), kommt durch das Rauschen danach nicht mehr exakt flach an und wird nicht
  sicher erkannt. Dafuer gibt es die zweite Pruefung:

Gepresst (Nutzer, 25.12.2026: Gain zu hoch, evtl. zusammen mit Kompressor/Limiter im Pult):
- Misst den Abstand Spitze - Durchschnitt (dB) je Sekunde. Er bleibt gleich, wenn der Ton spaeter leiser
  gestellt wird, zeigt also auch Verzerrung, die schon am Pult entstand.
- Grenze aus zehn Aufnahmen (Okt.-Dez. 2026): sonst nie unter 9,6 dB (10-s-Median), an den gepressten
  Stellen am 29.11., 20.12. und 24.12. unter 7 dB. Woher es kommt (Gain oder Kompressor), zeigt der Wert nicht.

Einstellungen [ton] in einstellungen.toml: aktiv, quelle (OBS-Audioquelle, leer = erste aktive
Eingabe-Aufnahme), geraet (Windows-Name, leer = das Geraet dieser OBS-Quelle).
"""

from __future__ import annotations

import ctypes
import logging
import threading
import time
from collections import deque
from ctypes import wintypes

import numpy as np

log = logging.getLogger("liedfilter")

RATE = 48000
BLOCK_S = 0.1
PLATEAU_MIN_48K = 12       # so viele gleiche Werte in Folge an der Spitze = abgeschnitten
MINDEST_PEGEL = 1000       # Spitzen darunter (ca. -30 dBFS) zaehlen nicht (Stille, leise Stellen)
VOLLAUSSCHLAG = 32700      # 16 bit: Werte darueber sind am Anschlag
FENSTER_S = 10             # Uebersteuert = mindestens STELLEN_MIN Bloecke mit Spitzen in FENSTER_S
STELLEN_MIN = 3
HALTEN_S = 20              # Warnung bleibt so lange nach der letzten Stelle stehen
OBS_PRUEFEN_S = 30
PRESS_DB = 7.0             # Spitze - Durchschnitt darunter (Median ueber PRESS_FENSTER) = gepresst
PRESS_PEGEL_DB = -30.0     # leiser zaehlt nicht (Durchschnitt ueber das Fenster, dBFS)
PRESS_FENSTER = 10         # Sekunden
EINGABE_ARTEN = ("wasapi_input_capture", "dshow_input")


# --- Erkennung (ohne Geraet, fuer Tests) ------------------------------------------
def block_pruefen(daten: np.ndarray, rate: int = RATE) -> dict:
    """Ein Block 16-bit-Ton (Form: Werte x Kanaele). Liefert spitze (0..1), flach (Anzahl
    flacher Spitzen) und anschlag (Werte am Vollausschlag)."""
    if daten.ndim == 1:
        daten = daten[:, None]
    plateau_min = max(6, round(PLATEAU_MIN_48K * rate / 48000))
    flach = anschlag = 0
    spitze = 0
    for c in range(daten.shape[1]):
        s = daten[:, c].astype(np.int32)
        if not len(s):
            continue
        a = np.abs(s)
        hoch = int(a.max())
        spitze = max(spitze, hoch)
        anschlag += int(np.count_nonzero(a >= VOLLAUSSCHLAG))
        if hoch < MINDEST_PEGEL:
            continue
        # Folgen exakt gleicher Werte nahe der Spitze dieses Blocks
        gleich = (s[1:] == s[:-1]) & (a[1:] >= 0.9 * hoch)
        if not gleich.any():
            continue
        r = np.diff(np.concatenate(([0], gleich.view(np.int8), [0])))
        laengen = np.flatnonzero(r == -1) - np.flatnonzero(r == 1)  # Anzahl gleicher Paare
        flach += int(np.count_nonzero(laengen + 1 >= plateau_min))
    return {"spitze": spitze / 32768, "flach": flach, "anschlag": anschlag}


class Bewertung:
    """Sammelt Bloecke und entscheidet, ob gerade "uebersteuert" gilt (zeitlich geglaettet)."""

    def __init__(self):
        self.stellen: deque[float] = deque()
        self.seit: float | None = None   # time.time() des Beginns der laufenden Uebersteuerung
        self.letzte = 0.0
        self.anzahl = 0                  # Stellen in der laufenden Uebersteuerung
        self.spitze_db: float | None = None

    def block(self, ergebnis: dict, jetzt: float | None = None) -> None:
        jetzt = time.time() if jetzt is None else jetzt
        sp = ergebnis["spitze"]
        self.spitze_db = round(20 * np.log10(sp), 1) if sp > 0 else None
        if ergebnis["flach"] or ergebnis["anschlag"] >= 3:
            self.stellen.append(jetzt)
            self.letzte = jetzt
            if self.seit is not None:
                self.anzahl += 1
        while self.stellen and jetzt - self.stellen[0] > FENSTER_S:
            self.stellen.popleft()
        if self.seit is None and len(self.stellen) >= STELLEN_MIN:
            self.seit, self.anzahl = self.stellen[0], len(self.stellen)
            log.warning("TON: Übersteuerung erkannt (%d Stellen in %d s)", len(self.stellen), FENSTER_S)
        elif self.seit is not None and jetzt - self.letzte > HALTEN_S:
            log.info("TON: Übersteuerung vorbei (%d Stellen seit %s)", self.anzahl,
                     time.strftime("%H:%M:%S", time.localtime(self.seit)))
            self.seit, self.anzahl = None, 0

    def zustand(self) -> dict | None:
        if self.seit is None:
            return None
        return {"seit": time.strftime("%H:%M", time.localtime(self.seit)), "stellen": self.anzahl,
                "gerade": time.time() - self.letzte < 3}


def leistung(daten: np.ndarray) -> float:
    """Mittleres Quadrat (0..1) des lautesten Kanals eines 16-bit-Blocks."""
    if daten.ndim == 1:
        daten = daten[:, None]
    if not len(daten):
        return 0.0
    return float(((daten.astype(np.float32) / 32768) ** 2).mean(axis=0).max())


class Pressung:
    """Entscheidet aus Spitze und Leistung der Bloecke, ob der Ton gerade "gepresst" ist."""

    def __init__(self):
        self.sekunden: deque[tuple[float, float]] = deque(maxlen=PRESS_FENSTER)  # (Abstand dB, Leistung)
        self._block_spitze, self._block_leistung, self._bloecke = 0.0, 0.0, 0
        self.seit: float | None = None
        self.letzte = 0.0
        self.abstand_db: float | None = None

    def block(self, spitze: float, leist: float, dauer_s: float = BLOCK_S, jetzt: float | None = None) -> None:
        jetzt = time.time() if jetzt is None else jetzt
        self._block_spitze = max(self._block_spitze, spitze)
        self._block_leistung += leist
        self._bloecke += 1
        if self._bloecke * dauer_s < 0.999:
            return
        mittel = self._block_leistung / self._bloecke
        abstand = 20 * np.log10(max(self._block_spitze, 1e-9)) - 10 * np.log10(max(mittel, 1e-12))
        self.sekunden.append((float(abstand), mittel))
        self._block_spitze, self._block_leistung, self._bloecke = 0.0, 0.0, 0
        if len(self.sekunden) == PRESS_FENSTER:
            self.abstand_db = round(float(np.median([a for a, _ in self.sekunden])), 1)
            pegel = 10 * np.log10(max(sum(p for _, p in self.sekunden) / PRESS_FENSTER, 1e-12))
            if self.abstand_db < PRESS_DB and pegel > PRESS_PEGEL_DB:
                self.letzte = jetzt
                if self.seit is None:
                    self.seit = jetzt - PRESS_FENSTER
                    log.warning("TON: gepresst (Spitze nur %.1f dB über dem Durchschnitt, %.0f dBFS)", self.abstand_db, pegel)
        if self.seit is not None and jetzt - self.letzte > HALTEN_S:
            log.info("TON: nicht mehr gepresst (seit %s)", time.strftime("%H:%M:%S", time.localtime(self.seit)))
            self.seit = None

    def zustand(self) -> dict | None:
        if self.seit is None:
            return None
        return {"seit": time.strftime("%H:%M", time.localtime(self.seit)), "gerade": time.time() - self.letzte < 3}


# --- Aufnahme ueber winmm ---------------------------------------------------------
class WAVEFORMATEX(ctypes.Structure):
    _fields_ = [("wFormatTag", wintypes.WORD), ("nChannels", wintypes.WORD),
                ("nSamplesPerSec", wintypes.DWORD), ("nAvgBytesPerSec", wintypes.DWORD),
                ("nBlockAlign", wintypes.WORD), ("wBitsPerSample", wintypes.WORD), ("cbSize", wintypes.WORD)]


class WAVEHDR(ctypes.Structure):
    pass


WAVEHDR._fields_ = [("lpData", ctypes.c_void_p), ("dwBufferLength", wintypes.DWORD),
                    ("dwBytesRecorded", wintypes.DWORD), ("dwUser", ctypes.c_size_t),
                    ("dwFlags", wintypes.DWORD), ("dwLoops", wintypes.DWORD),
                    ("lpNext", ctypes.POINTER(WAVEHDR)), ("reserved", ctypes.c_size_t)]


class WAVEINCAPSW(ctypes.Structure):
    _fields_ = [("wMid", wintypes.WORD), ("wPid", wintypes.WORD), ("vDriverVersion", wintypes.UINT),
                ("szPname", wintypes.WCHAR * 32), ("dwFormats", wintypes.DWORD),
                ("wChannels", wintypes.WORD), ("wReserved1", wintypes.WORD)]


WAVE_MAPPER = 0xFFFFFFFF
WHDR_DONE = 1
_winmm = ctypes.WinDLL("winmm") if hasattr(ctypes, "WinDLL") else None
if _winmm is not None:
    _H, _K = wintypes.HANDLE, ctypes.POINTER(WAVEHDR)
    _winmm.waveInGetNumDevs.argtypes = []
    _winmm.waveInGetDevCapsW.argtypes = [ctypes.c_size_t, ctypes.POINTER(WAVEINCAPSW), wintypes.UINT]
    _winmm.waveInOpen.argtypes = [ctypes.POINTER(_H), wintypes.UINT, ctypes.POINTER(WAVEFORMATEX),
                                  ctypes.c_size_t, ctypes.c_size_t, wintypes.DWORD]
    for _f in ("waveInPrepareHeader", "waveInUnprepareHeader", "waveInAddBuffer"):
        getattr(_winmm, _f).argtypes = [_H, _K, wintypes.UINT]
    for _f in ("waveInStart", "waveInReset", "waveInClose"):
        getattr(_winmm, _f).argtypes = [_H]


def geraete() -> list[str]:
    """Namen der Aufnahmegeraete (Windows kuerzt sie hier auf 31 Zeichen); Index = Geraete-Nr."""
    if _winmm is None:
        return []
    aus = []
    for i in range(_winmm.waveInGetNumDevs()):
        caps = WAVEINCAPSW()
        if _winmm.waveInGetDevCapsW(i, ctypes.byref(caps), ctypes.sizeof(caps)) == 0:
            aus.append(caps.szPname)
        else:
            aus.append("")
    return aus


def geraet_finden(name: str) -> int | None:
    """Geraete-Nr. zu einem (auch laengeren) Namen; "" oder "Standard" = Windows-Standard."""
    if not name or name.casefold() in ("default", "standard"):
        return WAVE_MAPPER
    n = name.casefold()
    for i, g in enumerate(geraete()):
        g = g.casefold().strip()
        if g and (n.startswith(g) or g.startswith(n) or n in g):
            return i
    return None


class Aufnahme:
    """Nimmt fortlaufend auf und ruft bei_block(np.ndarray Werte x Kanaele) auf (eigener Faden)."""

    def __init__(self, geraet: int, bei_block, kanaele: int = 2, rate: int = RATE,
                 block_s: float = BLOCK_S, puffer: int = 4):
        self.block_s, self.anzahl = block_s, puffer
        self.geraet, self.bei_block, self.kanaele, self.rate = geraet, bei_block, kanaele, rate
        self.h = wintypes.HANDLE()
        self.koepfe: list[WAVEHDR] = []
        self.puffer = []
        self.lauf = False

    def oeffnen(self) -> int:
        for kanaele, rate in ((self.kanaele, self.rate), (2, 44100), (1, 48000), (1, 44100)):
            f = WAVEFORMATEX(1, kanaele, rate, rate * kanaele * 2, kanaele * 2, 16, 0)
            code = _winmm.waveInOpen(ctypes.byref(self.h), self.geraet, ctypes.byref(f), 0, 0, 0)
            if code == 0:
                self.kanaele, self.rate = kanaele, rate
                break
        else:
            return code
        groesse = int(self.rate * self.block_s) * self.kanaele * 2
        for _ in range(self.anzahl):
            p = ctypes.create_string_buffer(groesse)
            k = WAVEHDR(ctypes.cast(p, ctypes.c_void_p), groesse, 0, 0, 0, 0, None, 0)
            _winmm.waveInPrepareHeader(self.h, ctypes.byref(k), ctypes.sizeof(k))
            _winmm.waveInAddBuffer(self.h, ctypes.byref(k), ctypes.sizeof(k))
            self.puffer.append(p)
            self.koepfe.append(k)
        _winmm.waveInStart(self.h)
        self.lauf = True
        return 0

    def lesen(self) -> bool:
        """Fertige Puffer abarbeiten; False = nichts kam (Geraet weg?)."""
        etwas = False
        for k, p in zip(self.koepfe, self.puffer):
            if k.dwFlags & WHDR_DONE:
                etwas = True
                n = k.dwBytesRecorded
                if n:
                    daten = np.frombuffer(p.raw[:n], dtype="<i2").reshape(-1, self.kanaele)
                    self.bei_block(daten, self.rate)
                k.dwBytesRecorded = 0
                k.dwFlags &= ~WHDR_DONE
                _winmm.waveInAddBuffer(self.h, ctypes.byref(k), ctypes.sizeof(k))
        return etwas

    def schliessen(self) -> None:
        if not self.koepfe:
            return
        self.lauf = False
        _winmm.waveInReset(self.h)
        for k in self.koepfe:
            _winmm.waveInUnprepareHeader(self.h, ctypes.byref(k), ctypes.sizeof(k))
        _winmm.waveInClose(self.h)
        self.koepfe, self.puffer = [], []


# --- Waechter ---------------------------------------------------------------------
class TonWaechter:
    def __init__(self, e: dict):
        self.aktiv = bool(e.get("aktiv", True))
        self.quelle_fest = str(e.get("quelle", "")).strip()   # OBS-Audioquelle
        self.geraet_fest = str(e.get("geraet", "")).strip()   # Windows-Geraet
        self.lock = threading.Lock()
        self.bewertung = Bewertung()
        self.pressung = Pressung()
        self.quelle = ""           # OBS-Audioquelle, die beobachtet wird
        self.geraet_name = ""      # Windows-Name des Geraets (aus OBS oder fest)
        self.offen_name: str | None = None
        self.fehler: str | None = None
        self._obs_um = 0.0
        self.version = 0

    # Aufnahme-Faden
    def start(self) -> None:
        if self.aktiv and _winmm is not None:
            threading.Thread(target=self._schleife, name="ton", daemon=True).start()

    def _block(self, daten: np.ndarray, rate: int) -> None:
        ergebnis, leist = block_pruefen(daten, rate), leistung(daten)
        with self.lock:
            vorher = self.bewertung.seit, self.pressung.seit
            self.bewertung.block(ergebnis)
            self.pressung.block(ergebnis["spitze"], leist, len(daten) / rate)
            if (self.bewertung.seit, self.pressung.seit) != vorher:
                self.version += 1

    def _schleife(self) -> None:
        aufnahme: Aufnahme | None = None
        still_seit = time.monotonic()
        while True:
            ziel = self.geraet_fest or self.geraet_name
            if aufnahme is not None and ziel != self.offen_name:
                aufnahme.schliessen()
                aufnahme = None
            if aufnahme is None:
                if not ziel and not self.quelle:
                    time.sleep(2)  # noch keine Antwort von OBS
                    continue
                nr = geraet_finden(ziel)
                if nr is None:
                    self._setze_fehler(f"Aufnahmegerät „{ziel}“ nicht gefunden")
                    time.sleep(10)
                    continue
                aufnahme = Aufnahme(nr, self._block)
                code = aufnahme.oeffnen()
                if code:
                    self._setze_fehler(f"Aufnahmegerät „{ziel or 'Standard'}“ lässt sich nicht öffnen (winmm {code})")
                    aufnahme = None
                    time.sleep(10)
                    continue
                self.offen_name = ziel
                self._setze_fehler(None)
                log.info("TON: höre mit auf „%s“ (%d Hz, %d Kanäle)", ziel or "Standard", aufnahme.rate, aufnahme.kanaele)
                still_seit = time.monotonic()
            try:
                if aufnahme.lesen():
                    still_seit = time.monotonic()
                elif time.monotonic() - still_seit > 5:
                    raise OSError("seit 5 s keine Daten")
            except Exception as fehler:
                log.warning("TON: Aufnahme unterbrochen: %s", fehler)
                self._setze_fehler(f"Mithören unterbrochen ({fehler}) – neuer Versuch")
                aufnahme.schliessen()
                aufnahme = None
                time.sleep(5)
                continue
            time.sleep(0.03)

    def _setze_fehler(self, text: str | None) -> None:
        with self.lock:
            if text != self.fehler:
                self.fehler = text
                self.version += 1
                if text:
                    log.warning("TON: %s", text)

    # OBS (Hauptfaden)
    def obs_pruefen(self, obs) -> None:
        """Hauptfaden, alle 30 s: welche OBS-Audioquelle, welches Geraet."""
        if not self.aktiv:
            return
        jetzt = time.monotonic()
        if jetzt - self._obs_um < OBS_PRUEFEN_S:
            return
        self._obs_um = jetzt
        try:
            self._obs_lesen(obs)
        except Exception as fehler:
            log.info("TON: OBS-Abfrage: %s", fehler)

    def _obs_lesen(self, obs) -> None:
        eingaenge = obs._anfrage("GetInputList").get("inputs", [])
        quelle = ""
        for e in eingaenge:
            name, art = e.get("inputName", ""), e.get("unversionedInputKind") or e.get("inputKind", "")
            try:
                stumm = obs._anfrage("GetInputMute", {"inputName": name}).get("inputMuted", False)
            except Exception:
                continue  # keine Audioquelle
            if stumm:
                continue
            if art in EINGABE_ARTEN and (not self.quelle_fest or name == self.quelle_fest):
                quelle = name
                break
        if self.quelle_fest and not quelle:
            quelle = self.quelle_fest
        geraet = self.geraet_name
        if quelle and not self.geraet_fest:
            geraet = self._geraet_von(obs, quelle)
        with self.lock:
            if quelle != self.quelle or geraet != self.geraet_name:
                self.quelle, self.geraet_name = quelle, geraet
                self.version += 1

    @staticmethod
    def _geraet_von(obs, quelle: str) -> str:
        """Windows-Name des Geraets, das die OBS-Quelle aufnimmt ("" = Standardgeraet)."""
        einst = obs._anfrage("GetInputSettings", {"inputName": quelle}).get("inputSettings", {})
        kennung = einst.get("device_id", "default")
        if not kennung or kennung == "default":
            return ""
        try:
            liste = obs._anfrage("GetInputPropertiesListPropertyItems",
                                 {"inputName": quelle, "propertyName": "device_id"}).get("propertyItems", [])
        except Exception:
            liste = []
        return next((i.get("itemName", "") for i in liste if i.get("itemValue") == kennung), "")

    # Dock
    def hinweise(self) -> list[dict]:
        """Fuer oben im Dock."""
        aus = []
        with self.lock:
            z = self.bewertung.zustand()
            if z:
                aus.append({"rot": True, "art": "uebersteuert", "text":
                    f"Stream-Ton übersteuert{' (gerade)' if z['gerade'] else ''} – seit {z['seit']}, {z['stellen']} "
                    "Stellen mit abgeschnittenen Spitzen. Meist vor dem PC: Pegel des Pult-Ausgangs/Aux zum "
                    "Stream oder Eingangspegel der Soundkarte zu hoch (Windows-Pegel hilft dann nicht)."})
            z = self.pressung.zustand()
            if z:
                aus.append({"rot": True, "art": "gepresst", "text":
                    f"Stream-Ton klingt gepresst{' (gerade)' if z['gerade'] else ''} – seit {z['seit']}. Meist ist der Gain "
                    "am Pult zu hoch oder ein Kompressor/Limiter im Pult greift zu stark. Gain der lauten Mikros "
                    "zurückdrehen – der Fader allein hilft dann nicht."})
        return aus

    def schnappschuss(self) -> dict:
        h = self.hinweise()
        with self.lock:
            return {"aktiv": self.aktiv, "quelle": self.quelle,
                    "geraet": self.offen_name if self.offen_name is not None else None,
                    "fehler": self.fehler,  # kein Pegel: aendert sich dauernd, Dock zeichnete staendig neu
                    "hinweise": h, "version": self.version}


if __name__ == "__main__":  # Probe: 10 s auf dem Standardgeraet mithoeren
    logging.basicConfig(level=logging.INFO)
    print("Aufnahmegeraete:", geraete())
    b = Bewertung()
    gesamt = {"bloecke": 0, "flach": 0, "anschlag": 0, "spitze": 0.0}

    def bei(daten, rate):
        e = block_pruefen(daten, rate)
        b.block(e)
        gesamt["bloecke"] += 1
        gesamt["flach"] += e["flach"]
        gesamt["anschlag"] += e["anschlag"]
        gesamt["spitze"] = max(gesamt["spitze"], e["spitze"])

    a = Aufnahme(WAVE_MAPPER, bei)
    print("öffnen:", a.oeffnen() or "ok", a.rate, "Hz", a.kanaele, "Kanäle")
    ende = time.time() + 10
    while time.time() < ende:
        a.lesen()
        time.sleep(0.03)
    a.schliessen()
    print(gesamt, "übersteuert:", b.zustand())
