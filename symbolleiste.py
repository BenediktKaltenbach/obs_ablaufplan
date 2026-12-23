"""Symbol unten rechts (Infobereich der Taskleiste): zeigt, dass das Regie-Plugin laeuft.

Nutzerwunsch 23.12.2026: Das Plugin laeuft ohne Fenster - man soll sehen, dass es da ist, und es
oeffnen oder beenden koennen. Klick (links oder rechts) -> Menue:
  Zustand (grau) | Regie öffnen (Programmfenster) | Regie im Browser oeffnen | Protokoll oeffnen | Regie-Plugin beenden (mit Rueckfrage)
Reiner ctypes-Code (kein Zusatzpaket), eigener Faden mit eigener Nachrichtenschleife. Startet der
Explorer neu, wird das Symbol wieder eingetragen (TaskbarCreated).
"""
from __future__ import annotations

import ctypes
import logging
import os
import threading
import webbrowser
from ctypes import wintypes as w
from pathlib import Path
from typing import Callable

log = logging.getLogger("liedfilter")

_u32 = ctypes.WinDLL("user32", use_last_error=True)
_s32 = ctypes.WinDLL("shell32", use_last_error=True)
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", w.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", w.HINSTANCE), ("hIcon", w.HICON),
                ("hCursor", w.HANDLE), ("hbrBackground", w.HBRUSH), ("lpszMenuName", w.LPCWSTR),
                ("lpszClassName", w.LPCWSTR)]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [("cbSize", w.DWORD), ("hWnd", w.HWND), ("uID", w.UINT), ("uFlags", w.UINT),
                ("uCallbackMessage", w.UINT), ("hIcon", w.HICON), ("szTip", w.WCHAR * 128),
                ("dwState", w.DWORD), ("dwStateMask", w.DWORD), ("szInfo", w.WCHAR * 256),
                ("uVersion", w.UINT), ("szInfoTitle", w.WCHAR * 64), ("dwInfoFlags", w.DWORD),
                ("guidItem", ctypes.c_byte * 16), ("hBalloonIcon", w.HICON)]


