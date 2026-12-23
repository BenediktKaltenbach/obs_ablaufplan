"""SongBeamer erst starten, wenn der Liedfilter mithoert.

Ob SongBeamer meldet, haengt vor allem am Knopf "Netzwerk" in SongBeamer (siehe songbeamer.py).
Zur Sicherheit startet SongBeamer trotzdem erst, wenn der Liedfilter seinen Mailslot
(RemoteSender) angelegt hat - dann geht keine Meldung vom Start verloren.

Deshalb steht im Autostart-Ordner nicht SongBeamer selbst, sondern dieses Skript:
- Laeuft SongBeamer schon, passiert nichts.
- Sonst wartet es, bis der Liedfilter (mit OBS gestartet) seinen Mailslot angelegt hat, und
  startet dann SongBeamer.
- Kommt der Liedfilter nicht innerhalb von [songbeamer] start_warten_s (Standard 180 s),
  startet SongBeamer trotzdem - es soll immer da sein.

Aufruf (Autostart):  .venv\\Scripts\\pythonw.exe songbeamer_starten.py
Protokoll:           songbeamer_starten.log (nur der letzte Start)
"""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
import tomllib
from ctypes import wintypes
from pathlib import Path

HIER = Path(__file__).resolve().parent
EMPFANG = [r"\\.\mailslot\SongBeamer\RemoteSender", r"\\.\mailslot\SongBeamer\RemoteSender2"]
STANDARD_PROGRAMM = r"C:\Program Files (x86)\SongBeamer\SongBeamer.exe"

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.CreateFileW.restype = wintypes.HANDLE
_k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                             wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
_k32.CloseHandle.argtypes = [wintypes.HANDLE]
_UNGUELTIG = wintypes.HANDLE(-1).value

_protokoll: list[str] = []


def melden(text: str) -> None:
    zeile = time.strftime("%Y-%m-%d %H:%M:%S  ") + text
    _protokoll.append(zeile)
    try:
        (HIER / "songbeamer_starten.log").write_text("\n".join(_protokoll) + "\n", encoding="utf-8")
    except OSError:
        pass


def liedfilter_hoert_mit() -> bool:
    """Gibt es einen der Mailslots? (Nur oeffnen und wieder schliessen - es wird nichts gesendet.)"""
    for name in EMPFANG:
        h = _k32.CreateFileW(name, 0x40000000, 3, None, 3, 0, None)  # GENERIC_WRITE, OPEN_EXISTING
        if h not in (None, _UNGUELTIG):
            _k32.CloseHandle(h)
            return True
    return False


def songbeamer_laeuft() -> bool:
    erg = subprocess.run(["tasklist", "/FI", "IMAGENAME eq SongBeamer.exe", "/NH", "/FO", "CSV"],
                         capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    return b'"songbeamer.exe"' in erg.stdout.lower()


def netzwerk_einschalten(konfig: Path) -> str:
    """SongBeamers Knopf "Netzwerk" (General.EnableIPCSender) in SBConfig.sfs4 einschalten -
    nur bei beendetem SongBeamer. Delphi-Stream: nach dem Namen folgt 0x08 (aus) oder 0x09 (an);
    es wird nur dieses eine Byte geaendert, vorher einmal gesichert (.vor-liedfilter)."""
    try:
        daten = bytearray(konfig.read_bytes())
    except OSError as fehler:
        return f"SongBeamer-Einstellungen nicht lesbar: {fehler}"
    name = b"General.EnableIPCSender"
    if daten.count(name) != 1:
        return "Netzwerk-Einstellung nicht gefunden (noch nie gespeichert?) - bitte in SongBeamer einschalten"
    i = daten.index(name) + len(name)
    if i >= len(daten) or daten[i] not in (0x08, 0x09):
        return "Netzwerk-Einstellung unbekannt gespeichert - nicht verändert"
    if daten[i] == 0x09:
        return "Netzwerk ist an"
    sicherung = konfig.with_name(konfig.name + ".vor-liedfilter")
    try:
        if not sicherung.exists():
            sicherung.write_bytes(bytes(daten))
        daten[i] = 0x09
        konfig.write_bytes(bytes(daten))
    except OSError as fehler:
        return f"Netzwerk nicht eingeschaltet: {fehler}"
    return "Netzwerk war aus - eingeschaltet"


def einstellungen() -> dict:
    """Abschnitt [songbeamer] aus einstellungen.toml + einstellungen.lokal.toml."""
    try:
        from einstellungen import lade_toml
        return lade_toml(HIER / "einstellungen.toml").get("songbeamer", {})
    except (OSError, ImportError, tomllib.TOMLDecodeError):
        return {}


def jetzt_starten() -> str:
    """Vom Regie-Plugin (Knopf „SongBeamer starten“): ohne Warten, Netzwerk-Knopf vorher an. Gibt einen Satz zurueck."""
    e = einstellungen()
    programm = Path(e.get("programm", STANDARD_PROGRAMM))
    if songbeamer_laeuft():
        return "SongBeamer läuft schon."
    if not programm.is_file():
        return f"SongBeamer nicht gefunden ({programm})."
    if e.get("netzwerk_einschalten", True):
        netzwerk_einschalten(Path(os.environ["APPDATA"]) / "SongBeamer" / "SBConfig.sfs4")
    subprocess.Popen([str(programm)], cwd=programm.parent, close_fds=True,
                     creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
    return "SongBeamer startet …"


def main() -> int:
    e = einstellungen()
    programm = Path(e.get("programm", STANDARD_PROGRAMM))
    warten = float(e.get("start_warten_s", 180))
    if songbeamer_laeuft():
        melden("SongBeamer läuft schon - nichts zu tun")
        return 0
    if not programm.is_file():
        melden(f"SongBeamer nicht gefunden: {programm}")
        return 1
    if e.get("netzwerk_einschalten", True):
        melden(netzwerk_einschalten(Path(os.environ["APPDATA"]) / "SongBeamer" / "SBConfig.sfs4"))
    melden(f"warte bis zu {warten:.0f} s auf das Regie-Plugin (OBS) ...")
    start = time.monotonic()
    while not liedfilter_hoert_mit():
        if time.monotonic() - start > warten:
            melden("Regie-Plugin nicht da - starte SongBeamer trotzdem")
            break
        if songbeamer_laeuft():
            melden("SongBeamer wurde inzwischen von Hand gestartet - nichts zu tun")
            return 0
        time.sleep(1)
    else:
        melden(f"Regie-Plugin hört mit (nach {time.monotonic() - start:.0f} s)")
        time.sleep(1)
    subprocess.Popen([str(programm), *sys.argv[1:]], cwd=programm.parent, close_fds=True,
                     creationflags=subprocess.DETACHED_PROCESS)
    melden(f"SongBeamer gestartet: {programm}")
    return 0


if __name__ == "__main__":
    os.chdir(HIER)
    sys.exit(main())
