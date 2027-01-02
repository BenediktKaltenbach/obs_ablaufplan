"""Test: Headset-Traeger in Klammern am Punkt (ablauf.py, headset_personen).
Aufruf: .venv\\Scripts\\python.exe test_headset_person.py"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import ablauf as ab
from mikros import Mikros

fehler = 0


def pruefe(ok, text):
    global fehler
    print(("  ok    " if ok else "  FEHLER ") + text)
    if not ok:
        fehler += 1


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        pult = tmp / "pult.json"
        pult.write_text(json.dumps({
            "kanaele": [{"name": n, "midi": f"cc:1:{70 + i}"} for i, n in enumerate(["Pult", "Altar", "Kanzel", "Headset", "Raum 1"])],
            "kategorien": {"pult": {"an": ["Pult"], "aus": []}, "liturgie": {"an": ["Raum 1", "Headset"], "aus": []},
                           "predigt": {"an": ["Kanzel"], "aus": []}, "lied": {"an": ["Raum 1"], "aus": []}}}), encoding="utf-8")
        ordner = tmp / "ablaeufe"
        ordner.mkdir()
        (ordner / "a.txt").write_text("Gottesdienst am 10.01.2027, 10:00 Uhr\nBegrüßung (Muster)\nLesung (Muster, Lektorin)\n"
                                      "Predigt (Pfr. Muster)\nAbkündigungen\nFürbitten (Muster und Kirchenvorstand)\n"
                                      "Lied (Musterfrau)\n", encoding="utf-8")
        a = ab.Ablauf(ordner, tmp / "stand.json", {"anfang_szene": "", "headset_personen": ["Muster"]})
        a.mikros = Mikros(pult, None, ab.MIKRO_KATEGORIEN)
        a.laden("a.txt")
        kat = {"Begrüßung (Muster)": "pult", "Lesung (Muster, Lektorin)": "pult", "Predigt (Pfr. Muster)": "predigt",
               "Abkündigungen": "pult", "Fürbitten (Muster und Kirchenvorstand)": "pult", "Lied (Musterfrau)": "lied"}
        with a.lock:
            for p in a.punkte:
                p["kategorie"] = kat[p["text"]]
        an = {p["text"]: p["mikros"]["an"] for p in a.schnappschuss()["punkte"]}
        aus = {p["text"]: p["mikros"]["aus"] for p in a.schnappschuss()["punkte"]}
        pruefe(an["Begrüßung (Muster)"] == ["Headset"] and "Pult" in aus["Begrüßung (Muster)"],
               f"allein: Headset statt Pult ({an['Begrüßung (Muster)']})")
        pruefe(an["Lesung (Muster, Lektorin)"] == ["Pult", "Headset"], f"mit anderen: Pult und Headset ({an['Lesung (Muster, Lektorin)']})")
        pruefe(an["Fürbitten (Muster und Kirchenvorstand)"] == ["Pult", "Headset"], "„und“ zählt als mehrere")
        pruefe(an["Predigt (Pfr. Muster)"] == ["Headset"], f"Titel davor stört nicht ({an['Predigt (Pfr. Muster)']})")
        pruefe(an["Abkündigungen"] == ["Pult"], "ohne Namen: Standard")
        pruefe(an["Lied (Musterfrau)"] == ["Raum 1"], "nur ganze Namen („Musterfrau“ ist nicht gemeint)")
        with a.lock:
            a.optionen["headset"] = False
        an = {p["text"]: p["mikros"]["an"] for p in a.schnappschuss()["punkte"]}
        pruefe(an["Begrüßung (Muster)"] == ["Pult"], "Gottesdienst ohne Headset: Regel greift nicht")
        with a.lock:
            a.optionen.pop("headset")
            a.punkte[0]["mikros"] = {"an": ["Altar"], "aus": []}
        an = {p["text"]: p["mikros"]["an"] for p in a.schnappschuss()["punkte"]}
        pruefe(an["Begrüßung (Muster)"] == ["Altar"], "am Punkt selbst Eingetragenes geht vor")
        a.headset_personen = []
        with a.lock:
            a.punkte[0]["mikros"] = None
        pruefe({p["text"]: p["mikros"]["an"] for p in a.schnappschuss()["punkte"]}["Begrüßung (Muster)"] == ["Pult"],
               "ohne eingetragene Namen: nichts")

    print()
    print("Alles in Ordnung" if not fehler else f"{fehler} FEHLER")
    sys.exit(1 if fehler else 0)


if __name__ == "__main__":
    main()
