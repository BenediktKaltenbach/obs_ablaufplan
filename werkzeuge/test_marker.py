"""Test: marker_setzen.py (Teil-Ueberschriften in .sng setzen).

    .venv\\Scripts\\python.exe test_marker.py
"""
import subprocess
import sys
import tempfile
from pathlib import Path

from pathlib import Path as _Pfad

sys.path.insert(0, str(_Pfad(__file__).resolve().parent.parent))  # Plugin-Module

import marker_setzen as ms
import sbplan

fehler = 0


def pruefe(ok: bool, text: str) -> None:
    global fehler
    print(("  ok    " if ok else "  FEHLER ") + text)
    fehler += 0 if ok else 1


LIED = "\r\n".join(["#Title=Test", "---", "1. Macht hoch die Tür", "die Tor macht weit", "---",
                    "Refrain: Gloria", "in excelsis", "---", "2. Ein König aller Königreich", "---",
                    "noch Vers 2", "---", "REFRAIN:", "Hosianna", ""])


def main() -> None:
    print("1) Umbauen")
    neu, aend, grund = ms.umbauen(LIED)
    z = neu.split("\r\n")
    pruefe(z[2:5] == ["Vers 1", "Macht hoch die Tür", "die Tor macht weit"], f"Vers 1 + Umbruch {z[2:5]}")
    pruefe(z[6:9] == ["Refrain", "Gloria", "in excelsis"], "Refrain + Umbruch")
    pruefe("Refrain" in z[14:] and "REFRAIN:" not in z, "„REFRAIN:“ → „Refrain“")
    pruefe("noch Vers 2" in z and len(aend) == 4 and not grund, f"Folgefolie bleibt, {len(aend)} Änderungen")
    pruefe(neu.count("\r\n") >= LIED.count("\r\n") and "\n" not in neu.replace("\r\n", ""), "Zeilenenden bleiben CRLF")
    pruefe(ms.umbauen(LIED.replace("2. Ein", "1. Ein"))[2].startswith("Nummern nicht aufsteigend"), "doppelte Nummer: übersprungen")
    pruefe(ms.umbauen("#LangCount=2\n---\n1. Text\n")[2] == "mehrsprachig", "mehrsprachig: übersprungen")
    pruefe(ms.umbauen("#Title=x\n---\nVers 1\nText\n")[0] is None, "schon richtig: nichts zu tun")
    pruefe(ms.umbauen("#Title=x\n---\n1.2 Text\n")[0] is None, "„1.2“ ist keine Strophe")

    print("2) Skript über einen Ordner (Probe, dann schreiben)")
    with tempfile.TemporaryDirectory() as tmp_:
        tmp = Path(tmp_)
        (tmp / "Songs").mkdir()
        lied = tmp / "Songs" / "Test.sng"
        lied.write_bytes(LIED.encode("cp1252"))
        r = subprocess.run([sys.executable, "marker_setzen.py", "--ordner", str(tmp)], capture_output=True, text=True,
                           encoding="utf-8", cwd=Path(__file__).parent, env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"})
        pruefe(lied.read_bytes() == LIED.encode("cp1252") and "Würde ändern: 1 Lieder" in r.stdout, "Probe ändert nichts")
        r = subprocess.run([sys.executable, "marker_setzen.py", "--ordner", str(tmp / "Songs"), "--schreiben",
                            "--sicherung", str(tmp / "sicherung")], capture_output=True,
                           text=True, encoding="utf-8", cwd=Path(__file__).parent,
                           env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"})
        info = sbplan.sng_info(lied)
        pruefe([n for n, _ in info["teile"]] == ["Vers 1", "Refrain", "Vers 2", "Refrain"], f"danach erkannt: {info['teile']}")
        pruefe(lied.read_bytes().decode("cp1252").startswith("#Title=Test\r\n"), "Kodierung cp1252 bleibt")
        orig = tmp / "sicherung" / "Test.sng"
        pruefe(orig.is_file() and orig.read_bytes() == LIED.encode("cp1252"), f"Original gesichert {r.stderr[-300:]}")
    print()
    print("Alles in Ordnung" if not fehler else f"{fehler} FEHLER")
    sys.exit(1 if fehler else 0)


if __name__ == "__main__":
    main()
