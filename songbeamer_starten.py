"""SongBeamer erst starten, wenn der Liedfilter mithoert.

Ob SongBeamer meldet, haengt vor allem am Knopf "Netzwerk" in SongBeamer (siehe songbeamer.py).
Zur Sicherheit startet SongBeamer trotzdem erst, wenn der Liedfilter seinen Mailslot
(RemoteSender) angelegt hat - dann geht keine Meldung vom Start verloren.

Deshalb steht im Autostart-Ordner nicht SongBeamer selbst, sondern dieses Skript:
- Laeuft SongBeamer schon, passiert nichts.
- Sonst wartet es, bis der Liedfilter (mit OBS gestartet) seinen Mailslot angelegt hat, fragt ihn nach
  dem Plan fuer heute (/ablauf/tagesplan, eine .col; bisheriger Plan -> Autosave.col.vor-tagesplan) und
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


def tagesplan_fragen(port: int = 8765, warten_s: float = 20) -> dict:
    """Das Regie-Plugin fragen, mit welcher .col SongBeamer heute starten soll ({"col", "grund"}).
    Nur lokal (127.0.0.1); antwortet das Plugin nicht, ohne Plan."""
    import json
    import urllib.request
    ende = time.monotonic() + warten_s
    while True:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/ablauf/tagesplan", timeout=5) as r:
                return json.loads(r.read().decode("utf-8"))
        except (OSError, ValueError) as fehler:
            if time.monotonic() > ende:
                return {"col": "", "grund": f"Regie-Plugin antwortet nicht ({fehler})"}
            time.sleep(1)


def mit_tagesplan(col: str) -> list[str]:
    """Argumente fuer SongBeamer: die .col fuer heute (SongBeamer uebernimmt sie beim Start als Plan, ohne
    Rueckfrage). Vorher wird der bisherige Plan (Autosave.col) gesichert: Autosave.col.vor-tagesplan."""
    if not col or not Path(col).is_file():
        return []
    auto = Path(os.environ["APPDATA"]) / "SongBeamer" / "Autosave.col"
    try:
        if auto.is_file():
            auto.with_name(auto.name + ".vor-tagesplan").write_bytes(auto.read_bytes())
    except OSError as fehler:
        melden(f"bisheriger Plan nicht gesichert ({fehler}) - starte ohne Tagesplan")
        return []
    return [col]


def plan_vermerken(argumente: list[str]) -> None:
    """Die mitgegebene .col in Windows' „Zuletzt verwendet“ eintragen. Daran erkennt sbplan.aktueller_plan, welchen
    Plan SongBeamer offen hat: Autosave.col schreibt er erst spaeter, und ein Start mit Argument traegt sich dort nicht
    von selbst ein (25.12.2026: alle Lieder „fehlten“, weil noch der Plan vom Vortag galt)."""
    if not argumente or Path(argumente[0]).suffix.lower() != ".col":
        return
    try:
        import ctypes
        ctypes.windll.ole32.CoInitialize(None)
        ctypes.windll.shell32.SHAddToRecentDocs(3, ctypes.c_wchar_p(str(Path(argumente[0]))))  # 3 = Pfad (Unicode)
        time.sleep(1)  # Windows schreibt den Eintrag nebenbei; der Autostart ist danach gleich zu Ende
    except (OSError, AttributeError) as fehler:
        melden(f"Plan nicht in „Zuletzt verwendet“ eingetragen ({fehler})")


def _port() -> int:
    try:
        from einstellungen import lade_einstellungen
        return int(lade_einstellungen(None).panel_port or 8765)
    except Exception:
        return 8765


def jetzt_starten(col: str = "") -> str:
    """Vom Regie-Plugin (Knopf „SongBeamer starten“): ohne Warten, Netzwerk-Knopf vorher an, mit dem Plan fuer
    heute (col, vom Plugin bestimmt). Gibt einen Satz zurueck."""
    e = einstellungen()
    programm = Path(e.get("programm", STANDARD_PROGRAMM))
    if songbeamer_laeuft():
        return "SongBeamer läuft schon."
    if not programm.is_file():
        return f"SongBeamer nicht gefunden ({programm})."
    if e.get("netzwerk_einschalten", True):
        netzwerk_einschalten(Path(os.environ["APPDATA"]) / "SongBeamer" / "SBConfig.sfs4")
    argumente = mit_tagesplan(col) if e.get("tagesplan", True) else []
    subprocess.Popen([str(programm), *argumente], cwd=programm.parent, close_fds=True,
                     creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
    plan_vermerken(argumente)
    return "SongBeamer startet" + (f" mit „{Path(argumente[0]).name}“ …" if argumente else " …")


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
    argumente = list(sys.argv[1:])
    if not argumente and e.get("tagesplan", True):  # Plan fuer heute (Nutzer, 23.12.2026)
        plan = tagesplan_fragen(_port())
        melden(f"Tagesplan: {plan.get('grund', '')}")
        argumente = mit_tagesplan(plan.get("col", ""))
        if songbeamer_laeuft():  # in der Zwischenzeit von Hand gestartet
            melden("SongBeamer wurde inzwischen von Hand gestartet - nichts zu tun")
            return 0
    subprocess.Popen([str(programm), *argumente], cwd=programm.parent, close_fds=True,
                     creationflags=subprocess.DETACHED_PROCESS)
    plan_vermerken(argumente)
    melden(f"SongBeamer gestartet: {programm}" + (f" mit {argumente[0]}" if argumente else ""))
    return 0


if __name__ == "__main__":
    os.chdir(HIER)
    sys.exit(main())
