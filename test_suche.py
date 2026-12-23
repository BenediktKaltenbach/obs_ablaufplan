"""Liedsuche (Ablauf.lieder_suche): Rangfolge, Nummern, Liedtext, Statistik, Tippfehler, Kopien."""
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

from abgleich import normalisiere
from ablauf import Ablauf

fehler = 0


def pruefe(name: str, ok: bool, info="") -> None:
    global fehler
    print(("ok    " if ok else "FEHLER") + " " + name + (f"  ({info})" if info and not ok else ""))
    fehler += not ok


tmp = Path(tempfile.mkdtemp())
songs = tmp / "Songs"
LIEDER = [  # (Ordner, Datei, Text)
    ("EG", "Tochter Zion freue dich", "Tochter Zion freue dich jauchze laut Jerusalem"),
    ("EG", "Großer Gott wir loben dich", "Großer Gott wir loben dich Herr wir preisen deine Stärke"),
    ("FL", "187 - Tochter Zion", "Tochter Zion freue dich"),
    ("FL", "1870 - Anderes Lied", "ganz anderer Text"),
    ("FL", "Großer Gott, wir loben Dich", "Großer Gott wir loben dich"),
    ("Kopie", "Wunderbarer Gnadenthron", "wunderbarer Gnadenthron in der Krippen liegt"),
    ("Kopie", "Wunderbarer Gnadenthron ", "wunderbarer Gnadenthron in der Krippen liegt"),
]
lieder = []
for ordner, name, text in LIEDER:
    p = songs / ordner / (name + ".sng")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"#Title={name.strip()}\n---\n{text}\n", encoding="utf-8")
    lieder.append(SimpleNamespace(datei=p, titel=name.strip()))
ab = SimpleNamespace(bib=SimpleNamespace(lieder=lieder), titel_norm=[normalisiere(l.titel) for l in lieder],
                     folien_text=[normalisiere(t) for _, _, t in LIEDER], folie_lied=list(range(len(LIEDER))))
a = Ablauf(tmp / "ablaeufe", tmp / "stand.json", {})
a.lied_ordner = songs
a._abgleich = ab
statistik = {}
a._index_holen = lambda: {"dateien": statistik}
namen = lambda q: [x["name"] for x in a.lieder_suche(q)["eintraege"]]

r = namen("tochter zion")
pruefe("Titel trifft", set(r[:2]) == {"Tochter Zion freue dich", "187 - Tochter Zion"}, r)
pruefe("Nummer exakt", namen("187") == ["187 - Tochter Zion"], namen("187"))
pruefe("nur im Liedtext", namen("jerusalem") == ["Tochter Zion freue dich"], namen("jerusalem"))
pruefe("Kopien nur einmal", namen("gnadenthron") == ["Wunderbarer Gnadenthron"], namen("gnadenthron"))
pruefe("Titel vor Liedtext", namen("krippen")[:1] == ["Wunderbarer Gnadenthron"], namen("krippen"))
d = a.lieder_suche("tocher zoin")
pruefe("Tippfehler -> ähnlich", d["aehnlich"] and "Tochter Zion freue dich" in [x["name"] for x in d["eintraege"]], d)
pruefe("nichts -> leer", namen("xyzxyz") == [], namen("xyzxyz"))

vorher = namen("großer gott")
statistik["FL/Großer Gott, wir loben Dich.sng".casefold()] = {"anzahl": 12, "zuletzt": "2026-11-01"}
nachher = a.lieder_suche("großer gott")["eintraege"]
pruefe("Statistik hebt das oft gesungene nach oben",
       nachher[0]["name"] == "Großer Gott, wir loben Dich" and nachher[0]["anzahl"] == 12, (vorher, nachher))

# Medien aus der App: nur Medien-Endungen in den Medien-Ordnern; Vorschaubild als JPEG
from PIL import Image
medien = tmp / "Medien"; (medien / "Advent").mkdir(parents=True)
Image.new("RGB", (1920, 1080), (200, 30, 30)).save(medien / "Advent" / "Kerze.jpg")
(medien / "Advent" / "Notiz.txt").write_text("x", encoding="utf-8")
(tmp / "fremd.jpg").write_bytes((medien / "Advent" / "Kerze.jpg").read_bytes())
a.medien_ordner = medien
import sbplan
sbplan.sb_ordner = lambda: {k: tmp / "sb" for k in ("daten", "recent_dir", "songs", "hintergrund", "videos")}  # nie die echten Ordner
a.sb_plan_test = None
pruefe("Bild im Medien-Ordner", a.medien_datei(str(medien / "Advent" / "Kerze.jpg")) is not None)
pruefe("keine Textdatei", a.medien_datei(str(medien / "Advent" / "Notiz.txt")) is None)
pruefe("nichts ausserhalb", a.medien_datei(str(tmp / "fremd.jpg")) is None)
pruefe("kein Ausbrechen mit ..", a.medien_datei(str(medien / ".." / "fremd.jpg")) is None)
jpg = a.medien_bild(str(medien / "Advent" / "Kerze.jpg"))
pruefe("Vorschaubild", bool(jpg) and jpg[:2] == b"\xff\xd8" and Image.open(__import__("io").BytesIO(jpg)).width == 320)
pruefe("Medien-Suche findet es", [e["name"] for e in a.medien_auswahl("kerze")["eintraege"]] == ["Kerze.jpg"])

# Medien vom Handy: stueckweise in "Medien vom Handy" im Ablauf-Ordner, nie ueberschreiben, danach zeigbar
import io as _io
(tmp / "ablaeufe").mkdir(exist_ok=True)
_mp3 = b"ID3" + bytes(range(256)) * 9000
z1 = a.medium_ablegen("../../Predigt Lied.mp3", _io.BytesIO(_mp3).read, len(_mp3))
pruefe("vom Handy abgelegt", z1 == tmp / "ablaeufe" / "Medien vom Handy" / "Predigt Lied.mp3" and z1.read_bytes() == _mp3, str(z1))
z2 = a.medium_ablegen("Predigt Lied.mp3", _io.BytesIO(b"x").read, 1)
pruefe("gleicher Name -> (2)", z2.name == "Predigt Lied (2).mp3" and z1.read_bytes() == _mp3)
pruefe("hochgeladenes Medium darf gezeigt werden", a.medien_datei(str(z1)) is not None)
pruefe("in der Medien-Suche", "Predigt Lied.mp3" in [e["name"] for e in a.medien_auswahl("predigt")["eintraege"]])
for _name, _daten, _laenge, _warum in (("boese.exe", b"x", 1, "falsche Endung"), ("leer.mp4", b"", 5, "abgebrochen")):
    try:
        a.medium_ablegen(_name, _io.BytesIO(_daten).read, _laenge)
        pruefe(f"abgelehnt: {_warum}", False)
    except ValueError:
        pruefe(f"abgelehnt: {_warum}", not any((tmp / "ablaeufe" / "Medien vom Handy").glob("*.teil")))

print(f"FEHLER: {fehler}" if fehler else "Alles in Ordnung")
sys.exit(1 if fehler else 0)
