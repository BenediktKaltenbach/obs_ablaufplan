"""Kleine Hilfen, die mehrere Teile brauchen (vorher an mehreren Stellen kopiert)."""

from __future__ import annotations

import io
import subprocess
from pathlib import Path


def jpeg_verkleinert(pfad: Path | str, breite: int, qualitaet: int = 70, quadrat: bool = False) -> bytes:
    """Ein Bild als JPEG, hoechstens ``breite`` Pixel breit (``quadrat``: auch hoechstens so hoch).
    Wirft bei unlesbaren Dateien (Aufrufer fangen das ab). Braucht Pillow."""
    from PIL import Image
    with Image.open(pfad) as b:
        if quadrat:
            b.thumbnail((breite, breite))
        b = b.convert("RGB")
        if not quadrat and b.width > breite:
            b = b.resize((breite, max(1, round(b.height * breite / b.width))))
        aus = io.BytesIO()
        b.save(aus, "JPEG", quality=qualitaet)
    return aus.getvalue()


def losgeloest_starten(befehl: list[str], ordner: Path | str, neue_gruppe: bool = True) -> subprocess.Popen:
    """Ein Programm starten, das unabhaengig von uns weiterlaeuft (eigene Konsole/Gruppe, keine
    geerbten Handles, Ein-/Ausgabe ins Leere). Wirft OSError, wenn es nicht startet."""
    flags = getattr(subprocess, "DETACHED_PROCESS", 0)
    if neue_gruppe:
        flags |= getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    return subprocess.Popen([str(t) for t in befehl], cwd=str(ordner), close_fds=True, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)


MISCHPULT_LOKAL = "mischpult.lokal.json"


def mischpult_datei(hier: Path | str | None = None) -> Path:
    """Die Pult-Einstellungen dieses Rechners (Nutzer, 02.01.2027: nicht mehr im Git-Repo, damit das
    Selbst-Aktualisieren nie daran scheitert). mischpult.json im Repo ist nur noch die Vorlage: Fehlt die lokale
    Datei, wird sie daraus angelegt. Hatte dieser Rechner mischpult.json schon geaendert (so war es bis
    02.01.2027), zieht genau dieser Stand um, und mischpult.json wird wieder die unveraenderte Vorlage."""
    hier = Path(hier) if hier else Path(__file__).parent
    lokal, vorlage = hier / MISCHPULT_LOKAL, hier / "mischpult.json"
    if lokal.is_file() or not vorlage.is_file():
        return lokal
    import shutil
    try:
        shutil.copy2(vorlage, lokal)
    except OSError:
        return vorlage  # lieber die alte Datei weiter benutzen als ohne Pult-Einstellungen
    try:  # Vorlage zuruecksetzen (nur wenn der Umzug sicher angekommen ist)
        if lokal.read_bytes() == vorlage.read_bytes():
            subprocess.run(["git", "checkout", "--", vorlage.name], cwd=str(hier), capture_output=True, timeout=20,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        pass
    return lokal


def anmeldezeit() -> int:
    """Wann sich der Nutzer an diesem Rechner angemeldet hat (Windows-Zeitstempel in s), 0 = unbekannt. Aendert sich
    mit jedem Neustart - anders als die Laufzeit von Windows, die nach "Herunterfahren" wegen des Schnellstarts
    weiterzaehlt. Sperren und Energiesparen aendern sie nicht."""
    import ctypes
    from ctypes import wintypes

    class Info(ctypes.Structure):  # WTSINFOW
        _fields_ = [("State", ctypes.c_int), ("SessionId", wintypes.DWORD), ("zaehler", wintypes.DWORD * 6),
                    ("station", wintypes.WCHAR * 32), ("domain", wintypes.WCHAR * 17), ("user", wintypes.WCHAR * 21),
                    ("zeiten", ctypes.c_longlong * 5)]  # Connect, Disconnect, LastInput, Logon, Current

    try:
        wts = ctypes.WinDLL("wtsapi32", use_last_error=True)
        puffer, groesse = ctypes.c_void_p(), wintypes.DWORD()
        if not wts.WTSQuerySessionInformationW(None, wintypes.DWORD(0xFFFFFFFF), 24, ctypes.byref(puffer),
                                               ctypes.byref(groesse)):
            return 0
        try:
            if groesse.value < ctypes.sizeof(Info):
                return 0
            return int(ctypes.cast(puffer, ctypes.POINTER(Info)).contents.zeiten[3] // 10_000_000)
        finally:
            wts.WTSFreeMemory(puffer)
    except (OSError, AttributeError):
        return 0
