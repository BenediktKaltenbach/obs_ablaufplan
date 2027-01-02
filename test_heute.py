"""Test: den einzigen Ablauf von heute von selbst laden (ablauf.py, heute_laden).
Aufruf: .venv\\Scripts\\python.exe test_heute.py"""

from __future__ import annotations

import datetime
import os
import sys
import tempfile
import time
from pathlib import Path

import ablauf as ab

fehler = 0


def pruefe(ok, text):
    global fehler
    print(("  ok    " if ok else "  FEHLER ") + text)
    if not ok:
        fehler += 1


def ablauf_datei(ordner: Path, name: str, tag: datetime.date, punkte=("Begrüßung", "Predigt", "Segen")) -> Path:
    p = ordner / name
    p.write_text(f"Gottesdienst am {tag:%d.%m.%Y}, 10:00 Uhr\n" + "\n".join(punkte) + "\n", encoding="utf-8")
    return p


def main() -> None:
    heute = datetime.date.today()
    gestern = heute - datetime.timedelta(days=1)
    with tempfile.TemporaryDirectory() as tmp:
        ordner = Path(tmp) / "ablaeufe"
        ordner.mkdir()
        alt = ablauf_datei(ordner, "alt.txt", gestern)
        a = ab.Ablauf(ordner, Path(tmp) / "stand.json", {"anfang_szene": ""})

        print("1) Kein Ablauf von heute: nichts")
        a.laden(alt.name)
        pruefe(not a.heute_laden() and a.datei == alt.name, "gestriger bleibt, solange es keinen von heute gibt")

        print("2) Genau einer von heute: wird geladen, mit Meldung")
        neu = ablauf_datei(ordner, "Gottesdienst.txt", heute, ("Orgel", "Lesung", "Segen"))
        pruefe(a.heute_ablaeufe() == [neu.name], f"gefunden ({a.heute_ablaeufe()})")
        pruefe(a.heute_laden() and a.datei == neu.name and a.datum == heute.isoformat(), "heutiger geladen")
        pruefe((a.meldung or {}).get("text", "").startswith("Heutigen Ablauf geladen"), "Meldung im Dock")
        pruefe(not a.heute_laden(), "schon geladen: nichts mehr")

        print("3) Gespeicherte Liste wird mitgenommen")
        a.befehl({"nr": a.nr, "aktion": "ablauf_punkt_loeschen", "index": 0, "punkt_text": "Orgel"})
        a.laden(alt.name)
        pruefe(a.heute_laden() and [p["text"] for p in a.punkte] == ["Lesung", "Segen"], "mit der Änderung von vorher")

        print("4) Zwei von heute: nichts, man wählt selbst")
        ablauf_datei(ordner, "Abendgottesdienst.txt", heute)
        a.laden(alt.name)
        pruefe(not a.heute_laden() and a.datei == alt.name, "bei zwei bleibt die Auswahl")
        (ordner / "Abendgottesdienst.txt").unlink()

        print("5) Heute von Hand geladen: nie von selbst tauschen")
        a.befehl({"aktion": "ablauf_laden", "datei": alt.name})
        pruefe(not a.heute_laden() and a.datei == alt.name, "von Hand gewählter bleibt")
        b = ab.Ablauf(ordner, Path(tmp) / "stand.json", {"anfang_szene": ""})
        pruefe(not b.heute_laden() and b.datei == alt.name, "auch nach einem Neustart")

        print("6) Ablauf ohne Datum bleibt, Datum aus dem Dateinamen zählt")
        b._von_hand_am = ""
        ohne = ordner / "Sonderablauf.txt"
        ohne.write_text("Andacht\nGebet\nSegen\n", encoding="utf-8")
        b.laden(ohne.name)
        pruefe(not b.heute_laden() and b.datei == ohne.name, "ohne Datum: bleibt")
        os.remove(neu)
        namens = ordner / f"{heute:%y%m%d} Gottesdienst.docx"
        pruefe(b._datei_datum(namens) is None, "fehlende Datei: kein Datum")
        nur_name = ordner / f"{heute:%y%m%d}.txt"
        nur_name.write_text("Gottesdienst\nBegrüßung\nSegen\n", encoding="utf-8")
        pruefe(b._datei_datum(nur_name) == heute.isoformat(), "Datum aus dem Namen (JJMMTT)")

    print()
    print("Alles in Ordnung" if not fehler else f"{fehler} FEHLER")
    sys.exit(1 if fehler else 0)


if __name__ == "__main__":
    main()
