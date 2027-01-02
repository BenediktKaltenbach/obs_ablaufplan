"""Ablauf-Zeilen ordnen: Was wird ein Punkt im Dock, was ist nur Text dazu?

Grundregel (Nutzer, 02.01.2027): EINE ZEILE = EIN PUNKT. Ein Punkt zu viel ist schnell geloescht, ein
fehlender faellt erst im Gottesdienst auf (am 01.01.2027 steckten Segen und Interview als Text in
anderen Punkten). Im Zweifel also immer ein Punkt.

Nur was sicher kein Punkt ist, wird einklappbarer Text am Punkt davor:
  - Echte Word-Aufzaehlung, eingerueckt unter einem Punkt, oder sehr weit eingerueckt (ab EXTREM).
    Nur mit Tab Eingeruecktes bleibt ein Punkt.
  - Ausformulierter Text: eine sehr lange Zeile oder mindestens BLOCK ganze Saetze hintereinander.
  - Anhang: Nach Segen UND Nachspiel wiederholt die naechste Zeile einen frueheren Punkt
    ("Eingangsgebet"): ab da stehen die Texte zu den Punkten.
  - Ende: Nach dem letzten Nachspiel (mit Segen davor) ist der Gottesdienst zu Ende, der Rest sind Notizen
    (Nutzer, 02.01.2027). Sie haengen am Nachspiel; nur Liedzeilen bleiben auch dort Punkte.
Nie Text wird eine Zeile, die mit einem Programmwort ("Segen ...") oder einer Liednummer anfaengt
(ausser im Anhang). Die KI stuft nichts herunter, sie macht hoechstens Text wieder zum Punkt.
"""

from __future__ import annotations

import io
import os
import re
from pathlib import Path

from abgleich import normalisiere

ENDE_MUSTER = ["%nachspiel%", "ausgang%"]

# Woerter, die einen kurzen Programmpunkt verraten (normalisiert, Teilwort genuegt)
PROGRAMM_WOERTER = (
    "lied", "chor", "musik", "orgel", "band", "votum", "begruessung", "gebet", "psalm", "lesung",
    "evangelium", "predigt", "ansprache", "impuls", "fuerbitt", "vaterunser", "vater unser", "segen",
    "abkuendig", "glaubensbekenntnis", "kyrie", "gloria", "halleluja", "abendmahl", "kollekte",
    "taufe", "anspiel", "theater", "musical", "film", "video", "bild", "vorspiel", "nachspiel",
    "zwischenspiel", "instrumental", "eingang", "ausgang", "einzug", "auszug", "stille", "gedanken",
    "credo", "friedensgruss", "einsetzung", "austeilung", "dankgebet", "sendung", "kanon",
)
ABENDMAHL_WOERTER = ("abendmahl", "einsetzung", "austeilung", "agnus", "sanctus", "praefation")
# Liednummer: "EG 46", "Lied 37,1+2", "46,1-3", "NL 12"
LIEDNR_RE = re.compile(r"\b(?:eg|gl|nl|wl|fj|lh|eh|lied|nr\.?)\s*\d{1,4}\b|\b\d{1,4}\s*,\s*\d", re.I)

# Liedzeile: faengt mit "Lied 36,1-3", "Lobvers: 37,4", "EG 46" an - immer ein eigener Punkt, auch mit Punkt am Ende
LIEDZEILE_RE = re.compile(r"^\s*(?:\w*(?:lied(?:er)?|lobvers)\s*:?\s*(?:(?:eg|gl|nl|wl|fj|nr\.?)\s*)?|(?:eg|nl)\s*)\d{1,4}\b", re.I)


def datei_bytes(pfad: Path) -> bytes:
    """Datei lesen, auch wenn sie gerade in Word offen ist. Word sperrt mehr als Python
    beim normalen Oeffnen erlaubt ("Permission denied"); mit voller Freigabe geht es."""
    try:
        return Path(pfad).read_bytes()
    except PermissionError:
        if os.name != "nt":
            raise
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    h = k32.CreateFileW(str(pfad), 0x80000000, 0x7, None, 3, 0x80, None)  # GENERIC_READ, alle Freigaben, OPEN_EXISTING
    if h in (None, wintypes.HANDLE(-1).value):
        raise PermissionError(ctypes.get_last_error(), "Datei gesperrt", str(pfad))
    try:
        teile, puffer, gelesen = [], ctypes.create_string_buffer(1 << 16), wintypes.DWORD()
        while k32.ReadFile(h, puffer, len(puffer), ctypes.byref(gelesen), None) and gelesen.value:
            teile.append(puffer.raw[:gelesen.value])
        return b"".join(teile)
    finally:
        k32.CloseHandle(h)


def datei_oeffnen(pfad: Path) -> io.BytesIO:
    return io.BytesIO(datei_bytes(pfad))


def _n(text: str) -> str:
    return " " + normalisiere(text) + " "


def passt(text: str, muster: str) -> bool:
    """SQL-artig: "%nachspiel%" = enthaelt, "ausgang%" = faengt an mit (gross/klein egal)."""
    teile = [normalisiere(t) for t in muster.split("%")]
    if not any(teile):
        return False
    rx = "^" + ".*".join(re.escape(t) for t in teile) + "$"
    return re.search(rx, normalisiere(text)) is not None


