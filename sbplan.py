"""SongBeamer-Ablaufplan (.col) und Lieder (.sng) lesen und pruefen - nur lesend.

Liest den aktuellen Ablaufplan aus SongBeamer (``%APPDATA%\\SongBeamer\\Autosave.col``,
dort stehen auch noch nicht gespeicherte Aenderungen), loest die Dateinamen so auf, wie
SongBeamer es tut, und berechnet fuer Lieder die tatsaechliche Folienfolge
(Strophenfolge aus dem Ablaufplan > ``#VerseOrder`` der Liedatei > Reihenfolge in der Datei).

Dazu Pruefungen fuer Warnungen im Ablauf-Dock: fehlende Dateien, Strophenfolge passt nicht
zum Lied oder zum Gottesdienstablauf, alte Rechtschreibung (``daß``, ``muß`` ...).

Nur Standardbibliothek (rapidfuzz wird benutzt, wenn vorhanden). Schreibt nie etwas,
weder an SongBeamer-Dateien noch an Einstellungen.

Wichtige Funktionen::

    sb_ordner()                      -> {"songs", "daten", "recent_dir", ...}
    aktueller_plan()                 -> (Pfad | None, [Eintrag, ...])
    lese_col(pfad)                   -> [Eintrag, ...]
    sng_info(pfad)                   -> Kopfdaten, Teile, Folienzahl, alte Rechtschreibung
    folien_folge(pfad, vers_order)   -> [(Teilname, Folie im Teil), ...]
    pruefe_lied(pfad, vers_order, vers_stop, strophen_soll) -> [Warnung, ...]
    strophen_aus_text("EG 1, 1-3")   -> [1, 2, 3]
    suche_im_plan(eintraege, None, "Eingangslied: EG 1 Macht hoch die Tuer") -> Eintrag
"""

from __future__ import annotations

import difflib
import os
import re
import threading
import unicodedata
from pathlib import Path, PureWindowsPath

from sng import _dekodieren  # .sng-Zeichensatz (UTF-16, doppelt kodiert ...): nur dort gepflegt

try:  # schneller und besser als difflib, im venv vorhanden
    from rapidfuzz import fuzz as _fuzz
except Exception:  # pragma: no cover - Rueckfall
    _fuzz = None

# Ohne STOP am Ende der Strophenfolge zeigt SongBeamer danach (vermutlich) die uebrigen,
# nicht genannten Teile in Dateireihenfolge. Mit echtem SongBeamer noch nicht geprueft.
ANHANG_OHNE_STOP = True

_SPERRE = threading.Lock()

# ---------------------------------------------------------------------------
# Ordner von SongBeamer
# ---------------------------------------------------------------------------

_ordner_cache: tuple[float, dict] | None = None


def _appdata() -> Path:
    return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")


def _ini_pfad() -> Path:
    return _appdata() / "SongBeamer" / "SongBeamer.ini"


def autosave_pfad() -> Path:
    """Pfad von ``Autosave.col`` (der lebende Ablaufplan von SongBeamer)."""
    return _appdata() / "SongBeamer" / "Autosave.col"


def _eigene_dokumente() -> Path:
    """Echter Dokumente-Ordner (kann z. B. ins OneDrive umgeleitet sein)."""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
            wert, _ = winreg.QueryValueEx(k, "Personal")
        if wert:
            return Path(os.path.expandvars(wert))
    except Exception:
        pass
    return Path.home() / "Documents"


def _lese_ini_text(pfad: Path) -> str:
    daten = pfad.read_bytes()
    if daten.startswith((b"\xff\xfe", b"\xfe\xff")):
        return daten.decode("utf-16", errors="replace")
    if daten.startswith(b"\xef\xbb\xbf"):
        return daten[3:].decode("utf-8", errors="replace")
    if len(daten) > 1 and daten[1:2] == b"\x00":  # UTF-16 LE ohne BOM
        return daten.decode("utf-16-le", errors="replace")
    try:
        return daten.decode("utf-8")
    except UnicodeDecodeError:
        return daten.decode("cp1252", errors="replace")


def _ini_abschnitte(text: str) -> dict[str, dict[str, str]]:
    """Einfacher INI-Leser (configparser stolpert ueber doppelte Schluessel)."""
    abschnitte: dict[str, dict[str, str]] = {}
    aktuell: dict[str, str] | None = None
    for zeile in text.splitlines():
        z = zeile.strip()
        if z.startswith("[") and z.endswith("]"):
            aktuell = abschnitte.setdefault(z[1:-1].strip().casefold(), {})
        elif aktuell is not None and "=" in z and not z.startswith(";"):
            k, _, v = z.partition("=")
            aktuell.setdefault(k.strip().casefold(), v.strip())
    return abschnitte


def _expandiere(pfad: str, doku: Path) -> Path:
    p = re.sub(r"%my documents%", lambda _: str(doku), pfad, flags=re.I)
    return Path(os.path.expandvars(p))


def ini_wert(abschnitt: str, schluessel: str) -> str | None:
    """Ein Eintrag aus SongBeamer.ini (der eine Leser fuer alle Module), None wenn nicht da."""
    try:
        abschnitte = _ini_abschnitte(_lese_ini_text(_ini_pfad()))
    except OSError:
        return None
    return abschnitte.get(abschnitt.casefold(), {}).get(schluessel.casefold())


def ini_ordner(schluessel: str) -> Path | None:
    """Ein Ordner aus [Directories] (FolienBaseDir, HintergrundBaseDir ...): %My Documents% und
    Umgebungsvariablen aufgeloest, relativ = neben der INI. None, wenn nicht eingestellt."""
    wert = ini_wert("directories", schluessel)
    if not wert:
        return None
    ordner = _expandiere(wert, _eigene_dokumente())
    return ordner if ordner.is_absolute() else _ini_pfad().parent / ordner


def sb_ordner(neu: bool = False) -> dict:
    """Ordner von SongBeamer aus ``SongBeamer.ini`` (nur lesend).

    Rueckgabe ``{"songs", "daten", "recent_dir", "imports", "autosave", "ini", "recent"}``,
    alles ``Path`` (``recent`` ist die Liste der zuletzt geoeffneten Ablaufplaene).
    Zwischengespeichert, solange sich die INI nicht aendert. Fehlen INI oder
    Registry-Eintrag, gelten die Standardorte unter ``Dokumente\\SongBeamer``.
    """
    global _ordner_cache
    ini = _ini_pfad()
    try:
        mtime = ini.stat().st_mtime
    except OSError:
        mtime = -1.0
    with _SPERRE:
        if not neu and _ordner_cache and _ordner_cache[0] == mtime:
            return _ordner_cache[1]

    doku = _eigene_dokumente()
    standard_daten = doku / "SongBeamer"
    abschnitte: dict[str, dict[str, str]] = {}
    if mtime >= 0:
        try:
            abschnitte = _ini_abschnitte(_lese_ini_text(ini))
        except OSError:
            abschnitte = {}

    roh = abschnitte.get("directories", {}).get("folienbasedir", "")
    songs = _expandiere(roh, doku) if roh else standard_daten / "Songs"
    songs = Path(os.path.normpath(songs))
    # Datenordner: der Ordner ueber "Songs" (dort liegen Imports, die .col-Dateien ...)
    daten = songs.parent if songs.name.casefold() == "songs" else standard_daten
    if not daten.is_dir() and standard_daten.is_dir():
        daten = standard_daten

    recent: list[Path] = []
    rs = abschnitte.get("recentschedules", {})
    for k in sorted(rs, key=lambda s: int(s) if s.isdigit() else 999):
        if rs[k]:
            recent.append(_expandiere(rs[k], doku))
    recent_dir = recent[0].parent if recent else daten
    # Hintergrund-Ordner (fuer "backgrounds://Bild.png" im Ablaufplan; Standard: <daten>\Hintergrund)
    roh_hg = abschnitte.get("directories", {}).get("hintergrundbasedir", "")
    hintergrund = _expandiere(roh_hg, doku) if roh_hg else daten / "Hintergrund"
    roh_vid = abschnitte.get("directories", {}).get("videobasedir", "")  # fuer "bgvideos://"
    videos = _expandiere(roh_vid, doku) if roh_vid else daten / "Videos"

    ergebnis = {
        "hintergrund": hintergrund,
        "videos": videos,
        "songs": songs,
        "daten": daten,
        "recent_dir": recent_dir,
        "imports": daten / "Imports",
        "autosave": autosave_pfad(),
        "ini": ini,
        "recent": recent,
    }
    with _SPERRE:
        _ordner_cache = (mtime, ergebnis)
    return ergebnis


