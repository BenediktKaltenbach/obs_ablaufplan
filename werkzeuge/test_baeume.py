"""Test: baeume.kern (gespiegelte Ordnerbaeume) und liederindex.umzug_lesen.

    .venv\\Scripts\\python.exe test_baeume.py
"""
import json
import sys
import tempfile
from pathlib import Path

from pathlib import Path as _Pfad

sys.path.insert(0, str(_Pfad(__file__).resolve().parent.parent))  # Plugin-Module

import baeume
import liederindex

fehler = 0


def pruefe(ok, text):
    global fehler
    print(("  ok    " if ok else "  FEHLER ") + text)
    fehler += 0 if ok else 1


k = baeume.kern
pruefe(k(Path("Songs/Songs/Psalm 23.sng")) == k(Path("Songs/Psalm 23.sng")) == "psalm 23.sng", "Songs\\Songs = Songs")
pruefe(k(Path("Songs/Songs/Songs/EG/A.sng")) == "eg/a.sng", "dreifach")
pruefe(k(Path("Songs/Users/sekre/OneDrive/Dokumente/SongBeamer/Songs/Waymaker.sng")) == "waymaker.sng", "Kopie eines anderen Rechners")
pruefe(k(Path("Songs/EG/A.sng")) != k(Path("Songs/FJ/A.sng")), "anderes Liederbuch bleibt getrennt")
with tempfile.TemporaryDirectory() as t:
    p = Path(t) / "u.json"
    p.write_text(json.dumps({"Songs/Songs/A.sng": "Songs/A.sng"}), encoding="utf-8")
    pruefe(liederindex.umzug_lesen(p) == {"songs/songs/a.sng": "Songs/A.sng"}, "Umzüge gelesen (klein)")
    pruefe(liederindex.umzug_lesen(Path(t) / "fehlt.json") == {}, "ohne Datei: leer")
print()
print("Alles in Ordnung" if not fehler else f"{fehler} FEHLER")
sys.exit(1 if fehler else 0)