_u32.DefWindowProcW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
_u32.DefWindowProcW.restype = LRESULT
_u32.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                 ctypes.c_int, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID]
_u32.CreateWindowExW.restype = w.HWND
_u32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
_u32.LoadImageW.argtypes = [w.HINSTANCE, w.LPCWSTR, w.UINT, ctypes.c_int, ctypes.c_int, w.UINT]
_u32.LoadImageW.restype = w.HANDLE
_u32.TrackPopupMenu.argtypes = [w.HMENU, w.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.HWND, w.LPVOID]
_u32.AppendMenuW.argtypes = [w.HMENU, w.UINT, ctypes.c_size_t, w.LPCWSTR]
_u32.CreatePopupMenu.restype = w.HMENU
_u32.MessageBoxW.argtypes = [w.HWND, w.LPCWSTR, w.LPCWSTR, w.UINT]
_u32.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
_u32.SetTimer.argtypes = [w.HWND, ctypes.c_size_t, w.UINT, ctypes.c_void_p]
_u32.GetMessageW.argtypes = [ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT]
_s32.Shell_NotifyIconW.argtypes = [w.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
_k32.GetModuleHandleW.restype = w.HMODULE

WM_DESTROY, WM_CLOSE, WM_TIMER, WM_NULL = 0x0002, 0x0010, 0x0113, 0x0000
WM_LBUTTONUP, WM_RBUTTONUP = 0x0202, 0x0205
WM_RUECKRUF = 0x8000 + 1  # WM_APP + 1
NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP = 1, 2, 4
MF_STRING, MF_GRAYED, MF_SEPARATOR = 0, 1, 0x800
TPM_RETURNCMD, TPM_RIGHTBUTTON, TPM_BOTTOMALIGN = 0x100, 0x2, 0x20
MB_YESNO, MB_ICONQUESTION, MB_SETFOREGROUND, IDYES = 0x4, 0x20, 0x10000, 6
OEFFNEN, PROTOKOLL, BEENDEN, PROGRAMM = 10, 11, 12, 13
KLASSE = "RegiePluginSymbol"


class Symbolleiste:
    def __init__(self, adresse: str, protokoll: Path | None, beenden: Callable[[], None],
                 zustand: Callable[[], str] = lambda: "", ico: Path | None = None):
        self.adresse, self.protokoll, self.beenden, self.zustand = adresse, protokoll, beenden, zustand
        self.ico = ico or Path(__file__).with_name("regie.ico")
        self.hwnd = None
        self.bereit = threading.Event()
        self._proc = WNDPROC(self._fenster)  # Referenz halten (sonst raeumt Python sie weg)
        self._taskbar = _u32.RegisterWindowMessageW("TaskbarCreated")
        self._faden = threading.Thread(target=self._lauf, name="symbolleiste", daemon=True)

    def starten(self) -> "Symbolleiste":
        self._faden.start()
        self.bereit.wait(5)
        return self

    def stoppen(self) -> None:
        if self.hwnd:
            _u32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)
        self._faden.join(3)

    # --- intern ---
    def _daten(self, flags: int) -> NOTIFYICONDATAW:
        d = NOTIFYICONDATAW()
        d.cbSize, d.hWnd, d.uID, d.uFlags = ctypes.sizeof(d), self.hwnd, 1, flags
        d.uCallbackMessage, d.hIcon = WM_RUECKRUF, self._icon
        d.szTip = self._tip()[:127]
        return d

    def _tip(self) -> str:
        try:
            z = self.zustand()
        except Exception:
            z = ""
        return "Regie-Plugin läuft" + (f"\n{z}" if z else "")

    def _eintragen(self) -> None:
        if not _s32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(self._daten(NIF_MESSAGE | NIF_ICON | NIF_TIP))):
            log.info("Symbol unten rechts nicht eingetragen (Explorer noch nicht bereit?)")

    def _lauf(self) -> None:
        try:
            inst = _k32.GetModuleHandleW(None)
            wc = WNDCLASSW(lpfnWndProc=self._proc, hInstance=inst, lpszClassName=KLASSE)
            _u32.RegisterClassW(ctypes.byref(wc))
            self.hwnd = _u32.CreateWindowExW(0, KLASSE, "Regie-Plugin", 0, 0, 0, 0, 0, None, None, inst, None)
            groesse = _u32.GetSystemMetrics(49)  # SM_CXSMICON
            self._icon = _u32.LoadImageW(None, str(self.ico), 1, groesse, groesse, 0x10) if self.ico.is_file() else None
            if not self._icon:
                self._icon = _u32.LoadImageW(None, ctypes.c_wchar_p(32512), 1, 0, 0, 0x8000)  # IDI_APPLICATION
            self._eintragen()
            _u32.SetTimer(self.hwnd, 1, 5000, None)
        except Exception:
            log.exception("Symbol unten rechts nicht angelegt")
            return
        finally:
            self.bereit.set()
        msg = w.MSG()
        while _u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            _u32.TranslateMessage(ctypes.byref(msg))
            _u32.DispatchMessageW(ctypes.byref(msg))

    def _fenster(self, hwnd, nachricht, wparam, lparam):
        try:
            if nachricht == WM_RUECKRUF and lparam in (WM_LBUTTONUP, WM_RBUTTONUP):
                self._menue()
                return 0
            if nachricht == WM_TIMER:  # Zustand im Hinweistext aktuell halten
                _s32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(self._daten(NIF_TIP)))
                return 0
            if nachricht == self._taskbar:  # Explorer neu gestartet
                self._eintragen()
                return 0
            if nachricht == WM_CLOSE:
                _u32.DestroyWindow(hwnd)
                return 0
            if nachricht == WM_DESTROY:
                _s32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._daten(0)))
                _u32.PostQuitMessage(0)
                return 0
        except Exception:
            log.exception("Symbol unten rechts: Fehler")
        return _u32.DefWindowProcW(hwnd, nachricht, wparam, lparam)

    def _menue(self) -> None:
        m = _u32.CreatePopupMenu()
        zustand = self._tip().split("\n", 1)[-1] if "\n" in self._tip() else ""
        if zustand:
            for zeile in zustand.split("\n"):
                _u32.AppendMenuW(m, MF_STRING | MF_GRAYED, 0, zeile)
            _u32.AppendMenuW(m, MF_SEPARATOR, 0, None)
        _u32.AppendMenuW(m, MF_STRING, PROGRAMM, "Regie öffnen")
        _u32.AppendMenuW(m, MF_STRING, OEFFNEN, "Regie im Browser öffnen")
        if self.protokoll:
            _u32.AppendMenuW(m, MF_STRING, PROTOKOLL, "Protokoll öffnen")
        _u32.AppendMenuW(m, MF_SEPARATOR, 0, None)
        _u32.AppendMenuW(m, MF_STRING, BEENDEN, "Regie-Plugin beenden …")
        _u32.SetMenuDefaultItem(m, PROGRAMM, 0)
        pkt = w.POINT()
        _u32.GetCursorPos(ctypes.byref(pkt))
        _u32.SetForegroundWindow(self.hwnd)  # sonst schliesst das Menue nicht beim Klick daneben
        wahl = _u32.TrackPopupMenu(m, TPM_RETURNCMD | TPM_RIGHTBUTTON | TPM_BOTTOMALIGN, pkt.x, pkt.y, 0, self.hwnd, None)
        _u32.PostMessageW(self.hwnd, WM_NULL, 0, 0)
        _u32.DestroyMenu(m)
        if wahl == PROGRAMM:
            import programm
            programm.oeffnen()
        elif wahl == OEFFNEN:
            webbrowser.open(self.adresse)
        elif wahl == PROTOKOLL and self.protokoll:
            os.startfile(self.protokoll)
        elif wahl == BEENDEN:
            frage = ("Regie-Plugin wirklich beenden?\n\nDann laufen Liedfilter, Ablauf, Handy-App und Ton-Steuerung "
                     "nicht mehr, bis du es wieder startest (Symbol „Regie“ auf dem Desktop).")
            if _u32.MessageBoxW(self.hwnd, frage, "Regie-Plugin", MB_YESNO | MB_ICONQUESTION | MB_SETFOREGROUND) == IDYES:
                log.info("Beenden über das Symbol unten rechts")
                self.beenden()


def starten(**kw) -> Symbolleiste | None:
    """Nie das Plugin verhindern: bei jedem Fehler einfach ohne Symbol weiter."""
    try:
        return Symbolleiste(**kw).starten()
    except Exception as fehler:
        log.warning("Symbol unten rechts nicht verfügbar: %s", fehler)
        return None
