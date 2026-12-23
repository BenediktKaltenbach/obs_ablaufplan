"""regie.ico aus dem App-Logo zeichnen (Kreuzkirche mit Schallwellen, wie app-symbol.svg).

Nur zum Neubauen nach einer Logo-Aenderung:  .venv\\Scripts\\python.exe symbol_bauen.py
Das Ergebnis (regie.ico) liegt im Repo; zur Laufzeit wird nichts gezeichnet.
"""
from pathlib import Path

from PIL import Image, ImageDraw

HG, HELL, HELM, GOLD, DUNKEL = "#1D2430", "#F2C649", "#C8693C", "#E8B84A", "#1D2430"
GROESSEN = (16, 20, 24, 32, 40, 48, 64, 256)


def zeichnen(s: int = 4) -> Image.Image:
    """Logo auf 512*s Pixeln (Koordinaten wie im SVG, 512er Raster)."""
    bild = Image.new("RGBA", (512 * s, 512 * s), (0, 0, 0, 0))
    d = ImageDraw.Draw(bild)
    r = lambda x0, y0, x1, y1, f: d.rectangle([x0 * s, y0 * s, x1 * s, y1 * s], fill=f)
    p = lambda pkt, f: d.polygon([(x * s, y * s) for x, y in pkt], fill=f)
    k = lambda cx, cy, rad, f: d.ellipse([(cx - rad) * s, (cy - rad) * s, (cx + rad) * s, (cy + rad) * s], fill=f)
    d.rounded_rectangle([0, 0, 512 * s - 1, 512 * s - 1], radius=96 * s, fill=HG)
    r(290, 324, 440, 432, HELL)                                         # Kirchenschiff
    p([(284, 330), (302, 266), (424, 266), (450, 330)], HELM)           # Dach
    p([(150, 432), (150, 378), (180, 356), (206, 378), (206, 432)], HELL)  # Vorbau
    r(198, 198, 290, 432, HELL)                                         # Turm
    p([(186, 204), (244, 64), (302, 204)], HELM)                        # Helm
    r(239, 26, 249, 68, HELL); r(229, 38, 259, 47, HELL)                # Kreuz
    k(244, 244, 12, DUNKEL); r(232, 244, 256, 268, DUNKEL)              # Schallfenster
    k(244, 306, 20, DUNKEL); r(242, 293, 246, 307, HELL)                # Uhr
    r(238, 350, 250, 372, DUNKEL)                                       # Turmfenster
    k(180, 404, 8, DUNKEL); r(172, 404, 188, 432, DUNKEL)               # Tuer
    for x in (318, 362, 406):                                           # Rundbogenfenster
        k(x + 10, 360, 10, DUNKEL); r(x, 360, x + 20, 402, DUNKEL)
    for rad, deckung in ((66, 255), (98, 191), (130, 128)):             # Schallwellen links
        gold = Image.new("RGBA", bild.size, (0, 0, 0, 0))
        ImageDraw.Draw(gold).arc([(244 - rad) * s, (256 - rad) * s, (244 + rad) * s, (256 + rad) * s],
                                 150, 210, fill=GOLD, width=14 * s)
        gold.putalpha(gold.getchannel("A").point(lambda a: a * deckung // 255))
        bild = Image.alpha_composite(bild, gold)
    return bild


def main() -> None:
    gross = zeichnen()
    ziel = Path(__file__).with_name("regie.ico")
    gross.resize((256, 256), Image.LANCZOS).save(ziel, sizes=[(g, g) for g in GROESSEN])
    print(f"geschrieben: {ziel}")


if __name__ == "__main__":
    main()
