"""Mischpult (Yamaha 01V96) per USB-MIDI: Kanaele mitlesen und ein-/ausschalten.

Ohne Zusatzpakete: Windows-MIDI (winmm) ueber ctypes.

- Mitlesen: Control Change (Fader, ON-Tasten je nach CTL-ASGN-Tabelle des Pults) und SysEx
  (Parameter Change). Jede Meldung bekommt einen Schluessel ("cc:1:68" = Control Change,
  MIDI-Kanal 1, Controller 68; "sx:..." = SysEx-Parameter ohne den Wert).
- Lernen: Fuer einen Kanal-Alias die ON-Taste am Pult druecken - die erste Schalt-Meldung
  (Wert an/aus) danach wird diesem Alias zugeordnet.
- Schalten: dieselbe Meldung mit Wert "an" bzw. "aus" ans Pult zuruecksenden.
- Zustand: an/aus je Alias, soweit seit dem Start eine Meldung kam oder wir selbst geschaltet
  haben (das 01V96 meldet den Zustand nicht von sich aus).

Am Pult noetig: DIO/SETUP -> MIDI/HOST: Rx/Tx Port USB 1; MIDI -> SETUP: Tx/Rx fuer
Control Change und Parameter Change an.

Aufruf zum Ausprobieren: python mischpult.py [sekunden]  (hoert mit und zeigt alles)
"""

from __future__ import annotations

import ctypes
import logging
import queue
import sys
import threading
import time
from ctypes import wintypes

log = logging.getLogger("liedfilter")

MIM_DATA, MIM_LONGDATA = 0x3C3, 0x3C4
CALLBACK_FUNCTION = 0x30000
PUFFER = 4
PUFFER_GROESSE = 1024


class _MIDIINCAPSW(ctypes.Structure):
    _fields_ = [("wMid", wintypes.WORD), ("wPid", wintypes.WORD), ("vDriverVersion", wintypes.UINT),
                ("szPname", wintypes.WCHAR * 32), ("dwSupport", wintypes.DWORD)]


class _MIDIOUTCAPSW(ctypes.Structure):
    _fields_ = [("wMid", wintypes.WORD), ("wPid", wintypes.WORD), ("vDriverVersion", wintypes.UINT),
                ("szPname", wintypes.WCHAR * 32), ("wTechnology", wintypes.WORD),
                ("wVoices", wintypes.WORD), ("wNotes", wintypes.WORD),
                ("wChannelMask", wintypes.WORD), ("dwSupport", wintypes.DWORD)]


class _MIDIHDR(ctypes.Structure):
    pass


_MIDIHDR._fields_ = [("lpData", ctypes.c_void_p), ("dwBufferLength", wintypes.DWORD),
                     ("dwBytesRecorded", wintypes.DWORD), ("dwUser", ctypes.c_size_t),
                     ("dwFlags", wintypes.DWORD), ("lpNext", ctypes.POINTER(_MIDIHDR)),
                     ("reserved", ctypes.c_size_t), ("dwOffset", wintypes.DWORD),
                     ("dwReserved", ctypes.c_size_t * 8)]

_CB = ctypes.WINFUNCTYPE(None, wintypes.HANDLE, wintypes.UINT, ctypes.c_size_t, ctypes.c_size_t, ctypes.c_size_t)


def _winmm():
    return ctypes.WinDLL("winmm")


def eingaenge() -> list[str]:
    w = _winmm()
    namen = []
    for i in range(w.midiInGetNumDevs()):
        c = _MIDIINCAPSW()
        w.midiInGetDevCapsW(i, ctypes.byref(c), ctypes.sizeof(c))
        namen.append(c.szPname)
    return namen


def ausgaenge() -> list[str]:
    w = _winmm()
    namen = []
    for i in range(w.midiOutGetNumDevs()):
        c = _MIDIOUTCAPSW()
        w.midiOutGetDevCapsW(i, ctypes.byref(c), ctypes.sizeof(c))
        namen.append(c.szPname)
    return namen


def meldung_schluessel(daten: bytes) -> tuple[str, int] | None:
    """(Schluessel, Wert) einer Schalt-/Regler-Meldung, sonst None.
    Control Change: "cc:<kanal 1-16>:<controller>", Wert 0-127.
    Yamaha-SysEx Parameter Change (F0 43 1n 3E ...): Schluessel = alles bis vor die
    Wert-Bytes (die letzten 4 Datenbytes vor F7), Wert = letztes Datenbyte."""
    if not daten:
        return None
    st = daten[0]
    if 0xB0 <= st <= 0xBF and len(daten) >= 3:
        return f"cc:{(st & 0x0F) + 1}:{daten[1]}", daten[2]
    if st == 0xF0 and len(daten) >= 9 and daten[1] == 0x43 and daten[-1] == 0xF7:
        inhalt = daten[1:-1]
        if (inhalt[1] & 0xF0) == 0x10:  # Parameter Change (nicht Request/Bulk)
            return "sx:" + inhalt[:-4].hex(), inhalt[-1]
    return None


