"""Zeilenumbrueche in SongBeamer-Liedern (.sng) vorschlagen – Prototyp, schreibt nichts.

SongBeamer steht meist auf Autoscale (Schriftgroesse 0): Die Schrift wird so gross, dass die
laengste Zeile in die Breite und alle Zeilen in die Hoehe passen. Eine einzige lange Zeile
macht also die ganze Folie klein. Dieses Werkzeug sucht je Folie die Umbrueche, die
  * semantisch passen: an Versende/Reim, nach Satzzeichen, vor "und/doch/denn ...",
    nie nach Artikel, Pronomen oder Praeposition, und
  * dabei die groesste Schrift ergeben (gemessen mit der echten Schrift, nicht in Zeichen).
Vorhandene Zeilenumbrueche bleiben immer (das sind meist Versenden). Wird eine Folie zu voll,
wird sie geteilt – bevorzugt an einem Satzende.

    .venv\\Scripts\\python.exe umbruch.py                    die 20 am schlechtesten umbrochenen Lieder
    .venv\\Scripts\\python.exe umbruch.py --anzahl 50
    .venv\\Scripts\\python.exe umbruch.py --lied "Name"      bestimmte Lieder (Teil des Dateinamens)

Ergebnis: umbruch_vorschau.html (vorher/nachher, wie auf dem Beamer).
Uebersprungen werden Lieder mit Akkorden (#Chords haengt an Zeilen) und mehrsprachige.
"""

from __future__ import annotations

import argparse
import html
import re
import sys
from functools import lru_cache
from pathlib import Path

from PIL import ImageFont

HIER = Path(__file__).resolve().parent.parent  # Daten (whitelist.csv, sng_sicherung ...) im Plugin-Ordner
sys.path.insert(0, str(HIER))
import sbplan  # noqa: E402
from marker_setzen import AUSLASSEN, lesen  # noqa: E402

# Beamer-Modell (relativ; genaue Raender sind fuer den Vergleich nicht wichtig)
BREITE, HOEHE = 1920 * 0.90, 1080 * 0.86
ZEILENHOEHE = 1.18          # Zeilenabstand in Schriftgroessen
MIN_SCHRIFT = 62            # darunter wird die Folie geteilt (px bei 1080p)
MAX_ZEILEN = 12             # mehr Zeilen -> Folie teilen (sonst nur, wenn die Schrift zu klein wird; Nutzer 21.12.2026)
GENUG_SCHRIFT = 100          # groesser bringt nichts mehr: keine weiteren Umbrueche nur fuer die Groesse
ZIEL_SCHRIFT = 80           # so gross wird zu voller Text beim Verteilen gesetzt
GEWICHT = 2.5               # px Schrift, die ein Strafpunkt "kostet"
SCHRIFTEN = {"arial": "arialbd.ttf", "comic sans ms": "comicbd.ttf", "tahoma": "tahomabd.ttf"}

NIE_DANACH = set("""der die das den dem des ein eine einer einem einen eines kein keine
ich du er sie es wir ihr mein dein sein unser euer meine deine seine unsre unsere eure
in im an am auf mit zu zum zur von vom für bei beim aus nach vor über unter durch um ohne gegen
bis seit hinter neben zwischen so wie als und oder sehr ganz gar nur noch schon all alle
the a an my your his our their of to in on at for with by from and or""".split())
GUT_DAVOR = set("""und oder doch aber denn wenn als wie dass daß weil bis da damit ob
sondern wo was wer der die das dann drum darum so and but for when that who""".split())


@lru_cache(maxsize=8)
def _schrift(name: str) -> ImageFont.FreeTypeFont:
    datei = SCHRIFTEN.get(name.casefold(), "arialbd.ttf")
    try:
        return ImageFont.truetype(datei, 100)
    except OSError:
        return ImageFont.truetype("arialbd.ttf", 100)


@lru_cache(maxsize=200_000)
def breite(text: str, schrift: str = "arial") -> float:
    """Breite in Schriftgroessen (em)."""
    return _schrift(schrift).getlength(text) / 100.0


def schriftgroesse(zeilen: list[str], schrift: str = "arial") -> float:
    if not zeilen:
        return 999.0
    w = max(breite(z, schrift) for z in zeilen) or 0.01
    return min(BREITE / w, HOEHE / (len(zeilen) * ZEILENHOEHE), 140.0)


