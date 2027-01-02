"""Test: Uebersicht Ablauf <-> SongBeamer-Plan mit Linien (ablauf.py, zuordnung_uebersicht, ablauf_lied_neu).
Aufruf: .venv\\Scripts\\python.exe test_zuordnung.py"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import ablauf as ab

fehler = 0


def pruefe(ok, text):
    global fehler
    print(("  ok    " if ok else "  FEHLER ") + text)
    if not ok:
        fehler += 1


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        lieder = tmp / "lieder"
        lieder.mkdir()
        dateien = {}
        for n in ("Lobe den Herren", "Tochter Zion", "Stille Nacht", "Macht hoch die Tuer", "O du froehliche"):
            f = lieder / f"{n}.sng"
            f.write_text(f"#Title={n}\n---\nText\n", encoding="utf-8")
            dateien[n] = str(f)
        ordner = tmp / "ablaeufe"
        ordner.mkdir()
        (ordner / "a.txt").write_text("Gottesdienst am 10.01.2027, 10:00 Uhr\nBegrüßung\nLied A\nLesung\nLied B\nPredigt\n"
                                      "Lied C\nSegen\nLied D\n", encoding="utf-8")
        a = ab.Ablauf(ordner, tmp / "stand.json", {"anfang_szene": ""})
        a.laden("a.txt")
        a.lied_datei = lambda pfad: Path(pfad) if Path(pfad).is_file() else None  # ohne Bibliothek
        plan = ["Lobe den Herren", "Tochter Zion", "Stille Nacht", "Macht hoch die Tuer", "O du froehliche"]
        a.plan_quelle = lambda: [{"typ": "lied", "datei": dateien[n], "existiert": True} for n in plan] \
            + [{"typ": "bild", "datei": str(tmp / "bild.jpg"), "existiert": False}]
        idx = {p["text"]: i for i, p in enumerate(a.punkte)}
        with a.lock:
            for p in a.punkte:
                p["kategorie"] = "lied" if p["text"].startswith("Lied") else "pult"
            a.punkte[idx["Lied A"]]["sb"] = {"datei": dateien["Lobe den Herren"]}
            a.punkte[idx["Lied B"]]["sb"] = {"datei": dateien["Stille Nacht"]}      # ueber Kreuz mit C
            a.punkte[idx["Lied C"]]["sb"] = {"datei": dateien["Tochter Zion"]}

        print("1) Linien, Kreuzungen, Lücken")
        d = a.zuordnung_uebersicht()
        pruefe([r["name"] for r in d["rechts"]][:2] == ["Lobe den Herren", "Tochter Zion"] and d["rechts"][5]["typ"] == "bild",
               "rechts SongBeamers Plan in Reihenfolge, Medien dabei")
        lin = {x["i"]: x for x in d["linien"]}
        pruefe(lin[idx["Lied A"]]["k"] == 0 and not lin[idx["Lied A"]]["kreuzt"], "Lied A gerade")
        pruefe(lin[idx["Lied B"]]["kreuzt"] and lin[idx["Lied C"]]["kreuzt"], "B und C über Kreuz")
        frei = [r["name"] for r in d["rechts"] if r["frei"]]
        pruefe(frei == ["Macht hoch die Tuer", "O du froehliche"], f"freie Lieder rechts ({frei})")
        pruefe(not any(l["datei"] for l in d["links"] if l["text"] == "Lied D"), "Lied D ohne Lied")
        pruefe(d["vorschlaege"] == [], f"bei zwei freien rechts kein Vorschlag ({d['vorschlaege']})")

        print("2) Passende Lücke = Vorschlag")
        plan.remove("O du froehliche")
        d = a.zuordnung_uebersicht()
        pruefe(d["vorschlaege"] == [{"i": idx["Lied D"], "k": 3}], f"Lied D ↔ Macht hoch ({d['vorschlaege']})")

        print("3) Zuordnen und neuer Punkt")
        a.befehl({"nr": a.nr, "aktion": "ablauf_lied_setzen", "index": idx["Lied D"], "pfad": dateien["Macht hoch die Tuer"],
                  "punkt_text": "Lied D"})
        pruefe(Path(a._gewaehlt(a.punkte[idx["Lied D"]])).name == "Macht hoch die Tuer.sng", "von Hand zugeordnet")
        d = a.zuordnung_uebersicht()
        pruefe(any(x["i"] == idx["Lied D"] and x["k"] == 3 for x in d["linien"]), "jetzt mit Linie")
        plan.append("O du froehliche")
        d = a.zuordnung_uebersicht()
        r = next(r for r in d["rechts"] if r["name"] == "O du froehliche")
        pruefe(r["frei"] and r["nach"] == idx["Lied D"], f"neuer Punkt käme nach Lied D (nach={r['nach']})")
        n = len(a.punkte)
        a.befehl({"nr": a.nr, "aktion": "ablauf_lied_neu", "index": r["nach"], "pfad": r["pfad"], "punkt_text": "Lied D"})
        pruefe(len(a.punkte) == n + 1 and a.punkte[idx["Lied D"] + 1]["text"] == "O du froehliche"
               and a.punkte[idx["Lied D"] + 1]["kategorie"] == "lied", "als Liedpunkt eingefügt")
        a.befehl({"nr": a.nr, "aktion": "ablauf_lied_neu", "index": -1, "pfad": dateien["Stille Nacht"]})
        pruefe(a.punkte[0]["text"] == "Stille Nacht", "-1 = ganz vorne")
        a.befehl({"nr": a.nr, "aktion": "ablauf_lied_neu", "index": 0, "pfad": "C:/gibt/es/nicht.sng"})
        pruefe(a.punkte[1]["text"] != "nicht", "nur Lieder der Bibliothek")

    print()
    print("Alles in Ordnung" if not fehler else f"{fehler} FEHLER")
    sys.exit(1 if fehler else 0)


if __name__ == "__main__":
    main()
