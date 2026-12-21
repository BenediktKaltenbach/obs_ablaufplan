"""Test: gedruckten Ablauf scannen (scan.py) - mit einem gezeichneten "Foto" und echter Windows-OCR.

    .venv\\Scripts\\python.exe test_scan.py
"""

from __future__ import annotations

import io
import json
import socket
import sys
import tempfile
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))

import ablauf as ab  # noqa: E402
import panel as pn  # noqa: E402
import scan  # noqa: E402

scan.SCAN_ORDNER = Path(tempfile.mkdtemp())  # Test-Fotos nicht in scans\ ablegen

FEHLER = 0


def pruefe(ok: bool, text: str) -> None:
    global FEHLER
    print(f"  {'ok    ' if ok else 'FEHLER'} {text}")
    if not ok:
        FEHLER += 1


ZEILEN = [("", "Gottesdienst am 4. Advent, 21.12.2026, 10:00 Uhr", ""),
          ("10:00", "Glocken", "Küster"),
          ("10:02", "Orgelvorspiel", "Organistin"),
          ("10:05", "Begrüßung und Abkündigungen", "Pfarrerin"),
          ("10:10", "Eingangslied EG 1, 1-3", "Gemeinde"),
          ("10:20", "Predigt", "Pfarrerin"),
          ("10:40", "Segen", "")]


def foto() -> bytes:
    """Ablauf als Tabelle auf "Papier", leicht schraeg und unscharf, hochkant gespeichert mit
    EXIF-Drehung (wie ein Handyfoto)."""
    schrift = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 34)
    fett = ImageFont.truetype("C:/Windows/Fonts/arialbd.ttf", 38)
    bild = Image.new("L", (1700, 1100), 238)
    d = ImageDraw.Draw(bild)
    y = 80
    for zeit, punkt, wer in ZEILEN:
        if not zeit:
            d.text((90, y), punkt, font=fett, fill=20)
            y += 110
            continue
        d.text((90, y), zeit, font=schrift, fill=25)
        d.text((330, y), punkt, font=schrift, fill=25)
        d.text((1250, y), wer, font=schrift, fill=25)
        y += 80
    bild = bild.rotate(1.2, expand=True, fillcolor=120).filter(ImageFilter.GaussianBlur(0.8))
    bild = bild.rotate(90, expand=True)  # gespeichert hochkant ...
    exif = Image.Exif()
    exif[0x0112] = 6  # ... mit "um 90 Grad drehen" in den EXIF-Daten
    puffer = io.BytesIO()
    bild.convert("RGB").save(puffer, "JPEG", quality=85, exif=exif)
    return puffer.getvalue()


def main() -> int:
    print("1) Zeilen aus Woertern")
    w = [(330, 100, 120, 30, "Glocken"), (90, 104, 80, 30, "10:00"), (1250, 98, 90, 30, "Küster"),
         (90, 180, 80, 30, "10:02"), (330, 182, 200, 30, "Orgelvorspiel")]
    pruefe(scan.zeilen_aus_woertern(w) == ["10:00 – Glocken – Küster", "10:02 – Orgelvorspiel"],
           "Spalten einer Zeile zusammen, grosse Luecke als –")
    pruefe(scan.aufraeumen(["  ", "Seite 2", "- 3 -", "Predigt –"]) == ["Predigt"], "Seitenzahl und Kruemel weg")
    z = scan.aufraeumen(["GD 24.12. 17:00 Uhr", "17•.00 – Orgelvorspiel", "17:02 – Begrüßung – Orgel", "17:30",
                         "Lied 44, 1-3 0 du fröhliche", "ca. 17.45 Uhr Segen"])
    pruefe(z == ["GD 24.12. 17:00 Uhr", "Orgelvorspiel", "Begrüßung – Orgel", "Lied 44, 1-3 O du fröhliche", "Segen"],
           f"Tabelle: Uhrzeit vorn weg, Überschrift behält sie, '0 du' -> 'O du' {z}")

    print("2) Foto mit echter Windows-OCR")
    zeilen = scan.erkennen(foto())
    print("       " + "\n       ".join(zeilen))
    text = "\n".join(zeilen)
    for wort in ("4. Advent", "Glocken", "Orgelvorspiel", "Begrüßung", "Eingangslied EG 1", "Predigt", "Segen"):
        pruefe(wort in text, f"erkannt: {wort}")
    glocken = next((z for z in zeilen if "Glocken" in z), "")
    pruefe(glocken == "Glocken – Küster", f"Tabellenzeile bleibt zusammen, Uhrzeit vorn weg: {glocken!r}")
    pruefe(len(zeilen) == len(ZEILEN), f"{len(zeilen)} Zeilen (erwartet {len(ZEILEN)})")
    try:
        scan.erkennen(b"kein Bild")
        pruefe(False, "kaputtes Bild meldet Fehler")
    except ValueError as fehler:
        pruefe("nicht lesbar" in str(fehler), "kaputtes Bild: verstaendliche Meldung")

    print("3) Ueber das Bedienfeld (HTTP) scannen und als Ablauf laden")
    with tempfile.TemporaryDirectory() as tmp_:
        tmp = Path(tmp_)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        p = pn.starte_panel(port)
        a = ab.Ablauf(tmp, tmp / "stand.json", {})
        p.ablauf = a
        try:
            r = urllib.request.Request(f"http://127.0.0.1:{port}/ablauf/scan", data=foto(),
                                       headers={"X-Liedfilter": "1", "Content-Type": "image/jpeg"})
            d = json.loads(urllib.request.urlopen(r, timeout=30).read())
            pruefe(len(d.get("zeilen", [])) >= 6, f"Antwort mit Zeilen ({len(d.get('zeilen', []))})")
            ohne = urllib.request.Request(f"http://127.0.0.1:{port}/ablauf/scan", data=b"x")
            try:
                urllib.request.urlopen(ohne, timeout=5)
                pruefe(False, "ohne Kopfzeile abgewiesen")
            except urllib.error.HTTPError as e:
                pruefe(e.code == 403, "ohne Kopfzeile abgewiesen (403)")
            text = "\n".join(d["zeilen"])
            r = urllib.request.Request(f"http://127.0.0.1:{port}/befehl",
                                       data=json.dumps({"aktion": "ablauf_text_laden", "text": text}).encode(),
                                       headers={"X-Liedfilter": "1", "Content-Type": "application/json"})
            urllib.request.urlopen(r, timeout=5).read()
            texte = [q["text"] for q in a.punkte]
            pruefe(a.datei.startswith("Scan ") and a.startzeit == "10:00" and a.datum == "2026-12-21",
                   f"geladen: {a.datei}, Beginn {a.startzeit}, {a.datum}")
            pruefe(any("Predigt" in t for t in texte) and len(texte) >= 6, f"{len(texte)} Punkte")
            pruefe(any(q["kategorie"] == "predigt" for q in a.punkte), "Kategorien wie bei einer Datei erkannt")
            pruefe((a.listen_ordner / (a.datei + ".json")).is_file(), "als gespeicherte Liste im Laden-Menü")
        finally:
            p.server.shutdown()

    print()
    print("Alles in Ordnung" if FEHLER == 0 else f"{FEHLER} FEHLER")
    return 1 if FEHLER else 0


if __name__ == "__main__":
    sys.exit(main())
