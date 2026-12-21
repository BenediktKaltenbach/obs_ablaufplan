"""Stream-Deck-Plugin "Regie-Plugin" bauen: Bilder zeichnen und das Installationspaket
de.liedfilter.streamDeckPlugin packen (Doppelklick darauf installiert es in der
Stream-Deck-Software).

Aufruf:  .venv\\Scripts\\python.exe streamdeck\\paket_bauen.py
"""
from __future__ import annotations

import zipfile
from pathlib import Path

from PIL import Image, ImageDraw

HIER = Path(__file__).resolve().parent
PLUGIN = HIER / "de.liedfilter.sdPlugin"
BILDER = PLUGIN / "imgs"
PAKET = HIER / "de.liedfilter.streamDeckPlugin"

BLAU, BLAU_DUNKEL, GRAU_DUNKEL, WEISS = (74, 143, 224), (29, 49, 80), (49, 52, 62), (232, 233, 238)
GRUEN, GRUEN_DUNKEL = (47, 158, 85), (23, 58, 37)


def speichern(name: str, groesse: int, zeichnen) -> None:
    """name.png in Normal- und @2x-Groesse."""
    for faktor, endung in ((1, ""), (2, "@2x")):
        s = groesse * faktor
        bild = Image.new("RGBA", (s, s), (0, 0, 0, 0))
        zeichnen(ImageDraw.Draw(bild), s)
        bild.save(BILDER / f"{name}{endung}.png")


def dreieck(d, s, farbe, x0=0.30, x1=0.74):
    d.polygon([(s * x0, s * 0.22), (s * x1, s * 0.5), (s * x0, s * 0.78)], fill=farbe)


def taste(hintergrund, rand):
    def zeichnen(d, s):
        d.rounded_rectangle([0, 0, s - 1, s - 1], radius=s * 0.12, fill=hintergrund)
        d.rounded_rectangle([s * 0.04, s * 0.04, s * 0.96, s * 0.96], radius=s * 0.1,
                            outline=rand, width=max(2, s // 30))
    return zeichnen


def main() -> None:
    BILDER.mkdir(parents=True, exist_ok=True)
    # Tastenbilder (der Text kommt vom Plugin darueber)
    speichern("taste_weiter", 72, taste(BLAU_DUNKEL, BLAU))
    speichern("taste_grau", 72, taste(GRAU_DUNKEL, (90, 94, 108)))
    speichern("taste_an", 72, taste(GRUEN_DUNKEL, GRUEN))       # Schalter an
    speichern("taste_aus", 72, taste(GRAU_DUNKEL, (70, 73, 84)))  # Schalter aus
    # Symbole in der Aktionsliste (weiss auf transparent)
    speichern("aktion_weiter", 20, lambda d, s: dreieck(d, s, WEISS))
    speichern("aktion_zurueck", 20, lambda d, s: d.polygon(
        [(s * 0.70, s * 0.22), (s * 0.26, s * 0.5), (s * 0.70, s * 0.78)], fill=WEISS))
    speichern("aktion_punkt", 20, lambda d, s: (dreieck(d, s, WEISS, 0.18, 0.62),
                                                d.rectangle([s * 0.66, s * 0.22, s * 0.80, s * 0.78], fill=WEISS)))
    speichern("aktion_schalter", 20, lambda d, s: (   # kleiner Kippschalter
        d.rounded_rectangle([s * 0.08, s * 0.28, s * 0.92, s * 0.72], radius=s * 0.22, outline=WEISS, width=max(1, s // 12)),
        d.ellipse([s * 0.52, s * 0.34, s * 0.84, s * 0.66], fill=WEISS)))
    speichern("kategorie", 28, lambda d, s: dreieck(d, s, WEISS))
    speichern("plugin", 256, lambda d, s: (d.rounded_rectangle([0, 0, s - 1, s - 1], radius=s * 0.16, fill=BLAU_DUNKEL),
                                           dreieck(d, s, BLAU, 0.34, 0.72)))
    # Paket: ZIP mit dem Ordner de.liedfilter.sdPlugin an der Wurzel
    PAKET.unlink(missing_ok=True)
    with zipfile.ZipFile(PAKET, "w", zipfile.ZIP_DEFLATED) as z:
        for datei in sorted(PLUGIN.rglob("*")):
            if datei.is_file():
                z.write(datei, datei.relative_to(HIER).as_posix())
    print(f"Paket gebaut: {PAKET} ({PAKET.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
