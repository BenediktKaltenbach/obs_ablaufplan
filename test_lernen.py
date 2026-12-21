"""Test: Lernmodus fuer Kategorien (lernen.py) mit dem Ablauf.

    .venv\\Scripts\\python.exe test_lernen.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import ablauf as ab  # noqa: E402
import lernen  # noqa: E402

FEHLER = 0


def pruefe(ok: bool, text: str) -> None:
    global FEHLER
    print(f"  {'ok    ' if ok else 'FEHLER'} {text}")
    if not ok:
        FEHLER += 1


def liste(ordner: Path, datei: str, punkte: list[dict]) -> None:
    ordner.mkdir(exist_ok=True)
    (ordner / (datei + ".json")).write_text(json.dumps({"datei": datei, "punkte": punkte}), encoding="utf-8")


def main() -> int:
    print("1) Schluessel")
    pruefe(lernen.schluessel("Lesung: Lukas 1,26-38") == "lesung", "Lesung: Bibelstelle faellt weg")
    pruefe(lernen.schluessel("Eingangslied: EG 1 Macht hoch") == "eingangslied", "Liednummer faellt weg")
    pruefe(lernen.schluessel("Musik zur Austeilung") == "musik zur austeilung", "kurzer Text bleibt")

    with tempfile.TemporaryDirectory() as tmp_:
        tmp = Path(tmp_)
        a = ab.Ablauf(tmp, tmp / "ablauf_stand.json")
        lo = a.listen_ordner
        zeilen = ["Gottesdienst am 1. Advent, 10:00 Uhr", "Musik zur Austeilung", "Anspiel der Konfis", "Predigt"]

        print("2) Erst einmal von Hand: noch keine Regel")
        liste(lo, "a.docx", [{"text": "Musik zur Austeilung", "kategorie": "abendmahl", "kategorie_hand": True}])
        a._aus_zeilen("neu.docx", zeilen)
        pruefe(a.punkte[1]["kategorie"] == "lied" and not a.punkte[1].get("kategorie_gelernt"), "einmal reicht nicht")

        print("3) Zweimal von Hand (eine aeltere Liste ohne Markierung): Regel gilt")
        liste(lo, "b.docx", [{"text": "Musik zur Austeilung", "kategorie": "abendmahl"},   # weicht von Stichwort ab
                             {"text": "Predigt", "kategorie": "predigt"},                 # = Stichwort: zaehlt nicht
                             {"text": "Anspiel der Konfis", "kategorie": "sonstiges", "kategorie_hand": True}])
        a._aus_zeilen("neu.docx", zeilen)
        pruefe(a.punkte[1]["kategorie"] == "abendmahl" and a.punkte[1].get("kategorie_gelernt"), "gelernt: Abendmahl")
        pruefe(a.punkte[2]["kategorie"] != "sonstiges" or not a.punkte[2].get("kategorie_gelernt"), "Anspiel nur einmal: nicht gelernt")
        sn = a.schnappschuss()
        regeln = sn["gelernt"]["regeln"]
        pruefe(len(regeln) == 1 and regeln[0]["kategorie"] == "abendmahl" and regeln[0]["anzahl"] == 2, f"im Dock: {regeln}")
        pruefe("gelernt" not in json.dumps(sn["punkte"][1]), "im Ablauf selbst kein Hinweis")

        print("4) Gelernt gesetzte Kategorien zaehlen nicht mit")
        a._liste_speichern()
        gespeichert = json.loads((lo / "neu.docx.json").read_text(encoding="utf-8"))
        pruefe(gespeichert["punkte"][1]["kategorie_gelernt"] and not gespeichert["punkte"][1]["kategorie_hand"],
               "als gelernt markiert gespeichert")
        a.lernen.neu_lesen()
        pruefe(a.lernen.liste["musik zur austeilung"]["anzahl"] == 2, "Anzahl bleibt 2")

        print("5) Von Hand gewaehlt geht vor, Mehrheit")
        a.befehl({"aktion": "ablauf_kategorie", "index": 1, "wert": "lied", "nr": a.nr})
        pruefe(a.punkte[1]["kategorie"] == "lied" and a.punkte[1]["kategorie_hand"], "von Hand umgestellt")
        r = a.lernen.liste.get("musik zur austeilung")
        pruefe(r is not None and r["andere"] == 1 and r["anzahl"] == 2, "eine Gegenstimme: Regel gilt noch (2 gegen 1)")
        a._aus_zeilen("neu.docx", zeilen)
        pruefe(a.punkte[1]["kategorie"] == "lied", "beim Neuladen bleibt die Handwahl dieser Liste")

        print("6) Regel abschalten")
        (lo / "neu.docx.json").unlink()
        a.befehl({"aktion": "ablauf_lernen_aus", "schluessel": "musik zur austeilung", "nr": a.nr})
        a._aus_zeilen("anders.docx", zeilen)
        pruefe(a.punkte[1]["kategorie"] == "lied", "abgeschaltet: wieder Stichwort")
        pruefe(json.loads((tmp / "gelernt.json").read_text(encoding="utf-8"))["aus"] == {"musik zur austeilung": "abendmahl"},
               "in gelernt.json gemerkt")
        a.befehl({"aktion": "ablauf_lernen_wieder", "schluessel": "musik zur austeilung", "nr": a.nr})
        a.befehl({"aktion": "ablauf_lernen_an", "wert": False, "nr": a.nr})
        a._aus_zeilen("anders.docx", zeilen)
        pruefe(a.punkte[1]["kategorie"] == "lied", "Schalter aus: nichts angewendet")
        a.befehl({"aktion": "ablauf_lernen_an", "wert": True, "nr": a.nr})
        a._aus_zeilen("anders.docx", zeilen)
        pruefe(a.punkte[1]["kategorie"] == "abendmahl", "wieder an")

    print()
    print("Alles in Ordnung" if FEHLER == 0 else f"{FEHLER} FEHLER")
    return 1 if FEHLER else 0


if __name__ == "__main__":
    sys.exit(main())
