"""Gedruckten Gottesdienstablauf scannen (Foto vom Handy) -> Zeilen fuer das Ablauf-Dock.

Texterkennung mit der Windows-OCR (wie der Liedfilter, lokal, kein Internet). Die Woerter
werden nach ihrer Lage zu Zeilen zusammengesetzt: Eine Tabelle "10:00 | Glocken | Kuester"
ergibt eine Zeile, auch wenn die OCR die Spalten getrennt liefert. Das Ergebnis wird im Dock
angezeigt und kann vor dem Laden korrigiert werden - Handschrift erkennt die Windows-OCR kaum.
"""

from __future__ import annotations

import io
import logging
import re
import statistics
import threading
import time
from pathlib import Path

from PIL import Image, ImageOps

log = logging.getLogger("liedfilter")

_SPERRE = threading.Lock()
_ocr = None
MAX_BYTES = 25 * 1024 * 1024


def _engine():
    global _ocr
    if _ocr is None:
        from ocr import Texterkennung
        _ocr = Texterkennung()  # eigene Instanz (eigene Ereignisschleife) - nicht die des Liedfilters
    return _ocr


def bild_vorbereiten(daten: bytes, max_seite: int) -> Image.Image:
    bild = Image.open(io.BytesIO(daten))
    bild = ImageOps.exif_transpose(bild)  # Handyfotos: Drehung aus den EXIF-Daten
    bild = ImageOps.autocontrast(bild.convert("L"), cutoff=1)
    groesste = max(bild.size)
    if groesste > max_seite:
        f = max_seite / groesste
        bild = bild.resize((max(1, int(bild.width * f)), max(1, int(bild.height * f))), Image.LANCZOS)
    return bild


def gerade_ruecken(zeilen_ocr: list[list[tuple]]) -> list[tuple]:
    """Schraeg fotografiert: Die Neigung steckt in den OCR-Zeilen (Woerter einer Zeile liegen auf
    einer schiefen Geraden). Mittlere Neigung herausrechnen, damit die Spalten einer Tabelle
    wieder auf gleicher Hoehe liegen. -> alle Woerter mit korrigiertem y."""
    neigungen = []
    for ws in zeilen_ocr:
        if len(ws) >= 2:
            (x1, y1, b1, h1, _), (x2, y2, b2, h2, _) = ws[0], ws[-1]
            dx = (x2 + b2 / 2) - (x1 + b1 / 2)
            if dx > 4 * max(h1, h2):
                neigungen.append(((y2 + h2 / 2) - (y1 + h1 / 2)) / dx)
    s = statistics.median(neigungen) if neigungen else 0.0
    if abs(s) > 0.1:  # mehr als ~6 Grad: lieber nicht raten
        s = 0.0
    return [(x, y - s * (x + b / 2), b, h, text) for ws in zeilen_ocr for x, y, b, h, text in ws]


def zeilen_aus_woertern(woerter: list[tuple[float, float, float, float, str]]) -> list[str]:
    """woerter: (x, y, breite, hoehe, text) -> Textzeilen von oben nach unten. Woerter, deren
    Mitte etwa auf gleicher Hoehe liegt, gehoeren zu einer Zeile; links nach rechts sortiert."""
    if not woerter:
        return []
    h = statistics.median(w[3] for w in woerter) or 1
    reihen: list[list[tuple]] = []
    for w in sorted(woerter, key=lambda w: w[1] + w[3] / 2):
        mitte = w[1] + w[3] / 2
        if reihen and abs(mitte - statistics.mean(w[5] for w in reihen[-1])) < 0.6 * h:
            reihen[-1].append((*w, mitte))
        else:
            reihen.append([(*w, mitte)])
    zeilen = []
    for r in reihen:
        r.sort(key=lambda w: w[0])
        teile, rechts = [], None
        for x, _, b, hw, text, _m in r:
            if rechts is not None and x - rechts > 2.5 * h:
                teile.append("–")  # grosse Luecke: andere Spalte
            teile.append(text)
            rechts = x + b
        zeilen.append(" ".join(teile))
    return zeilen


