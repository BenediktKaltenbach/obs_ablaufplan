"""Test: Ablauf als .docx hochladen (Ablauf.hochladen) und Lied-Statistik nicht verschlechtern.

    .venv\\Scripts\\python.exe test_hochladen.py
"""
import io
import json
import sys
import tempfile
import zipfile
from pathlib import Path

import ablauf as ab
import liederindex

fehler = 0


def pruefe(ok, text):
    global fehler
    print(("  ok    " if ok else "  FEHLER ") + text)
    fehler += 0 if ok else 1


def docx(zeilen):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
                   + "".join(f"<w:p><w:r><w:t>{t}</w:t></w:r></w:p>" for t in zeilen) + "</w:body></w:document>")
    return b.getvalue()


with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    ordner = tmp / "Abläufe"; ordner.mkdir()
    a = ab.Ablauf(ordner, tmp / "stand.json", {})
    print("1) Hochladen")
    d1 = docx(["Gottesdienst 3.1.2027", "Predigt", "Segen"])
    pruefe(a.hochladen("270103.docx", d1) == "270103.docx", "abgelegt")
    pruefe((ordner / "270103.docx").read_bytes() == d1, "Inhalt gleich")
    pruefe(a.hochladen("270103.docx", d1) == "270103.docx", "gleiche Datei nochmal: kein Duplikat")
    d2 = docx(["Gottesdienst 3.1.2027", "Predigt", "Lied 1", "Segen"])
    pruefe(a.hochladen("270103.docx", d2) == "270103 (2).docx", "anderer Inhalt: nicht überschrieben")
    pruefe((ordner / "270103.docx").read_bytes() == d1, "Original unverändert")
    pruefe(a.hochladen("..\\..\\boese.docx", d1) == "boese.docx" and (ordner / "boese.docx").exists(), "kein Pfad außerhalb")
    for name, daten, was in [("x.exe", d1, "keine .exe"), ("x.docx", b"kein zip", "kein Word"), ("~$x.docx", d1, "keine Sperrdatei")]:
        try:
            a.hochladen(name, daten); pruefe(False, was)
        except ValueError:
            pruefe(True, was)
    a.laden("270103 (2).docx")
    pruefe(len(a.punkte) >= 3, f"hochgeladene Datei lädt ({len(a.punkte)} Punkte)")

    print("2) Statistik nicht verschlechtern")
    pfad = a._index_pfad()
    liederindex.schreiben(pfad, {"version": 1, "plaene": 151, "ablaeufe": 3, "dateien": {"x": {}}, "zuordnung": {}})
    a._index_laeuft = True
    a._index_lauf()
    pruefe(json.loads(pfad.read_text(encoding="utf-8"))["plaene"] == 151, "Statistik mit mehr Plänen bleibt")
    liederindex.schreiben(pfad, {"version": 1, "plaene": 0, "ablaeufe": 0, "dateien": {}, "zuordnung": {}})
    a._index_laeuft = True
    a._index_lauf()
    pruefe(json.loads(pfad.read_text(encoding="utf-8")).get("erstellt"), "gleich viele/mehr: neu geschrieben")

print()
print("Alles in Ordnung" if not fehler else f"{fehler} FEHLER")
sys.exit(1 if fehler else 0)