# ---------------------------------------------------------------------------
# Hilfen: Mojibake, Normalisierung
# ---------------------------------------------------------------------------

# Manche Dateinamen sind kaputt: Windows-1252 als Codepage 850 gelesen.
_MOJIBAKE = str.maketrans({"³": "ü", "÷": "ö", "õ": "ä", "¯": "ß", "▄": "Ü", "─": "Ä", "Í": "Ö"})


def anzeige(text: str) -> str:
    """Kaputte Umlaute in Dateinamen/Captions fuer Anzeige und Vergleich reparieren
    (``T³r`` -> ``Tür``). Zum Oeffnen immer den rohen Namen nehmen."""
    return text.translate(_MOJIBAKE) if text else text


def _titel_norm(text: str) -> str:
    """Standard-Normalisierung fuer Titelvergleiche."""
    t = anzeige(text).casefold().replace("ß", "ss")
    t = unicodedata.normalize("NFKD", t)
    t = "".join(z for z in t if not unicodedata.combining(z))
    t = re.sub(r"[^a-z0-9]+", " ", t)
    return " ".join(t.split())


# ---------------------------------------------------------------------------
# .col lesen (Delphi-DFM-Text)
# ---------------------------------------------------------------------------

_ZEICHEN_RE = re.compile(r"#(\$[0-9A-Fa-f]+|\d+)")
_IDENT_RE = re.compile(r"[A-Za-z_][\w.]*")
_ZAHL_RE = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?")


def _dfm_tokens(text: str) -> list[tuple[str, object]]:
    toks: list[tuple[str, object]] = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c.isspace():
            i += 1
        elif c in "'#":
            teile: list[str] = []
            while i < n and text[i] in "'#":
                if text[i] == "'":
                    j = i + 1
                    puffer: list[str] = []
                    while j < n:
                        if text[j] == "'":
                            if j + 1 < n and text[j + 1] == "'":
                                puffer.append("'")
                                j += 2
                                continue
                            break
                        puffer.append(text[j])
                        j += 1
                    teile.append("".join(puffer))
                    i = j + 1
                else:
                    m = _ZEICHEN_RE.match(text, i)
                    if not m:
                        raise ValueError(f"DFM: unerwartetes '#' an Stelle {i}")
                    v = m.group(1)
                    teile.append(chr(int(v[1:], 16) if v.startswith("$") else int(v)))
                    i = m.end()
            toks.append(("str", "".join(teile)))
        elif c == "{":
            j = text.find("}", i)
            if j < 0:
                raise ValueError("DFM: '{' ohne '}'")
            toks.append(("bin", re.sub(r"\s+", "", text[i + 1:j])))
            i = j + 1
        elif c.isalpha() or c == "_":
            m = _IDENT_RE.match(text, i)
            toks.append(("id", m.group()))
            i = m.end()
        elif c.isdigit() or (c == "-" and i + 1 < n and text[i + 1].isdigit()):
            m = _ZAHL_RE.match(text, i)
            toks.append(("zahl", m.group()))
            i = m.end()
        else:
            toks.append(("sym", c))
            i += 1
    return toks


class _DfmParser:
    def __init__(self, text: str):
        self.t = _dfm_tokens(text)
        self.p = 0

    def _peek(self, k: int = 0):
        return self.t[self.p + k] if self.p + k < len(self.t) else ("ende", None)

    def _naechstes(self):
        tok = self._peek()
        if tok[0] == "ende":
            raise ValueError("DFM: Datei endet zu frueh")
        self.p += 1
        return tok

    def _erwarte(self, art: str, wert=None):
        tok = self._naechstes()
        if tok[0] != art or (wert is not None and str(tok[1]).casefold() != wert):
            raise ValueError(f"DFM: {wert or art} erwartet, gefunden {tok[1]!r}")
        return tok

    def objekt(self) -> dict:
        kopf = self._naechstes()
        if kopf[0] != "id" or str(kopf[1]).casefold() not in ("object", "inherited", "inline"):
            raise ValueError("DFM: 'object' erwartet")
        name = self._erwarte("id")[1]
        klasse = None
        if self._peek() == ("sym", ":"):
            self.p += 1
            klasse = self._erwarte("id")[1]
        eig = self._eigenschaften(ende="end")
        eig["_name"], eig["_klasse"] = name, klasse
        return eig

    def _eigenschaften(self, ende: str) -> dict:
        eig: dict = {}
        while True:
            tok = self._peek()
            if tok[0] == "id" and str(tok[1]).casefold() == ende:
                self.p += 1
                return eig
            if tok[0] == "id" and str(tok[1]).casefold() in ("object", "inherited", "inline"):
                eig.setdefault("_kinder", []).append(self.objekt())
                continue
            name = self._erwarte("id")[1]
            self._erwarte("sym", "=")
            eig[name] = self._wert()

    def _wert(self):
        art, wert = self._naechstes()
        if art == "str":
            teile = [wert]
            while self._peek() == ("sym", "+") and self._peek(1)[0] == "str":
                self.p += 1
                teile.append(self._naechstes()[1])
            return "".join(teile)
        if art in ("id", "zahl", "bin"):
            return wert
        if art == "sym" and wert == "[":
            menge = []
            while self._peek() != ("sym", "]"):
                tok = self._naechstes()
                if tok != ("sym", ","):
                    menge.append(tok[1])
            self.p += 1
            return menge
        if art == "sym" and wert == "(":
            liste = []
            while self._peek() != ("sym", ")"):
                liste.append(self._wert())
            self.p += 1
            return liste
        if art == "sym" and wert == "<":
            eintraege = []
            while self._peek() != ("sym", ">"):
                self._erwarte("id", "item")
                eintraege.append(self._eigenschaften(ende="end"))
            self.p += 1
            return eintraege
        raise ValueError(f"DFM: unerwarteter Wert {wert!r}")


def _lese_textdatei(pfad: Path) -> str:
    daten = pfad.read_bytes()
    if daten.startswith(b"\xef\xbb\xbf"):
        return daten[3:].decode("utf-8", errors="replace")
    try:
        return daten.decode("utf-8")
    except UnicodeDecodeError:
        return daten.decode("cp1252", errors="replace")


def parse_dfm(text: str) -> dict:
    """Delphi-DFM-Text in verschachtelte dicts/listen (``items = <...>`` -> Liste von dicts)."""
    return _DfmParser(text).objekt()


