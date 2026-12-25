"""Direkte Verbindung zu SongBeamer (5.09e getestet am 19.12.2026), rein lokal.

SongBeamer schreibt bei jedem Ereignis eine kleine XML-Nachricht in die Windows-Mailslots
\\\\.\\mailslot\\SongBeamer\\RemoteSender und ...\\RemoteSender2 (gedacht fuer das Zusatz-
programm "SongBeamer Remote"), sofern es sie gibt. Wir legen einen davon an und lesen mit:

    <SongBeamerIPC><Remote><SBAction_LoadItem Param1="..\\Downloads\\Bild.jpeg" Param2=""/></Remote></SongBeamerIPC>
    SBAction_Presenter_SetPage Param1="3"      Folie 3 (ab 1)
    SBAction_Presenter_Black                   Schwarz

Befehle nimmt SongBeamer im Mailslot \\\\.\\mailslot\\SongBeamer\\Messages im selben Format
an, z. B. SBAction_Presenter_NextPage, _PrevPage, _NextSong, _PrevSong, _Black, _Logo.

Kein Netzwerk, kein Port. In SongBeamer muss aber der Umschaltknopf "Netzwerk" (Werkzeug-
leiste "Allgemein", ganz rechts; intern btnIPCSender / General.EnableIPCSender) an sein, sonst
schickt es keine Meldungen - Befehle nimmt es trotzdem an. Laeuft das echte
"SongBeamer Remote" auf diesem Rechner, belegt es die Mailslots - dann nehmen wir den
anderen oder lesen nicht mit (Meldung im Protokoll).
"""

from __future__ import annotations

import ctypes
import logging
import re
import threading
import time
from ctypes import wintypes
from pathlib import PureWindowsPath
from xml.etree import ElementTree
from xml.sax.saxutils import quoteattr

log = logging.getLogger("liedfilter")

EMPFANG = [r"\\.\mailslot\SongBeamer\RemoteSender", r"\\.\mailslot\SongBeamer\RemoteSender2"]
BEFEHLE = r"\\.\mailslot\SongBeamer\Messages"

from sbplan import ENDUNGEN  # die eine Liste der Dateiarten (lied, bild, praesentation, video, audio, text)

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.CreateMailslotW.restype = wintypes.HANDLE
_k32.CreateMailslotW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID]
_k32.CreateFileW.restype = wintypes.HANDLE
_k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                             wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
_k32.ReadFile.argtypes = [wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD,
                          ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID]
_k32.WriteFile.argtypes = [wintypes.HANDLE, wintypes.LPCVOID, wintypes.DWORD,
                           ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID]
_k32.CloseHandle.argtypes = [wintypes.HANDLE]
_UNGUELTIG = wintypes.HANDLE(-1).value
_TIMEOUT = 121


def typ_von(datei: str) -> str:
    """lied | bild | praesentation | video | audio | text | sonstiges"""
    endung = PureWindowsPath(datei).suffix.lower()
    if endung in (".mid", ".midi"):  # spielt unser Tonspieler (MCI mpegvideo) nicht - nicht als Audio anbieten
        return "sonstiges"
    return next((t for t, e in ENDUNGEN.items() if endung in e), "sonstiges")


def nachrichten(daten: bytes) -> list[tuple[str, str]]:
    """XML aus dem Mailslot -> [(Aktion ohne 'SBAction_', Param1)]"""
    text = daten.decode("utf-8-sig", errors="replace").strip("\x00 \r\n")
    erg = []
    # Sicherheitshalber auch mehrere aneinandergehaengte Dokumente
    for teil in re.findall(r"<SongBeamerIPC>.*?</SongBeamerIPC>", text, re.S):
        try:
            wurzel = ElementTree.fromstring(teil)
        except ElementTree.ParseError:
            continue
        for el in wurzel.iter():
            if el.tag.startswith("SBAction_"):
                erg.append((el.tag[len("SBAction_"):], el.get("Param1", "")))
    return erg


