"""Laden der Einstellungen.

Zwei Dateien im Projektordner:
- einstellungen.toml        allgemeine Vorgaben, liegt im Git-Repo
- einstellungen.lokal.toml  nur dieser Rechner (Liedordner, OBS-Namen, ...), nicht im Repo

Die lokale Datei ueberschreibt abschnittsweise: Tabellen werden Schluessel fuer Schluessel
zusammengefuehrt, alle anderen Werte (auch Listen) ersetzt. Relative Pfade gelten in beiden
Dateien relativ zum Projektordner.

[bibliothek] ordner = "auto" (Standard): Liedordner wie in SongBeamer eingestellt
(FolienBaseDir in %APPDATA%\\SongBeamer\\SongBeamer.ini). So folgt der Liedfilter, wenn der
Ordner in SongBeamer umgestellt wird. Ohne SongBeamer-Einstellung gilt ../Songs.
"""

from __future__ import annotations

import copy
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

STANDARD = Path(__file__).with_name("einstellungen.toml")
ORDNER_NOTFALL = "../Songs"  # wenn "auto" nichts findet


def _dokumente_ordner() -> Path:
    """Der echte Dokumente-Ordner (kann umgeleitet sein, z. B. ins OneDrive)."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
            return Path(os.path.expandvars(winreg.QueryValueEx(k, "Personal")[0]))
    except (ImportError, OSError):
        return Path.home() / "Documents"


def songbeamer_ini_wert(abschnitt: str, schluessel: str) -> str | None:
    """Ein Eintrag aus %APPDATA%\\SongBeamer\\SongBeamer.ini (UTF-16), None wenn nicht da."""
    ini = Path(os.environ.get("APPDATA", "")) / "SongBeamer" / "SongBeamer.ini"
    try:
        roh = ini.read_bytes()
    except OSError:
        return None
    text = roh.decode("utf-16") if roh.startswith((b"\xff\xfe", b"\xfe\xff")) else roh.decode("utf-8-sig", errors="replace")
    aktuell = ""
    for zeile in text.splitlines():
        z = zeile.strip()
        if z.startswith("[") and z.endswith("]"):
            aktuell = z[1:-1].strip().lower()
        elif aktuell == abschnitt.lower() and z.lower().startswith(schluessel.lower() + "="):
            return z.split("=", 1)[1].strip()
    return None


def songbeamer_schalter(name: str, konfig: Path | None = None) -> bool | None:
    """Ein Ja/Nein-Wert aus SongBeamers SBConfig.sfs4 (Delphi-Stream: nach dem Namen 0x09 = an,
    0x08 = aus), None wenn nicht da. SongBeamer schreibt die Datei erst beim Beenden."""
    konfig = konfig or Path(os.environ.get("APPDATA", "")) / "SongBeamer" / "SBConfig.sfs4"
    try:
        daten = konfig.read_bytes()
    except OSError:
        return None
    n = name.encode("ascii")
    i = daten.rfind(bytes([len(n)]) + n)
    wert = daten[i + 1 + len(n):i + 2 + len(n)] if i >= 0 else b""
    return {b"\x09": True, b"\x08": False}.get(wert)


def songbeamer_ordner(schluessel: str) -> Path | None:
    """Ein Ordner aus [Directories] (z. B. HintergrundBaseDir), %My Documents% aufgeloest."""
    wert = songbeamer_ini_wert("directories", schluessel)
    if not wert:
        return None
    wert = re.sub("%my documents%", lambda _: str(_dokumente_ordner()), wert, flags=re.I)
    ordner = Path(os.path.expandvars(wert))
    return ordner if ordner.is_absolute() else Path(os.environ.get("APPDATA", "")) / "SongBeamer" / ordner


def songbeamer_liedordner() -> Path | None:
    """Liedordner aus SongBeamers Einstellungen ([Directories] FolienBaseDir in
    %APPDATA%\\SongBeamer\\SongBeamer.ini, UTF-16). None, wenn nicht eingestellt."""
    ini = Path(os.environ.get("APPDATA", "")) / "SongBeamer" / "SongBeamer.ini"
    try:
        roh = ini.read_bytes()
    except OSError:
        return None
    if roh.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = roh.decode("utf-16")
    else:
        text = roh.decode("utf-8-sig", errors="replace")
    abschnitt = ""
    for zeile in text.splitlines():
        z = zeile.strip()
        if z.startswith("[") and z.endswith("]"):
            abschnitt = z[1:-1].strip().lower()
        elif abschnitt == "directories" and z.lower().startswith("folienbasedir="):
            wert = z.split("=", 1)[1].strip()
            if not wert:
                return None
            wert = re.sub("%my documents%", lambda _: str(_dokumente_ordner()), wert, flags=re.I)
            ordner = Path(os.path.expandvars(wert))
            return ordner if ordner.is_absolute() else (ini.parent / ordner)
    return None


def lokal_pfad(pfad: str | Path | None = None) -> Path:
    """Die rechnerspezifische Datei neben pfad: einstellungen.toml -> einstellungen.lokal.toml."""
    pfad = Path(pfad) if pfad else STANDARD
    return pfad.with_name(pfad.stem + ".lokal" + pfad.suffix)


def zusammenfuehren(basis: dict, oben: dict) -> dict:
    """Tiefes Zusammenfuehren: Tabellen Schluessel fuer Schluessel, sonst gewinnt oben."""
    ergebnis = copy.deepcopy(basis)
    for k, v in oben.items():
        if isinstance(v, dict) and isinstance(ergebnis.get(k), dict):
            ergebnis[k] = zusammenfuehren(ergebnis[k], v)
        else:
            ergebnis[k] = copy.deepcopy(v)
    return ergebnis


def lade_toml(pfad: str | Path | None = None) -> dict:
    """einstellungen.toml (oder pfad) laden und die lokale Datei daneben darueberlegen,
    falls es sie gibt. Fehlt die Hauptdatei, gilt nur die lokale."""
    pfad = Path(pfad) if pfad else STANDARD
    d: dict = {}
    if pfad.exists():
        with pfad.open("rb") as f:
            d = tomllib.load(f)
    lokal = lokal_pfad(pfad)
    if lokal.exists():
        with lokal.open("rb") as f:
            d = zusammenfuehren(d, tomllib.load(f))
    return d


@dataclass
class Einstellungen:
    bibliothek_ordner: Path
    whitelist: Path
    obs_host: str = "localhost"
    obs_port: int = 0
    obs_passwort: str = ""
    quelle: str = "Liedtexte"
    lesequelle: str = ""
    szenen: list[str] = field(default_factory=list)
    intervall_ms: int = 200
    mindest_aehnlichkeit: float = 85
    mindest_aehnlichkeit_im_lied: float = 70
    abstand_zur_konkurrenz: float = 8
    mindest_woerter_zum_einschalten: int = 4
    anfangswoerter: int = 6
    uebergang_ms: int = 300
    bild_breite: int = 1280
    nur_protokollieren: bool = False
    protokoll: Path | None = None
    panel_port: int = 8765  # 0 = kein Panel
    verlauf_ordner: Path | None = None
    ablauf_ordner: Path | None = None
    ablauf_stand: Path | None = None
    ablauf: dict = field(default_factory=dict)  # Abschnitt [ablauf] wie in der Datei
    songbeamer: dict = field(default_factory=dict)  # Abschnitt [songbeamer] wie in der Datei
    mischpult: dict = field(default_factory=dict)  # Abschnitt [mischpult] wie in der Datei
    ton: dict = field(default_factory=dict)  # Abschnitt [ton] wie in der Datei
    programm: dict = field(default_factory=dict)  # Abschnitt [programm] wie in der Datei


def lade_einstellungen(pfad: str | Path | None = None) -> Einstellungen:
    pfad = Path(pfad) if pfad else STANDARD
    d = lade_toml(pfad)
    basis = pfad.resolve().parent  # gilt auch fuer einstellungen.lokal.toml (liegt daneben)

    def p(wert: str) -> Path:
        return (basis / wert).resolve()

    bib, obs, erk, betr = d.get("bibliothek", {}), d.get("obs", {}), d.get("erkennung", {}), d.get("betrieb", {})
    panel = d.get("panel", {})
    def liedordner(wert: str) -> Path:
        if str(wert).strip().lower() == "auto":
            sb = songbeamer_liedordner()
            return sb.resolve() if sb is not None and sb.is_dir() else p(ORDNER_NOTFALL)
        return p(wert)

    return Einstellungen(
        bibliothek_ordner=liedordner(bib.get("ordner", "auto")),
        whitelist=p(bib.get("whitelist", "whitelist.csv")),
        obs_host=obs.get("host", "localhost"),
        obs_port=int(obs.get("port", 0)),
        obs_passwort=obs.get("passwort", ""),
        quelle=obs.get("quelle", "Liedtexte"),
        lesequelle=obs.get("lesequelle", ""),
        szenen=list(obs.get("szenen", [])),
        intervall_ms=int(erk.get("intervall_ms", 200)),
        mindest_aehnlichkeit=float(erk.get("mindest_aehnlichkeit", 85)),
        mindest_aehnlichkeit_im_lied=float(erk.get("mindest_aehnlichkeit_im_lied", 70)),
        abstand_zur_konkurrenz=float(erk.get("abstand_zur_konkurrenz", 8)),
        mindest_woerter_zum_einschalten=int(erk.get("mindest_woerter_zum_einschalten", 4)),
        anfangswoerter=int(erk.get("anfangswoerter", 6)),
        uebergang_ms=int(erk.get("uebergang_ms", 300)),
        bild_breite=int(erk.get("bild_breite", 1280)),
        nur_protokollieren=bool(betr.get("nur_protokollieren", False)),
        protokoll=p(betr["protokoll"]) if betr.get("protokoll") else None,
        panel_port=int(panel.get("port", 8765)),
        verlauf_ordner=p(panel["verlauf"]) if panel.get("verlauf", "verlauf") else None,
        ablauf_ordner=p(d.get("ablauf", {}).get("ordner", "ablaeufe")),
        ablauf_stand=p("ablauf_stand.json"),
        ablauf=d.get("ablauf", {}),
        songbeamer=d.get("songbeamer", {}),
        mischpult=d.get("mischpult", {}),
        ton=d.get("ton", {}),
        programm=d.get("programm", {}),
    )