def _endung(wort: str) -> str:
    w = re.sub(r"[^a-zäöüß]", "", wort.casefold())
    m = re.search(r"[aeiouyäöü]+[^aeiouyäöü]*$", w)
    return m.group(0) if m and len(w) > 2 else ""


def reim_endungen(zeilen: list[str]) -> set[str]:
    """Endungen, die in der Folie mindestens zweimal vor Satzzeichen oder am Zeilenende stehen –
    dort enden vermutlich Verszeilen ("schwinden, ... finden,")."""
    zaehler: dict[str, int] = {}
    for z in zeilen:
        w = z.split()
        for i, x in enumerate(w):
            if i == len(w) - 1 or re.search(r"[,.;:!?]$", x):
                e = _endung(x)
                if len(e) >= 2:
                    zaehler[e] = zaehler.get(e, 0) + 1
    return {e for e, n in zaehler.items() if n >= 2}


def strafe(woerter: list[str], i: int, reime: set[str]) -> float:
    """Strafpunkte fuer einen Umbruch nach woerter[i]."""
    w, n = woerter[i], woerter[i + 1]
    roh = re.sub(r"[^\wäöüß]", "", w.casefold())
    if roh in NIE_DANACH and not re.search(r"[,.;:!?]$", w):
        return 14.0
    if re.search(r"[.!?;:]['\"»«“”)]*$", w):
        p = 0.0
    elif re.search(r"[,–—-]['\"»«“”)]*$", w):
        p = 0.6
    elif re.sub(r"[^\wäöüß]", "", n.casefold()) in GUT_DAVOR:
        p = 1.6
    else:
        p = 6.0  # mitten im Satz ohne Satzzeichen
    if _endung(w) and _endung(w) in reime:
        p -= 1.2  # Reim: wahrscheinlich ein Versende
    if n[:1] in "(\"„»" or w.endswith("("):
        p += 0.5
    return max(p, 0.0)


def _zeile_teilen(zeile: str, grenze: float, schrift: str, reime: set[str]) -> tuple[list[str], float] | None:
    """Eine Zeile in moeglichst wenige, gut gesetzte Teile <= grenze (em). None = geht nicht."""
    woerter = zeile.split()
    if breite(zeile, schrift) <= grenze or len(woerter) < 2:
        return ([zeile], 0.0) if breite(zeile, schrift) <= grenze else None
    n = len(woerter)
    unendlich = (10**9, 10**9.0)
    best: list[tuple[int, float]] = [unendlich] * (n + 1)  # (teile, strafe) bis Wort j (exkl.)
    zurueck = [0] * (n + 1)
    best[0] = (0, 0.0)
    for j in range(1, n + 1):
        for i in range(j - 1, -1, -1):
            stueck = " ".join(woerter[i:j])
            if breite(stueck, schrift) > grenze:
                break
            if best[i][0] >= 10**9:
                continue
            p = best[i][1] + (strafe(woerter, i - 1, reime) if i > 0 else 0.0)
            stueck_w = woerter[i:j]
            for k, w in enumerate(stueck_w[:-1]):
                if re.search(r"[.;!?:]['\"»«“”)]*$", w):
                    # Satzende mitten in der Zeile: schlecht, wenn davor oder danach nur ein, zwei
                    # Woerter stehen ("Leben. Vor Dir ...", "vergeben; es ist")
                    p += 6.0 if k <= 1 or len(stueck_w) - k - 1 <= 2 else 1.0
                elif w.endswith(",") and k <= 1 and i > 0:
                    p += 2.0  # Zeile beginnt mit dem Rest des vorigen Satzteils ("und Gunst, ...")
                elif w.endswith(",") and 0 < len(stueck_w) - k - 1 <= 2 and j < n:
                    p += 2.0  # Komma, danach nur ein, zwei Woerter und die Zeile bricht weiter um
            if j - i <= 2 and n > 3:
                p += 3.0 if j - i == 1 else 2.0  # Rest aus ein, zwei Woertern allein in der Zeile
            elif breite(stueck, schrift) < grenze * 0.35:
                p += 1.5
            kand = (best[i][0] + 1, p)
            if kand[1] + 3 * kand[0] < best[j][1] + 3 * best[j][0]:
                best[j], zurueck[j] = kand, i
    if best[n][0] >= 10**9:
        return None
    teile, j = [], n
    while j > 0:
        i = zurueck[j]
        teile.append(" ".join(woerter[i:j]))
        j = i
    teile = teile[::-1]
    if len(teile) == 2:  # eine Zeile in zwei: lieber ausgewogen ("Land / kann ploetzlich" statt "kann / ploetzlich")
        a_, b_ = breite(teile[0], schrift), breite(teile[1], schrift)
        return teile, best[n][1] + 2.5 * (1 - min(a_, b_) / max(a_, b_))
    return teile, best[n][1]


