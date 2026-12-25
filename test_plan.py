"""Test: Plan im gemeinsamen Ordner, Lied-Statistik (liederindex.py), Fragen nach dem Laden.

    .venv\\Scripts\\python.exe test_plan.py
"""

from __future__ import annotations

import json
import sys
import tempfile
import zipfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))

import ablauf as ab  # noqa: E402
import liederindex as li  # noqa: E402
from abgleich import normalisiere  # noqa: E402

FEHLER = 0


def pruefe(ok: bool, text: str) -> None:
    global FEHLER
    print(f"  {'ok    ' if ok else 'FEHLER'} {text}")
    if not ok:
        FEHLER += 1


def lied(titel: str, strophen: list[str]) -> str:
    return f"#Title={titel}\n" + "".join(f"---\nVers {i}\n{s}\n" for i, s in enumerate(strophen, 1))


WECHSEL = "#Title=Psalm 24\n---\n##2 Die Erde ist des Herrn\n##1 und was darinnen ist\n--\n##2 Machet die Tore weit\n##1 und die Türen hoch\n"
PSALM_ALT = "#Title=Psalm 24\n---\nDie Erde ist des Herrn und was darinnen ist, der Erdkreis und die darauf wohnen.\n"


def docx(pfad: Path, zeilen: list[str]) -> None:
    w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    body = "".join(f"<w:p><w:r><w:t>{z}</w:t></w:r></w:p>" for z in zeilen)
    with zipfile.ZipFile(pfad, "w") as z:
        z.writestr("word/document.xml", f'<?xml version="1.0"?><w:document {w}><w:body>{body}</w:body></w:document>')


def col(pfad: Path, eintraege: list[tuple[str, str]]) -> None:
    items = "".join(f"    item\n      Caption = '{c}'\n      FileName = '{f}'\n    end\n" for c, f in eintraege)
    pfad.write_text("object AblaufPlanItems: TAblaufPlanItems\n  items = <\n" + items.rstrip("\n") + ">\nend\n",
                    encoding="cp1252")


def falscher_abgleich(songs: Path):
    lieder, titel = [], []
    for d in sorted(songs.rglob("*.sng")):
        t = next(z[7:] for z in d.read_text(encoding="utf-8").splitlines() if z.startswith("#Title="))
        lieder.append(SimpleNamespace(kopf={}, datei=d, folien=[1, 2, 3]))
        titel.append(normalisiere(t))
    return SimpleNamespace(bib=SimpleNamespace(lieder=lieder), titel_norm=titel)


class Pult:  # genug von mikros.Mikros fuer "ohne Headset"
    kanaele = [{"name": "Headset"}, {"name": "Kanzel"}, {"name": "Altar"}]

    def zuordnung(self, kategorie, eigen=None):
        z = eigen or {"predigt": {"an": ["Headset"], "aus": ["Altar"]}, "liturgie": {"an": ["Altar"], "aus": []}}.get(kategorie, {"an": [], "aus": []})
        return {"an": list(z["an"]), "aus": list(z["aus"])}


