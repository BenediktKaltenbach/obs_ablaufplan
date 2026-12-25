"""Eigene Schrift-Angaben aus den Liedern entfernen: Standardschrift des Hintergrundprofils
(Nutzer, 22.12.2026: "grundsaetzlich die Standardschriftart").

Entfernt im Kopf der .sng nur die feste Schriftart: #Font, #FontLang2..4. Schriftgroesse,
Umriss, Hintergrundbilder, Format (fett/kursiv je
Sprache), Ausrichtung und alles andere bleiben. Original vorher nach
sng_sicherung\\<Datum>_schrift\\ (mit protokoll.log).

    .venv\\Scripts\\python.exe schrift.py               Probe
    .venv\\Scripts\\python.exe schrift.py --schreiben
"""
from __future__ import annotations

import argparse
import datetime
import os
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # Plugin-Module (sbplan ...) liegen eine Ebene hoeher

import sbplan
from marker_setzen import AUSLASSEN, lesen
from umbruch_pruefen import kodieren

HIER = Path(__file__).resolve().parent.parent  # Daten (whitelist.csv, sng_sicherung ...) im Plugin-Ordner
SCHRIFT_RE = re.compile(r"^#(Font|FontLang\d)=.*$", re.IGNORECASE)  # nur die Schriftart (Nutzer, 22.12.2026)


def ohne_schrift(text: str) -> tuple[str, list[str]]:
    nl = "\r\n" if "\r\n" in text else "\n"
    zeilen = text.split(nl)
    ende = next((i for i, z in enumerate(zeilen) if z.rstrip() in ("---", "--")), len(zeilen))
    weg = [z for z in zeilen[:ende] if SCHRIFT_RE.match(z)]
    if not weg:
        return text, []
    return nl.join([z for z in zeilen[:ende] if not SCHRIFT_RE.match(z)] + zeilen[ende:]), weg


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--schreiben", action="store_true")
    ap.add_argument("--ordner")
    a = ap.parse_args()
    ordner = Path(a.ordner) if a.ordner else Path(sbplan.sb_ordner()["songs"])
    sich = HIER / "sng_sicherung" / f"{datetime.date.today().isoformat()}_schrift"
    n = 0
    zaehler: dict[str, int] = {}
    log = []
    for f in sorted(ordner.rglob("*.sng")):
        rel = f.relative_to(ordner)
        if any(t in x.lower() for x in rel.parts[:-1] for t in AUSLASSEN):
            continue
        r = lesen(f.read_bytes())
        if not r:
            continue
        neu, weg = ohne_schrift(r[0])
        if not weg:
            continue
        n += 1
        for z in weg:
            k = z[1:].split("=")[0]
            zaehler[k] = zaehler.get(k, 0) + 1
        log.append(f"{rel}\t{'; '.join(weg)}")
        if a.schreiben:
            ziel = sich / rel
            ziel.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, ziel)
            tmp = f.with_name(f.name + ".neu")
            tmp.write_bytes(kodieren(neu, r[1]))
            os.replace(tmp, f)
    print(f"{n} Lieder mit eigener Schrift; Angaben: {zaehler}")
    if a.schreiben and n:
        with (sich / "protokoll.log").open("a", encoding="utf-8") as p:
            p.write(f"=== {datetime.datetime.now():%Y-%m-%d %H:%M} – aus {ordner}\n" + "\n".join(log) + "\n")
        print("geschrieben, Sicherung:", sich)
    elif not a.schreiben:
        print("Nur Probe – zum Schreiben: --schreiben")
    return 0


if __name__ == "__main__":
    sys.exit(main())