class SongBeamer:
    def __init__(self, einstellungen: dict | None = None):
        e = einstellungen or {}
        self.mitlesen = bool(e.get("mitlesen", True))
        # Video abspielen/stoppen (in SongBeamer: "Praesentation starten" / Stop). Die Namen
        # stehen so in SongBeamer.exe; falls am Kirchenrechner ein anderer wirkt, hier umstellen.
        self.video_start = str(e.get("video_start", "Presenter_VideoPlay"))
        self.video_stop = str(e.get("video_stop", "Presenter_VideoStop"))
        self.lock = threading.Lock()
        self.verbunden = False      # Mailslot angelegt
        self.datei = ""             # zuletzt geladener Eintrag
        self.typ = ""               # lied | bild | praesentation | video | sonstiges
        self.seite: int | None = None
        self.schwarz = False
        self.hintergrund = False    # H in SongBeamer: nur Hintergrund, Text weg
        self.video_seit: float | None = None  # monotonic: wann wir das Video gestartet haben (SongBeamer meldet keine Position)
        self.zuletzt = 0.0          # Zeit der letzten Meldung (monotonic)
        self._lief: bool | None = None  # bei der letzten Abfrage lief SongBeamer (None = noch nicht gefragt)
        self.beobachter: list = []  # Funktionen (aktion, param) - laufen im Lesefaden!
        self._handle = None
        if self.mitlesen:
            threading.Thread(target=self._lesen, name="songbeamer", daemon=True).start()

    # --- Mitlesen ---------------------------------------------------------------
    def _lesen(self) -> None:
        for name in EMPFANG:
            h = _k32.CreateMailslotW(name, 0, 1000, None)
            if h not in (None, _UNGUELTIG):
                self._handle = h
                self.verbunden = True
                log.info("SongBeamer: lese mit (%s)", name.rsplit("\\", 1)[1])
                break
        else:
            log.warning("SongBeamer: Mailslots belegt (laeuft 'SongBeamer Remote'?) - lese nicht mit")
            return
        puffer = ctypes.create_string_buffer(65536)
        n = wintypes.DWORD()
        while True:
            if not _k32.ReadFile(self._handle, puffer, len(puffer), ctypes.byref(n), None):
                if ctypes.get_last_error() != _TIMEOUT:
                    time.sleep(1)
                continue
            for aktion, param in nachrichten(puffer.raw[:n.value]):
                self._verarbeite(aktion, param)

    def _verarbeite(self, aktion: str, param: str) -> None:
        with self.lock:
            self.zuletzt = time.monotonic()
            if aktion == "LoadItem":
                if param != self.datei:
                    self.video_seit = None
                self.datei, self.typ = param, typ_von(param)
                self.seite, self.schwarz, self.hintergrund = None, False, False
                log.info("SongBeamer: geladen %s (%s)", PureWindowsPath(param).name, self.typ)
            elif aktion == "Presenter_SetPage":
                self.seite = int(param) if param.isdigit() else None
                self.schwarz = self.hintergrund = False
            elif aktion in ("Presenter_Black", "Presenter_Logo", "Presenter_BGOnly"):
                self.schwarz = True  # kein Text zu sehen
                self.hintergrund = aktion == "Presenter_BGOnly"  # H: nur Hintergrund, B: schwarz
                self.video_seit = None
            elif aktion in ("Presenter_VideoStop", "Remote_VideoStop", "Video_Stop"):
                self.video_seit = None
            elif "video" in aktion.lower() or "presentation" in aktion.lower():
                # noch ungeprueft, was SongBeamer beim Video meldet: ins Protokoll
                log.info("SongBeamer meldet: %s %s", aktion, param)
        for f in list(self.beobachter):
            try:
                f(aktion, param)
            except Exception:
                log.exception("SongBeamer: Fehler in Beobachter")

    @staticmethod
    def laeuft() -> bool:
        """Laeuft SongBeamer? Seinen Befehls-Mailslot gibt es nur dann (nur oeffnen, nichts schreiben)."""
        h = _k32.CreateFileW(BEFEHLE, 0x40000000, 3, None, 3, 0, None)
        if h in (None, _UNGUELTIG):
            return False
        _k32.CloseHandle(h)
        return True

    def zustand(self) -> dict:
        laeuft = self.laeuft()
        with self.lock:
            if not laeuft and self.datei:
                # SongBeamer ist weg (beendet/abgestuerzt): nach dem Neustart zeigt er nichts mehr. Den alten Stand
                # vergessen - sonst blaetterte Weiter in einem leeren SongBeamer, statt das Lied neu zu laden
                if self._lief:
                    log.info("SongBeamer laeuft nicht mehr - letzter Stand (%s) vergessen", PureWindowsPath(self.datei).name)
                self.datei, self.typ, self.seite = "", "", None
                self.schwarz, self.hintergrund, self.video_seit = False, False, None
            self._lief = laeuft
            return {"verbunden": self.verbunden, "laeuft": laeuft, "datei": PureWindowsPath(self.datei).name if self.datei else "",
                    "pfad": self.datei,
                    "typ": self.typ, "seite": self.seite, "schwarz": self.schwarz, "hintergrund": self.hintergrund,
                    "meldet": self.zuletzt > 0,  # False: von SongBeamer kam noch keine einzige Meldung
                    "video_s": None if self.video_seit is None else round(time.monotonic() - self.video_seit)}  # False: von SongBeamer kam noch keine einzige Meldung

    def zeigt_kein_lied(self, typen: set[str]) -> bool:
        """True: SongBeamer hat zuletzt ein Bild/eine Praesentation (o. ae.) geladen und
        zeigt nicht Schwarz."""
        with self.lock:
            return self.verbunden and bool(self.datei) and self.typ in typen and not self.schwarz

    # --- Befehle ----------------------------------------------------------------
    def senden(self, aktion: str, param1: str = "") -> bool:
        """aktion z. B. 'Presenter_NextPage'. True = zugestellt."""
        xml = ('<?xml version="1.0" encoding="UTF-8"?>\r\n<SongBeamerIPC><Remote><SBAction_' + aktion +
               " Param1=" + quoteattr(param1) + ' Param2=""/></Remote></SongBeamerIPC>\r\n')
        daten = xml.encode("utf-8-sig")
        h = _k32.CreateFileW(BEFEHLE, 0x40000000, 3, None, 3, 0, None)
        if h in (None, _UNGUELTIG):
            log.warning("SongBeamer: Befehl %s nicht zugestellt (SongBeamer laeuft nicht?)", aktion)
            return False
        try:
            n = wintypes.DWORD()
            ok = bool(_k32.WriteFile(h, daten, len(daten), ctypes.byref(n), None))
        finally:
            _k32.CloseHandle(h)
        log.info("SongBeamer: %s%s", aktion, " " + param1 if param1 else "")
        if ok and aktion == self.video_start:
            with self.lock:
                self.video_seit = time.monotonic()
        elif ok and aktion == self.video_stop:
            with self.lock:
                self.video_seit = None
        if ok and aktion == "LoadItem":
            # gleich als geladen merken: Ein schneller Druck auf Weiter soll nicht auf die
            # Rueckmeldung von SongBeamer warten muessen (die kommt kurz danach und bestaetigt)
            with self.lock:
                if param1 != self.datei:
                    self.video_seit = None
                self.datei, self.typ, self.seite, self.schwarz = param1, typ_von(param1), None, False
                self.hintergrund = False
        elif ok and aktion == "Presenter_SetPage" and param1.isdigit():
            # PowerPoint meldet SongBeamer keine Seiten: was wir anspringen, gilt als gezeigt
            with self.lock:
                self.seite, self.schwarz, self.hintergrund = int(param1), False, False
        elif ok and aktion in ("Presenter_Black", "Presenter_BGOnly"):
            # ebenso: gleich als schwarz merken (danach darf das naechste Lied vorbereitet werden)
            with self.lock:
                self.schwarz, self.hintergrund = True, aktion == "Presenter_BGOnly"
                self.video_seit = None
        return ok