def main() -> int:
    print("1) Bausteine")
    pruefe(li.datum_aus_name("261213 Gottesdienst.docx") == "2026-12-13", "Datum JJMMTT im Namen")
    pruefe(li.datum_aus_name("GoDi 13.12.2026.col") == "2026-12-13" and li.datum_aus_name("2026-12-13.col") == "2026-12-13",
           "Datum TT.MM.JJJJ und JJJJ-MM-TT")
    pruefe(li.schluessel("Eingangslied: EG 331 Großer Gott") == "eg 331", "Schluessel Liederbuchnummer")
    pruefe(li.schluessel("Psalm 24 (EG 712)") == "psalm 24" or li.schluessel("Psalm 24 (EG 712)") == "eg 712",
           f"Schluessel Psalm ({li.schluessel('Psalm 24 (EG 712)')})")
    pruefe(li.schluessel("Wochenlied: Großer Gott, wir loben dich (1-3)") == "grosser gott wir loben dich", "Schluessel Titel")

    with tempfile.TemporaryDirectory() as tmp_:
        tmp = Path(tmp_)
        songs = tmp / "SongBeamer" / "Songs"
        for o in ("EG", "Lobpreis", "Kopie", "Psalmen"):
            (songs / o).mkdir(parents=True)
        a_text = lied("Großer Gott, wir loben dich", ["Großer Gott, wir loben dich", "Alles, was dich preisen kann",
                                                     "Heilig, Herr Gott Zebaoth", "Der Apostel heilger Chor", "Dich, Gott Vater"])
        (songs / "EG" / "Großer Gott A.sng").write_text(a_text, encoding="utf-8")
        (songs / "Kopie" / "Großer Gott A.sng").write_text(a_text, encoding="utf-8")
        (songs / "Lobpreis" / "Großer Gott B.sng").write_text(
            lied("Großer Gott, wir loben dich", ["Neue Fassung eins", "zwei", "drei", "vier", "fünf"]), encoding="utf-8")
        (songs / "Psalmen" / "Psalm 24 Wechsel.sng").write_text(WECHSEL, encoding="utf-8")
        (songs / "EG" / "Psalm 24.sng").write_text(PSALM_ALT, encoding="utf-8")
        gg_a, gg_b = str(songs / "EG" / "Großer Gott A.sng"), str(songs / "Lobpreis" / "Großer Gott B.sng")
        alle_gg = [gg_a, str(songs / "Kopie" / "Großer Gott A.sng"), gg_b]

        print("2) Kandidaten ohne Statistik")
        k = li.kandidaten("Wochenlied: Großer Gott, wir loben dich", alle_gg, None, songs)
        pruefe(len(k) == 2 and sum(x["kopien"] for x in k) == 3, "gleicher Text in zwei Ordnern zaehlt als eine Moeglichkeit")
        pruefe(not li.sicher(k), "ohne Statistik nicht sicher -> Frage")
        pruefe(li.vorschau(gg_a)[:2] == ["Großer Gott, wir loben dich", "Alles, was dich preisen kann"],
               f"Vorschau: erste zwei Strophen ohne Marker ({li.vorschau(gg_a)[:2]})")
        ps = li.kandidaten("Psalm 24", [str(songs / "Psalmen" / "Psalm 24 Wechsel.sng"), str(songs / "EG" / "Psalm 24.sng")], None, songs)
        pruefe(len(ps) == 1 and ps[0]["wechsel"] and li.sicher(ps), "Psalm: nur die Datei im Wechsel-Format, ohne Frage")
        pruefe(li.vorschau(ps[0]["datei"])[0] == "Die Erde ist des Herrn\nund was darinnen ist", "Vorschau ohne ##-Kennung")

        print("3) Lied-Statistik aus alten Ablaeufen")
        ablaeufe = tmp / "Abläufe"
        ablaeufe.mkdir()
        daten = tmp / "SongBeamer"
        docx(ablaeufe / "261213.docx", ["Gottesdienst am 13.12.2026, 10:00 Uhr", "Wochenlied: Großer Gott, wir loben dich", "Predigt"])
        col(daten / "261213.col", [("Lied", "Songs\\EG\\Großer Gott A.sng")])
        col(daten / "261206.col", [("Lied", "Songs\\EG\\Großer Gott A.sng")])
        col(songs / "Liederbuch.col", [("x", f"EG\\Psalm 24.sng")] * (li.MAX_EINTRAEGE + 1))
        idx = li.bauen([ablaeufe], [daten], songs, ab.lese_zeilen, lambda z: ab.kategorie_erkennen(z) in ("lied", ""), ab.datum_finden)
        pruefe(idx["plaene"] == 2 and idx["ablaeufe"] == 1, f"2 Plaene (Liederbuch im Songs-Ordner nicht), 1 Ablauf zugeordnet ({idx['plaene']}, {idx['ablaeufe']})")
        pruefe(idx["dateien"].get("EG/Großer Gott A.sng".casefold(), {}).get("anzahl") == 2, "Datei A zweimal benutzt")
        pruefe(idx["zuordnung"].get("grosser gott wir loben dich", {}).get("EG/Großer Gott A.sng".casefold(), 0) >= 2,
               "Ablaufzeile 'Großer Gott …' war Datei A")
        k = li.kandidaten("Eingangslied: Großer Gott, wir loben dich", alle_gg, idx, songs)
        pruefe(Path(k[0]["datei"]).parent.name == "EG" and li.sicher(k), f"mit Statistik: A sicher ({[x['punkte'] for x in k]})")

        print("4) Gemeinsamer Ordner, Fragen nach dem Laden")
        stand = tmp / "lokal" / "stand.json"
        stand.parent.mkdir()
        (stand.parent / "ablauf_listen").mkdir()
        (stand.parent / "ablauf_listen" / "alt.docx.json").write_text(json.dumps({"datei": "alt.docx", "punkte": []}), encoding="utf-8")
        a = ab.Ablauf(ablaeufe, stand, {"anfang_szene": ""})
        a.pruefung_anstossen = lambda *x, **y: None  # nicht den echten SongBeamer-Plan dieses Rechners lesen
        a.lied_ordner, a.medien_ordner = songs, daten
        g = a.gemeinsam()
        pruefe(g == ablaeufe / "Regie-Plugin" and (g / "Abläufe" / "alt.docx.json").is_file(),
               "Ordner Regie-Plugin im Ablauf-Ordner, alte Listen umgezogen")
        a.bereit(falscher_abgleich(songs))  # baut die Statistik (fehlt noch) im Hintergrund
        for _ in range(100):
            if (g / "liederindex.json").is_file() and not a._index_laeuft:
                break
            __import__("time").sleep(0.05)
        pruefe((g / "liederindex.json").is_file(), "Lied-Statistik von selbst im gemeinsamen Ordner")
        (g / "liederindex.json").unlink()  # fuer die Fragen: ohne Statistik (beide Fassungen gleich wahrscheinlich)
        a._index_holen()
        docx(ablaeufe / "261220.docx", ["Gottesdienst am 20.12.2026, 10:00 Uhr", "Eingangslied: Großer Gott, wir loben dich",
                                        "Psalm 24", "Predigt", "Das Sakrament"])
        a.laden("261220.docx")
        s = a.schnappschuss()
        arten = [f["art"] for f in s["fragen"]]
        pruefe(arten == ["headset", "lied", "kategorie"], f"Fragen: Headset, Lied, Kategorie ({arten})")
        f_lied = next(f for f in s["fragen"] if f["art"] == "lied")
        pruefe(len(f_lied["optionen"]) == 2 and all(o["vorschau"] for o in f_lied["optionen"])
               and all(o["wert"].startswith("{songs}/") for o in f_lied["optionen"]), "Lied: 2 Moeglichkeiten mit Vorschau, Pfade portabel")
        psalm = next(i for i, p in enumerate(a.punkte) if p["text"] == "Psalm 24")
        pruefe(Path(a._lied_datei(a.punkte[psalm])).name == "Psalm 24 Wechsel.sng", "Psalm 24: Wechsel-Datei ohne Frage")

        b_wert = next(o["wert"] for o in f_lied["optionen"] if "B" in o["text"])
        a.befehl({"aktion": "ablauf_frage", "id": f_lied["id"], "text": f_lied["text"], "wert": b_wert, "nr": a.nr})
        lp = a.punkte[f_lied["index"]]
        pruefe(lp["lied"] == "{songs}/Lobpreis/Großer Gott B.sng" and a._lied_datei(lp) == gg_b, "Antwort: Fassung B gilt")
        s = a.schnappschuss()
        f_st = next((f for f in s["fragen"] if f["art"] == "strophen"), None)
        pruefe(f_st is not None and [o["wert"] for o in f_st["optionen"]] == [1, 2, 3, 4, 5], "danach: Welche Strophen? (1-5)")
        a.befehl({"aktion": "ablauf_frage", "id": f_st["id"], "text": f_st["text"], "wert": [1, 3], "nr": a.nr})
        pruefe(lp.get("folge") == ["Vers 1", "Vers 3"], f"Strophen 1 und 3 ({lp.get('folge')})")
        a.befehl({"aktion": "ablauf_frage", "id": "headset", "wert": False, "nr": a.nr})
        f_kat = next(f for f in a.schnappschuss()["fragen"] if f["art"] == "kategorie")
        a.befehl({"aktion": "ablauf_frage", "id": f_kat["id"], "text": f_kat["text"], "wert": "abendmahl", "nr": a.nr})
        pruefe(a.schnappschuss()["fragen"] == [], "alle Fragen beantwortet")
        # Assistent "Zurueck": Antworten in umgekehrter Reihenfolge aufheben
        a.befehl({"aktion": "ablauf_frage", "id": f_kat["id"], "text": f_kat["text"], "zurueck": True, "nr": a.nr})
        pruefe([f["art"] for f in a.schnappschuss()["fragen"]] == ["kategorie"] and a.punkte[f_kat["index"]]["kategorie"] == "",
               "Zurück: Kategorie-Frage wieder offen")
        a.befehl({"aktion": "ablauf_frage", "id": f_st["id"], "text": f_st["text"], "zurueck": True, "nr": a.nr})
        a.befehl({"aktion": "ablauf_frage", "id": "headset", "zurueck": True, "nr": a.nr})
        pruefe([f["art"] for f in a.schnappschuss()["fragen"]] == ["headset", "strophen", "kategorie"] and "folge" not in lp,
               "Zurück: Strophen und Headset wieder offen")
        a.befehl({"aktion": "ablauf_frage", "id": "headset", "wert": False, "nr": a.nr})
        a.befehl({"aktion": "ablauf_frage", "id": f_st["id"], "text": f_st["text"], "wert": [1, 3], "nr": a.nr})
        a.befehl({"aktion": "ablauf_frage", "id": f_kat["id"], "text": f_kat["text"], "wert": "abendmahl", "nr": a.nr})
        pruefe(a.schnappschuss()["fragen"] == [], "wieder alles beantwortet")

        plan = json.loads((g / "Abläufe" / "261220.docx.json").read_text(encoding="utf-8"))
        pp = {q["text"]: q for q in plan["punkte"]}
        pruefe(plan["optionen"] == {"headset": False} and pp["Eingangslied: Großer Gott, wir loben dich"]["lied"].startswith("{songs}/")
               and pp["Das Sakrament"]["kategorie"] == "abendmahl", "Plan im gemeinsamen Ordner (Headset, Lied, Kategorie)")

        print("5) Ohne Headset: Kanzel statt Headset")
        a.mikros = Pult()
        pruefe(a._ohne_headset("predigt", None) == {"an": ["Kanzel"], "aus": ["Altar", "Headset"]}, "Predigt: Kanzel an, Headset aus")
        pruefe(a._ohne_headset("liturgie", None) is None, "Liturgie (Altar) bleibt, wie sie ist")
        am_punkt = {"an": ["Headset"], "aus": []}
        pruefe(a._ohne_headset("predigt", am_punkt) is am_punkt, "Headset am Punkt selbst eingetragen: gilt auch ohne Headset")
        i = next(n for n, p in enumerate(a.punkte) if not p.get("anfang"))
        alt = (a.punkte[i]["kategorie"], a.punkte[i].get("mikros"))
        a.punkte[i]["kategorie"], a.punkte[i]["mikros"] = "predigt", None
        zeigt = lambda: a._ohne_headset("predigt", a.punkte[i]["mikros"]) or a.punkte[i]["mikros"]
        pruefe(zeigt()["an"] == ["Kanzel"], "Ablauf zeigt, was wirklich geschaltet wird (Kanzel)")
        a.punkte[i]["kategorie"], a.punkte[i]["mikros"] = alt
        a.mikros = None

        print("6) Anderer Rechner: Plan wird uebernommen")
        b = ab.Ablauf(ablaeufe, tmp / "anders" / "stand.json", {"anfang_szene": ""})
        b.pruefung_anstossen = lambda *x, **y: None
        b.lied_ordner, b.medien_ordner = songs, daten
        b.bereit(falscher_abgleich(songs))
        b.laden("261220.docx")
        bp = {q["text"]: q for q in b.punkte}
        pruefe(b._lied_datei(bp["Eingangslied: Großer Gott, wir loben dich"]) == gg_b
               and bp["Eingangslied: Großer Gott, wir loben dich"].get("folge") == ["Vers 1", "Vers 3"]
               and b.optionen == {"headset": False} and bp["Das Sakrament"]["kategorie"] == "abendmahl",
               "Lied, Strophen, Headset und Kategorie kommen mit")
        pruefe(b.schnappschuss()["fragen"] == [], "keine Fragen mehr")
        i = b.punkte.index(bp["Eingangslied: Großer Gott, wir loben dich"])
        b.befehl({"aktion": "ablauf_lied_neu_waehlen", "index": i, "nr": b.nr})
        pruefe([f["art"] for f in b.schnappschuss()["fragen"]] == ["lied"], "„andere Datei“: Frage kommt wieder")

        print("7) Kategorien im gemeinsamen Ordner")
        b.befehl({"aktion": "ablauf_kat_neu", "label": "Taufe", "stichworte": "taufe"})
        gk = json.loads((g / "kategorien.json").read_text(encoding="utf-8"))
        pruefe(any(k["label"] == "Taufe" for k in gk["kategorien"]), "neue Kategorie steht im gemeinsamen Ordner")
        a.laden("261220.docx")
        pruefe("Taufe" in a.kategorie_namen().values(), "der andere Rechner sieht sie beim naechsten Laden")

    print("7b) Kameras tauschen")
    with tempfile.TemporaryDirectory() as tmp_:
        tmp = Path(tmp_)
        a = ab.Ablauf(tmp, tmp / "stand.json", {"anfang_szene": ""})
        a.standard_kameras.update({"predigt": "Kamera 1", "liturgie": "Kamera 2", "lied": "Totale"})
        a.stichwort_kameras = {"austeilung": "Kamera 1"}
        a.punkte = [{"text": "x", "kategorie": "", "kamera": "Kamera 2", "erledigt": False, "titel": [], "medien": []},
                    {"text": "y", "kategorie": "", "kamera": "-", "erledigt": False, "titel": [], "medien": []}]
        a.befehl({"aktion": "ablauf_szenen_tauschen", "a": "Kamera 1", "b": "Kamera 2"})
        pruefe(a.standard_kameras["predigt"] == "Kamera 2" and a.standard_kameras["liturgie"] == "Kamera 1"
               and a.standard_kameras["lied"] == "Totale" and a.stichwort_kameras["austeilung"] == "Kamera 2"
               and a.punkte[0]["kamera"] == "Kamera 1" and a.punkte[1]["kamera"] == "-",
               "Kategorien, Stichwort und Punkte getauscht, Rest unverändert")
        a.befehl({"aktion": "ablauf_szenen_tauschen", "a": "Kamera 1", "b": "Kamera 2"})
        pruefe(a.standard_kameras["predigt"] == "Kamera 1" and a.punkte[0]["kamera"] == "Kamera 2", "nochmal: wie vorher")
        a.nah = {"pult": {"basis": "Kamera 1", "zoom": 1.2, "mx": 0.5, "my": 0.4, "szene": "Nah Pult"}}
        a.befehl({"aktion": "ablauf_szenen_tauschen", "a": "Kamera 1", "b": "Kamera 2"})
        pruefe(a.nah["pult"].get("basis_neu") == "Kamera 2" and "Nah Pult" in a.meldung["text"],
               "Nah-Szene: neue Kamera wird vorgeschlagen, Hinweis in der Meldung")
        a.befehl({"aktion": "ablauf_szenen_tauschen", "a": "Kamera 1", "b": "Kamera 2"})
        pruefe("basis_neu" not in a.nah["pult"], "nochmal getauscht: nichts mehr zu tun")

    print("8) Abendmahl: nur die Austeilung, der Rest ist Liturgie")
    pruefe(ab.kategorie_erkennen("Austeilung") == "abendmahl" and ab.kategorie_erkennen("Einsetzungsworte") == "liturgie"
           and ab.kategorie_erkennen("Abendmahl") == "liturgie", "Stichworte")
    with tempfile.TemporaryDirectory() as tmp_:
        tmp = Path(tmp_)
        alt = {"kategorien": [{"key": "liturgie", "label": "Liturgie", "stichworte": ["segen"]},
                              {"key": "abendmahl", "label": "Abendmahl", "stichworte": ["abendmahl", "sanctus", "austeilung", "brot"]}]}
        (tmp / "kategorien.json").write_text(json.dumps(alt), encoding="utf-8")
        a = ab.Ablauf(tmp / "gibtsnicht", tmp / "stand.json", {"anfang_szene": ""})
        pruefe(a.stichworte["abendmahl"] == ["austeilung", "brot"] and a.stichworte["liturgie"] == ["segen", "abendmahl", "sanctus"],
               f"alte kategorien.json: einmalig umgezogen ({a.stichworte['abendmahl']}, {a.stichworte['liturgie']})")
        pruefe(json.loads((tmp / "kategorien.json").read_text(encoding="utf-8"))["version"] == 2, "gleich gespeichert (Version 2)")

    print("\nAlles in Ordnung" if not FEHLER else f"\n{FEHLER} FEHLER")
    return 1 if FEHLER else 0


if __name__ == "__main__":
    sys.exit(main())