def folie_setzen(zeilen: list[str], schrift: str = "arial") -> tuple[list[str], float]:
    """Beste Umbrueche fuer eine Folie (vorhandene Zeilenumbrueche bleiben)."""
    zeilen = [z.strip() for z in zeilen if z.strip()]
    if not zeilen:
        return zeilen, 0.0
    reime = reim_endungen(zeilen)
    jetzt = schriftgroesse(zeilen, schrift)
    bestes = (jetzt, zeilen, 0.0)
    max_w = max(breite(z, schrift) for z in zeilen)
    # Breiten-Stufen in festen Schritten (em): von der Breite fuer GENUG_SCHRIFT bis zur laengsten Zeile
    unten = max(max(breite(w, schrift) for z in zeilen for w in z.split()), BREITE / (GENUG_SCHRIFT * 1.4))
    grenzen, g = [], unten
    while g < max_w:
        grenzen.append(round(g, 3))
        g *= 1.06
    for g in reversed(grenzen):  # breit zuerst: bei Gleichstand gewinnt die Fassung mit weniger Umbruechen
        neu, p = [], 0.0
        for z in zeilen:
            r = _zeile_teilen(z, g, schrift, reime)
            if r is None:
                break
            neu += r[0]
            p += r[1]
        else:
            s = schriftgroesse(neu, schrift)
            wert = min(s, GENUG_SCHRIFT) - GEWICHT * p
            if wert > min(bestes[0], GENUG_SCHRIFT) - GEWICHT * bestes[2] + 1.0:
                bestes = (s, neu, p)
    return bestes[1], bestes[0]


