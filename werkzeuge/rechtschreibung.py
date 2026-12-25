"""Alte ss/ß-Schreibung in SongBeamer-Liedern (.sng) auf die neue Rechtschreibung bringen.

    daß -> dass, läßt -> lässt, mußt -> musst, Fluß -> Fluss, gewiß -> gewiss, Roß -> Ross ...

Erkannt wird mit denselben Mustern, mit denen das Ablauf-Dock vor alter Rechtschreibung warnt
(``sbplan.ALT_SS``): nur ein ß nach kurzem Vokal, das heute ss geschrieben wird. Fuß, groß,
Straße, weiß, heiß, süß bleiben. Geaendert wird nur das alte ß, nicht ein anderes ß im selben
Wort, und nur im Liedtext (nach dem ersten ---), nie im Kopf (#Title= ...) und nie in
Ueberschriften. Ausnahmen (Tippfehler, Plattdeutsch) stehen in AUSNAHMEN.

    .venv\\Scripts\\python.exe rechtschreibung.py                Probe: zeigt nur, was sich aendern wuerde
    .venv\\Scripts\\python.exe rechtschreibung.py --schreiben    aendert die Dateien (mit Sicherung)
    .venv\\Scripts\\python.exe rechtschreibung.py --ordner PFAD  anderer Liedordner

Vor dem Schreiben kommt jede geaenderte Datei unveraendert nach
sng_sicherung\\<Datum>_rechtschreibung\\ (gleiche Unterordner, dazu protokoll.log).
Kodierung und Zeilenenden bleiben, wie sie sind.
"""

from __future__ import annotations

import argparse
import collections
import datetime
import re
import shutil
import sys
from pathlib import Path

HIER = Path(__file__).resolve().parent.parent  # Daten (whitelist.csv, sng_sicherung ...) im Plugin-Ordner
sys.path.insert(0, str(HIER))
import sbplan  # noqa: E402
from marker_setzen import AUSLASSEN, lesen  # noqa: E402

# Der Kern von sbplan.ALT_SS (ohne \b\w* drumherum): endet immer auf dem alten ß
KERN = re.compile(r"""(?ix)(?:
   daß | l[aä]ß | h[aä]ß | n[aä]ß | bl[aä]ß | faß | (?<!s)p[aä]ß
 | m[uü]ß(?!e|ig) | w[uü]ß
 | (?<![aeäiu])iß | (?<![eiä])eß
 | schl[oö]ß | (?<!g)r[oö]ß | g[oö]ß | genoß | spr[oö]ß | tr[oö]ß | dr[oö]ß | floß
 | (?:fl|schl|k|sch|g|n|dr)[uü]ß
)""")
# Nicht aendern: Tippfehler ("Grißer Gott" = Großer, "goße Pracht" = große) und Plattdeutsch
AUSNAHMEN = {"grißer", "goße", "wiß", "wißlich"}


def wort_neu(wort: str) -> str:
    """Nur die ß, auf die ein Muster passt, werden ss."""
    if wort.lower() in AUSNAHMEN:  # nicht casefold: das macht aus ß schon ss
        return wort
    stellen = {m.end() - 1 for m in KERN.finditer(wort) if wort[m.end() - 1] == "ß"}
    return "".join("ss" if i in stellen else c for i, c in enumerate(wort))


def umbauen(text: str) -> tuple[str | None, list[tuple[str, str]]]:
    """-> (neuer Text oder None, [(alt, neu), ...])."""
    nl = "\r\n" if "\r\n" in text else "\n"
    zeilen = text.split(nl)
    trenner = next((i for i, z in enumerate(zeilen) if z.rstrip() in ("---", "--")), None)
    if trenner is None:
        return None, []
    aenderungen: list[tuple[str, str]] = []

    def ersetzen(m: re.Match) -> str:
        alt = m.group(0)
        neu = wort_neu(alt)
        if neu != alt:
            aenderungen.append((alt, neu))
        return neu

    for i in range(trenner + 1, len(zeilen)):
        z = zeilen[i]
        if z.rstrip() in ("---", "--") or sbplan._MARKER_RE.match(z.strip()):
            continue
        zeilen[i] = sbplan.ALT_SS.sub(ersetzen, z)
    if not aenderungen:
        return None, []
    return nl.join(zeilen), aenderungen


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--schreiben", action="store_true", help="Dateien wirklich aendern (sonst nur Probe)")
    ap.add_argument("--ordner", help="Liedordner (Standard: SongBeamers Liedordner)")
    ap.add_argument("--sicherung", help="Ordner fuer die Originale (Standard: sng_sicherung\\<Datum>_rechtschreibung)")
    a = ap.parse_args()
    ordner = Path(a.ordner) if a.ordner else Path(sbplan.sb_ordner()["songs"])
    if not ordner.is_dir():
        print(f"Liedordner nicht gefunden: {ordner}")
        return 1
    heute = datetime.date.today().isoformat()
    sicherung = Path(a.sicherung) if a.sicherung else HIER / "sng_sicherung" / f"{heute}_rechtschreibung"
    geaendert: list[tuple[Path, list]] = []
    woerter: collections.Counter = collections.Counter()
    for pfad in sorted(ordner.rglob("*.sng")):
        rel = pfad.relative_to(ordner)
        if any(t in part.lower() for part in rel.parts[:-1] for t in AUSLASSEN):
            continue
        try:
            gelesen = lesen(pfad.read_bytes())
        except OSError as f:
            print(f"  nicht lesbar: {rel}: {f}")
            continue
        if gelesen is None:
            continue
        text, kodierung = gelesen
        neu, aenderungen = umbauen(text)
        if neu is None:
            continue
        geaendert.append((rel, aenderungen))
        woerter.update(f"{x} → {y}" for x, y in aenderungen)
        if a.schreiben:
            ziel = sicherung / rel
            ziel.parent.mkdir(parents=True, exist_ok=True)
            if not ziel.exists():
                shutil.copy2(pfad, ziel)
            daten = neu.encode("utf-8") if kodierung == "utf-8" else (
                b"\xef\xbb\xbf" + neu.encode("utf-8") if kodierung == "utf-8-sig" else neu.encode("cp1252"))
            tmp = pfad.with_name(pfad.name + ".neu")
            tmp.write_bytes(daten)
            tmp.replace(pfad)
    print("Häufigste Änderungen: " + ", ".join(f"{w} ({n})" for w, n in woerter.most_common(25)))
    print()
    print(f"Liedordner: {ordner}")
    print(f"{'Geändert' if a.schreiben else 'Würde ändern'}: {len(geaendert)} Lieder, "
          f"{sum(len(x) for _, x in geaendert)} Wörter ({len(woerter)} verschiedene)")
    if a.schreiben and geaendert:
        sicherung.mkdir(parents=True, exist_ok=True)
        with (sicherung / "protokoll.log").open("a", encoding="utf-8") as p:
            p.write(f"=== {datetime.datetime.now():%Y-%m-%d %H:%M} – {ordner}\n")
            for rel, x in geaendert:
                p.write(f"{rel}: " + ", ".join(f"{s}→{t}" for s, t in x) + "\n")
        print(f"Sicherung der Originale: {sicherung}")
    elif not a.schreiben:
        print("Nur Probe – nichts geändert. Zum Ändern: --schreiben")
    return 0


if __name__ == "__main__":
    sys.exit(main())
