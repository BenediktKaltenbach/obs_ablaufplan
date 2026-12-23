"""Bedienfeld, Ablauf und Ablauf-Einstellungen automatisch als Docks in OBS eintragen.

OBS speichert seine benutzerdefinierten Browser-Docks in der Benutzer-
konfiguration (%APPDATA%\\obs-studio\\user.ini, aeltere Versionen global.ini),
Abschnitt [BasicWindow], Schluessel ExtraBrowserDocks (eine JSON-Liste).
OBS liest die Datei beim Start und ueberschreibt sie beim Beenden - deshalb
wird nur eingetragen, waehrend OBS NICHT laeuft (nach dem Beenden von OBS).
Das Dock erscheint dann ab dem naechsten Start von OBS.

Die Adresse zeigt auf dock.html in DIESEM Ordner - auf jedem Rechner
automatisch richtig. Liegt der Ordner spaeter woanders, wird sie angepasst.
Ein vorhandenes Liedfilter-Dock (auch ein von Hand angelegtes mit
http://localhost:8765) wird uebernommen, damit seine Position erhalten bleibt.

Das Dock „Ablauf-Einstellungen“ ist freiwillig: Es wird nur einmal eingetragen (gemerkt in
EINSTELLUNGEN_MERKER). Entfernt der Nutzer es in OBS, kommt es nicht wieder.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import time
import uuid
from pathlib import Path

log = logging.getLogger("liedfilter")

TITEL = "Liedfilter"
ADRESSE = Path(__file__).with_name("dock.html").as_uri()
ABLAUF_TITEL = "Ablauf"
ABLAUF_ADRESSE = ADRESSE + "?seite=ablauf"
EINSTELLUNGEN_TITEL = "Ablauf-Einstellungen"
EINSTELLUNGEN_ADRESSE = ADRESSE + "?seite=einstellungen"
EINSTELLUNGEN_MERKER = Path(__file__).with_name("dock_einstellungen.eingetragen")


def obs_laeuft() -> bool:
    try:
        aus = subprocess.run(["tasklist", "/FI", "IMAGENAME eq obs64.exe", "/NH"], capture_output=True,
                             stdin=subprocess.DEVNULL, timeout=10,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if aus.returncode != 0 or aus.stdout is None:  # 19.12.2026 unter pythonw: stdout None
            return True  # im Zweifel nichts anfassen
        return b"obs64.exe" in aus.stdout.lower()
    except (OSError, subprocess.SubprocessError):
        return True  # im Zweifel nichts anfassen


def obs_programm() -> Path | None:
    """obs64.exe: Installationsordner aus der Registry (Eintrag des OBS-Installers), sonst der Standardort."""
    orte = []
    try:
        import winreg
        for wurzel, schluessel in ((winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\OBS Studio"),
                                   (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\OBS Studio")):
            try:
                with winreg.OpenKey(wurzel, schluessel) as k:
                    orte.append(Path(winreg.QueryValueEx(k, "")[0]))
            except OSError:
                pass
    except ImportError:
        pass
    orte.append(Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "obs-studio")
    for ort in orte:
        exe = ort / "bin" / "64bit" / "obs64.exe"
        if exe.is_file():
            return exe
    return None


def obs_starten() -> str:
    """OBS starten (eigenstaendiger Betrieb, Knopf „OBS starten“). Gibt einen Text fuer die Rueckmeldung."""
    if obs_laeuft():
        return "OBS läuft schon."
    exe = obs_programm()
    if exe is None:
        return "OBS nicht gefunden (obs64.exe)."
    try:  # OBS findet seine Dateien nur mit dem eigenen Ordner als Arbeitsordner; eigenes Fenster, nicht an uns gebunden
        subprocess.Popen([str(exe)], cwd=str(exe.parent), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, close_fds=True,
                         creationflags=getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    except OSError as fehler:
        return f"OBS ließ sich nicht starten: {fehler}"
    log.info("OBS gestartet (%s)", exe)
    return "OBS wird gestartet …"


def konfig_datei() -> Path | None:
    basis = Path(os.environ.get("APPDATA", "")) / "obs-studio"
    for name in ("user.ini", "global.ini"):  # OBS ab 31 / aeltere Versionen
        datei = basis / name
        if datei.exists() and "[BasicWindow]" in datei.read_text(encoding="utf-8-sig", errors="replace"):
            return datei
    return None


def _ist_einstellungen(d: dict) -> bool:
    url = d.get("url", "").lower()
    return "seite=einstellungen" in url or "ansicht=einstellungen" in url


def _ist_ablauf(d: dict) -> bool:
    url = d.get("url", "").lower()
    if _ist_einstellungen(d):
        return False
    return "seite=ablauf" in url or re.search(r"(localhost|127\.0\.0\.1):8765/ablauf", url) is not None


def _ist_unseres(d: dict) -> bool:
    url = d.get("url", "")
    if _ist_ablauf(d) or _ist_einstellungen(d):
        return False
    return (d.get("title") == TITEL or re.search(r"(localhost|127\.0\.0\.1):8765", url) is not None
            or url.lower().endswith("/liedfilter/dock.html") or url == ADRESSE)


def dock_eintragen(datei: Path | None = None, merker: Path | None = None) -> str | None:
    """Traegt die Docks (Liedfilter, Ablauf, einmalig Ablauf-Einstellungen) ein bzw. korrigiert sie.
    Rueckgabe: was geaendert wurde (None = nichts)."""
    merker = merker or EINSTELLUNGEN_MERKER
    erstmals = not merker.exists()
    was = [_ein_dock_eintragen(TITEL, ADRESSE, _ist_unseres, datei),
           _ein_dock_eintragen(ABLAUF_TITEL, ABLAUF_ADRESSE, _ist_ablauf, datei)]
    einst = _ein_dock_eintragen(EINSTELLUNGEN_TITEL, EINSTELLUNGEN_ADRESSE, _ist_einstellungen, datei,
                                neu_anlegen=erstmals)
    if erstmals and (einst or _schon_da(_ist_einstellungen, datei)):  # auch von Hand angelegt
        merker.write_text("Das Dock Ablauf-Einstellungen wurde einmal in OBS eingetragen.\n", encoding="utf-8")
    was = [w for w in was + [einst] if w]
    return ", ".join(was) or None


def _schon_da(ist_es, datei: Path | None) -> bool:
    datei = datei or konfig_datei()
    if datei is None:
        return False
    for z in datei.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        if z.startswith("ExtraBrowserDocks="):
            try:
                return any(ist_es(d) for d in json.loads(z.split("=", 1)[1]))
            except ValueError:
                return False
    return False


def _ein_dock_eintragen(titel: str, adresse: str, ist_es, datei: Path | None,
                        neu_anlegen: bool = True) -> str | None:
    datei = datei or konfig_datei()
    if datei is None:
        return None
    roh = datei.read_bytes()
    bom = roh.startswith(b"\xef\xbb\xbf")
    text = roh.decode("utf-8-sig")
    nl = "\r\n" if "\r\n" in text else "\n"
    zeilen = text.split(nl)

    abschnitt = None
    kopf = schluessel = None
    for i, z in enumerate(zeilen):
        if z.startswith("[") and z.rstrip().endswith("]"):
            abschnitt = z.strip()
            if abschnitt == "[BasicWindow]":
                kopf = i
        elif abschnitt == "[BasicWindow]" and z.startswith("ExtraBrowserDocks="):
            schluessel = i
    try:
        docks = json.loads(zeilen[schluessel].split("=", 1)[1]) if schluessel is not None else []
    except ValueError:
        log.warning("Dock: ExtraBrowserDocks in %s nicht lesbar - nichts geaendert", datei)
        return None

    unsere = [d for d in docks if ist_es(d)]
    if unsere and unsere[0].get("url") == adresse and unsere[0].get("title") == titel and len(unsere) == 1:
        return None  # schon richtig
    if unsere:
        erstes = unsere[0]
        erstes.update(title=titel, url=adresse)  # uuid bleibt: OBS merkt sich daran die Position
        docks = [d for d in docks if d is erstes or not ist_es(d)]
        was = f"{titel}-Dock angepasst"
    elif not neu_anlegen:
        return None  # vom Nutzer entfernt - nicht wieder eintragen
    else:
        docks.append({"title": titel, "url": adresse, "uuid": uuid.uuid4().hex})
        was = f"{titel}-Dock eingetragen"
    zeile = "ExtraBrowserDocks=" + json.dumps(docks, ensure_ascii=False)
    if schluessel is not None:
        zeilen[schluessel] = zeile
    elif kopf is not None:
        zeilen.insert(kopf + 1, zeile)
    else:
        zeilen += ["[BasicWindow]", zeile]

    sicherung = datei.with_name(datei.name + ".vor-liedfilter")
    if not sicherung.exists():
        shutil.copy2(datei, sicherung)
    neu = datei.with_name(datei.name + ".tmp")
    neu.write_bytes((b"\xef\xbb\xbf" if bom else b"") + nl.join(zeilen).encode("utf-8"))
    neu.replace(datei)
    log.info("%s (%s) - erscheint ab dem naechsten Start von OBS", was, datei)
    return was


def nach_obs_ende_eintragen(warten_s: float = 120) -> None:
    """Wartet, bis OBS beendet ist (und seine Konfiguration gespeichert hat), dann eintragen."""
    frist = time.monotonic() + warten_s
    while obs_laeuft():
        if time.monotonic() > frist:
            return  # OBS laeuft weiter (z. B. nur das Skript neu geladen) - beim naechsten Mal
        time.sleep(1)
    time.sleep(1)
    try:
        dock_eintragen()
    except OSError as fehler:
        log.warning("Dock nicht eingetragen: %s", fehler)
