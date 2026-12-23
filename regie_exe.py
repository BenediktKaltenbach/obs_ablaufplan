"""Regie-Plugin.exe: das Plugin soll im Task-Manager „Regie-Plugin“ heissen, nicht „Python“.

Dafuer wird der venv-Starter (.venv\\Scripts\\pythonw.exe) kopiert und in der Kopie nur
Versionsangaben (Beschreibung/Name) und Symbol ersetzt. Der Starter findet die venv ueber
pyvenv.cfg im Ordner darueber und startet pythonw der Python-Installation - der Dateiname ist
ihm egal (geprueft 23.12.2026, Python 3.14). Die Kopie wird bei jedem Plugin-Start nachgezogen,
wenn pythonw.exe oder regie.ico neuer sind (z. B. nach einem Python-Update).
"""
from __future__ import annotations

import ctypes
import logging
import shutil
import struct
from ctypes import wintypes
from pathlib import Path

log = logging.getLogger("liedfilter")

HIER = Path(__file__).resolve().parent
NAME = "Regie-Plugin"
RT_ICON, RT_GROUP_ICON, RT_VERSION = 3, 14, 16

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.BeginUpdateResourceW.restype = wintypes.HANDLE
_k32.BeginUpdateResourceW.argtypes = [wintypes.LPCWSTR, wintypes.BOOL]
_k32.UpdateResourceW.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, wintypes.WORD,
                                 ctypes.c_void_p, wintypes.DWORD]
_k32.EndUpdateResourceW.argtypes = [wintypes.HANDLE, wintypes.BOOL]
_k32.LoadLibraryExW.restype = ctypes.c_void_p
_k32.LoadLibraryExW.argtypes = [wintypes.LPCWSTR, wintypes.HANDLE, wintypes.DWORD]
_k32.FreeLibrary.argtypes = [ctypes.c_void_p]
_SPRACHE = ctypes.WINFUNCTYPE(wintypes.BOOL, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, wintypes.WORD,
                              ctypes.c_void_p)
_k32.EnumResourceLanguagesW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, _SPRACHE, ctypes.c_void_p]
_NAMEN = ctypes.WINFUNCTYPE(wintypes.BOOL, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)
_k32.EnumResourceNamesW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, _NAMEN, ctypes.c_void_p]


def _block(schluessel: str, wert: bytes, typ: int, kinder: list[bytes] = (), wert_laenge: int | None = None) -> bytes:
    """Ein Eintrag der Versionsressource (wLength, wValueLength, wType, Schluessel, Wert, Kinder)."""
    k = (schluessel + "\0").encode("utf-16-le")
    teil = k + b"\0" * ((-(6 + len(k))) % 4) + wert
    if kinder:
        teil += b"\0" * ((-(6 + len(teil))) % 4)
        teil += b"".join(c + b"\0" * ((-len(c)) % 4) for c in kinder)
    return struct.pack("<HHH", 6 + len(teil), len(wert) if wert_laenge is None else wert_laenge, typ) + teil


def versionsressource(beschreibung: str = NAME, datei: str = NAME + ".exe") -> bytes:
    def text(schluessel: str, wert: str) -> bytes:
        return _block(schluessel, (wert + "\0").encode("utf-16-le"), 1, wert_laenge=len(wert) + 1)
    fest = struct.pack("<13I", 0xFEEF04BD, 0x00010000, 0x00010000, 0, 0x00010000, 0, 0x3F, 0, 0x40004, 1, 0, 0, 0)
    tabelle = _block("000004b0", b"", 1, [text("FileDescription", beschreibung), text("ProductName", NAME),
                                          text("InternalName", NAME), text("OriginalFilename", datei),
                                          text("FileVersion", "1.0"), text("ProductVersion", "1.0")])
    return _block("VS_VERSION_INFO", fest, 0, [_block("StringFileInfo", b"", 1, [tabelle]),
                                               _block("VarFileInfo", b"", 1, [_block("Translation", struct.pack("<HH", 0, 1200), 0)])])