# Die eine Liste der Dateiarten fuer alles (Plan, App, Ablauf, SongBeamer-Meldungen) - nur hier pflegen
ENDUNGEN = {
    "lied": {".sng"},
    "bild": {".jpg", ".jpeg", ".png", ".bmp", ".gif", ".tif", ".tiff", ".webp", ".heic"},
    "praesentation": {".ppt", ".pptx", ".pps", ".ppsx", ".pdf", ".odp", ".key", ".xps"},
    "video": {".mp4", ".mov", ".avi", ".wmv", ".mkv", ".m4v", ".mpg", ".mpeg", ".webm", ".flv"},
    "audio": {".mp3", ".wav", ".wma", ".m4a", ".ogg", ".flac", ".aac", ".mid", ".midi"},
    "text": {".txt", ".rtf", ".doc", ".docx", ".odt"},
}


def typ_von(datei: str, stream_klasse: str | None = None) -> str:
    """lied | bild | praesentation | video | audio | text | diashow | sonstiges"""
    if stream_klasse and "slideshow" in stream_klasse.casefold():
        return "diashow"
    endung = PureWindowsPath(datei or "").suffix.casefold()
    for typ, endungen in ENDUNGEN.items():
        if endung in endungen:
            return typ
    return "diashow" if stream_klasse else "sonstiges"


def datei_aufloesen(roh: str, col_dir: Path | None = None) -> str:
    """Dateinamen aus einem Ablaufplan so aufloesen wie SongBeamer.

    Reihenfolge (wichtig, es gibt einen alten doppelten Baum ``Songs\\Songs``):
    ``imports://name`` -> ``<daten>\\Imports\\name``; ``backgrounds://name`` -> Hintergrund-Ordner
    (HintergrundBaseDir); absolute Pfade unveraendert;
    relative: Liedordner, Ordner der .col, Ordner des zuletzt geoeffneten Plans,
    Datenordner - der erste, den es gibt. Gibt ``""`` zurueck, wenn nichts existiert.
    """
    if not roh:
        return ""
    o = sb_ordner()
    if roh.casefold().startswith("imports://"):
        p = o["imports"] / roh[len("imports://"):]
        return os.path.normpath(p) if p.exists() else ""
    # SongBeamers Kurzschreibweisen (23.12.2026): Hintergrund-Bilder und -Videos aus seinen Ordnern
    for schema, basen_k in (("backgrounds://", (o.get("hintergrund"), o["daten"] / "Hintergrund")),
                            ("bgvideos://", (o.get("videos"), o["daten"] / "Videos", o.get("hintergrund")))):
        if roh.casefold().startswith(schema):
            rest = roh[len(schema):]
            for b in basen_k:
                if b and (Path(b) / rest).exists():
                    return os.path.normpath(Path(b) / rest)
            return ""
    if roh.casefold().startswith("file://"):
        from urllib.parse import unquote, urlsplit
        teile = urlsplit(roh)
        p = unquote(teile.path).lstrip("/") if not teile.netloc else f"//{teile.netloc}{unquote(teile.path)}"
        return os.path.normpath(p) if p and Path(p).exists() else ""
    if PureWindowsPath(roh).is_absolute():
        return os.path.normpath(roh) if Path(roh).exists() else ""
    basen = [o["songs"]]
    if col_dir:
        basen.append(Path(col_dir))
    basen += [o["recent_dir"], o["daten"]]
    gesehen: set[str] = set()
    for b in basen:
        p = os.path.normpath(Path(b) / roh)
        if p.casefold() in gesehen:
            continue
        gesehen.add(p.casefold())
        if os.path.exists(p):
            return p
    return ""


def vorschau_ordner() -> Path:
    """SongBeamers eigene Folienbilder (PowerPoint/PDF): %LOCALAPPDATA%\\SongBeamer\\Thumbnails."""
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / "SongBeamer" / "Thumbnails"


def folien_vorschau(datei: str, wurzel: Path | None = None) -> list[Path]:
    """Folienbilder, die SongBeamer selbst fuer eine Praesentation abgelegt hat (gefunden 23.12.2026).

    Je Datei ein Ordner mit ``Index.cfg`` (``FileName = '<voller Pfad>'``) und ``Page <B>x<H> <n>.png``.
    Pro Folie das groesste Bild; leer, solange SongBeamer die Datei noch nie geladen hat.
    """
    wurzel = wurzel or vorschau_ordner()
    ziel = os.path.normcase(os.path.normpath(datei))
    for cfg in wurzel.glob("**/Index.cfg") if wurzel.is_dir() else ():
        try:
            text = cfg.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        m = re.search(r"FileName\s*=\s*'((?:[^']|'')*)'", text)
        if not m or os.path.normcase(os.path.normpath(m.group(1).replace("''", "'"))) != ziel:
            continue
        seiten: dict[int, tuple[int, Path]] = {}
        for p in cfg.parent.glob("Page *.png"):
            t = re.fullmatch(r"Page (\d+)x(\d+) (\d+)\.png", p.name)
            if t:
                n, flaeche = int(t.group(3)), int(t.group(1)) * int(t.group(2))
                if n not in seiten or flaeche > seiten[n][0]:
                    seiten[n] = (flaeche, p)
        return [seiten[n][1] for n in sorted(seiten)]
    return []


def _parse_reihenfolge(wert) -> tuple[list[str] | None, bool]:
    """``'Vers 1,Vers 2,Vers 6,STOP'`` -> (['Vers 1', 'Vers 2', 'Vers 6'], True)."""
    if wert is None:
        return None, False
    if isinstance(wert, (list, tuple)):
        teile = [str(t).strip() for t in wert]
    else:
        teile = [t.strip() for t in str(wert).split(",")]
    teile = [t for t in teile if t]
    stop = False
    for n, t in enumerate(teile):
        if t.casefold() == "stop":
            teile, stop = teile[:n], True
            break
    if not teile and not stop:
        return None, False
    return teile, stop


def _diashow_dateien(hexdaten: str) -> list[str]:
    try:
        text = bytes.fromhex(hexdaten).decode("cp1252", errors="replace")
        obj = parse_dfm(text)
    except Exception:
        return []
    dateien: list[str] = []

    def sammeln(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if k.casefold() == "filename" and isinstance(v, str) and v:
                    dateien.append(v)
                else:
                    sammeln(v)
        elif isinstance(o, list):
            for v in o:
                sammeln(v)

    sammeln(obj)
    return dateien


def lese_col(pfad, col_dir: Path | None = None) -> list[dict]:
    """Ablaufplan (.col) lesen. Ein dict je Eintrag:

    ``nr`` (0-basiert), ``caption``, ``caption_anzeige`` (Umlaute repariert),
    ``datei`` (aufgeloester absoluter Pfad oder ``""``), ``datei_roh``, ``existiert``,
    ``typ`` (lied|bild|praesentation|video|audio|text|diashow|sonstiges),
    ``vers_order`` (Liste ohne STOP oder ``None``), ``vers_stop``, ``farbe``,
    ``diashow_dateien`` (bei eingebetteten Diashows). ``col_dir`` ersetzt den Ordner der
    .col beim Aufloesen relativer Namen (fuer ``Autosave.col``).
    Wirft ``OSError``/``ValueError``, wenn die Datei fehlt oder kaputt ist.
    """
    pfad = Path(pfad)
    obj = parse_dfm(_lese_textdatei(pfad))
    basis = Path(col_dir) if col_dir else pfad.parent
    eintraege: list[dict] = []
    for nr, it in enumerate(obj.get("items") or []):
        if not isinstance(it, dict):
            continue
        caption = str(it.get("Caption", ""))
        roh = str(it.get("FileName", "") or "")
        klasse = it.get("StreamClass")
        order, stop = _parse_reihenfolge(it.get("VerseOrder"))
        datei = datei_aufloesen(roh, basis)
        e = {
            "nr": nr,
            "caption": caption,
            "caption_anzeige": anzeige(caption),
            "datei": datei,
            "datei_roh": roh,
            "existiert": bool(datei),
            "typ": typ_von(roh, klasse),
            "vers_order": order,
            "vers_stop": stop,
            "farbe": it.get("Color"),
            "diashow_dateien": [],
        }
        if isinstance(it.get("Data"), str) and klasse:
            bilder = _diashow_dateien(it["Data"])
            e["diashow_dateien"] = bilder
            if not roh:
                e["existiert"] = bool(bilder) and all(Path(b).exists() for b in bilder)
        eintraege.append(e)
    return eintraege


_plan_cache: dict = {}


def plan_mtime() -> float:
    """Aenderungszeit von ``Autosave.col`` (0.0, wenn es sie nicht gibt) - billig zum Pollen."""
    try:
        return autosave_pfad().stat().st_mtime
    except OSError:
        return 0.0


def _songbeamer_start() -> float | None:
    """Startzeit des laufenden SongBeamer (Unix-Zeit), None wenn er nicht laeuft."""
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class PE(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                    ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                    ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_wchar * 260)]
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    snap = k32.CreateToolhelp32Snapshot(2, 0)
    if not snap or snap == wintypes.HANDLE(-1).value:
        return None
    pid = None
    try:
        e = PE(); e.dwSize = ctypes.sizeof(PE)
        ok = k32.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            if e.szExeFile.lower() == "songbeamer.exe":
                pid = e.th32ProcessID
                break
            ok = k32.Process32NextW(snap, ctypes.byref(e))
    finally:
        k32.CloseHandle(snap)
    if pid is None:
        return None
    k32.OpenProcess.restype = wintypes.HANDLE
    h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return None
    try:
        t = [wintypes.FILETIME() for _ in range(4)]
        if not k32.GetProcessTimes(h, *[ctypes.byref(x) for x in t]):
            return None
        ft = (t[0].dwHighDateTime << 32) | t[0].dwLowDateTime
        return ft / 1e7 - 11644473600
    finally:
        k32.CloseHandle(h)


