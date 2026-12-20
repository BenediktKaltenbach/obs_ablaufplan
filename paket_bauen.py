"""Baut das Paket fuer einen anderen Rechner: paket/Liedfilter-<Datum>.zip

Enthaelt den Ordner "liedfilter" ohne .venv, Verlauf, Protokolle und Sicherungen.
Auf dem Zielrechner nach Dokumente\\SongBeamer\\ auspacken und einrichten.cmd starten.
    python paket_bauen.py [Zielordner]
"""

from __future__ import annotations

import sys
import time
import zipfile
from pathlib import Path

ORDNER = Path(__file__).resolve().parent
WEG_ORDNER = {".venv", "__pycache__", "verlauf", "paket", ".claude"}
WEG_DATEIEN = {"liedfilter.log", "einrichtung_bericht.txt", "einrichtung_testbild.jpg",
               "eg_wikidata_auswertung.csv", "whitelist.tmp", "einstellungen.vor-einrichtung.toml"}


def gehoert_rein(pfad: Path) -> bool:
    teile = pfad.relative_to(ORDNER).parts
    if any(t in WEG_ORDNER for t in teile[:-1]):
        return False
    name = pfad.name
    return not (name in WEG_DATEIEN or ".vor-" in name or name.endswith((".tmp", ".bak", ".pyc")))


def main() -> None:
    ziel = Path(sys.argv[1]) if len(sys.argv) > 1 else ORDNER / "paket"
    ziel.mkdir(parents=True, exist_ok=True)
    datei = ziel / f"Liedfilter-{time.strftime('%Y-%m-%d')}.zip"
    dateien = sorted(p for p in ORDNER.rglob("*") if p.is_file() and gehoert_rein(p))
    with zipfile.ZipFile(datei, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for p in dateien:
            z.write(p, Path("liedfilter") / p.relative_to(ORDNER))
    print(f"{datei} ({len(dateien)} Dateien, {datei.stat().st_size / 1e6:.1f} MB)")
    for p in dateien:
        print("  " + p.relative_to(ORDNER).as_posix())


if __name__ == "__main__":
    main()
