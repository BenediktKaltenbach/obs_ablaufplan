"""Rendert Liedfolien so aehnlich wie SongBeamer (fuer Tests ohne SongBeamer/NDI)."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

SCHRIFT = "C:/Windows/Fonts/arial.ttf"
HINTERGRUND_ORDNER = Path(__file__).resolve().parent.parent / "Hintergrund"


def hintergruende() -> list[Path]:
    return sorted(p for p in HINTERGRUND_ORDNER.iterdir()
                  if p.suffix.lower() in (".jpg", ".jpeg", ".png"))


def helligkeit(hintergrund: Path) -> float:
    return sum(Image.open(hintergrund).convert("L").resize((64, 36)).getdata()) / (64 * 36)


def rendere_folie(text: str, hintergrund: Path | None = None, groesse=(1920, 1080),
                  schriftgroesse=64, fusszeile: str = "", farbe: str = "weiss") -> Image.Image:
    # weiss: weisse Schrift mit schwarzem Rand; schwarz: schwarze Schrift ohne Rand
    fuellung, rand, randbreite = ("white", "black", 3) if farbe == "weiss" else ("black", None, 0)
    if hintergrund is not None:
        bild = ImageOps.fit(Image.open(hintergrund).convert("RGB"), groesse)
    else:
        bild = Image.new("RGB", groesse, (0, 0, 0))
    zeichnen = ImageDraw.Draw(bild)
    zeilen = text.splitlines()
    schrift = ImageFont.truetype(SCHRIFT, schriftgroesse)
    # Schrift verkleinern, bis jede Zeile passt
    while schriftgroesse > 20 and max(zeichnen.textlength(z, font=schrift) for z in zeilen) > groesse[0] * 0.9:
        schriftgroesse -= 4
        schrift = ImageFont.truetype(SCHRIFT, schriftgroesse)
    zeilenhoehe = int(schriftgroesse * 1.3)
    y = (groesse[1] - zeilenhoehe * len(zeilen)) // 2
    for z in zeilen:
        breite = zeichnen.textlength(z, font=schrift)
        zeichnen.text(((groesse[0] - breite) / 2, y), z, font=schrift, fill=fuellung,
                      stroke_width=randbreite, stroke_fill=rand)
        y += zeilenhoehe
    if fusszeile:
        klein = ImageFont.truetype(SCHRIFT, 28)
        zeichnen.text((40, groesse[1] - 60), fusszeile, font=klein, fill="white",
                      stroke_width=2, stroke_fill="black")
    return bild
