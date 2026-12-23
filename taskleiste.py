"""Taskleiste: Das Fenster „Regie“ gehoert zu Regie.exe + programm.py, nicht zu „Python“.

Ohne diese Angaben heftet Windows beim „An Taskleiste anheften“ pythonw.exe ohne Argumente an: falsches Symbol, und ein
Klick darauf oeffnet nichts (23.12.2026 passiert). Reiner ctypes-Code.
  python taskleiste.py <Verknuepfung.lnk>   traegt die Kennung in eine Verknuepfung ein (autostart_einrichten.ps1)
"""
from __future__ import annotations

import ctypes
import sys
import uuid
from ctypes import wintypes as w
from pathlib import Path

HIER = Path(__file__).resolve().parent
KENNUNG = "de.regie.programm"
_FMT = "{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}"  # System.AppUserModel.*
BEFEHL, SYMBOL, NAME, ID = 2, 3, 4, 5
_IID_STORE = "{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}"


class _GUID(ctypes.Structure):
    _fields_ = [("b", ctypes.c_ubyte * 16)]

    def __init__(self, text: str):
        super().__init__((ctypes.c_ubyte * 16)(*uuid.UUID(text).bytes_le))


class _KEY(ctypes.Structure):
    _fields_ = [("fmtid", _GUID), ("pid", w.DWORD)]


class _VARIANT(ctypes.Structure):
    _fields_ = [("vt", ctypes.c_ushort), ("r", ctypes.c_ushort * 3), ("text", ctypes.c_wchar_p), ("rest", ctypes.c_void_p)]


def _methode(store, nr: int, *typen):
    tabelle = ctypes.cast(store, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *typen)(tabelle[nr])


def _schreiben(store, werte: list[tuple[int, str]]) -> None:
    try:
        setzen = _methode(store, 6, ctypes.POINTER(_KEY), ctypes.POINTER(_VARIANT))  # IPropertyStore::SetValue
        for pid, text in werte:
            schluessel = _KEY(_GUID(_FMT), pid)
            wert = _VARIANT(vt=31, text=text)  # VT_LPWSTR
            setzen(store, ctypes.byref(schluessel), ctypes.byref(wert))
        _methode(store, 7)(store)  # Commit
    finally:
        ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(ctypes.cast(store, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents[2])(store)


def fenster(hwnd: int, starter: Path) -> None:
    """Angaben am Fenster: Befehl, Name und Symbol, die beim Anheften gelten. Die Kennung zuletzt."""
    ctypes.windll.ole32.CoInitialize(None)
    store = ctypes.c_void_p()
    f = ctypes.windll.shell32.SHGetPropertyStoreForWindow
    f.restype, f.argtypes = ctypes.HRESULT, [w.HWND, ctypes.c_void_p, ctypes.c_void_p]
    f(hwnd, ctypes.byref(_GUID(_IID_STORE)), ctypes.byref(store))
    _schreiben(store, [(BEFEHL, f'"{starter}" "{HIER / "programm.py"}"'), (NAME, "Regie"),
                       (SYMBOL, f"{HIER / 'regie.ico'},0"), (ID, KENNUNG)])


def verknuepfung(lnk: Path) -> None:
    ctypes.windll.ole32.CoInitialize(None)
    store = ctypes.c_void_p()
    f = ctypes.windll.shell32.SHGetPropertyStoreFromParsingName
    f.restype, f.argtypes = ctypes.HRESULT, [w.LPCWSTR, ctypes.c_void_p, w.DWORD, ctypes.c_void_p, ctypes.c_void_p]
    f(str(lnk), None, 2, ctypes.byref(_GUID(_IID_STORE)), ctypes.byref(store))  # GPS_READWRITE
    _schreiben(store, [(ID, KENNUNG)])


if __name__ == "__main__":
    verknuepfung(Path(sys.argv[1]).resolve())
    print("Kennung eingetragen:", sys.argv[1])
