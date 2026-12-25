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
    Program Change: "pc:<kanal>:<programm 0-127>", Wert 127 (ein Ereignis, kein Zustand).
    Note On/Off: "no:<kanal>:<note>", Wert = Anschlagstaerke (Note Off = 0).
    Yamaha-SysEx Parameter Change (F0 43 1n 3E ...): Schluessel = alles bis vor die
    Wert-Bytes (die letzten 4 Datenbytes vor F7), Wert = diese 4 x 7 bit (an/aus: 0/1,
    Fader: 0-1023)."""
    if not daten:
        return None
    st = daten[0]
    kanal = (st & 0x0F) + 1
    if 0xB0 <= st <= 0xBF and len(daten) >= 3:
        return f"cc:{kanal}:{daten[1]}", daten[2]
    if 0xC0 <= st <= 0xCF and len(daten) >= 2:
        return f"pc:{kanal}:{daten[1]}", 127
    if 0x80 <= st <= 0x9F and len(daten) >= 3:
        return f"no:{kanal}:{daten[1]}", daten[2] if st >= 0x90 else 0
    if st == 0xF0 and len(daten) >= 9 and daten[1] == 0x43 and daten[-1] == 0xF7:
        inhalt = daten[1:-1]
        # Pegelanzeige (Antwort auf die Meter-Anfrage, 43 1n 3E 0D 21 ...): ein fester Schluessel, sonst waere
        # jede Meldung ein neuer (die Pegel stehen mitten in der Nachricht); ausgewertet in mischer.py
        if len(inhalt) > 5 and inhalt[2] == 0x3E and inhalt[3] == 0x0D and inhalt[4] == 0x21:
            return "pegel", 0
        if (inhalt[1] & 0xF0) == 0x10:  # Parameter Change (nicht Request/Bulk)
            w = inhalt[-4:]
            return "sx:" + inhalt[:-4].hex(), (w[0] << 21) | (w[1] << 14) | (w[2] << 7) | w[3]
    return None


def szene_aus_programm(programm: int) -> int | None:
    """Szenennummer am Pult zu einer empfangenen Program-Change-Nummer (Datenbyte 0-127).
    Werkseinstellung des 01V96 (MIDI -> PGM ASGN): Programm 1-99 = Szene 1-99, Programm 100
    = Szene 0. Im Datenbyte ist Programm 1 die 0.  AM PULT PRUEFEN (KIRCHENRECHNER_TODO 5)."""
    if 0 <= programm <= 98:
        return programm + 1
    if programm == 99:
        return 0
    return None


def fader_schluessel(gesehen: list[str]) -> str | None:
    """Aus den Meldungen einer Faderfahrt den Fader-Schluessel waehlen. Das 01V96 schickt Fader
    als Paar grob/fein (CC n und n+32, 14 bit) - gelernt wird der grobe Teil."""
    if not gesehen:
        return None
    ccs = {s for s in gesehen if s.startswith("cc:")}
    for s in sorted(ccs, key=lambda s: int(s.split(":")[2])):
        _, kanal, cc = s.split(":")
        if int(cc) < 32:
            return s
    return max(set(gesehen), key=gesehen.count)


# winmm-Fehlercodes beim Oeffnen
MMSYSERR_ALLOCATED = 4
MMSYSERR_BADDEVICEID = 2
MMSYSERR_NODRIVER = 6

_OHNE_FENSTER = 0x08000000  # CREATE_NO_WINDOW: kein aufblitzendes Fenster (SongBeamer behaelt den Fokus)


def geraete_in_windows(muster: str = "yamaha|01v96") -> list[tuple[str, str]]:
    """(Status, Name) der angeschlossenen Geraete, deren Name zum Muster passt - nur zur
    Fehlersuche, wenn kein MIDI-Eingang da ist (dauert 1-2 s)."""
    import subprocess
    befehl = ("Get-PnpDevice -PresentOnly | Where-Object { $_.FriendlyName -match '" + muster + "' } | "
              "ForEach-Object { $_.Status + '|' + $_.FriendlyName }")
    try:
        aus = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", befehl],
                             capture_output=True, text=True, timeout=15, creationflags=_OHNE_FENSTER)
    except (OSError, subprocess.SubprocessError):
        return []
    return [tuple(z.split("|", 1)) for z in aus.stdout.splitlines() if "|" in z]


def diagnose_text(art: str, info: str = "") -> str:
    """Klartext fuer das Dock: was fehlt und was man tun kann."""
    return {
        "kein_midi": "Windows sieht kein MIDI-Gerät. USB-Kabel vom Pult (Buchse TO HOST USB) prüfen "
                     "und ob das Pult eingeschaltet ist.",
        "treiber": f"Das Pult ist per USB da, aber ohne funktionierenden Treiber ({info}). "
                   "Yamaha USB-MIDI-Treiber (neu) installieren, dann Kabel ab- und wieder anstecken.",
        "anderes": f"Kein 01V96 unter den MIDI-Geräten ({info}). Ist das richtige Kabel eingesteckt?",
        "belegt": f"„{info}“ ist von einem anderen Programm belegt (z. B. Studio Manager, MIDI-OX, "
                  "eine DAW). Das Programm schließen – der Liedfilter verbindet sich dann selbst.",
        "oeffnen": f"„{info}“ lässt sich nicht öffnen. Kabel ab- und wieder anstecken.",
        "getrennt": f"Verbindung zum Pult um {info} verloren – USB-Kabel herausgezogen oder Pult "
                    "ausgeschaltet? Wieder einstecken, der Liedfilter verbindet sich selbst.",
    }.get(art, info or art)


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
        self.mitleser: list = []  # (wer, funktion(schluessel, wert)): was das Plugin selbst ans Pult geschickt hat
        self._lernen: tuple[threading.Event, list, str] | None = None
        self._q: queue.Queue = queue.Queue()
        # Fehlersuche: warum keine Verbindung (art fuer diagnose_text, info = Geraetename o. ae.)
        self.diagnose: tuple[str, str] | None = None
        self.empfangen = 0              # Meldungen seit dem Verbinden
        self.letzte_meldung = 0.0       # time.time() der letzten Meldung
        self._windows_geprueft = 0.0
        self._cb = _CB(self._rueckruf)
        self._puffer: list[tuple[_MIDIHDR, ctypes.Array]] = []
        self._lauf = False
        self.lock = threading.Lock()

    # --- Verbinden -------------------------------------------------------------
    def verbinden(self) -> bool:
        """Ersten Eingang/Ausgang oeffnen, dessen Name self.name enthaelt (z. B. "Yamaha 01V96-1")."""
        alle = eingaenge()
        ein = [i for i, n in enumerate(alle) if self.name.lower() in n.lower()]
        aus = [i for i, n in enumerate(ausgaenge()) if self.name.lower() in n.lower()]
        if not ein:
            self._diagnose_ohne_eingang(alle)
            return False
        self._q = queue.Queue()  # je Verbindung eine eigene Schlange (alter Faden endet mit der alten)
        self._puffer = []
        h = wintypes.HANDLE()
        fehler = self.w.midiInOpen(ctypes.byref(h), ein[0], ctypes.cast(self._cb, ctypes.c_void_p), 0,
                                   CALLBACK_FUNCTION)
        if fehler:
            art = "belegt" if fehler == MMSYSERR_ALLOCATED else "oeffnen"
            self._setze_diagnose(art, alle[ein[0]])
            return False
        self.ein, self.ein_name = h, alle[ein[0]]
        self.diagnose = None
        self.empfangen = 0
        for _ in range(PUFFER):  # Puffer fuer SysEx
            daten = ctypes.create_string_buffer(PUFFER_GROESSE)
            hdr = _MIDIHDR()
            hdr.lpData = ctypes.cast(daten, ctypes.c_void_p)
            hdr.dwBufferLength = PUFFER_GROESSE
            self.w.midiInPrepareHeader(h, ctypes.byref(hdr), ctypes.sizeof(hdr))
            self.w.midiInAddBuffer(h, ctypes.byref(hdr), ctypes.sizeof(hdr))
            self._puffer.append((hdr, daten))
        self._lauf = True
        threading.Thread(target=self._verarbeiten, args=(self._q,), name="midi", daemon=True).start()
        self.w.midiInStart(h)
        if aus:
            ha = wintypes.HANDLE()
            if not self.w.midiOutOpen(ctypes.byref(ha), aus[0], 0, 0, 0):
                self.aus = ha
        log.info("MIDI: verbunden mit %s (%s)", self.ein_name, "lesen und schalten" if self.aus else "nur lesen")
        return True

    def _setze_diagnose(self, art: str, info: str = "") -> None:
        if self.diagnose != (art, info):
            log.warning("MIDI: %s", diagnose_text(art, info))
        self.diagnose = (art, info)

    def _diagnose_ohne_eingang(self, alle: list[str]) -> None:
        if alle:
            self._setze_diagnose("anderes", ", ".join(alle))
            return
        # Kein MIDI-Eingang: Kabel weg - oder Pult da, aber Treiber kaputt? (hoechstens alle 60 s nachsehen)
        if time.monotonic() - self._windows_geprueft < 60 and self.diagnose:
            return
        self._windows_geprueft = time.monotonic()
        kaputt = [name for status, name in geraete_in_windows() if status.strip().upper() != "OK"]
        if kaputt:
            self._setze_diagnose("treiber", ", ".join(kaputt))
        else:
            self._setze_diagnose("kein_midi")

    def noch_da(self) -> bool:
        """Ist der geoeffnete Eingang noch in Windows vorhanden? (USB-Kabel gezogen = nein)"""
        return bool(self.ein_name) and self.ein_name in eingaenge()

    def getrennt(self) -> None:
        """Verbindung ist weg (Kabel gezogen): aufraeumen und den Grund merken."""
        self.schliessen()
        self._setze_diagnose("getrennt", time.strftime("%H:%M"))

    def schliessen(self) -> None:
        self._lauf = False
        # Ohne Verbindung kann sich am Pult alles aendern (von Hand, Szene, Pult aus/an): der gemerkte
        # Stand gilt nicht mehr - unbekannt heisst, die Automatik schaltet beim naechsten Punkt sicher
        with self.lock:
            self.letzte.clear()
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

    def _verarbeiten(self, q: queue.Queue) -> None:
        while self._lauf:
            e = q.get()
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
            self.empfangen += 1
            self.letzte_meldung = time.time()
            lernen = self._lernen
        if lernen:
            ereignis, ziel, art = lernen
            if art == "schalter":
                # ON-Taste: an/aus-Wert, keine Faderfahrt, kein Szenenwechsel
                passt = wert in (0, 1, 127) and not schluessel.startswith("pc:")
            elif art == "taste":
                passt = wert > 0  # irgendeine Meldung beim Druecken (User-Taste), nicht beim Loslassen
            else:  # "fader": alles sammeln, ausgewertet wird nach der Fahrt
                passt = schluessel.startswith(("cc:", "sx:"))
            if passt and (art == "fader" or not ereignis.is_set()):
                ziel.append(schluessel)
                ereignis.set()
        for b in list(self.beobachter):
            try:
                b(schluessel, wert, daten)
            except Exception as fehler:  # ein Beobachter darf das Mitlesen nicht stoppen
                log.warning("MIDI-Beobachter: %s", fehler)

    def lernen(self, warten_s: float = 15, art: str = "schalter") -> str | None:
        """Wartet auf die naechste passende Meldung und gibt ihren Schluessel.
        art: "schalter" = ON-Taste (an/aus), "taste" = beliebige Meldung beim Druecken
        (User-Taste), "fader" = Faderfahrt (sammelt 1,5 s, nimmt den groben Teil)."""
        ereignis, ziel = threading.Event(), []
        with self.lock:
            self._lernen = (ereignis, ziel, art)
        try:
            if ereignis.wait(warten_s) and art == "fader":
                time.sleep(1.5)  # die ganze Fahrt mitnehmen (grob/fein kommen abwechselnd)
        finally:
            with self.lock:
                self._lernen = None
        if art == "fader":
            return fader_schluessel(ziel)
        return ziel[0] if ziel else None

    def wert(self, schluessel: str) -> int | None:
        """Zuletzt gehoerter Wert (Fader: grob 0-127 bzw. SysEx 0-1023), None = unbekannt."""
        with self.lock:
            w = self.letzte.get(schluessel)
        return None if w is None else w[0]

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
            self.merken(schluessel, wert)
        return ok

    def merken(self, schluessel: str, wert: int, quelle=None) -> None:
        """Stand festhalten, den das Pult nicht selbst meldet: selbst Gesendetes (kommt nie zurueck) und Antworten auf
        Abfragen. Mikro-Automatik und Ton-Teil sehen so denselben Stand; vorher wusste keiner, was der andere
        geschaltet hatte (24.12.2026: Anzeige bis 20 s alt, Mikros blieben an)."""
        with self.lock:
            self.letzte[schluessel] = (wert, time.time())
        for wer, f in list(self.mitleser):
            if wer is not quelle:
                try:
                    f(schluessel, wert)
                except Exception as fehler:
                    log.warning("MIDI-Mitleser: %s", fehler)

    def fader_setzen(self, schluessel: str, anteil: float) -> bool:
        """Fader auf einen Anteil des Wegs (0..1) stellen. Nur fuer CC-Fader: das 01V96 nimmt
        grob (CC n) und fein (CC n+32) als 14-bit-Wert (Rx Control Change muss an sein)."""
        if not self.aus or not schluessel.startswith("cc:"):
            return False
        _, kanal, cc = schluessel.split(":")
        k, cc = int(kanal) - 1, int(cc)
        wert = max(0, min(16383, round(anteil * 16383)))
        grob, fein = wert >> 7, wert & 0x7F
        ok = self.w.midiOutShortMsg(self.aus, (0xB0 | k) | (cc << 8) | (grob << 16)) == 0
        if ok and cc < 32:
            ok = self.w.midiOutShortMsg(self.aus, (0xB0 | k) | ((cc + 32) << 8) | (fein << 16)) == 0
        if ok:
            self.merken(schluessel, grob)
            if cc < 32:
                self.merken(f"cc:{k + 1}:{cc + 32}", fein)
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