def _zuletzt_geoeffnete_col(seit: float) -> str | None:
    """Name der .col, die Windows zuletzt (nach ``seit``) als geoeffnet vermerkt hat (Recent-Ordner)."""
    try:
        recent = _appdata() / "Microsoft" / "Windows" / "Recent"
        kand = [(q.stat().st_mtime, q.name[:-4]) for q in recent.glob("*.col.lnk")]
    except OSError:
        return None
    kand = [k for k in kand if k[0] >= seit - 5]
    return max(kand)[1] if kand else None


def aktueller_plan(ordner: list[Path] | None = None) -> tuple[Path | None, list[dict]]:
    """Den lebenden Ablaufplan aus ``Autosave.col`` lesen.

    Gibt ``(Pfad, Eintraege)`` zurueck, ``(None, [])`` wenn es keine Autosave-Datei gibt.
    Ist die Datei gerade halb geschrieben (Lesefehler), kommt der letzte gute Stand.

    SongBeamer schreibt Autosave.col erst beim Aendern oder Beenden. Wurde er mit einer .col
    gestartet (Doppelklick), steht dort noch der Plan von vorher (gefunden 22.12.2026). Dann:
    die zuletzt geoeffnete .col (Windows-Recent) in ``ordner`` bzw. den SongBeamer-Ordnern suchen.
    """
    pfad = autosave_pfad()
    try:
        start = _songbeamer_start()
        if start is not None and pfad.stat().st_mtime < start - 2:
            name = _zuletzt_geoeffnete_col(start)
            if name:
                o = sb_ordner()
                for d in [*(ordner or []), o["recent_dir"], o["daten"], o["songs"]]:
                    q = Path(d) / name
                    if q.is_file():
                        return q, lese_col(q, col_dir=o["recent_dir"])
    except Exception:
        pass  # nie den Ablauf stoeren (z. B. kein Zugriff auf den Prozess)
    try:
        st = pfad.stat()
    except OSError:
        return None, []
    schluessel = (st.st_mtime_ns, st.st_size)
    with _SPERRE:
        if _plan_cache.get("schluessel") == schluessel:
            return pfad, _plan_cache["eintraege"]
    try:
        eintraege = lese_col(pfad, col_dir=sb_ordner()["recent_dir"])
    except (OSError, ValueError):
        with _SPERRE:
            return pfad, _plan_cache.get("eintraege", [])
    with _SPERRE:
        _plan_cache.update(schluessel=schluessel, eintraege=eintraege)
    return pfad, eintraege


# ---------------------------------------------------------------------------
# .sng lesen
# ---------------------------------------------------------------------------

_MARKER_RE = re.compile(
    r"^(vers|verse|strophe|refrain|chorus|bridge|br[üu]cke|pre-?chorus|pre-?refrain|intro|outro|ending|"
    r"schluss|coda|zwischenspiel|interlude|instrumental|teil|part|misc|tag)(\s*\d+[a-z]?)?\s*:?\s*$",
    re.IGNORECASE,
)
_NUMMER_RE = re.compile(r"^(\d{1,2})\.\s+\S")
_SPRACHPRAEFIX_RE = re.compile(r"^#{1,2}[0-9A-Za-z]*\s")

ALT_SS = re.compile(r"""(?ix)\b\w*?(?:
   daß | l[aä]ß | h[aä]ß | n[aä]ß | bl[aä]ß | faß | (?<!s)p[aä]ß
 | m[uü]ß(?!e|ig) | w[uü]ß
 | (?<![aeäiu])iß | (?<![eiä])eß
 | schl[oö]ß | (?<!g)r[oö]ß | g[oö]ß | genoß | spr[oö]ß | tr[oö]ß | dr[oö]ß | floß
 | (?:fl|schl|k|sch|g|n|dr)[uü]ß
)\w*""")

_TEIL_ALIAS = {
    "verse": "vers", "strophe": "vers", "chorus": "refrain", "prechorus": "pre-refrain",
    "pre-chorus": "pre-refrain", "prerefrain": "pre-refrain", "brücke": "bridge", "brucke": "bridge",
}


def teil_norm(name: str) -> str:
    """Teilnamen vergleichbar machen: ``'Verse1'``, ``'strophe 1'``, ``'Vers  1:'`` -> ``'vers 1'``."""
    t = " ".join(str(name).casefold().strip().rstrip(":").split())
    t = re.sub(r"^([^\d\s]+)\s*(\d)", r"\1 \2", t)
    wort, _, rest = t.partition(" ")
    wort = _TEIL_ALIAS.get(wort, wort)
    return f"{wort} {rest}".strip()


def alte_rechtschreibung(text: str) -> list[str]:
    """Woerter in alter Rechtschreibung (``daß``, ``muß``, ``Fluß`` ...), sortiert, ohne Doppelte."""
    return sorted({m.group(0) for m in ALT_SS.finditer(text)}, key=str.casefold)


def _liederbuch(wert: str) -> list[tuple[str, str]]:
    ergebnis = []
    for teil in wert.split(";"):
        teil = teil.strip()
        if not teil:
            continue
        if "/" in teil:
            name, _, nr = teil.rpartition("/")
        else:
            m = re.match(r"^(.*?)[\s\-]*(\d+\s*[a-zA-Z]?)$", teil)
            name, nr = (m.group(1), m.group(2)) if m else (teil, "")
        ergebnis.append((name.strip(), nr.strip()))
    return ergebnis