def _vorhandene(exe: Path) -> tuple[int, list[int]]:
    """Sprache der Versionsressource und Nummern der vorhandenen Einzel-Symbole."""
    h = _k32.LoadLibraryExW(str(exe), None, 0x2)  # LOAD_LIBRARY_AS_DATAFILE
    if not h:
        raise OSError(f"{exe} nicht lesbar")
    sprachen, symbole = [], []
    f1 = _SPRACHE(lambda m, t, n, sprache, p: sprachen.append(sprache) or True)
    f2 = _NAMEN(lambda m, t, n, p: symbole.append(n) or True)
    try:
        _k32.EnumResourceLanguagesW(h, RT_VERSION, 1, f1, None)
        _k32.EnumResourceNamesW(h, RT_ICON, f2, None)
    finally:
        _k32.FreeLibrary(h)
    return (sprachen[0] if sprachen else 0), [n for n in symbole if n < 0x10000]


def _setzen(exe: Path, ico: Path, name: str = NAME) -> None:
    sprache, alte_symbole = _vorhandene(exe)
    daten = ico.read_bytes()
    _, _, anzahl = struct.unpack_from("<HHH", daten, 0)
    eintraege = [struct.unpack_from("<BBBBHHII", daten, 6 + 16 * i) for i in range(anzahl)]
    h = _k32.BeginUpdateResourceW(str(exe), False)
    if not h:
        raise ctypes.WinError(ctypes.get_last_error())
    ok = False
    try:
        def schreiben(typ: int, nummer: int, inhalt: bytes | None) -> None:
            puffer = ctypes.create_string_buffer(inhalt, len(inhalt)) if inhalt else None
            if not _k32.UpdateResourceW(h, typ, nummer, sprache, puffer, len(inhalt) if inhalt else 0):
                raise ctypes.WinError(ctypes.get_last_error())
        gruppe = struct.pack("<HHH", 0, 1, anzahl)
        for i, (b, hoehe, farben, res, ebenen, bits, laenge, ab) in enumerate(eintraege, start=1):
            schreiben(RT_ICON, i, daten[ab:ab + laenge])
            gruppe += struct.pack("<BBBBHHIH", b, hoehe, farben, res, ebenen, bits, laenge, i)
        for n in alte_symbole:
            if n > anzahl:
                schreiben(RT_ICON, n, None)  # loeschen
        schreiben(RT_GROUP_ICON, 1, gruppe)
        schreiben(RT_VERSION, 1, versionsressource(name, name + ".exe"))
        ok = True
    finally:
        if not _k32.EndUpdateResourceW(h, not ok) and ok:
            raise ctypes.WinError(ctypes.get_last_error())


def bereitstellen(scripts: Path | None = None, name: str = NAME) -> Path | None:
    """Regie-Plugin.exe (bzw. Regie.exe, das Programmfenster) neben pythonw.exe anlegen bzw. auffrischen. None, wenn das nicht geht."""
    scripts = scripts or HIER / ".venv" / "Scripts"
    quelle, ziel, ico = scripts / "pythonw.exe", scripts / (name + ".exe"), HIER / "regie.ico"
    if not quelle.is_file() or not ico.is_file():
        return None
    try:
        if ziel.is_file() and ziel.stat().st_mtime >= max(quelle.stat().st_mtime, ico.stat().st_mtime):
            return ziel
        neu = ziel.with_name(name + ".neu.exe")
        shutil.copyfile(quelle, neu)
        _setzen(neu, ico, name)
        neu.replace(ziel)  # scheitert nur, wenn Regie-Plugin.exe gerade laeuft -> beim naechsten Start
        log.info("%s angelegt (eigener Name im Task-Manager)", ziel.name)
        return ziel
    except OSError as fehler:
        log.info("%s nicht aufgefrischt: %s", ziel.name, fehler)
        return ziel if ziel.is_file() else None


def alle() -> list[Path | None]:
    return [bereitstellen(), bereitstellen(name="Regie")]


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print(*alle())
