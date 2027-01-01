"""SongBeamer nicht minimieren lassen (Nutzer, 01.01.2027).

Wird SongBeamers Hauptfenster minimiert, versteckt SongBeamer auch das Ausgabefenster: der Beamer wird
schwarz. Wechselt man nur zu einem anderen Programm, bleibt das Bild. Darum holt der Waechter ein
minimiertes SongBeamer sofort zurueck, ohne es nach vorne zu holen (SW_SHOWNOACTIVATE), und legt es
direkt hinter das Fenster, das gerade vorne ist. Fuer den Bediener sieht das aus wie ein Programmwechsel.

Am Laptop mit SongBeamer 4.31 geprueft: Hauptfenster TForm1 (eigener Taskleisten-Knopf), beim Minimieren
verschwindet TPresentationFormIE, nach SW_SHOWNOACTIVATE ist es wieder da, der Fokus bleibt, wo er war.

Abschalten: [songbeamer] minimieren_abfangen = false (Programmfenster → Einstellungen).
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import logging
import sys
import threading
import time

log = logging.getLogger("liedfilter")

PRUEFEN_S = 0.1        # so oft nachsehen: der Beamer ist hoechstens so lange schwarz
NEU_SUCHEN_S = 2.0     # so oft SongBeamers Fenster neu suchen (Neustart, neue Fenster)
PROGRAMM = "songbeamer.exe"
SW_SHOWNOACTIVATE = 4
SWP = 0x0001 | 0x0002 | 0x0010  # NOSIZE | NOMOVE | NOACTIVATE
GW_OWNER = 4


class Waechter:
    def __init__(self, an: bool = True):
        self.an = an
        self.zurueckgeholt = 0          # wie oft (fuer Protokoll und Tests)
        self._fenster: list[int] = []
        self._gesucht = 0.0
        self._stop = threading.Event()
        self._faden: threading.Thread | None = None
        self._u = ctypes.windll.user32 if sys.platform == "win32" else None
        self._k = ctypes.windll.kernel32 if sys.platform == "win32" else None

    # --- Fenster finden ------------------------------------------------------------------------
    def _programm(self, hwnd: int) -> str:
        pid = wt.DWORD()
        self._u.GetWindowThreadProcessId(wt.HWND(hwnd), ctypes.byref(pid))
        h = self._k.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ""
        try:
            puffer, n = ctypes.create_unicode_buffer(300), wt.DWORD(300)
            if not self._k.QueryFullProcessImageNameW(h, 0, puffer, ctypes.byref(n)):
                return ""
            return puffer.value.rsplit("\\", 1)[-1].lower()
        finally:
            self._k.CloseHandle(h)

    def fenster_suchen(self) -> list[int]:
        """Oberste Fenster von SongBeamer ohne Besitzer: Hauptfenster (und bei alten Versionen TApplication)."""
        gefunden: list[int] = []
        pids: dict[int, bool] = {}

        @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
        def je_fenster(hwnd, _):
            if self._u.GetWindow(hwnd, GW_OWNER):
                return True
            pid = wt.DWORD()
            self._u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value not in pids:
                pids[pid.value] = self._programm(hwnd) == PROGRAMM
            if pids[pid.value]:
                gefunden.append(hwnd)
            return True
        self._u.EnumWindows(je_fenster, 0)
        return gefunden

    # --- Zurueckholen --------------------------------------------------------------------------
    def pruefen(self) -> bool:
        """Einmal nachsehen; True, wenn SongBeamer zurueckgeholt wurde."""
        if not self.an or self._u is None:
            return False
        jetzt = time.monotonic()
        if jetzt - self._gesucht > NEU_SUCHEN_S:
            self._fenster, self._gesucht = self.fenster_suchen(), jetzt
        geholt = False
        for hwnd in self._fenster:
            if self._u.IsWindowVisible(hwnd) and self._u.IsIconic(hwnd):
                vorne = self._u.GetForegroundWindow()
                self._u.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
                if vorne and vorne != hwnd and vorne not in self._fenster:
                    self._u.SetWindowPos(hwnd, vorne, 0, 0, 0, 0, SWP)  # direkt hinter das vordere Fenster
                geholt = True
        if geholt:
            self.zurueckgeholt += 1
            log.info("SongBeamer war minimiert - zurueckgeholt, der Beamer bleibt an")
        return geholt

    def _laufen(self) -> None:
        while not self._stop.wait(PRUEFEN_S):
            try:
                self.pruefen()
            except Exception as fehler:  # nie den Faden verlieren
                log.debug("SongBeamer-Fenster: %s", fehler)
                self._gesucht = 0.0

    def start(self) -> None:
        if self._u is None or self._faden is not None:
            return
        self._faden = threading.Thread(target=self._laufen, name="sb_fenster", daemon=True)
        self._faden.start()

    def stoppen(self) -> None:
        self._stop.set()


waechter: Waechter | None = None  # vom Plugin gesetzt (liedfilter.py), Einstellungen schalten .an um