def _lese_sng(pfad: Path) -> dict:
    text = _dekodieren(pfad.read_bytes()).replace("\x0b", "\n")
    zeilen = text.splitlines()
    trenner = next((n for n, z in enumerate(zeilen) if z.rstrip() in ("---", "--")), len(zeilen))

    kopf: dict[str, str] = {}
    buecher: list[tuple[str, str]] = []
    vorspann: list[str] = []  # Textzeilen vor dem ersten Trenner (ohne Kopf)
    letzter = None
    kopfzeilen = zeilen[:trenner]
    for n, z in enumerate(kopfzeilen):
        if z.startswith("#") and "=" in z:
            k, _, v = z[1:].partition("=")
            letzter = k.strip().casefold()
            kopf.setdefault(letzter, v.strip())
            if letzter == "songbook":
                buecher += _liederbuch(v)
        elif letzter is not None and any(re.match(r"#[\w()]+=", x) for x in kopfzeilen[n + 1:]):
            kopf[letzter] = (kopf[letzter] + " " + z.strip()).strip()
        elif z.strip():
            vorspann.append(z)

    folien: list[list[str]] = [vorspann] if vorspann else []
    aktuell: list[str] | None = None
    for z in zeilen[trenner:]:
        if z.rstrip() in ("---", "--"):
            aktuell = []
            folien.append(aktuell)
        else:
            aktuell.append(_SPRACHPRAEFIX_RE.sub("", z.rstrip()))
    folien = [[z for z in f if z.strip()] for f in folien]
    folien = [f for f in folien if f]

    hat_marker = any(_MARKER_RE.match(f[0].strip()) for f in folien)
    teile: list[dict] = []
    liedtext: list[str] = []
    ohne_marker: list[tuple[int, str]] = []  # (Strophennummer "7.", Teil, in dem sie landet)
    for f in folien:
        erste = f[0].strip()
        if hat_marker and _MARKER_RE.match(erste):
            teile.append({"name": erste.rstrip(":").strip(), "folien": 0})
            rest = f[1:]
        elif hat_marker and teile and (m := _NUMMER_RE.match(erste)):
            # "7. Ihr duerft ..." ohne Marker in einer Datei mit Markern -> gehoert zum vorigen Teil
            if _vers_nr(teile[-1]["name"]) != int(m.group(1)):
                ohne_marker.append((int(m.group(1)), teile[-1]["name"]))
            rest = f
        elif not hat_marker and (m := _NUMMER_RE.match(erste)):
            teile.append({"name": f"Vers {int(m.group(1))}", "folien": 0, "heuristik": True})
            rest = f
        else:
            if not teile:
                teile.append({"name": "", "folien": 0})
            rest = f
        if rest:
            teile[-1]["folien"] += 1
            teile[-1].setdefault("texte", []).append(rest)
            liedtext += rest

    order, stop = _parse_reihenfolge(kopf.get("verseorder"))
    titel = kopf.get("title") or anzeige(pfad.stem)
    return {
        "datei": str(pfad),
        "titel": titel,
        "liederbuch": buecher,
        "teile": [(t["name"], t["folien"]) for t in teile],
        "texte": [t.get("texte", []) for t in teile],  # je Teil die Folien (Zeilen), fuer die Handy-App
        "folien_gesamt": sum(t["folien"] for t in teile),
        "vers_order_datei": order,
        "vers_stop_datei": stop,
        "alt_rechtschreibung": alte_rechtschreibung("\n".join(liedtext)),
        "hat_marker": hat_marker,
        "hat_nummern": any(t.get("heuristik") for t in teile),
        "strophen_ohne_marker": ohne_marker,
        "sprachen": int(kopf["langcount"]) if kopf.get("langcount", "").isdigit() else 1,
        "hintergrund": kopf.get("backgroundimage", ""),  # wie in der Datei (meist relativ zum Hintergrund-Ordner)
    }


_sng_cache: dict[str, tuple[tuple, dict]] = {}


def sng_info(pfad) -> dict:
    """Ein Lied (.sng) lesen.

    Rueckgabe: ``titel``, ``liederbuch`` (Liste von (Name, Nr)), ``teile`` (Liste von
    (Teilname, Folienzahl) in Dateireihenfolge, ``""`` = Folien vor dem ersten Marker),
    ``folien_gesamt``, ``vers_order_datei`` (oder ``None``), ``vers_stop_datei``,
    ``alt_rechtschreibung`` (gefundene Woerter), ``hat_marker`` (echte Marker wie "Vers 1"),
    ``hat_nummern`` (Teile aus "1. ..." am Folienanfang abgeleitet, nur ohne echte Marker),
    ``strophen_ohne_marker`` (Liste (Nummer, Teil): "7. ..." steht ohne Marker im Teil davor).

    Zwischengespeichert nach (Pfad, Aenderungszeit, Groesse): Aenderungen an der Datei
    wirken sofort. Das Ergebnis nicht veraendern. Wirft ``OSError``, wenn die Datei fehlt.
    """
    p = Path(pfad)
    st = p.stat()
    schluessel = (st.st_mtime_ns, st.st_size)
    name = os.path.normcase(str(p))
    with _SPERRE:
        treffer = _sng_cache.get(name)
        if treffer and treffer[0] == schluessel:
            return treffer[1]
    info = _lese_sng(p)
    with _SPERRE:
        _sng_cache[name] = (schluessel, info)
    return info


def _wirksame_reihenfolge(info: dict, vers_order, vers_stop) -> tuple[list[str] | None, bool, str]:
    if vers_order is not None:
        order, stop = _parse_reihenfolge(vers_order)
        if vers_stop is not None:
            stop = stop or bool(vers_stop)
        return order, stop, "plan"
    if info["vers_order_datei"] is not None:
        return info["vers_order_datei"], info["vers_stop_datei"], "datei"
    return None, False, ""


def _folge(info: dict, order: list[str] | None, stop: bool) -> tuple[list[tuple[str, int]], list[str], list[str]]:
    """-> (Folge, unbekannte Namen, angehaengte Teile)"""
    teile = info["teile"]
    if order is None:
        return [(n, k) for n, z in teile for k in range(1, z + 1)], [], []
    index: dict[str, int] = {}
    for i, (n, _) in enumerate(teile):
        if n:
            index.setdefault(teil_norm(n), i)
    folge: list[tuple[str, int]] = []
    unbekannt: list[str] = []
    benutzt: set[int] = set()
    for name in order:
        i = index.get(teil_norm(name))
        if i is None:
            unbekannt.append(name)
            continue
        benutzt.add(i)
        n, z = teile[i]
        folge += [(n, k) for k in range(1, z + 1)]
    angehaengt: list[str] = []
    if not stop and ANHANG_OHNE_STOP:
        for i, (n, z) in enumerate(teile):
            if i not in benutzt and z:
                angehaengt.append(n)
                folge += [(n, k) for k in range(1, z + 1)]
    return folge, unbekannt, angehaengt


def folien_folge(pfad, vers_order=None, vers_stop: bool | None = None) -> list[tuple[str, int]]:
    """Folienfolge eines Liedes, wie SongBeamer sie zeigt: Liste von (Teilname, Folie im Teil).

    Vorrang: ``vers_order`` (Liste oder ``'Vers 1,Vers 2,STOP'``) > ``#VerseOrder`` der
    Datei > Dateireihenfolge. Wiederholte Teile (Refrain) erscheinen mehrfach, unbekannte
    Namen werden uebersprungen. Ohne STOP folgen danach die nicht genannten Teile
    (``ANHANG_OHNE_STOP``).
    """
    info = sng_info(pfad)
    order, stop, _ = _wirksame_reihenfolge(info, vers_order, vers_stop)
    return _folge(info, order, stop)[0]


def folien_mit_text(pfad, vers_order=None, vers_stop: bool | None = None) -> list[dict]:
    """Wie ``folien_folge``, dazu der Text: [{"teil", "nr", "zeilen"}] (Seite = Index + 1)."""
    info = sng_info(pfad)
    texte: dict[str, list[list[str]]] = {}
    for (n, _), t in zip(info["teile"], info.get("texte", [])):
        texte.setdefault(n, t)
    erg = []
    for n, k in folien_folge(pfad, vers_order, vers_stop):
        t = texte.get(n, [])
        erg.append({"teil": n, "nr": k, "zeilen": list(t[k - 1]) if k <= len(t) else []})
    return erg


