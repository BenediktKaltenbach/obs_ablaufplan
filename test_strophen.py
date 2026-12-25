"""Test: Strophenfolge (strophen.py) und Weiter mit gewaehlten Strophen im Ablauf.

    .venv\\Scripts\\python.exe test_strophen.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import ablauf as ab  # noqa: E402
import sbplan  # noqa: E402
import songbeamer as sbm  # noqa: E402
import strophen as st  # noqa: E402

FEHLER = 0


def pruefe(ok: bool, text: str) -> None:
    global FEHLER
    print(f"  {'ok    ' if ok else 'FEHLER'} {text}")
    if not ok:
        FEHLER += 1


LIED = "#Title=Testlied\n---\nVers 1\na\n---\nb\n---\nRefrain\nr\n---\nVers 2\nc\n---\nVers 3\nd\n---\nVers 4\ne\n"


class FalscherSongBeamer:
    def __init__(self):
        self.z = {"verbunden": True, "datei": "", "typ": "", "seite": None, "schwarz": True, "hintergrund": False}
        self.gesendet = []

    def zustand(self):
        return self.z

    def senden(self, aktion, p=""):
        self.gesendet.append((aktion, p) if p and aktion != "LoadItem" else aktion)
        if aktion == "LoadItem":
            self.z = dict(self.z, datei=Path(p).name, typ=sbm.typ_von(p), seite=None, schwarz=False)
        elif aktion in ("Presenter_Black", "Presenter_BGOnly"):
            self.z = dict(self.z, schwarz=True, hintergrund=aktion == "Presenter_BGOnly")
        return True


def main() -> int:
    print("1) Bausteine")
    info = {"teile": [("Vers 1", 2), ("Refrain", 1), ("Vers 2", 1), ("Vers 3", 1), ("Vers 4", 1)], "vers_order_datei": None}
    pruefe(st.aus_strophen(info, [1, 3]) == (["Vers 1", "Refrain", "Vers 3", "Refrain"], []),
           "Datei ohne Folge: Refrain nach jeder gewaehlten Strophe")
    mit = dict(info, vers_order_datei=["Refrain", "Vers 1", "Refrain", "Vers 2", "Vers 3", "Refrain", "Vers 4"])
    pruefe(st.aus_strophen(mit, [2, 3, 9]) == (["Refrain", "Vers 2", "Vers 3", "Refrain"], [9]),
           "mit #VerseOrder: Muster des Lieds bleibt, fehlende Strophe gemeldet")
    pruefe(st.lesen("1 R 2-3, ref", info) == (["Vers 1", "Refrain", "Vers 2", "Vers 3", "Refrain"], []), "Eingabe '1 R 2-3, ref'")
    pruefe(st.lesen("1 x", info)[1] == ["x"], "Unbekanntes wird gemeldet")
    pruefe(st.text(["Vers 1", "Refrain", "Bridge", "Vers 12"]) == "1 R B 12", "Kurzform")
    pruefe(st.mit_refrain(info, ["Vers 1", "Refrain", "Vers 2", "Vers 3"]) == ["Vers 1", "Refrain", "Vers 2", "Refrain", "Vers 3", "Refrain"],
           "ein Refrain, mehrere Strophen: Refrain zwischen den Strophen")
    pruefe(st.mit_refrain(info, ["Refrain", "Vers 1", "Vers 2"]) == ["Refrain", "Vers 1", "Refrain", "Vers 2", "Refrain"],
           "Refrain vor der ersten Strophe: Lied beginnt mit dem Refrain")
    gstop = {"teile": [("Vers 1", 1), ("Refrain", 1)] + [(f"Vers {k}", 1) for k in range(2, 7)],
             "vers_order_datei": ["Vers 1", "Refrain", "Vers 2", "Refrain", "Vers 5", "Refrain"]}
    pruefe(st.aus_strophen(gstop, [1, 2, 5, 6]) == (["Vers 1", "Refrain", "Vers 2", "Refrain", "Vers 5", "Refrain", "Vers 6", "Refrain"], []),
           "Strophe 6 steht nicht in der VerseOrder der Datei, aber im Lied: mit Refrain")
    vorn = {"teile": [("Refrain", 1), ("Vers 1", 1), ("Vers 2", 1), ("Vers 3", 1)], "vers_order_datei": None}
    pruefe(st.aus_strophen(vorn, [1, 3]) == (["Refrain", "Vers 1", "Refrain", "Vers 3", "Refrain"], []),
           "Strophen 1 und 3, Refrain am Anfang: R 1 R 3 R")
    zwei = {"teile": [("Vers 1", 1), ("Refrain 1", 1), ("Vers 2", 1), ("Refrain 2", 1)], "vers_order_datei": None}
    pruefe(st.mit_refrain(zwei, ["Vers 1", "Refrain 1", "Vers 2", "Refrain 2"]) == ["Vers 1", "Refrain 1", "Vers 2", "Refrain 2"],
           "zwei verschiedene Refrains: bleibt wie es ist")
    ohne = {"teile": [("", 2), ("Refrain", 1), ("Vers 2", 1), ("Vers 3", 1)], "vers_order_datei": None}
    pruefe(st.teilnamen(ohne) == ["", "Refrain", "Vers 2", "Vers 3"], "Strophe ohne Überschrift wird aufgenommen")
    pruefe(st.kurz("", ohne) == "1" and st.anzeige(ohne, "") == "Vers 1", "… und heißt Vers 1")
    pruefe(st.aus_strophen(ohne, [1, 3]) == (["", "Refrain", "Vers 3", "Refrain"], []), "Strophen 1 und 3 mit unbenannter 1. Strophe")
    pruefe(st.lesen("1 R 2", ohne) == (["", "Refrain", "Vers 2"], []), "Eingabe '1 R 2' findet die unbenannte Strophe")
    pruefe(st.folien(ohne, ["", "Refrain"]) == [("", 1), ("", 2), ("Refrain", 1)], "Folien der unbenannten Strophe")
    titel = {"teile": [("", 1), ("Vers 1", 1), ("Vers 2", 1)], "vers_order_datei": None}
    pruefe(st.kurz("", titel) == "A" and st.vers_nr(titel, "") is None, "gibt es schon 'Vers 1': unbenanntes = Anfang")
    folge = st.folien(info, ["Vers 1", "Refrain", "Vers 2"])
    pruefe(st.seite_fuer(folge, ("Refrain", 1)) == 3 and st.seite_fuer(folge, ("Vers 4", 1)) is None, "Seite finden")

    with tempfile.TemporaryDirectory() as tmp_:
        tmp = Path(tmp_)
        lied = tmp / "Testlied.sng"
        lied.write_text(LIED, encoding="utf-8")
        lied2 = tmp / "Zweites Lied.sng"
        lied2.write_text(LIED.replace("Testlied", "Zweites Lied"), encoding="utf-8")
        a = ab.Ablauf(tmp, tmp / "ablauf_stand.json", {"kameras_auto": False})
        a.listen_ordner = tmp / "listen"
        a.datei = "test.docx"
        punkt = lambda text, d=lied: {"text": text, "kategorie": "lied", "kamera": "", "erledigt": False,
                              "titel": ["testlied"], "medien": [],
                              "sb": {"datei": str(d), "vers_order": None, "vers_stop": False, "caption": ""}}
        a.punkte = [punkt("Lied: Testlied, Strophen 1 und 3"), punkt("Lied: Zweites Lied", lied2), {
            "text": "Segen", "kategorie": "liturgie", "kamera": "", "erledigt": False, "titel": [], "medien": []}]
        a.songbeamer = sb = FalscherSongBeamer()

        print("2) Weiter mit gewaehlten Strophen (1 und 3, Refrain dazwischen)")
        a.befehl({"aktion": "ablauf_jetzt", "index": 0, "nr": a.nr})
        pruefe(sb.gesendet == ["LoadItem"], "Lied geoeffnet")
        pruefe(a.cue_taste_text() == "▶ Vers 1\n1/2", f"Taste: {a.cue_taste_text()!r}")
        sb.gesendet.clear()
        erwartet = ["Presenter_NextPage", "Presenter_NextPage", "Presenter_NextPage",
                    ("Presenter_SetPage", "5"), ("Presenter_SetPage", "3")]
        texte, naechste = [], []
        for _ in erwartet:
            texte.append(a.cue_plan()[1])
            naechste.append(a.naechste_sb_seite())
            a.befehl({"aktion": "ablauf_cue", "nr": a.nr})
        pruefe(sb.gesendet == erwartet, f"Seiten: 1, 2, 3 (Refrain), Sprung zu 5 (Vers 3), zu 3 (Refrain) {sb.gesendet}")
        pruefe("springt zu Seite 5" in texte[3] and texte[3].startswith("▶ Vers 3"), f"Text vor dem Sprung: {texte[3]!r}")
        pruefe(naechste == [1, 2, 3, 5, 3], f"App markiert die nächste Folie laut Ablauf, auch den Refrain zum zweiten Mal ({naechste})")
        sn = a.schnappschuss()["punkte"][0]["folge"]
        pruefe(sn["teile"] == ["1", "R", "3", "R"] and sn["quelle"] == "ablauf" and sn["jetzt"] == 3
               and sn["songbeamer"] == "1 R 2 3 4", f"Dock: Folge und aktueller Teil {sn}")
        pruefe(a.cue_plan()[0] == "abblenden", "nach dem letzten Refrain: Text weg")
        a.befehl({"aktion": "ablauf_cue", "nr": a.nr})
        a.befehl({"aktion": "ablauf_cue", "nr": a.nr})
        pruefe(a.aktuell == 1, "danach Schwarz und naechster Punkt")

        print("3) Ohne Strophenangabe: SongBeamers Folge, aber mit Teilnamen")
        pruefe(a.cue_taste_text() == "▶ Vers 1\n1/2" and a.cue_plan()[1] == "▶ Vers 1 (1/2)", "erste Folie: Vers 1")
        sb.gesendet.clear()
        for _ in range(3):
            a.befehl({"aktion": "ablauf_cue", "nr": a.nr})
        pruefe(sb.gesendet == ["Presenter_NextPage"] * 3 and a.cue_taste_text() == "▶ Vers 2", "blaettert normal, naechstes: Vers 2")
        sn1 = a.schnappschuss()["punkte"][1]["folge"]
        pruefe(sn1["quelle"] == "refrain" and sn1["teile"] == ["1", "R", "2", "R", "3", "R", "4", "R"],
               f"nur ein Refrain im Lied: nach jeder Strophe {sn1['teile']}")

        print("3b) Lied ganz ohne Überschriften: keine einzelne „1“")
        nackt = tmp / "Ohne Marker.sng"
        nackt.write_text("#Title=Ohne Marker\n---\nZeile eins\nZeile zwei\n---\nZeile drei\n", encoding="utf-8")
        pruefe(a._strophen({"text": "Lied", "titel": [], "sb": {"datei": str(nackt), "vers_order": None,
                                                                  "vers_stop": False, "caption": ""}}) is None,
               "keine Strophenfolge, Weiter blättert einfach")

        print("4) Folge eintippen")
        a.befehl({"aktion": "ablauf_folge", "index": 1, "wert": "4 R", "nr": a.nr})
        pruefe(a.punkte[1]["folge"] == ["Vers 4", "Refrain"], "eigene Folge gespeichert")
        pruefe(a.cue_plan()[1] == "▶ Vers 4 – springt zu Seite 6", f"springt zu Vers 4: {a.cue_plan()[1]!r}")
        a.befehl({"aktion": "ablauf_folge", "index": 1, "wert": "4 Z", "nr": a.nr})
        pruefe(a.meldung["fehler"] and "Z" in a.meldung["text"] and a.punkte[1]["folge"] == ["Vers 4", "Refrain"],
               "Unbekanntes: Fehlermeldung, Folge bleibt")
        gespeichert = (a.listen_ordner / "test.docx.json").read_text(encoding="utf-8")
        pruefe('"Vers 4"' in gespeichert, "in der Liste gemerkt")
        with a.lock:
            a.punkte[1]["lied"], a.punkte[1]["lied_hand"] = "x.sng", True
            a._speichern()
        neu = ab.Ablauf(tmp, tmp / "ablauf_stand.json", {"kameras_auto": False})
        pruefe(neu.punkte[1].get("lied_hand") is True and neu.punkte[1].get("folge") == ["Vers 4", "Refrain"],
               "nach Neustart: Lied von Hand und Folge noch da")
        a.punkte[1].pop("lied"); a.punkte[1].pop("lied_hand")
        hinweise = ["Ablauf nennt Strophe 4, SongBeamer zeigt Vers 1–4", "alte Rechtschreibung: daß"]
        a.punkte[1]["warnungen"], automatik = list(hinweise), a.automatik
        a.automatik = True
        sn = a.schnappschuss()["punkte"][1]
        pruefe(sn["warnungen"] == hinweise[1:] and sn["warnungen_quittiert"] == 0,
               "Plugin zeigt die gewuenschten Strophen selbst: kein Strophen-Hinweis, andere bleiben")
        a.automatik = False
        pruefe(a.schnappschuss()["punkte"][1]["warnungen"] == hinweise, "SongBeamer von Hand: Hinweis bleibt")
        a.punkte[1]["warnungen"], a.automatik = [], automatik
        a.befehl({"aktion": "ablauf_folge", "index": 1, "wert": "", "nr": a.nr})
        pruefe("folge" not in a.punkte[1], "leer = wieder automatisch")

        print("5) Folge aufnehmen (Knopf, dann in SongBeamer durchklicken)")
        a.befehl({"aktion": "ablauf_folge_aufnehmen", "index": 1, "nr": a.nr})
        for seite in ("1", "2", "3", "5", "3", "6"):
            a.sb_meldung("Presenter_SetPage", seite)
        pruefe(a.schnappschuss()["punkte"][1]["folge"]["aufnahme"] == ["1", "R", "3", "R", "4"], "Aufnahme laeuft mit")
        a.befehl({"aktion": "ablauf_folge_fertig", "nr": a.nr})
        pruefe(a.punkte[1]["folge"] == ["Vers 1", "Refrain", "Vers 3", "Refrain", "Vers 4"], "fertig: als Folge uebernommen")
        a.befehl({"aktion": "ablauf_folge_aufnehmen", "index": 0, "nr": a.nr})
        a.sb_meldung("Presenter_SetPage", "4")
        pruefe(a._aufnahme["namen"] == [], "anderer Punkt laeuft: nichts aufgenommen")
        a.befehl({"aktion": "ablauf_folge_abbrechen", "nr": a.nr})
        pruefe(a._aufnahme is None and "folge" not in a.punkte[0], "abgebrochen")

        print("6) Von Hand in SongBeamer geblaettert: Stelle zieht nach")
        a.befehl({"aktion": "ablauf_jetzt", "index": 0, "nr": a.nr})
        a.sb_meldung("Presenter_SetPage", "5")  # Vers 3 von Hand
        pruefe(a.cue_plan()[1].startswith("▶ Refrain"), f"naechstes nach Vers 3: Refrain ({a.cue_plan()[1]})")

    print()
    print("Alles in Ordnung" if FEHLER == 0 else f"{FEHLER} FEHLER")
    return 1 if FEHLER else 0


if __name__ == "__main__":
    sys.exit(main())
