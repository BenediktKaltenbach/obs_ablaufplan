"""Ablauf-Zeilen ordnen: Was wird ein Punkt im Dock, was ist nur Text dazu?

Im Ablaufplan stehen neben den Programmpunkten oft ausformulierte Texte (Segensworte,
Gebete, Fuerbitten) und eingerueckte Notizen. Die sollen keine eigenen Punkte werden, aber
auch nicht verloren gehen: Sie haengen als einklappbarer Text am Punkt davor.

Regeln (ohne KI, damit es schnell und vorhersagbar ist):
  - Stopper: Nach dem ersten Punkt, der auf ein Ende-Muster passt ("%nachspiel%",
    "ausgang%", % = beliebiger Text), ist der Gottesdienst zu Ende. Alles danach ist Anhang.
    Steht im Anhang eine Zeile, die wie ein frueherer Punkt heisst ("Eingangsgebet"), kommt
    der Text danach zu diesem Punkt; sonst zum Stopper-Punkt.
  - Fliesstext: ganze Saetze (viele Woerter, Satzzeichen, klein angefangen) -> Text zum
    Punkt davor.
  - Eingerueckt (Ebene > 0): Notiz zum Punkt davor - ausser sie sieht selbst wie ein
    Programmpunkt aus (Liednummer, Stichwort wie "Lesung") oder steht unter Abendmahl
    (dort wird jede Zeile ein Punkt).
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


def sieht_wie_punkt_aus(text: str) -> bool:
    t = text.strip()
    w = len(t.split())
    if LIEDNR_RE.search(t):
        return w <= 14
    return w <= 8 and any(x in _n(t) for x in PROGRAMM_WOERTER)


def ist_fliesstext(text: str) -> bool:
    """Ausformulierter Text statt Programmpunkt."""
    t = text.strip()
    w = len(t.split())
    if w <= 14 and LIEDZEILE_RE.search(t):
        return False
    if sieht_wie_punkt_aus(t) and not (w >= 6 and re.search(r"[.!?;]\s*$", t)):
        return False
    if w >= 11:
        return True
    if w >= 5 and (re.search(r"[.!?;,:]\s*$", t) or re.search(r"[.!?]\s+\S", t)):
        return True
    if w >= 4 and t[:1].islower():
        return True
    return False


def ordnen(eintraege: list[dict], ende_muster: list[str] | None = None) -> tuple[list[str], dict[int, list[str]]]:
    """eintraege: [{"text", "ebene"}], erster = Ueberschrift.
    -> (Zeilen: Ueberschrift + Punkte, {Index in Zeilen: Textzeilen dazu})."""
    muster = ENDE_MUSTER if ende_muster is None else ende_muster
    if not eintraege:
        return [], {}
    zeilen = [eintraege[0]["text"]]
    text: dict[int, list[str]] = {}
    zu_ende = False          # Stopper erreicht
    ziel: int | None = None  # wohin der Text gerade gehoert (Index in zeilen)
    im_abendmahl = False

    def anhaengen(i: int | None, t: str) -> None:
        if i is None or i == 0:  # vor dem ersten Punkt: dann eben ein Punkt
            zeilen.append(t)
            return
        text.setdefault(i, []).append(t)

    for e in eintraege[1:]:
        t, ebene = e["text"].strip(), int(e.get("ebene", 0) or 0)
        if not t:
            continue
        if zu_ende:
            frueher = next((i for i in range(len(zeilen) - 1, 0, -1)
                            if normalisiere(zeilen[i]).startswith(normalisiere(t)) and len(normalisiere(t)) >= 4), None)
            if frueher is not None and not ist_fliesstext(t):
                ziel = frueher           # Ueberschrift im Anhang: "Eingangsgebet" -> Text dorthin
                continue
            anhaengen(ziel, t)
            continue
        if ebene > 0 and not im_abendmahl and not sieht_wie_punkt_aus(t) and len(zeilen) > 1:
            anhaengen(len(zeilen) - 1, t)
            continue
        if ist_fliesstext(t) and len(zeilen) > 1:
            anhaengen(len(zeilen) - 1, t)
            continue
        zeilen.append(t)
        if ebene == 0:
            im_abendmahl = any(w in _n(t) for w in ABENDMAHL_WOERTER)
        if any(passt(t, m) for m in muster):
            zu_ende, ziel = True, len(zeilen) - 1
    return zeilen, text