def folienzahl(pfad, vers_order=None, vers_stop: bool | None = None) -> int:
    """Anzahl Folien, die SongBeamer fuer dieses Lied zeigt (= ``len(folien_folge(...))``)."""
    return len(folien_folge(pfad, vers_order, vers_stop))


# ---------------------------------------------------------------------------
# Strophenangaben im Gottesdienstablauf
# ---------------------------------------------------------------------------

_BUCH = r"(?:EG|GL|FL|NL|KL|LH|FJ\s*(?:[IVX]+|\d)?|DbH\s*(?:[IVX]+|\d)?|Nr\.?|Lied)"
_STR_WORT = r"(?:Strophen?|Str\.?|Verse?|Vers\.?|V\.)"
_ZAHL = r"\d{1,3}"
_STUECK = rf"{_ZAHL}(?:\s*(?:-|–|—|bis)\s*{_ZAHL})?"
_TRENN = r"\s*(?:,|\.|\+|&|/|;|und|u\.)\s*"
_LISTE = rf"{_STUECK}(?:{_TRENN}{_STUECK})*"

_DATUM_RE = re.compile(
    r"\b\d{1,2}\.\s?\d{1,2}\.\s?(?:\d{4}|\d{2})\b"
    r"|\b\d{1,2}\.\s*(?:Jan|Feb|Mär|Mar|Apr|Mai|Jun|Jul|Aug|Sep|Okt|Nov|Dez)\w*\.?(?:\s*\d{4})?"
    r"|\b\d{1,2}[:.]\d{2}\s*(?:Uhr)?\b|\b\d{1,2}\s*Uhr\b", re.IGNORECASE)
_MIT_WORT_RE = re.compile(rf"(?<!\w){_STR_WORT}\s*(?P<l>{_LISTE})", re.IGNORECASE)
_NACH_BUCH_RE = re.compile(
    rf"\b{_BUCH}\s*\d{{1,4}}[a-z]?\b\s*(?:[,:;]\s*|\(\s*)(?:{_STR_WORT}\s*)?(?P<l>{_LISTE})(?!\s*\d)",
    re.IGNORECASE)
_KLAMMER_RE = re.compile(rf"\(\s*(?P<l>{_STUECK}(?:{_TRENN}{_STUECK})+|{_ZAHL}\s*(?:-|–|—|bis)\s*{_ZAHL})\s*\)",
                         re.IGNORECASE)
_ENDE_RE = re.compile(rf"(?<=[^\d\s,])\s*,\s*(?P<l>{_STUECK}(?:{_TRENN}{_STUECK})*)\s*\.?\s*$", re.IGNORECASE)

# "Nun jauchzet, all ihr Frommen 1.2.6": Liste am Zeilenende nach einem Wort, nur mit . + und
_ENDE_OHNE_KOMMA_RE = re.compile(
    rf"(?<=[^\W\d])\s+(?P<l>{_STUECK}(?:\s*(?:\.|\+|&|und)\s*{_STUECK})+)\s*\.?\s*$", re.IGNORECASE)

# "Von guten Mächten 1,2, 5,6", "Großer Gott 1-3": bei einem Lied ist jede Zahlenliste am Ende
# verdaechtig (Nutzer 22.12.2026) - auch mit Komma und Leerzeichen; eine einzelne Zahl nicht
# ("Du bist Herr 4", "Psalm 23"). "EG 65 1,2": die Liednummer nach EG/Nr. bleibt geschuetzt.
_ENDE_FREI_RE = re.compile(
    rf"(?<=[^\W\d])[\s:–-]+(?P<l>{_STUECK}(?:{_TRENN}{_STUECK})+|{_ZAHL}\s*(?:-|–|—|bis)\s*{_ZAHL})\s*\.?\s*$",
    re.IGNORECASE)
# ... aber nicht nach einem Bibelbuch: "Römer 8,1-3", "Joh 3,16" sind Kapitel und Verse
_BIBEL_VOR_RE = re.compile(
    r"\b(?:Gen|Ex|Lev|Num|Dtn|Jos|Ri|Rut|Sam|Kön|Chr|Esr|Neh|Est|Hiob|Ijob|Ps|Psalm|Spr|Pred|Koh|Hld|Jes|Jesaja|"
    r"Jer|Jeremia|Klgl|Ez|Hes|Dan|Hos|Joel|Am|Amos|Obd|Jona|Mi|Micha|Nah|Hab|Zef|Hag|Sach|Mal|Mose|Mt|Matth?\w*|Mk|"
    r"Mark\w*|Lk|Luk\w*|Joh|Johannes|Apg|Röm|Römer|Kor|Korinther|Gal|Eph|Phil|Kol|Thess|Tim|Tit|Phlm|Hebr|Jak|"
    r"Petr|Jud|Offb)\.?\s*$", re.IGNORECASE)
_BUCH_LEER_RE = re.compile(
    rf"\b{_BUCH}\s*\d{{1,4}}[a-z]?\s+(?:{_STR_WORT}\s*)?(?P<l>{_LISTE})\s*\.?\s*$", re.IGNORECASE)

MAX_STROPHE = 30


def _liste_zahlen(liste: str) -> list[int] | None:
    zahlen: list[int] = []
    for stueck in re.split(_TRENN, liste.strip(), flags=re.IGNORECASE):
        if not stueck:
            continue
        m = re.fullmatch(rf"({_ZAHL})(?:\s*(?:-|–|—|bis)\s*({_ZAHL}))?", stueck.strip(), re.IGNORECASE)
        if not m:
            return None
        a = int(m.group(1))
        b = int(m.group(2)) if m.group(2) else a
        if not (1 <= a <= MAX_STROPHE and 1 <= b <= MAX_STROPHE) or b < a:
            return None
        for z in range(a, b + 1):
            if z not in zahlen:
                zahlen.append(z)
    return zahlen or None


def strophen_aus_text(text: str) -> list[int] | None:
    """Strophenauswahl aus einer Zeile des Gottesdienstablaufs.

    ``"EG 1, 1-3"`` -> [1, 2, 3]; ``"EG 16,1.2.5"`` -> [1, 2, 5]; ``"Str. 1+2+5"``;
    ``"Strophen 1–3 und 6"``; ``"(1-3)"``; ``"V. 1, 4"``. Die Liednummer selbst
    (nach EG/GL/FL/NL/Nr.), Datum und Uhrzeit zaehlen nicht. ``None`` ohne Strophenangabe.
    """
    if not text:
        return None
    t = _DATUM_RE.sub(" ", text)
    if not _MIT_WORT_RE.search(t):  # "(Orgel)", "(mit Chor)" am Ende weg, "(Str. 1-3)" nicht
        t = re.sub(r"\s*\([^()]*[^\d\s,.+\-–()][^()]*\)\s*$", "", t)
    for regex in (_MIT_WORT_RE, _NACH_BUCH_RE, _BUCH_LEER_RE, _KLAMMER_RE, _ENDE_RE, _ENDE_OHNE_KOMMA_RE, _ENDE_FREI_RE):
        for m in regex.finditer(t):
            if regex is _ENDE_FREI_RE and _BIBEL_VOR_RE.search(t[:m.start()]):
                continue
            zahlen = _liste_zahlen(m.group("l"))
            if zahlen:
                return zahlen
    return None


# ---------------------------------------------------------------------------
# Pruefungen
# ---------------------------------------------------------------------------


