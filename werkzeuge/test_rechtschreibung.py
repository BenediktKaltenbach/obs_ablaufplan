"""Test: rechtschreibung.py (alte ss/ß-Schreibung in .sng).

    .venv\\Scripts\\python.exe test_rechtschreibung.py
"""
import sys

from pathlib import Path as _Pfad

sys.path.insert(0, str(_Pfad(__file__).resolve().parent.parent))  # Plugin-Module

import rechtschreibung as rs

fehler = 0


def pruefe(ok: bool, text: str) -> None:
    global fehler
    print(("  ok    " if ok else "  FEHLER ") + text)
    fehler += 0 if ok else 1


def main() -> None:
    print("1) Wörter")
    for alt, neu in [("daß", "dass"), ("Daß", "Dass"), ("läßt", "lässt"), ("mußt", "musst"), ("Fluß", "Fluss"),
                     ("gewiß", "gewiss"), ("Roß", "Ross"), ("vergißt", "vergisst"), ("Verdruß", "Verdruss"),
                     ("unermeßlich", "unermesslich"), ("Floß", "Floss")]:
        pruefe(rs.wort_neu(alt) == neu, f"{alt} → {neu} ({rs.wort_neu(alt)})")
    for bleibt in ("Fuß", "groß", "Straße", "weiß", "heiß", "süß", "Gruß", "Spaß", "Muße", "müßig", "Schoß", "fließt",
                   "Grißer", "goße", "wiß"):
        pruefe(rs.wort_neu(bleibt) == bleibt, f"{bleibt} bleibt")
    pruefe(rs.wort_neu("Großfluß") == "Großfluss", "nur das alte ß im Wort")

    print("2) Datei")
    t = "#Title=Daß du mich liebst\r\n---\r\nVers 1\r\nIch weiß, daß du mich läßt\r\n---\r\nGroß ist der Fluß\r\n"
    neu, aend = rs.umbauen(t)
    pruefe(neu.startswith("#Title=Daß du mich liebst\r\n"), "Kopf (Titel) bleibt")
    pruefe("Ich weiß, dass du mich lässt\r\n" in neu and "Groß ist der Fluss" in neu, "Liedtext geändert, weiß/Groß bleiben")
    pruefe(len(aend) == 3 and neu.count("\r\n") == t.count("\r\n"), f"3 Wörter, Zeilenenden gleich {aend}")
    pruefe(rs.umbauen("#Title=x\n---\nFuß und groß\n")[0] is None, "nichts zu tun")
    print()
    print("Alles in Ordnung" if not fehler else f"{fehler} FEHLER")
    sys.exit(1 if fehler else 0)


if __name__ == "__main__":
    main()