def _teilen(zeilen: list[str]) -> int:
    """Wo eine volle Folie teilen? Index der ersten Zeile der zweiten Haelfte."""
    n = len(zeilen)
    best, wo = 10**9, n // 2
    for k in range(max(1, n // 2 - 2), min(n, n // 2 + 3)):
        p = abs(k - n / 2) * 1.5
        if not re.search(r"[.!?;:]['\"»«“”)]*$", zeilen[k - 1]):
            p += 3 if zeilen[k - 1].rstrip().endswith(",") else 6
        if p < best:
            best, wo = p, k
    return wo


def _gruppieren(zeilen: list[str], schrift: str) -> list[tuple[list[str], float]]:
    s = schriftgroesse(zeilen, schrift)
    if (s >= MIN_SCHRIFT and len(zeilen) <= MAX_ZEILEN) or len(zeilen) < 2:
        return [(zeilen, s)]
    k = _teilen(zeilen)
    return _gruppieren(zeilen[:k], schrift) + _gruppieren(zeilen[k:], schrift)


CREDITS_RE = re.compile(r"(?i)(©|\(c\)|copyright|musik\s*(&|und)\s*text|^text\s*(&|und|:)|^melodie\s*:|ccli|"
                        r"words\s*(&|and)\s*music|verlag|publishing|music\s*:)")


def folie_mit_teilen(zeilen: list[str], schrift: str = "arial") -> list[tuple[list[str], float]]:
    """Folie setzen; ist sie dann noch zu voll: mit Zielschrift setzen und auf mehrere Folien
    verteilen (bevorzugt an Satzenden). Folien, die schon gross genug sind, und
    Copyright-Folien bleiben, wie sie sind."""
    roh = [z.strip() for z in zeilen if z.strip()]
    jetzt = schriftgroesse(roh, schrift)
    if (jetzt >= MIN_SCHRIFT and len(roh) <= MAX_ZEILEN) or any(CREDITS_RE.search(z) for z in roh):
        return [(roh, jetzt)]
    neu, s = folie_setzen(zeilen, schrift)
    if s >= MIN_SCHRIFT and len(neu) <= MAX_ZEILEN:
        return [(neu, s)]
    roh = [z.strip() for z in zeilen if z.strip()]
    ziel = BREITE / ZIEL_SCHRIFT
    reime = reim_endungen(roh)
    gesetzt: list[str] = []
    for z in roh:
        r = _zeile_teilen(z, ziel, schrift, reime)
        gesetzt += r[0] if r else [z]
    return _gruppieren(gesetzt, schrift)


# --- Lieder -------------------------------------------------------------------------
def folien(text: str) -> tuple[list[str], list[tuple[str | None, list[str]]]]:
    """-> (Kopfzeilen, [(Ueberschrift oder None, Textzeilen), ...])."""
    zeilen = text.replace("\r\n", "\n").split("\n")
    trenner = next((i for i, z in enumerate(zeilen) if z.rstrip() in ("---", "--")), len(zeilen))
    kopf, aus, aktuell = zeilen[:trenner], [], None
    for z in zeilen[trenner:]:
        if z.rstrip() in ("---", "--"):
            if aktuell is not None:
                aus.append(aktuell)
            aktuell = [None, []]
            continue
        if aktuell[0] is None and not aktuell[1] and sbplan._MARKER_RE.match(z.strip()):
            aktuell[0] = z.strip()
        else:
            aktuell[1].append(z)
    if aktuell is not None:
        aus.append(aktuell)
    return kopf, [(m, [z for z in t if z.strip()]) for m, t in aus]


def lied_pruefen(text: str) -> str | None:
    """Grund, warum ein Lied nicht angefasst wird, sonst None."""
    kopf = text.split("\n---", 1)[0]
    if re.search(r"(?m)^#Chords=\S", kopf):
        return "Akkorde"
    m = re.search(r"(?m)^#LangCount=(\d+)", kopf)
    if m and int(m.group(1)) > 1:
        return "mehrsprachig"
    if re.search(r"(?m)^##\d", text):
        return "mehrsprachig"
    return None


def lied_schrift(text: str) -> str:
    m = re.search(r"(?m)^#Font=(.+)$", text.split("\n---", 1)[0])
    return m.group(1).strip() if m else "arial"


def lied_vorschlag(text: str) -> list[dict]:
    schrift = lied_schrift(text)
    _, fs = folien(text)
    aus = []
    for marker, zeilen in fs:
        vorher = schriftgroesse(zeilen, schrift) if zeilen else 0.0
        nachher = folie_mit_teilen(zeilen, schrift) if zeilen else [([], 0.0)]
        aus.append({"marker": marker, "vorher": zeilen, "vorher_px": vorher,
                    "nachher": nachher, "geaendert": [z for t, _ in nachher for z in t] != [z.strip() for z in zeilen] or len(nachher) > 1})
    return aus


def vorschau(lieder: list[tuple[Path, str, list[dict]]], datei: Path) -> None:
    def folie(zeilen, px, schrift, klein=False):
        farbe = "#c33" if px < MIN_SCHRIFT else ("#c90" if px < MIN_SCHRIFT + 12 else "#3a3")
        inhalt = "<br>".join(html.escape(z) for z in zeilen)
        return (f'<div class="f"><div class="t" style="font-family:\'{html.escape(schrift)}\',Arial"><span class="i">{inhalt}</span></div>'
                f'<span class="px" style="background:{farbe}">{px:.0f}px · {len(zeilen)} Z.</span></div>')

    teile = []
    for pfad, schrift, vs in lieder:
        teile.append(f"<h2>{html.escape(sbplan.anzeige(pfad.stem))}</h2><p class='pfad'>{html.escape(str(pfad))}</p>")
        for v in vs:
            if not v["geaendert"]:
                continue
            nach = "".join(folie(z, px, schrift) for z, px in v["nachher"])
            teile.append(f"<div class='paar'><div class='m'>{html.escape(v['marker'] or '')}</div>"
                         f"{folie(v['vorher'], v['vorher_px'], schrift)}<div class='pf'>→</div>{nach}</div>")
    datei.write_text(f"""<!DOCTYPE html><html lang="de"><meta charset="utf-8"><title>Zeilenumbrüche – Vorschau</title>
<style>
body{{font-family:system-ui,sans-serif;background:#222;color:#eee;margin:16px}}
h2{{margin:28px 0 0}} .pfad{{color:#888;font-size:12px;margin:2px 0 8px}}
.paar{{display:flex;align-items:center;gap:10px;margin:8px 0;flex-wrap:wrap}}
.m{{width:70px;color:#aaa;font-size:13px}} .pf{{font-size:22px;color:#888}}
.f{{position:relative;width:384px;height:216px;background:#000;border:1px solid #444;overflow:hidden}}
.t{{position:absolute;left:5%;right:5%;top:7%;bottom:7%;display:flex;flex-direction:column;justify-content:center;
   align-items:center;text-align:center;color:#fff;font-weight:bold;white-space:nowrap;line-height:{ZEILENHOEHE}}}
.i{{display:inline-block}}
.px{{position:absolute;right:3px;bottom:3px;font-size:11px;padding:1px 4px;border-radius:3px;color:#fff}}
</style>
<p>Links wie jetzt, rechts der Vorschlag. Die Schrift ist wie bei Autoscale so groß wie möglich (Zahl = Schriftgröße bei 1080p,
rot = unter {MIN_SCHRIFT}px). Nur geänderte Folien.</p>
{''.join(teile)}
<script>
for (const t of document.querySelectorAll('.t')) {{
  let lo = 4, hi = 80;
  while (hi - lo > 0.5) {{ const m = (lo + hi) / 2; t.style.fontSize = m + 'px';
    const i = t.firstElementChild;
    (i.offsetWidth > t.clientWidth || i.offsetHeight > t.clientHeight) ? hi = m : lo = m; }}
  t.style.fontSize = lo + 'px';
}}
</script></html>""", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--anzahl", type=int, default=20)
    ap.add_argument("--lied", action="append", help="Teil des Dateinamens (mehrfach moeglich)")
    ap.add_argument("--ordner")
    ap.add_argument("--vorschau", default=str(HIER / "umbruch_vorschau.html"))
    a = ap.parse_args()
    ordner = Path(a.ordner) if a.ordner else Path(sbplan.sb_ordner()["songs"])
    kandidaten, gruende = [], {}
    for pfad in sorted(ordner.rglob("*.sng")):
        rel = pfad.relative_to(ordner)
        if any(t in part.lower() for part in rel.parts[:-1] for t in AUSLASSEN):
            continue
        if a.lied and not any(x.casefold() in pfad.stem.casefold() for x in a.lied):
            continue
        g = lesen(pfad.read_bytes())
        if not g:
            continue
        text = g[0]
        grund = lied_pruefen(text)
        if grund:
            gruende[grund] = gruende.get(grund, 0) + 1
            continue
        schrift = lied_schrift(text)
        fs = [z for _, z in folien(text)[1] if z]
        if not fs:
            continue
        kleinste = min(schriftgroesse(z, schrift) for z in fs)
        laengen = sorted(len(z) for f in fs for z in f)
        if not a.lied and laengen[len(laengen) // 2] > 80:
            gruende["Fließtext (Lesung)"] = gruende.get("Fließtext (Lesung)", 0) + 1
            continue
        kandidaten.append((kleinste, pfad, text, schrift))
    kandidaten.sort(key=lambda x: x[0])
    schlecht = sum(1 for k in kandidaten if k[0] < MIN_SCHRIFT)
    gewaehlt = kandidaten if a.lied else kandidaten[:a.anzahl]
    lieder = [(p, s, lied_vorschlag(t)) for _, p, t, s in gewaehlt]
    vorschau(lieder, Path(a.vorschau))
    print(f"Lieder geprüft: {len(kandidaten)} (übersprungen: {', '.join(f'{k} {v}' for k, v in gruende.items())})")
    print(f"Mit mindestens einer Folie unter {MIN_SCHRIFT}px: {schlecht}")
    for kl, p, _, _ in gewaehlt[:a.anzahl]:
        print(f"  {kl:5.0f}px  {sbplan.anzeige(p.stem)}")
    print(f"Vorschau: {a.vorschau}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