def _zahlen_text(zahlen: list[int]) -> str:
    """[1, 2, 3] -> '1–3', [1, 2, 6] -> '1, 2, 6'"""
    if len(zahlen) >= 2 and zahlen == list(range(zahlen[0], zahlen[0] + len(zahlen))):
        return f"{zahlen[0]}–{zahlen[-1]}"
    return ", ".join(str(z) for z in zahlen)


def _vers_nr(name: str) -> int | None:
    m = re.fullmatch(r"vers (\d+)[a-z]?", teil_norm(name))
    return int(m.group(1)) if m else None


def pruefe_lied(pfad, vers_order=None, vers_stop: bool | None = None,
                strophen_soll: list[int] | None = None) -> list[str]:
    """Kurze deutsche Warnungen zu einem Lied im Ablaufplan (leere Liste = alles gut).

    ``vers_order``/``vers_stop`` aus dem Ablaufplan-Eintrag, ``strophen_soll`` aus dem
    Gottesdienstablauf (siehe ``strophen_aus_text``).
    """
    if not pfad or not Path(pfad).exists():
        return ["Datei fehlt"]
    if Path(pfad).suffix.casefold() != ".sng":
        return []
    try:
        info = sng_info(pfad)
    except OSError as e:
        return [f"Liedatei nicht lesbar ({e.__class__.__name__})"]

    warnungen: list[str] = []
    order, stop, quelle = _wirksame_reihenfolge(info, vers_order, vers_stop)
    folge, unbekannt, angehaengt = _folge(info, order, stop)
    verse = sorted({n for n in (_vers_nr(t) for t, _ in info["teile"] if t) if n is not None})
    zusatz = " (in der Liedatei)" if quelle == "datei" else ""

    for name in unbekannt:
        if _vers_nr(name) is not None and verse:
            warnungen.append(f"Strophenfolge{zusatz} nennt '{name}', das Lied hat aber nur Vers {_zahlen_text(verse)}")
        else:
            warnungen.append(f"Strophenfolge{zusatz} nennt '{name}', diesen Teil hat das Lied nicht")
    if angehaengt:
        namen = ", ".join(n or "(ohne Namen)" for n in angehaengt)
        warnungen.append(f"Strophenfolge{zusatz} ohne STOP: danach folgen vermutlich noch {namen}")
    if not folge:
        warnungen.append("zeigt keine einzige Folie")
    gezeigte_teile = {t for t, _ in folge}
    ohne_marker = [(n, t) for n, t in info["strophen_ohne_marker"] if t in gezeigte_teile]
    if ohne_marker:  # nur melden, wenn der betroffene Teil auch gezeigt wird
        nummern = [n for n, _ in ohne_marker]
        teil = ohne_marker[0][1] or "(ohne Namen)"
        wort = "Strophe" if len(nummern) == 1 else "Strophen"
        warnungen.append(f"{wort} {_zahlen_text(nummern)} ohne Marker – SongBeamer zählt sie zu '{teil}'")

    if strophen_soll:
        soll = list(dict.fromkeys(int(z) for z in strophen_soll))
        if not verse:
            warnungen.append("keine Strophen-Marker – Strophenauswahl nicht prüfbar")
        else:
            ist = list(dict.fromkeys(n for n in (_vers_nr(t) for t, _ in folge) if n is not None))
            fehlen = [z for z in soll if z not in verse]
            if fehlen:
                wort = "Strophe" if len(fehlen) == 1 else "Strophen"
                warnungen.append(f"Ablauf nennt {wort} {_zahlen_text(fehlen)}, "
                                 f"das Lied hat aber nur Vers {_zahlen_text(verse)}")
            if set(ist) != set(soll):
                wort = "Strophe" if len(soll) == 1 else "Strophen"
                gezeigt = f"Vers {_zahlen_text(ist)}" if ist else "keine Strophe"
                warnungen.append(f"Ablauf nennt {wort} {_zahlen_text(soll)}, SongBeamer zeigt {gezeigt}")

    if info["alt_rechtschreibung"]:
        warnungen.append("alte Rechtschreibung: " + ", ".join(info["alt_rechtschreibung"]))
    return warnungen


# ---------------------------------------------------------------------------
# Eintrag im Ablaufplan zu einer Zeile des Gottesdienstablaufs finden
# ---------------------------------------------------------------------------

_BUCH_ALIAS = {
    "eg": "eg", "evgesangsbuch": "eg", "evgesangbuch": "eg", "evangelischesgesangbuch": "eg",
    "evangelischesgesangsbuch": "eg", "gesangbuch": "eg",
    "gl": "gl", "gotteslob": "gl",
    "nl": "nl", "neuelieder": "nl", "nlmitnoten": "nl", "neuegemeindelieder": "nl",
    "fl": "fl", "feiernloben": "fl", "feiernundloben": "fl",
    "fj": "fj", "feiertjesus": "fj",
    "dbh": "dbh", "dubistherr": "dbh", "dbhkids": "dbhkids", "dubistherrkids": "dbhkids",
}
_ROEMISCH = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6}


def buch_kuerzel(name: str) -> str:
    """Liederbuch-Namen vereinheitlichen: ``'Feiert Jesus II'`` -> ``'fj2'``,
    ``'Ev.Gesangsbuch'`` -> ``'eg'``, ``'Feiern & Loben'`` -> ``'fl'``."""
    s = anzeige(name or "").casefold().replace("&", " ")
    s = " ".join(re.sub(r"[^0-9a-zäöüß]+", " ", s).split())
    nummer = ""
    m = re.match(r"^(.*?)\s+(i{1,3}|iv|vi?)$", s) or re.match(r"^(.*?)\s*(\d+)$", s)
    if m and m.group(1):
        s, suf = m.group(1), m.group(2)
        nummer = str(_ROEMISCH.get(suf, suf))
    basis = s.replace(" ", "")
    return _BUCH_ALIAS.get(basis, basis) + nummer


def _nr_norm(nr) -> str:
    return re.sub(r"\s+", "", str(nr)).casefold().lstrip("0")


def _buch_gleich(a: str, b: str) -> bool:
    if a == b:
        return True
    ba, bb = a.rstrip("0123456789"), b.rstrip("0123456789")
    # "FJ" ohne Bandnummer passt zu jedem Band
    return ba == bb and (ba == a or bb == b)


_NR_IM_NAMEN = [
    (re.compile(r"^(\d{1,4})\s*n[lL]\b"), "nl"),
    (re.compile(r"\b(?:NL)\s*(\d{1,4})\b", re.I), "nl"),
    (re.compile(r"\bEG\s*(\d{1,4})\b", re.I), "eg"),
    (re.compile(r"\bGL\s*(\d{1,4})\b", re.I), "gl"),
]


def _nummern_von(eintrag: dict) -> set[tuple[str, str]]:
    nummern: set[tuple[str, str]] = set()
    datei = eintrag.get("datei") or ""
    namen = [eintrag.get("caption_anzeige") or ""]
    if datei:
        p = Path(datei)
        namen.append(anzeige(p.stem))
        m = re.match(r"^(\d{1,4}[a-z]?)\s*-\s+", p.stem)
        if m:
            nummern.add((buch_kuerzel(p.parent.name), _nr_norm(m.group(1))))
        if p.suffix.casefold() == ".sng":
            try:
                for buch, nr in sng_info(p)["liederbuch"]:
                    if nr:
                        nummern.add((buch_kuerzel(buch), _nr_norm(nr)))
            except OSError:
                pass
    for name in namen:
        for regex, buch in _NR_IM_NAMEN:
            for m in regex.finditer(name):
                nummern.add((buch, _nr_norm(m.group(1))))
    return nummern