LANG = 25        # ab so vielen Woertern (ohne Klammern) ist eine Zeile sicher ausformulierter Text
BLOCK = 3        # so viele ganze Saetze hintereinander sind ausformulierter Text (Segensworte, Gebet)
EXTREM = 1400    # twips (~2,5 cm, zwei Tabs): so weit eingerueckt ist es eine Notiz
ANFANG_RE = re.compile(r"[^\W\d_]+", re.U)


def faengt_wie_punkt_an(text: str) -> bool:
    """Erstes Wort ist ein Programmwort ("Segen (alle stehen ...)", "Schlusslied") oder es ist eine Liedzeile."""
    if LIEDZEILE_RE.search(text) or LIEDNR_RE.match(text.strip()):
        return True
    worte = [normalisiere(w) for w in ANFANG_RE.findall(text)[:2]]
    return bool(worte) and (any(x in worte[0] for x in PROGRAMM_WOERTER) or " ".join(worte) in PROGRAMM_WOERTER)


def ist_langer_text(text: str) -> bool:
    return len(re.sub(r"\([^)]*\)?", " ", text).split()) >= LANG and not faengt_wie_punkt_an(text)


def ist_satz(text: str) -> bool:
    """Koennte Teil eines ausformulierten Texts sein - zaehlt nur, wenn mehrere hintereinander stehen."""
    t = text.strip()
    return len(t.split()) >= 5 and not faengt_wie_punkt_an(t) and bool(
        re.search(r"([.!?;,]|\bamen)[\s\"“”«»']*$", t, re.I) or t[:1].islower())


def ist_nachspiel(text: str) -> bool:
    return "nachspiel" in normalisiere(text)


def ordnen(eintraege: list[dict], ende_muster: list[str] | None = None) -> tuple[list[str], dict[int, list[str]]]:
    """eintraege: [{"text", "ebene", "tiefe", "liste"}] (nur text noetig), erster = Ueberschrift.
    -> (Zeilen: Ueberschrift + Punkte, {Index in Zeilen: Textzeilen dazu})."""
    muster = ENDE_MUSTER if ende_muster is None else ende_muster
    if not eintraege:
        return [], {}
    rest = [e for e in eintraege[1:] if str(e["text"]).strip()]
    zeilen = [eintraege[0]["text"]]
    text: dict[int, list[str]] = {}
    ziel: int | None = None      # im Anhang: wohin der Text gerade gehoert (Index in zeilen)
    nach_ende = False            # Zeile davor war das Nachspiel nach dem Segen
    schluss: int | None = None   # das letzte Nachspiel (Index in zeilen)
    im_abendmahl = False

    block = [ist_satz(e["text"]) for e in rest]
    i = 0
    while i < len(block):        # einzelne Saetze bleiben Punkte
        j = i
        while j < len(block) and block[j]:
            j += 1
        if 0 < j - i < BLOCK:
            block[i:j] = [False] * (j - i)
        i = max(j, i + 1)

    def frueher(t: str) -> int | None:
        n = normalisiere(t)
        return next((k for k in range(len(zeilen) - 1, 0, -1)
                     if len(n) >= 4 and re.match(re.escape(n) + r"\b", normalisiere(zeilen[k]))), None)

    for nr, e in enumerate(rest):
        t, ebene = e["text"].strip(), int(e.get("ebene", 0) or 0)
        prosa = block[nr] or ist_langer_text(t)
        alt = frueher(t) if (nach_ende or ziel is not None) else None
        if alt is not None:                      # Ueberschrift im Anhang: Texte danach gehoeren dorthin
            ziel, nach_ende = alt, False
            continue
        if nach_ende and ziel is None and schluss is not None and not ist_nachspiel(t):
            ziel = schluss                       # Gottesdienst zu Ende: Notizen ans Nachspiel
        if ziel is not None and not LIEDZEILE_RE.search(t):
            text.setdefault(ziel, []).append(t)
            continue
        notiz = ebene > 0 and (e.get("liste") or (e.get("tiefe") or 0) >= EXTREM) \
            and not im_abendmahl and not faengt_wie_punkt_an(t)
        if (prosa or notiz) and len(zeilen) > 1:
            text.setdefault(len(zeilen) - 1, []).append(t)
            continue
        zeilen.append(t)
        if ebene == 0:
            im_abendmahl = any(w in _n(t) for w in ABENDMAHL_WOERTER)
        nach_ende = any(passt(t, m) for m in muster) and any("segen" in _n(z) for z in zeilen[1:-1])
        # wirklich das Ende? Nicht, wenn noch ein Nachspiel oder Segen kommt (Taufsegen, Blaesernachspiel mittendrin)
        spaeter = [_n(x["text"]) for x in rest[nr + 1:]]
        schluss = len(zeilen) - 1 if nach_ende and ist_nachspiel(t) and not any(
            "nachspiel" in s or s.startswith(" segen") for s in spaeter) else None
    return zeilen, text