ZEIT_VORN_RE = re.compile(r"^(?:ca\.?\s*)?\d{1,2}\s*[:.]\s*\d{2}\s*(?:uhr)?\s*(?:[–\-|]\s*)?", re.I)


def _ocr_fehler(z: str) -> str:
    """Typische Lesefehler der OCR auf Fotos."""
    z = re.sub(r"(\b\d{1,2})\s*[•·]\s*[.:]?\s*(\d{2}\b)", r"\1:\2", z)    # "17•.00" -> "17:00"
    z = re.sub(r"(\b\d{1,2})\s*[•·]\s*\.?\s*([O0o]{2}\b)", r"\1:00", z)    # "17•.OO" -> "17:00"
    z = re.sub(r"(^|\s)0(?= [a-zäöüß])", r"\1O", z)                        # "0 du fröhliche" -> "O du"
    return z


def aufraeumen(zeilen: list[str]) -> list[str]:
    """Leere Zeilen, Seitenzahlen und Kruemel weg, Spaltentrenner am Rand weg. Ab der zweiten
    Zeile (die erste ist die Ueberschrift mit Datum/Uhrzeit) faellt eine Uhrzeit vorn weg:
    Tabellen "17:05 | Lied 46 | Orgel" sollen "Lied 46 – Orgel" werden."""
    erg = []
    for z in zeilen:
        z = _ocr_fehler(re.sub(r"\s+", " ", z)).strip(" –-|·•")
        if erg:
            z = ZEIT_VORN_RE.sub("", z).strip(" –-|·•")
        if len(re.sub(r"[^A-Za-zÄÖÜäöüß0-9]", "", z)) < 2 or re.fullmatch(r"(seite\s*)?\d{1,2}(\s*/\s*\d{1,2})?", z, re.I):
            continue
        if erg and not re.search(r"[A-Za-zÄÖÜäöüß]{2}", z):  # nur Zahlen/Zeichen (Uhrzeit-Spalte allein)
            continue
        erg.append(z)
    return erg


SCAN_ORDNER = Path(__file__).with_name("scans")
SCANS_BEHALTEN = 10


def merken(daten: bytes) -> None:
    """Die letzten Fotos aufheben (nur auf diesem Rechner, nicht im Git), damit sich ein
    schlechter Scan hinterher nachvollziehen laesst."""
    try:
        SCAN_ORDNER.mkdir(exist_ok=True)
        endung = ".png" if daten[:4] == b"\x89PNG" else ".jpg"
        (SCAN_ORDNER / (time.strftime("scan_%Y%m%d_%H%M%S") + endung)).write_bytes(daten)
        for alt in sorted(SCAN_ORDNER.glob("scan_*"))[:-SCANS_BEHALTEN]:
            alt.unlink()
    except OSError as fehler:
        log.debug("Scan nicht gemerkt: %s", fehler)


def erkennen(daten: bytes) -> list[str]:
    """Foto (JPEG/PNG, auch gedreht) -> Zeilen. Wirft ValueError bei unlesbarem Bild."""
    if len(daten) > MAX_BYTES:
        raise ValueError("Bild zu groß")
    merken(daten)
    with _SPERRE:
        o = _engine()
        try:
            max_seite = int(o.engine.max_image_dimension) or 2600
        except Exception:
            max_seite = 2600
        try:
            bild = bild_vorbereiten(daten, max_seite)
        except Exception as fehler:
            raise ValueError(f"Bild nicht lesbar ({fehler.__class__.__name__})") from fehler
        ergebnis = o.erkenne_ergebnis(bild)
    zeilen_ocr = [[(w.bounding_rect.x, w.bounding_rect.y, w.bounding_rect.width, w.bounding_rect.height, w.text)
                   for w in zeile.words] for zeile in ergebnis.lines]
    zeilen = aufraeumen(zeilen_aus_woertern(gerade_ruecken(zeilen_ocr)))
    log.info("SCAN: %d Zeilen erkannt (%dx%d)", len(zeilen), bild.width, bild.height)
    return zeilen