def nummer_im_plan(col_items: list[dict], buch: str, nr) -> dict | None:
    """Eintrag mit dieser Liederbuchnummer (``buch`` z. B. ``"EG"``, ``"Feiert Jesus II"``).

    Quellen: ``#Songbook`` der .sng, fuehrende Nummer im Dateinamen (``182 - ...`` mit dem
    Ordner als Buch), ``11nl ...``, ``EG 123`` im Namen.
    """
    code, n = buch_kuerzel(buch), _nr_norm(nr)
    if not n:
        return None
    for e in col_items:
        for b, x in _nummern_von(e):
            if x == n and _buch_gleich(b, code):
                return e
    return None


_BUCH_NR_RE = re.compile(
    r"\b(EG|GL|NL|FL|KL|FJ\s*(?:[IVX]+\b|\d)?|DbH\s*(?:[IVX]+\b|\d)?)\s*(?:Nr\.?\s*)?(\d{1,4}[a-z]?)\b"
    r"|\b(\d{1,4})\s*n[lL]\b")


def buch_nummer_aus_text(text: str) -> tuple[str, str] | None:
    """``"Eingangslied: EG 1 Macht hoch"`` -> ``("EG", "1")``; ``"11nl ..."`` -> ``("NL", "11")``."""
    m = _BUCH_NR_RE.search(text or "")
    if not m:
        return None
    if m.group(3):
        return "NL", m.group(3)
    return " ".join(m.group(1).split()), m.group(2)


def _aehnlichkeit(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    if _fuzz is not None:
        return float(_fuzz.WRatio(a, b))
    kurz, lang = sorted((a, b), key=len)
    voll = difflib.SequenceMatcher(None, a, b).ratio()
    teil = max((difflib.SequenceMatcher(None, kurz, lang[i:i + len(kurz)]).ratio()
                for i in range(0, max(1, len(lang) - len(kurz) + 1))), default=0.0)
    return 100 * max(voll, 0.9 * teil if len(kurz) >= 8 else 0.0)


def _titel_aus_zeile(text: str) -> str:
    t = re.sub(r"^\s*[\w ./-]{1,25}:\s+", "", text)          # "Eingangslied: ..."
    # "Lied 45,1-4 Herbei o ihr." - das Wort vor der Nummer gehoert nicht zum Titel
    t = re.sub(r"^\s*\w*lied(?:er)?\s+(?=(?:(?:Nr\.?|EG|NL|FL|GL|KL|FJ)\s*)?\d)", "", t, flags=re.I)
    t = _BUCH_NR_RE.sub(" ", t)
    t = _MIT_WORT_RE.sub(" ", t)
    t = re.sub(r"\([^)]*\)", " ", t)
    t = re.sub(r"[\d,.;:+–—-]+(?:\s|$)", " ", t)
    return " ".join(t.split())


def _anfang_punkte(gesucht: str, anfang: str) -> float:
    """Wie gut beginnt ``anfang`` (Strophentext) mit ``gesucht`` (Text aus dem Ablauf)? 0-100, beide normalisiert."""
    n, worte = len(gesucht.split()), anfang.split()
    beste = 0.0
    for k in (n - 1, n, n + 1):  # ein Wort mehr oder weniger ("Gläub'gen" / "Gläubigen")
        if 0 < k <= len(worte):
            stueck = " ".join(worte[:k])
            beste = max(beste, float(_fuzz.ratio(gesucht, stueck)) if _fuzz is not None
                        else 100 * difflib.SequenceMatcher(None, gesucht, stueck).ratio())
    return beste


_LIED_LISTE_RE = re.compile(rf"\b\d{{1,4}}\s*,\s*(?P<l>{_LISTE})", re.IGNORECASE)


def suche_strophenanfang(col_items: list[dict], text: str, schwelle: float = 92.0) -> dict | None:
    """Lied im Ablaufplan ueber den Anfang einer Strophe finden (Nutzer, 25.12.2026): ``"Lobvers: 37,4 Ich sehe
    dich mit Freuden"`` ist Strophe 4 von "Ich steh an deiner Krippen hier".

    Rueckgabe ``{"eintrag", "teil", "strophe", "strophen", "punkte"}`` (``strophen``: was gesungen werden soll,
    ``None`` = nicht zu erkennen) oder ``None``: zu kurz, kein Treffer oder zwei Lieder aehnlich gut.
    Nur ein Vorschlag - entscheiden soll ein Mensch."""
    gesucht = _titel_norm(_titel_aus_zeile(text))
    if len(gesucht) < 10 or len(gesucht.split()) < 3:
        return None
    treffer: dict[str, tuple[float, dict, str]] = {}  # je Datei der beste Teil
    for e in col_items:
        datei = e.get("datei") or ""
        if Path(datei).suffix.casefold() != ".sng":
            continue
        try:
            info = sng_info(datei)
        except OSError:
            continue
        for (name, _), folien in zip(info["teile"], info["texte"]):
            if not folien:
                continue
            punkte = _anfang_punkte(gesucht, _titel_norm(re.sub(r"^\s*\d{1,2}\.\s+", "", " ".join(folien[0][:3]))))
            if punkte >= schwelle and punkte > treffer.get(datei, (0.0,))[0]:
                treffer[datei] = (punkte, e, name)
    if not treffer:
        return None
    folge = sorted(treffer.values(), key=lambda t: -t[0])
    if len(folge) > 1 and folge[1][0] > folge[0][0] - 4 and _titel_norm(Path(folge[0][1]["datei"]).stem) \
            != _titel_norm(Path(folge[1][1]["datei"]).stem):
        return None  # zwei verschiedene Lieder fangen so an
    punkte, eintrag, teil = folge[0]
    nr = _vers_nr(teil)
    m = _LIED_LISTE_RE.search(text)
    genannt = (_liste_zahlen(m.group("l")) if m else None) or strophen_aus_text(text) or []
    strophen = genannt if nr in genannt else [nr] if nr is not None and nr > 1 else None
    return {"eintrag": eintrag, "teil": teil, "strophe": nr, "strophen": strophen, "punkte": punkte}


def suche_im_plan(col_items: list[dict], titel_norm_fn=None, text: str = "",
                  schwelle: float = 82.0) -> dict | None:
    """Den Ablaufplan-Eintrag zu einer Zeile des Gottesdienstablaufs finden.

    Erst ueber die Liederbuchnummer (``EG 1``), sonst unscharf ueber Caption, Liedtitel
    und Dateinamen. ``titel_norm_fn`` normalisiert Titel (Standard: klein, ohne Akzente
    und Satzzeichen). Gibt den Eintrag oder ``None`` zurueck.
    """
    norm = titel_norm_fn or _titel_norm
    bn = buch_nummer_aus_text(text)
    if bn:
        e = nummer_im_plan(col_items, *bn)
        if e is not None:
            return e
    gesucht = norm(_titel_aus_zeile(text))
    if len(gesucht) < 4:
        return None
    bester, beste_punkte = None, 0.0
    for e in col_items:
        kandidaten = [e.get("caption_anzeige") or ""]
        datei = e.get("datei") or ""
        if datei:
            stamm = anzeige(Path(datei).stem)
            kandidaten += [stamm, re.sub(r"^\d+[a-zA-Z]{0,2}\s*-?\s*", "", stamm)]
            if Path(datei).suffix.casefold() == ".sng":
                try:
                    kandidaten.append(sng_info(datei)["titel"])
                except OSError:
                    pass
        for k in kandidaten:
            punkte = _aehnlichkeit(gesucht, norm(k))
            if e.get("typ") == "lied":
                punkte += 0.5  # bei Gleichstand Lieder vor PDFs
            if punkte > beste_punkte:
                bester, beste_punkte = e, punkte
    return bester if beste_punkte >= schwelle else None
