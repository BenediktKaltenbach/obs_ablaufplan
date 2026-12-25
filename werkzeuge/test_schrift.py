"""Test: schrift.ohne_schrift.   .venv\\Scripts\\python.exe test_schrift.py"""
import sys
from pathlib import Path as _Pfad

sys.path.insert(0, str(_Pfad(__file__).resolve().parent.parent))  # Plugin-Module

import schrift

t = "#Title=A\r\n#Font=Comic Sans MS\r\n#FontSize=40\r\n#FontLang2=Arial\r\n---\r\nVers 1\r\n#Font=bleibt im Text\r\n"
neu, weg = schrift.ohne_schrift(t)
ok = (neu == "#Title=A\r\n#FontSize=40\r\n---\r\nVers 1\r\n#Font=bleibt im Text\r\n"
      and weg == ["#Font=Comic Sans MS", "#FontLang2=Arial"] and schrift.ohne_schrift(neu) == (neu, []))
print("Alles in Ordnung" if ok else "FEHLER", repr(neu))
sys.exit(0 if ok else 1)
