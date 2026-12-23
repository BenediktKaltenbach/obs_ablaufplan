"""Tagesplan: mit welcher .col startet SongBeamer heute? (Ablauf.tagesplan, songbeamer_starten.mit_tagesplan)"""
import datetime
import os
import sys
import tempfile
from pathlib import Path

import sbplan
import songbeamer_starten
from ablauf import Ablauf

fehler = 0


def pruefe(name: str, ok: bool, info="") -> None:
    global fehler
    print(("ok    " if ok else "FEHLER") + " " + name + (f"  ({info})" if info and not ok else ""))
    fehler += not ok


def col(pfad: Path, lieder: list[str]) -> Path:
    z = ["object AblaufPlanItems: TAblaufPlanItems", "  items = <"]
    for n, l in enumerate(lieder):
        z += ["    item", f"      Caption = '{l}'", "      Color = clBlue", f"      FileName = '{l}.sng'",
              "    end>" if n == len(lieder) - 1 else "    end"]
    z.append("end")
    pfad.write_text("\r\n".join(z) + "\r\n", encoding="cp1252")
    return pfad


tmp = Path(tempfile.mkdtemp())
songs = tmp / "Songs"
songs.mkdir()
for l in ("Lied A", "Lied B", "Lied C", "Lied D"):
    (songs / f"{l}.sng").write_text(f"#Title={l}\n---\nText\n", encoding="utf-8")
heute = datetime.date(2026, 12, 24)
a = Ablauf(tmp / "ablaeufe", tmp / "stand.json", {})
a.lied_ordner = songs
offen: list[dict] = []
sbplan.sb_ordner = lambda: {k: tmp / "sb" for k in ("daten", "recent_dir", "songs", "hintergrund", "videos")}  # nie die echten Ordner
sbplan.aktueller_plan = lambda ordner=None: (None, offen)  # SongBeamers offener Plan (Autosave.col)

pruefe("ohne Plan-Datei: nichts", a.tagesplan(heute)["col"] == "")
# Plan-Datei im Ablauf-Ordner (OneDrive), auch in Unterordnern
(tmp / "ablaeufe" / "2026" / "Dezember").mkdir(parents=True)
onedrive = col(tmp / "ablaeufe" / "2026" / "Dezember" / "2026-12-24 Christvesper.col", ["Lied C"])
r = a.tagesplan(heute)
pruefe("Plan-Datei im OneDrive-Unterordner", r["col"] == str(onedrive), r)
onedrive.unlink()
col(songs / "261217 Gottesdienst.col", ["Lied D"])  # letzte Woche
pruefe("alte Plan-Datei zählt nicht", a.tagesplan(heute)["col"] == "")
datiert = col(songs / "261224 Heiligabend.col", ["Lied A", "Lied B"])
r = a.tagesplan(heute)
pruefe("Plan-Datei mit heutigem Datum", r["col"] == str(datiert), r)

# geladener Ablauf von heute: seine gleichnamige .col geht vor
a.datei, a.datum = "Christvesper.docx", heute.isoformat()
eigen = col(songs / "Christvesper.col", ["Lied B", "Lied C"])
r = a.tagesplan(heute)
pruefe("gleichnamige Plan-Datei zum Ablauf von heute zuerst", r["col"] == str(eigen), r)
a.datum = "2026-12-17"
pruefe("Ablauf nicht von heute: nur nach Datum", a.tagesplan(heute)["col"] == str(datiert))
a.datum = heute.isoformat()
eigen.unlink()
neben = col(tmp / "ablaeufe" / "Christvesper.col", ["Lied B", "Lied C"])  # neben der Ablauf-Datei im OneDrive
r = a.tagesplan(heute)
pruefe("gleichnamige Plan-Datei neben dem Ablauf (OneDrive)", r["col"] == str(neben), r)
neben.unlink()
eigen = col(songs / "Christvesper.col", ["Lied B", "Lied C"])
a.datum = heute.isoformat()

# SongBeamer hat schon die meisten Lieder offen: sein Plan bleibt (Team hat ihn vorbereitet)
offen[:] = [{"typ": "lied", "datei": str(songs / "Lied B.sng")}, {"typ": "lied", "datei": str(songs / "Lied C.sng")}]
r = a.tagesplan(heute)
pruefe("schon offen: kein Ersetzen", r["col"] == "" and "schon" in r["grund"], r)
offen[:] = [{"typ": "lied", "datei": str(songs / "Lied D.sng")}]
pruefe("anderer Gottesdienst offen: ersetzen", a.tagesplan(heute)["col"] == str(eigen))

# zwei Gottesdienste an einem Tag mit gemeinsamen Liedern
frueh = col(songs / "261224 Christvesperle.col", ["Lied A", "Lied B", "Lied C", "Lied D"])
offen[:] = [{"typ": "lied", "datei": str(songs / f"Lied {x}.sng")} for x in "ABCD"]
a.datei = "261224 Christvesperle.docx"
pruefe("erster Gottesdienst: sein Plan ist offen, bleibt", a.tagesplan(heute)["col"] == "")
a.datei = "Christvesper.docx"
r = a.tagesplan(heute)
pruefe("zweiter Gottesdienst: gemeinsame Lieder reichen nicht, Plan wird gewechselt", r["col"] == str(eigen), r)
frueh.unlink()

# Autostart: sichert den bisherigen Plan, gibt die .col als Argument
os.environ["APPDATA"] = str(tmp / "appdata")
auto = tmp / "appdata" / "SongBeamer" / "Autosave.col"
auto.parent.mkdir(parents=True)
auto.write_text("alter Plan", encoding="utf-8")
pruefe("Argument = Plan-Datei", songbeamer_starten.mit_tagesplan(str(eigen)) == [str(eigen)])
pruefe("bisheriger Plan gesichert", auto.with_name("Autosave.col.vor-tagesplan").read_text(encoding="utf-8") == "alter Plan")
pruefe("ohne Datei kein Argument", songbeamer_starten.mit_tagesplan("") == [] and
       songbeamer_starten.mit_tagesplan(str(tmp / "fehlt.col")) == [])

print(f"FEHLER: {fehler}" if fehler else "Alles in Ordnung")
sys.exit(1 if fehler else 0)