class Mischpult:
    """Verbindung zum Pult. beobachter(schluessel, wert, roh) wird im MIDI-Faden gerufen."""

    def __init__(self, name: str = "01V96"):
        self.name = name
        self.w = _winmm()
        self.ein = None
        self.aus = None
        self.ein_name = ""
        self.letzte: dict[str, tuple[int, float]] = {}  # Schluessel -> (Wert, Zeit)
        self.roh: dict[str, bytes] = {}  # Schluessel -> zuletzt gesehene Meldung (Vorlage zum Senden)
        self.beobachter: list = []
        self._lernen: tuple[threading.Event, list] | None = None
        self._q: queue.Queue = queue.Queue()
        self._cb = _CB(self._rueckruf)
        self._puffer: list[tuple[_MIDIHDR, ctypes.Array]] = []
        self._lauf = False
        self.lock = threading.Lock()

    # --- Verbinden -------------------------------------------------------------
    def verbinden(self) -> bool:
        """Ersten Eingang/Ausgang oeffnen, dessen Name self.name enthaelt (z. B. "Yamaha 01V96-1")."""
        ein = [i for i, n in enumerate(eingaenge()) if self.name.lower() in n.lower()]
        aus = [i for i, n in enumerate(ausgaenge()) if self.name.lower() in n.lower()]
        if not ein:
            return False
        h = wintypes.HANDLE()
        if self.w.midiInOpen(ctypes.byref(h), ein[0], ctypes.cast(self._cb, ctypes.c_void_p), 0, CALLBACK_FUNCTION):
            log.warning("MIDI: Eingang %s nicht zu oeffnen (von anderem Programm belegt?)", eingaenge()[ein[0]])
            return False
        self.ein, self.ein_name = h, eingaenge()[ein[0]]
        for _ in range(PUFFER):  # Puffer fuer SysEx
            daten = ctypes.create_string_buffer(PUFFER_GROESSE)
            hdr = _MIDIHDR()
            hdr.lpData = ctypes.cast(daten, ctypes.c_void_p)
            hdr.dwBufferLength = PUFFER_GROESSE
            self.w.midiInPrepareHeader(h, ctypes.byref(hdr), ctypes.sizeof(hdr))
            self.w.midiInAddBuffer(h, ctypes.byref(hdr), ctypes.sizeof(hdr))
            self._puffer.append((hdr, daten))
        self._lauf = True
        threading.Thread(target=self._verarbeiten, name="midi", daemon=True).start()
        self.w.midiInStart(h)
        if aus:
            ha = wintypes.HANDLE()
            if not self.w.midiOutOpen(ctypes.byref(ha), aus[0], 0, 0, 0):
                self.aus = ha
        log.info("MIDI: verbunden mit %s (%s)", self.ein_name, "lesen und schalten" if self.aus else "nur lesen")
        return True

    def schliessen(self) -> None:
        self._lauf = False
        if self.ein:
            self.w.midiInStop(self.ein)
            self.w.midiInReset(self.ein)
            for hdr, _ in self._puffer:
                self.w.midiInUnprepareHeader(self.ein, ctypes.byref(hdr), ctypes.sizeof(hdr))
            self.w.midiInClose(self.ein)
            self.ein = None
        if self.aus:
            self.w.midiOutClose(self.aus)
            self.aus = None
        self._q.put(None)

    # --- Empfang -----------------------------------------------------------------
    def _rueckruf(self, h, msg, inst, p1, p2):
        # Im Treiber-Faden: nur abholen, nichts aufrufen (winmm-Regel)
        if msg == MIM_DATA:
            st = p1 & 0xFF
            if st in (0xF8, 0xFE):
                return
            n = 3 if st < 0xC0 or 0xE0 <= st < 0xF0 else 2
            self._q.put(("kurz", bytes([st, (p1 >> 8) & 0xFF, (p1 >> 16) & 0xFF])[:n]))
        elif msg == MIM_LONGDATA:
            self._q.put(("lang", p1))

    def _verarbeiten(self) -> None:
        while self._lauf:
            e = self._q.get()
            if e is None:
                return
            art, wert = e
            if art == "lang":
                hdr = ctypes.cast(wert, ctypes.POINTER(_MIDIHDR)).contents
                daten = ctypes.string_at(hdr.lpData, hdr.dwBytesRecorded)
                if self._lauf and self.ein:
                    self.w.midiInAddBuffer(self.ein, ctypes.byref(hdr), ctypes.sizeof(hdr))
                if not daten:
                    continue
            else:
                daten = wert
            self._melden(daten)

    def _melden(self, daten: bytes) -> None:
        k = meldung_schluessel(daten)
        if k is None:
            return
        schluessel, wert = k
        with self.lock:
            self.letzte[schluessel] = (wert, time.time())
            self.roh[schluessel] = daten
            lernen = self._lernen
        if lernen and wert in (0, 1, 127):  # Schalt-Meldung (an/aus), keine Faderfahrt
            ereignis, ziel = lernen
            if not ereignis.is_set():
                ziel.append(schluessel)
                ereignis.set()
        for b in list(self.beobachter):
            try:
                b(schluessel, wert, daten)
            except Exception as fehler:  # ein Beobachter darf das Mitlesen nicht stoppen
                log.warning("MIDI-Beobachter: %s", fehler)

    def lernen(self, warten_s: float = 15) -> str | None:
        """Wartet auf die naechste Schalt-Meldung (z. B. ON-Taste) und gibt ihren Schluessel."""
        ereignis, ziel = threading.Event(), []
        with self.lock:
            self._lernen = (ereignis, ziel)
        try:
            ereignis.wait(warten_s)
        finally:
            with self.lock:
                self._lernen = None
        return ziel[0] if ziel else None

    # --- Schalten ----------------------------------------------------------------
    def schalten(self, schluessel: str, an: bool) -> bool:
        """Kanal ein-/ausschalten: die gelernte Meldung mit Wert an/aus senden."""
        if not self.aus:
            return False
        wert = 127 if an else 0
        if schluessel.startswith("cc:"):
            _, kanal, cc = schluessel.split(":")
            msg = (0xB0 | (int(kanal) - 1)) | (int(cc) << 8) | (wert << 16)
            ok = self.w.midiOutShortMsg(self.aus, msg) == 0
        elif schluessel.startswith("sx:"):
            with self.lock:
                vorlage = self.roh.get(schluessel)
            if not vorlage:
                return False
            # Wert-Bytes (4 x 7 bit) ersetzen: an = 1, aus = 0
            ok = self._sysex(vorlage[:-5] + bytes([0, 0, 0, 1 if an else 0]) + b"\xF7")
            wert = 1 if an else 0
        else:
            return False
        if ok:
            with self.lock:
                self.letzte[schluessel] = (wert, time.time())
        return ok

    def _sysex(self, daten: bytes) -> bool:
        puffer = ctypes.create_string_buffer(daten, len(daten))
        hdr = _MIDIHDR()
        hdr.lpData = ctypes.cast(puffer, ctypes.c_void_p)
        hdr.dwBufferLength = hdr.dwBytesRecorded = len(daten)
        self.w.midiOutPrepareHeader(self.aus, ctypes.byref(hdr), ctypes.sizeof(hdr))
        ok = self.w.midiOutLongMsg(self.aus, ctypes.byref(hdr), ctypes.sizeof(hdr)) == 0
        for _ in range(50):
            if self.w.midiOutUnprepareHeader(self.aus, ctypes.byref(hdr), ctypes.sizeof(hdr)) == 0:
                break
            time.sleep(0.01)
        return ok

    def abfragen(self, schluessel: str) -> bool:
        """Zustand beim Pult erfragen (Parameter Request; nur fuer gelernte SysEx-Kanaele).
        Die Antwort kommt als normale Meldung herein und setzt den Zustand."""
        if not self.aus or not schluessel.startswith("sx:"):
            return False
        kopf = bytearray(bytes.fromhex(schluessel[3:]))  # 43 1n 3E ...
        kopf[1] = 0x30 | (kopf[1] & 0x0F)
        return self._sysex(b"\xF0" + bytes(kopf) + b"\xF7")

    def ist_an(self, schluessel: str) -> bool | None:
        """Zuletzt bekannter Zustand (None = seit dem Start nichts gehoert)."""
        with self.lock:
            w = self.letzte.get(schluessel)
        return None if w is None else w[0] > 0


def main() -> None:
    dauer = float(sys.argv[1]) if len(sys.argv) > 1 else 60
    print("Eingaenge:", eingaenge())
    print("Ausgaenge:", ausgaenge())
    m = Mischpult()
    m.beobachter.append(lambda k, w, d: print(f"  {time.strftime('%H:%M:%S')} {k} = {w}   [{d.hex(' ')}]", flush=True))
    if not m.verbinden():
        print("Kein 01V96 gefunden oder belegt")
        return
    print(f"Hoere {dauer:.0f} s mit (ON-Tasten druecken, Fader bewegen) ...", flush=True)
    try:
        time.sleep(dauer)
    finally:
        m.schliessen()


if __name__ == "__main__":
    main()
