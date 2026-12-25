"""Lied ueber den Strophenanfang finden (sbplan.suche_strophenanfang), Frage im Dock, Pruefung der alten Ablaeufe."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import ablauf as ab
import lieder_pruefen as lp
import sbplan

FEHLER = 0


def pruefe(ok: bool, text: str) -> None:
    global FEHLER
    print(f"  {'ok    ' if ok else 'FEHLER'} {text}")
    FEHLER += not ok


def lied(ordner: Path, titel: str, strophen: list[str]) -> dict:
    d = ordner / f"{titel}.sng"
    d.write_text(f"#Title={titel}\n" + "".join(f"---\nVers {i}\n{s}\n" for i, s in enumerate(strophen, 1)), encoding="utf-8")
    return {"typ": "lied", "caption_anzeige": titel, "datei": str(d), "vers_order": None, "vers_stop": False}


def main() -> int:
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        krippe = lied(tmp, "Ich steh an deiner Krippen hier", ["Ich steh an deiner Krippen hier,\no Jesu, du mein Leben",
                      "Da ich noch nicht geboren war", "Ich lag in tiefster Todesnacht",
                      "Ich sehe dich mit Freuden an\nund kann mich nicht satt sehen", "Wann oft mein Herz im Leibe weint"])
        engel = lied(tmp, "Hört der Engel", ["Hört, der Engel helle Lieder\nklingen das weite Feld entlang", "Hirten, warum wird gesungen"])
        plan = [engel, krippe]

        print("1) Strophenanfang")
        v = sbplan.suche_strophenanfang(plan, "Lobvers: 37,4 Ich sehe dich mit Freuden")
        pruefe(bool(v) and v["eintrag"] is krippe and v["strophe"] == 4 and v["strophen"] == [4], f"Lobvers = Strophe 4 {v and v['strophen']}")
        v = sbplan.suche_strophenanfang(plan, "Lied 37,4+5 Ich sehe dich mit Freuden an")
        pruefe(bool(v) and v["strophen"] == [4, 5], "genannte Strophen gelten")
        v = sbplan.suche_strophenanfang(plan, "Ich steh an deiner Krippen")
        pruefe(bool(v) and v["strophe"] == 1 and v["strophen"] is None, "Strophe 1 ohne Nummer: ganze Lied")
        for z in ("Glaubensbekenntnis", "Ehre sei Gott", "Herr, erbarme dich", "Ich sehe", "Lesung Joh 1, 1-5.9-14.(Tomi.)"):
            pruefe(sbplan.suche_strophenanfang(plan, z) is None, f"kein Vorschlag: {z}")
        doppelt = lied(tmp, "Anderes Lied", ["Etwas ganz anderes hier", "Ich sehe dich mit Freuden an"])
        pruefe(sbplan.suche_strophenanfang(plan + [doppelt], "Lobvers: Ich sehe dich mit Freuden") is None, "zwei Lieder fangen so an: kein Raten")

        print("2) Frage im Dock")
        alt = sbplan.aktueller_plan
        sbplan.aktueller_plan = lambda ordner=None: (tmp / "x.col", plan)
        try:
            a = ab.Ablauf(tmp, tmp / "ablauf_stand.json", {"kameras_auto": False})
            a._aus_zeilen("x.docx", ["Gottesdienst 25.12.2026 10:00", "Lobvers: 37,4 Ich sehe dich mit Freuden", "Lied 54,1-2 Hört der Engel.", "Predigt"])
            i = next(k for k, p in enumerate(a.punkte) if p["text"].startswith("Lobvers"))
            a._pruefen_jetzt()
            p = a.punkte[i]
            pruefe(p["sb"] is None and not p.get("lied") and not p.get("folge"), "nichts von selbst eingestellt")
            f = next((f for f in a._fragen() if f["id"] == f"lied:{i}"), None)
            pruefe(bool(f) and f["optionen"][0]["text"].endswith("– Strophe 4"), f"Frage: {f and f['optionen'][0]['text']}")
            a._frage_beantworten({"id": f"lied:{i}", "wert": f["optionen"][0]["wert"]})
            pruefe(p.get("folge") == ["Vers 4"] and p.get("lied_hand") is True, "Antwort: Lied und Strophe 4 gesetzt")
            a._pruefen_jetzt()
            pruefe((p["sb"] or {}).get("datei") == krippe["datei"] and not p["warnungen"], "danach im Plan gefunden")
            pruefe(not any(f["id"] in (f"lied:{i}", f"strophen:{i}") for f in a._fragen()), "keine weitere Frage nach Lied oder Strophen")
            pruefe("vorschlag" not in (tmp / "ablauf_stand.json").read_text(encoding="utf-8").replace('"vorschlag": false', ""), "Vorschlag wird nicht gespeichert")
            a._frage_beantworten({"id": f"lied:{i}", "zurueck": True})
            a._pruefen_jetzt()
            a._frage_beantworten({"id": f"lied:{i}", "weg": True})
            pruefe(not p.get("folge") and not any(f["id"] == f"lied:{i}" for f in a._fragen()), "zurueck und ueberspringen")
        finally:
            sbplan.aktueller_plan = alt

        print("2b) Lied fehlt: freie Lieder des offenen SongBeamer-Plans anbieten (Nutzer, 25.12.2026)")
        import datetime
        stille = lied(tmp, "Stille Nacht", ["Stille Nacht, heilige Nacht"])
        sbplan.aktueller_plan = lambda ordner=None: (tmp / "x.col", [engel, stille])

        def neu_laden(datum: datetime.date, name: str = "y.docx") -> ab.Ablauf:
            a = ab.Ablauf(tmp, tmp / f"stand_{name}_{datum}.json", {"kameras_auto": False})
            a._aus_zeilen(name, [f"Gottesdienst {datum:%d.%m.%Y} 10:00", "Lied 54,1-2 Hört der Engel.",
                                     "Lied 46 Ganz woanders", "Predigt"])
            for p in a.punkte:  # hier ohne Bibliothek: Titel wie nach einem Treffer in der Bibliothek
                if p["kategorie"] == "lied":
                    p["titel"] = [p["text"]]
            a.lied_datei = lambda pfad: Path(pfad) if Path(pfad).is_file() else None
            a._pruefen_jetzt()
            return a
        try:
            heute = datetime.date.today()
            a = neu_laden(heute - datetime.timedelta(days=3))
            pruefe(not a.schnappschuss()["pruefung"].get("frei"), "vergangener Ablauf: nichts anbieten")
            a = neu_laden(heute)
            i = next(k for k, p in enumerate(a.punkte) if "46" in p["text"])
            frei = a.schnappschuss()["pruefung"].get("frei") or []
            pruefe([Path(e["pfad"]).name for e in frei] == ["Stille Nacht.sng"], f"Ablauf von heute: das freie Lied ({frei})")
            pruefe(any(w.startswith("fehlt im SongBeamer") for w in a.punkte[i]["warnungen"]), "Warnung am fehlenden Lied")
            a.befehl({"aktion": "ablauf_lied_setzen", "index": i, "pfad": stille["datei"], "nr": a.nr})
            a._pruefen_jetzt()
            p = a.punkte[i]
            pruefe((p["sb"] or {}).get("datei") == stille["datei"] and not p["warnungen"]
                   and not a.schnappschuss()["pruefung"].get("frei"), "angetippt: Lied gesetzt, Warnung und Angebot weg")
            sbplan.aktueller_plan = lambda ordner=None: (tmp / "x.col", [stille, lied(tmp, "Fremd", ["Ganz fremd"])])
            a = neu_laden(heute, "z.docx")
            pruefe(not a.schnappschuss()["pruefung"].get("frei"), "Plan eines anderen Gottesdienstes (nichts passt): nichts anbieten")
        finally:
            sbplan.aktueller_plan = alt

        print("2d) Lokale KI fuer den Rest (Nutzer, 25.12.2026), Modell nachgestellt")
        import ki
        import time
        christus = lied(tmp, "In Christus", ["In Christus ist mein ganzer Halt"])
        sbplan.aktueller_plan = lambda ordner=None: (tmp / "x.col", [engel, christus, stille])
        alt_ki, gefragt = (ki.modelle, ki.lied_finden), []
        ki.modelle = lambda *a, **k: ["qwen3:8b"]

        def antwort(zeile, lieder, modell, **k):
            gefragt.append(zeile)
            return next((i for i, (n, _) in enumerate(lieder) if n == "In Christus"), None) if "Alone" in zeile else None
        ki.lied_finden = antwort

        def ki_ablauf(name: str, **sendung) -> ab.Ablauf:
            a = ab.Ablauf(tmp, tmp / f"stand_{name}.json", {"kameras_auto": False, "ki_modell": "qwen3:8b"})
            a._aus_zeilen(f"{name}.docx", [f"Gottesdienst {datetime.date.today() + datetime.timedelta(days=3):%d.%m.%Y} 10:00",
                                           "Lied 54,1-2 Hört der Engel.", "Lied: In Christ Alone", "Lied: Ganz woanders", "Predigt"])
            next(p for p in a.punkte if "Engel" in p["text"])["titel"] = ["Hört der Engel"]  # wie nach einem Treffer in der Bibliothek
            a.sendung.update(sendung)
            for _ in range(2):
                a._pruefen_jetzt()
                bis = time.monotonic() + 5
                while a._ki_lieder_laeuft and time.monotonic() < bis:
                    time.sleep(0.02)
            return a
        try:
            a = ki_ablauf("ki")
            i = next(k for k, p in enumerate(a.punkte) if "Alone" in p["text"])
            f = next((f for f in a._fragen() if f["id"] == f"lied:{i}"), None)
            pruefe(bool(f) and "vielleicht" in f["frage"] and "KI" in f["optionen"][0]["ordner"], f"Frage mit KI-Hinweis: {f and f['frage']}")
            pruefe(a.punkte[i]["sb"] is None and not a.punkte[i].get("lied"), "nichts von selbst eingestellt")
            pruefe(a.punkte[i + 1].get("vorschlag") is None, "keins davon: kein Vorschlag")
            pruefe(sorted(gefragt) == ["Lied: Ganz woanders", "Lied: In Christ Alone"], f"jede offene Zeile genau einmal gefragt: {gefragt}")
            a._frage_beantworten({"id": f"lied:{i}", "wert": f["optionen"][0]["wert"]})
            a._pruefen_jetzt()
            pruefe((a.punkte[i]["sb"] or {}).get("datei") == christus["datei"], "Antwort: Lied gesetzt")
            gefragt.clear()
            ki_ablauf("ki_stream", stream=True)
            ki_ablauf("ki_aufnahme", aufnahme=True)
            pruefe(not gefragt, "nie bei laufendem Stream oder laufender Aufnahme")
        finally:
            sbplan.aktueller_plan = alt
            ki.modelle, ki.lied_finden = alt_ki

        print("2c) Namen fuer diesen Gottesdienst (Nutzer, 25.12.2026)")
        a = ab.Ablauf(tmp, tmp / "stand_namen.json", {"kameras_auto": False})
        a._aus_zeilen("namen.docx", ["Gottesdienst 25.12.2026 10:00", "Predigt"])
        v = a.version
        a.befehl({"aktion": "ablauf_kanal_name", "name": "Kanal1", "wert": "  Carla   Gesang ", "nr": a.nr})
        pruefe(a.schnappschuss()["kanal_namen"] == {"Kanal1": "Carla Gesang"} and a.version > v, "gesetzt, Leerzeichen bereinigt")
        a._aus_zeilen("namen.docx", ["Gottesdienst 25.12.2026 10:00", "Predigt"])
        a._liste_anwenden()
        pruefe(a.kanal_namen == {"Kanal1": "Carla Gesang"}, "nach erneutem Laden desselben Ablaufs noch da")
        b2 = ab.Ablauf(tmp, tmp / "stand_namen.json", {"kameras_auto": False})
        pruefe(b2.kanal_namen == {"Kanal1": "Carla Gesang"}, "nach Neustart noch da")
        a._aus_zeilen("anders.docx", ["Gottesdienst 26.12.2026 10:00", "Predigt"])
        a._liste_anwenden()
        pruefe(a.kanal_namen == {}, "anderer Gottesdienst: wieder die festen Namen")
        a._aus_zeilen("namen.docx", ["Gottesdienst 25.12.2026 10:00", "Predigt"])
        a._liste_anwenden()
        a.befehl({"aktion": "ablauf_kanal_name", "name": "Kanal1", "wert": "", "nr": a.nr})
        pruefe(a.kanal_namen == {}, "leer = fester Name")

        print("3) Pruefung alter Ablaeufe")
        r = lp.eine_pruefen(["Orgelvorspiel", "Lied 54,1-3 Hört der Engel.", "Lobvers: 37,4 Ich sehe dich mit Freuden", "Lied 99 Ganz unbekannt", "Predigt"], plan)
        pruefe([x["stand"] for x in r] == ["gefunden", "vorschlag", "fehlt"], f"{[x['stand'] for x in r]}")
        pruefe("hat aber nur" in r[0]["hinweis"], "Strophe 3 gibt es nicht: gemeldet")
        pruefe("1 über den Strophenanfang, 1 nicht gefunden, 1 mit falschen" in lp.zusammenfassung([("a", r)]), lp.zusammenfassung([("a", r)]))
    print("\nAlles in Ordnung" if not FEHLER else f"\n{FEHLER} FEHLER")
    return 1 if FEHLER else 0


if __name__ == "__main__":
    sys.exit(main())
