"""Test von sbplan.py (SongBeamer-Ablaufplan und Lieder lesen) - nur lesend.

    .venv\\Scripts\\python.exe test_sbplan.py               Einheitstests + echter Plan
    .venv\\Scripts\\python.exe test_sbplan.py --bibliothek  zusaetzlich alle .sng einmal lesen

Fasst keine SongBeamer-Datei schreibend an. Kuenstliche Dateien liegen in einem Temp-Ordner.
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

import sbplan as sb

fehler = 0


def pruefe(bedingung: bool, text: str) -> None:
    global fehler
    print(("  ok    " if bedingung else "  FEHLER ") + text)
    fehler += not bedingung


def gleich(ist, soll, text: str) -> None:
    pruefe(ist == soll, f"{text}: {ist!r}" + ("" if ist == soll else f" (erwartet {soll!r})"))


# ---------------------------------------------------------------------------


def test_dfm(tmp: Path) -> None:
    print("\n.col lesen (DFM)")
    (tmp / "Testlied.sng").write_text("#Title=Testlied\n---\nVers 1\nA\n---\nVers 2\nB\n", encoding="utf-8")
    nested = ("object PresentationSlideShow: TPresentationSlideShow\r\n  SlideCollection = <\r\n"
              "    item\r\n      FileName = \r\n        'C:\\gibt\\es\\nicht\\H' +\r\n"
              "        'aus.jpg'\r\n    end>\r\nend\r\n")
    hexzeilen = nested.encode("cp1252").hex().upper()
    hexblock = "\n".join("        " + hexzeilen[i:i + 64] for i in range(0, len(hexzeilen), 64))
    col = (
        "object AblaufPlanItems: TAblaufPlanItems\n"
        "  items = <\n"
        "    item\n"
        "      Caption = 'Mach hoch die T'#179'r ''Advent'' '#8222'x'#8220\n"
        "      Color = clBlue\n"
        "      FileName = 'Testlied.sng'\n"
        "      Props = []\n"
        "      VerseOrder = 'vers 2,Vers 1,STOP'\n"
        "    end\n"
        "    item\n"
        "      Caption = 'Lang'\n"
        "      FileName = \n"
        "        'imports://BibelStern 2023_ Was Ihre Hilfe in Kenia bewirkt hat.m' +\n"
        "        'p4'\n"
        "    end\n"
        "    item\n"
        "      Caption = 'Fehlt'\n"
        "      FileName = 'Gibt es nicht.pdf'\n"
        "      VerseOrder = 'Vers 1,Refrain'\n"
        "    end\n"
        "    item\n"
        "      Caption = '2024-08-12 Diashow'\n"
        "      Color = clBlack\n"
        "      StreamClass = 'TPresentationSlideShow'\n"
        "      GUID = '{BBC36ABA-14D2-40DE-A6B4-C1678517B8C9}'\n"
        "      Props = []\n"
        "      Data = {\n" + hexblock + "}\n"
        "    end>\n"
        "end\n"
    )
    (tmp / "test.col").write_text(col, encoding="ascii")
    e = sb.lese_col(tmp / "test.col")
    gleich(len(e), 4, "Anzahl Eintraege")
    gleich(e[0]["caption"], "Mach hoch die T³r 'Advent' „x“", "#nnn und '' in Caption")
    gleich(e[0]["caption_anzeige"], "Mach hoch die Tür 'Advent' „x“", "Mojibake repariert")
    gleich(e[0]["vers_order"], ["vers 2", "Vers 1"], "VerseOrder ohne STOP")
    gleich(e[0]["vers_stop"], True, "STOP erkannt")
    gleich(e[0]["typ"], "lied", "Typ lied")
    gleich(Path(e[0]["datei"]), tmp / "Testlied.sng", "relativ zum .col-Ordner aufgeloest")
    gleich(e[0]["existiert"], True, "existiert")
    gleich(e[1]["datei_roh"], "imports://BibelStern 2023_ Was Ihre Hilfe in Kenia bewirkt hat.mp4",
           "' +'-Umbruch zusammengefuegt")
    gleich(e[1]["typ"], "video", "Typ video")
    gleich((e[2]["existiert"], e[2]["datei"], e[2]["typ"]), (False, "", "praesentation"), "fehlende Datei")
    gleich((e[2]["vers_order"], e[2]["vers_stop"]), (["Vers 1", "Refrain"], False), "VerseOrder ohne STOP")
    gleich(e[3]["typ"], "diashow", "eingebettete Diashow")
    gleich(e[3]["diashow_dateien"], ["C:\\gibt\\es\\nicht\\Haus.jpg"], "Dateien der Diashow (verschachteltes DFM)")
    gleich(e[3]["existiert"], False, "Diashow-Bild fehlt")
    gleich(sb.folienzahl(e[0]["datei"], e[0]["vers_order"], e[0]["vers_stop"]), 2, "Folien mit kleingeschriebenem 'vers 2'")
    gleich(sb.folien_folge(e[0]["datei"], e[0]["vers_order"], e[0]["vers_stop"]), [("Vers 2", 1), ("Vers 1", 1)],
           "Reihenfolge aus dem Plan")


def schreibe(pfad: Path, text: str, kodierung: str = "utf-8") -> Path:
    pfad.write_bytes(text.replace("\n", "\r\n").encode(kodierung))
    return pfad


def test_sng(tmp: Path) -> None:
    print("\n.sng: Teile, Strophenfolge, Folienzahl")
    p = schreibe(tmp / "marker.sng",
                 "#Title=Mit Markern\n#Songbook=EG 450\n#VerseOrder=Vers 1,Refrain,Vers 2,Refrain,Vers 3,Refrain\n"
                 "---\nVers 1\nZeile a\nZeile b\n--\nZeile c\n---\nRefrain\nHalleluja\n---\nVerse 2\nZweite\n"
                 "---\nStrophe 3\nDritte\n---\nBridge\nBruecke\n---\n", "utf-8-sig")
    i = sb.sng_info(p)
    gleich(i["titel"], "Mit Markern", "Titel")
    gleich(i["liederbuch"], [("EG", "450")], "Liederbuch 'EG 450'")
    gleich(i["teile"], [("Vers 1", 2), ("Refrain", 1), ("Verse 2", 1), ("Strophe 3", 1), ("Bridge", 1)],
           "Teile ('--' trennt Folien im Teil, leere Endfolie zaehlt nicht)")
    gleich(i["folien_gesamt"], 6, "folien_gesamt")
    gleich((i["vers_order_datei"], i["vers_stop_datei"]),
           (["Vers 1", "Refrain", "Vers 2", "Refrain", "Vers 3", "Refrain"], False), "#VerseOrder")
    gleich(i["hat_marker"], True, "hat_marker")
    # #VerseOrder ohne STOP: Refrain dreimal, Bridge wird angehaengt
    gleich(sb.folienzahl(p), 2 + 1 + 1 + 1 + 1 + 1 + 1, "Datei-Reihenfolge mit Refrain x3 + Bridge angehaengt")
    gleich(sb.folien_folge(p, "Vers 2,Refrain,STOP"), [("Verse 2", 1), ("Refrain", 1)],
           "Plan-Reihenfolge hat Vorrang, 'Vers 2' findet 'Verse 2'")
    gleich(sb.folien_folge(p, ["Strophe 1", "Vers 3"], True), [("Vers 1", 1), ("Vers 1", 2), ("Strophe 3", 1)],
           "'Strophe 1' findet 'Vers 1', Liste + vers_stop")
    gleich(sb.folienzahl(p, "Vers 1,Vers 7,STOP"), 2, "unbekannter Teil wird uebersprungen")
    w = sb.pruefe_lied(p, "Vers 1,Vers 7,STOP")
    pruefe(any("'Vers 7'" in x and "Vers 1–3" in x for x in w), f"Warnung unbekannter Vers: {w}")
    w = sb.pruefe_lied(p, "Vers 1,Vers 2,Vers 3", False)
    pruefe(any("ohne STOP" in x and "Bridge" in x for x in w), f"Hinweis ohne STOP: {w}")

    print("\n.sng ohne Marker, nummerierte Strophen, Kodierung")
    p2 = schreibe(tmp / "ohne.sng", "#Title=Ohne Marker\n---\nErste Folie\n---\nZweite\n---\n\n---\nDritte\n", "cp1252")
    i2 = sb.sng_info(p2)
    gleich(i2["teile"], [("", 3)], "ohne Marker: ein Teil ohne Namen")
    gleich(sb.folienzahl(p2), 3, "Folienzahl Dateireihenfolge")
    gleich(sb.pruefe_lied(p2, strophen_soll=[1, 2]), ["keine Strophen-Marker – Strophenauswahl nicht prüfbar"],
           "Strophenauswahl nicht pruefbar")
    p3 = schreibe(tmp / "nummern.sng",
                  "#Title=Wie soll ich dich\n#Songbook=Feiern & Loben / 182\n---\n1. Wie soll ich\nDich\n---\n"
                  "O Jesu\n---\n2. Dein Zion\n---\nMein Herze\n---\n3. Was hast du\n---\n"
                  "Als mir das Reich\nweiß\n", "cp1252")
    i3 = sb.sng_info(p3)
    gleich(i3["teile"], [("Vers 1", 2), ("Vers 2", 2), ("Vers 3", 2)], "'1.'-Heuristik")
    gleich((i3["hat_marker"], i3["hat_nummern"]), (False, True), "hat_marker/hat_nummern")
    gleich(i3["liederbuch"], [("Feiern & Loben", "182")], "Liederbuch mit '/'")
    gleich(sb.folienzahl(p3, "Vers 1,Vers 3,STOP"), 4, "Strophenauswahl mit Heuristik")
    w = sb.pruefe_lied(p3, "Vers 1,Vers 3,STOP", strophen_soll=[1, 2])
    gleich(w, ["Ablauf nennt Strophen 1–2, SongBeamer zeigt Vers 1, 3"], "Abweichung Ablauf/SongBeamer")
    gleich(sb.pruefe_lied(p3, "Vers 1,Vers 2,STOP", strophen_soll=[1, 2]), [], "passt: keine Warnung")
    w = sb.pruefe_lied(p3, strophen_soll=[1, 2, 5])
    pruefe(any("Strophe 5" in x and "nur Vers 1–3" in x for x in w), f"Strophe gibt es nicht: {w}")

    p4 = schreibe(tmp / "gemischt.sng",
                  "#Title=Gemischt\n---\nVers 1\nA\n---\nVers 2\nB\n---\nC\n---\n3. Dritte\n---\nD\n", "utf-8")
    i4 = sb.sng_info(p4)
    gleich(i4["teile"], [("Vers 1", 1), ("Vers 2", 4)], "mit Markern: '3.' ohne Marker gehoert zu Vers 2")
    gleich(i4["strophen_ohne_marker"], [(3, "Vers 2")], "strophen_ohne_marker")
    w = sb.pruefe_lied(p4)
    pruefe(any("Strophe 3 ohne Marker" in x for x in w), f"Warnung ohne Marker: {w}")
    gleich(sb.pruefe_lied(p4, "Vers 1,STOP"), [], "keine Warnung, wenn der Teil nicht gezeigt wird")

    p5 = schreibe(tmp / "alt.sng", "#Title=Alt\n#Comment=daß im Kopf zaehlt nicht\n---\n"
                  "Vers 1\nIch weiß, daß du mußt\n##2 und läßt es\n", "utf-8")
    gleich(sb.sng_info(p5)["alt_rechtschreibung"], ["daß", "läßt", "mußt"], "alte Rechtschreibung nur im Liedtext")
    gleich(sb.pruefe_lied(tmp / "gibtsnicht.sng"), ["Datei fehlt"], "Datei fehlt")
    gleich(sb.pruefe_lied(""), ["Datei fehlt"], "leerer Pfad")

    print("\nCache: Aenderungen an der Datei wirken sofort")
    p6 = schreibe(tmp / "cache.sng", "#Title=Cache\n---\nVers 1\na\n---\nVers 2\nb\n---\nVers 3\nc\n"
                  "---\nVers 4\nd\n---\nVers 5\ne\n")
    gleich(sb.folienzahl(p6), 5, "vorher 5 Folien")
    t0 = time.perf_counter()
    for _ in range(200):
        sb.sng_info(p6)
    dauer = (time.perf_counter() - t0) / 200 * 1000
    pruefe(dauer < 1.0, f"erneutes Lesen aus dem Cache: {dauer:.3f} ms")
    schreibe(p6, "#Title=Cache\n---\nVers 1\na\n---\nVers 2\nb\n---\nVers 3\nc\n")
    st = p6.stat()
    os.utime(p6, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))  # sicher neue Zeit
    gleich(sb.folienzahl(p6), 3, "nachher 3 Folien")
    schreibe(p6, "#Title=Cache\n#VerseOrder=Vers 1,Vers 3,STOP\n---\nVers 1\na\n---\nVers 2\nb\n---\nVers 3\nc\n")
    gleich(sb.folienzahl(p6), 2, "neue #VerseOrder mit STOP erkannt (andere Groesse)")


def test_strophen() -> None:
    print("\nStrophen aus dem Gottesdienstablauf")
    faelle = {
        "EG 1, 1-3": [1, 2, 3],
        "EG 16,1.2.5": [1, 2, 5],
        "Str. 1+2+5": [1, 2, 5],
        "Strophen 1–3 und 6": [1, 2, 3, 6],
        "(1-3)": [1, 2, 3],
        "V. 1, 4": [1, 4],
        "Eingangslied: EG 1 Macht hoch die Tür (Str. 1-3)": [1, 2, 3],
        "EG 1 Macht hoch die Tür, 1-3": [1, 2, 3],
        "EG 1 (1-3)": [1, 2, 3],
        "EG 450,1-3+5": [1, 2, 3, 5],
        "FJ 2 Nr. 245, 1+3": [1, 3],
        "Strophe 4": [4],
        "Predigtlied: EG 16 Die Nacht ist vorgedrungen, Str. 1, 4 und 5": [1, 4, 5],
        "Nun jauchzet, all ihr Frommen 1.2.6": [1, 2, 6],
        "Macht hoch die Tür 1+2 und 5": [1, 2, 5],
        "Johannes 3.16": None,
        "EG 1": None,
        "10:00 Uhr": None,
        "Gottesdienst am 4. Advent – 21.12.2026, 10:00 Uhr": None,
        "Psalm 24 (EG 712)": None,
        "Lesung: Lukas 1,26-38": None,
        "Römer 8,1-3": None,
        "Von guten Mächten 1,2, 5,6": [1, 2, 5, 6],
        "Von guten Mächten 1, 2, 5 und 6 (Orgel)": [1, 2, 5, 6],
        "EG 65 1,2,5,6": [1, 2, 5, 6],
        "Großer Gott 1-3": [1, 2, 3],
        "Du bist Herr 4": None,
        "Joh 3,16": None,
        "Nr. 123": None,
        "Tochter Zion, freue dich": None,
        "Kanon (3x)": None,
        "Psalm 24 711 1+2": None,
        "": None,
    }
    for text, soll in faelle.items():
        gleich(sb.strophen_aus_text(text), soll, repr(text))


def test_rechtschreibung() -> None:
    print("\nAlte Rechtschreibung")
    alt = ("daß läßt laß muß müßt wußte Fluß Schluß Kuß küßt Genuß gewiß Haß häßlich naß blaß Schloß "
           "genoß Faß Paß eßt vergeßt biß Riß Roß Sproß wißt bißchen").split()
    neu = ("Straße groß heißt weiß süß Fuß Gruß Spaß bloß außer ließ Buße Muße müßig Größe Füße Grüße "
           "Maß saß aß Schoß Fleiß Spieß stoßen draußen fließt genießt Strauß heißen Blöße Gießen").split()
    for w in alt:
        gleich(sb.alte_rechtschreibung(f"und {w} da"), [w], f"alt: {w}")
    falsch = [w for w in neu if sb.alte_rechtschreibung(w)]
    gleich(falsch, [], f"keine Fehlalarme bei {len(neu)} heutigen Woertern")


def test_suche(tmp: Path) -> None:
    print("\nBuecher und Nummern")
    gleich(sb.buch_kuerzel("Feiert Jesus II"), "fj2", "Feiert Jesus II")
    gleich(sb.buch_kuerzel("FJ 2"), "fj2", "FJ 2")
    gleich(sb.buch_kuerzel("Ev.Gesangsbuch"), "eg", "Ev.Gesangsbuch")
    gleich(sb.buch_kuerzel("Feiern & Loben"), "fl", "Feiern & Loben")
    gleich(sb.buch_kuerzel("Du bist Herr 4"), "dbh4", "Du bist Herr 4")
    gleich(sb.buch_nummer_aus_text("Eingangslied: EG 1 Macht hoch"), ("EG", "1"), "EG 1 im Text")
    gleich(sb.buch_nummer_aus_text("11nl Christus dein Licht"), ("NL", "11"), "11nl")
    gleich(sb.buch_nummer_aus_text("Lesung: Lukas 1,26-38"), None, "keine Nummer")

    ordner = tmp / "Feiert Jesus II"
    ordner.mkdir(exist_ok=True)
    schreibe(ordner / "245 - Es wird nicht immer dunkel sein.sng", "#Title=Es wird nicht immer dunkel sein\n---\nx\n")
    schreibe(tmp / "Tochter.sng", "#Title=Tochter Zion, freue dich\n#Songbook=EG 13\n---\nVers 1\nx\n")
    schreibe(tmp / "Mach hoch die T³r die Tor macht weit.sng", "#Title=Mach hoch die Tür, die Tor macht weit\n---\nx\n")
    plan = []
    for n, (cap, datei) in enumerate([("Es wird nicht immer dunkel sein", ordner / "245 - Es wird nicht immer dunkel sein.sng"),
                                     ("Tochter Zion", tmp / "Tochter.sng"),
                                     ("Mach hoch die T³r die Tor macht weit", tmp / "Mach hoch die T³r die Tor macht weit.sng"),
                                     ("11nl Christus dein Licht", tmp / "11nl Christus dein Licht.pdf")]):
        plan.append({"nr": n, "caption": cap, "caption_anzeige": sb.anzeige(cap), "typ": sb.typ_von(str(datei)),
                     "datei": str(datei) if datei.exists() else "", "existiert": datei.exists()})
    gleich((sb.nummer_im_plan(plan, "EG", 13) or {}).get("nr"), 1, "EG 13 ueber #Songbook")
    gleich((sb.nummer_im_plan(plan, "Feiert Jesus II", "245") or {}).get("nr"), 0, "FJ2 245 ueber Ordner + Dateiname")
    gleich((sb.nummer_im_plan(plan, "FJ", "245") or {}).get("nr"), 0, "FJ ohne Band passt auch")
    gleich(sb.nummer_im_plan(plan, "FJ 3", "245"), None, "falscher Band passt nicht")
    gleich((sb.nummer_im_plan(plan, "NL", "11") or {}).get("nr"), 3, "11nl ueber Caption")
    gleich((sb.suche_im_plan(plan, None, "Eingangslied: EG 1 Macht hoch die Tür, Str. 1-3") or {}).get("nr"), 2,
           "unscharf: 'Macht hoch die Tür' (EG 1 nicht im Plan)")
    gleich((sb.suche_im_plan(plan, None, "Tochter Zion, freue dich") or {}).get("nr"), 1, "unscharf: Tochter Zion")
    gleich(sb.suche_im_plan(plan, None, "Glaubensbekenntnis"), None, "kein Treffer bei Liturgie")
    gleich(sb._titel_aus_zeile("Lied 45,1-4 Herbei o ihr.(Opfer)"), "Herbei o ihr", "'Lied 45' gehoert nicht zum Titel")
    gleich(sb._titel_aus_zeile("Lied der Hoffnung"), "Lied der Hoffnung", "'Lied' ohne Nummer bleibt")
    for zeile, titel in [("Lied 45,1-4 Herbei o ihr.(während des Liedes Opfer)", "Herbei o ihr Gläubgen"),
                         ("Lied 54,1-3 Hört der Engel.", "Hört der Engel helle Lieder")]:
        e = sb.suche_im_plan([{"nr": 0, "typ": "lied", "caption_anzeige": titel, "datei": None}], None, zeile)
        pruefe(e is not None, f"abgekuerzt: {zeile!r}")
    gleich(sb.suche_im_plan(plan, None, "Predigt"), None, "kein Treffer bei kurzem Wort")


# ---------------------------------------------------------------------------


def zeige_plan(name: str, eintraege: list[dict]) -> None:
    print(f"\n--- {name}: {len(eintraege)} Eintraege")
    for e in eintraege:
        vo = ",".join(e["vers_order"]) + (",STOP" if e["vers_stop"] else "") if e["vers_order"] is not None else "-"
        print(f"  {e['nr']:2} {e['typ']:13} {'da   ' if e['existiert'] else 'FEHLT'} {e['caption_anzeige'][:45]:45} "
              f"Folge: {vo}")
        if not e["existiert"]:
            print(f"       roh: {e['datei_roh']}")
        if e["typ"] == "lied" and e["existiert"]:
            i = sb.sng_info(e["datei"])
            ohne = sb.folienzahl(e["datei"])
            mit = sb.folienzahl(e["datei"], e["vers_order"], e["vers_stop"]) if e["vers_order"] is not None else ohne
            teile = ", ".join(f"{t or '(ohne)'}:{z}" for t, z in i["teile"])
            print(f"       Folien: Datei {ohne}, im Plan {mit}  | Teile {teile}"
                  + (f"  | #VerseOrder {','.join(i['vers_order_datei'])}" if i["vers_order_datei"] else ""))
            for w in sb.pruefe_lied(e["datei"], e["vers_order"], e["vers_stop"]):
                print(f"       ! {w}")
            print(f"       Datei: {e['datei']}")


def test_echt() -> None:
    print("\nEchte Daten (nur lesend)")
    o = sb.sb_ordner()
    for k in ("songs", "daten", "recent_dir"):
        print(f"  {k}: {o[k]}")
    pruefe(o["songs"].is_dir(), "Liedordner gefunden")
    pruefe(sb.sb_ordner() is o, "sb_ordner zwischengespeichert")
    bilder = sorted(o["hintergrund"].glob("*.png")) + sorted(o["hintergrund"].glob("*.jpg")) if o["hintergrund"].is_dir() else []
    if bilder:  # SongBeamer speichert Hintergrund-Bilder im Plan als backgrounds://Name
        gleich(sb.datei_aufloesen("backgrounds://" + bilder[0].name), str(bilder[0]), "backgrounds:// aufgeloest")
    gleich(sb.datei_aufloesen("backgrounds://gibt-es-nicht.png"), "", "backgrounds:// fehlt -> leer")
    pfad, plan = sb.aktueller_plan()
    pruefe(pfad is not None, f"Autosave.col: {pfad}")
    pruefe(sb.plan_mtime() > 0, "plan_mtime")
    pruefe(sb.aktueller_plan()[1] is plan, "aktueller_plan zwischengespeichert")
    zeige_plan("Autosave.col (aktueller Plan)", plan)
    for name in ("261220.col", "261220PoCo.col", "261222Bergschule.col"):
        p = o["daten"] / name
        if p.exists():
            zeige_plan(name, sb.lese_col(p))

    print("\nSuche im aktuellen Plan")
    for text, teil in [("Eingangslied: EG 1 Macht hoch die Tür (Str. 1-3)", "mach hoch"),
                       ("Tochter Zion, freue dich (EG 13)", "tochter zion"),
                       ("Wie soll ich dich empfangen, Str. 1-5", "wie soll ich"),
                       ("FL 182", "wie soll ich"),
                       ("Nun jauchzet, all ihr Frommen 1.2.6", "nun jauchzet"),
                       ("O du fröhliche", "fröhliche")]:
        e = sb.suche_im_plan(plan, None, text)
        cap = e["caption_anzeige"] if e else None
        if any(teil in x["caption_anzeige"].casefold() for x in plan):
            pruefe(bool(cap) and teil in cap.casefold(), f"{text!r} -> {cap!r}")
        else:
            print(f"  (nicht im Plan) {text!r} -> {cap!r}")

    print("\nAlle .col im Datenordner einlesen")
    fehlerhaft = []
    cols = sorted(o["daten"].glob("*.col"))
    t0 = time.perf_counter()
    for p in cols:
        try:
            sb.parse_dfm(sb._lese_textdatei(p))
        except Exception as ex:
            fehlerhaft.append(f"{p.name}: {ex}")
    pruefe(not fehlerhaft, f"{len(cols)} .col gelesen in {time.perf_counter() - t0:.2f} s"
           + (f", Fehler: {fehlerhaft[:5]}" if fehlerhaft else ""))


def test_bibliothek() -> None:
    print("\nGanze Bibliothek lesen")
    o = sb.sb_ordner()
    dateien = list(o["songs"].rglob("*.sng"))
    t0 = time.perf_counter()
    kaputt, marker, nummern, alt, ohne = [], 0, 0, 0, 0
    for p in dateien:
        try:
            i = sb.sng_info(p)
        except Exception as ex:
            kaputt.append(f"{p.name}: {ex}")
            continue
        marker += i["hat_marker"]
        nummern += i["hat_nummern"]
        alt += bool(i["alt_rechtschreibung"])
        ohne += bool(i["strophen_ohne_marker"])
    print(f"  {len(dateien)} Lieder in {time.perf_counter() - t0:.1f} s: {marker} mit Markern, "
          f"{nummern} nur nummeriert, {alt} mit alter Rechtschreibung, {ohne} mit Strophen ohne Marker")
    pruefe(not kaputt, f"alle lesbar ({len(kaputt)} Fehler) {kaputt[:3]}")
    t0 = time.perf_counter()
    for p in dateien:
        sb.sng_info(p)
    print(f"  zweiter Durchlauf (Cache): {time.perf_counter() - t0:.2f} s")


def test_schemata(tmp: Path) -> None:
    print("\nSongBeamers Kurzschreibweisen (backgrounds://, bgvideos://, file://)")
    hg, vid = tmp / "HG", tmp / "Vid"
    (vid / "Advent").mkdir(parents=True); hg.mkdir()
    (hg / "Kinder.png").write_bytes(b"x"); (vid / "Advent" / "Kerze.mp4").write_bytes(b"x")
    echt = sb.sb_ordner
    sb.sb_ordner = lambda: {**echt(), "hintergrund": hg, "videos": vid, "daten": tmp}
    try:
        gleich(sb.datei_aufloesen("backgrounds://Kinder.png"), str(hg / "Kinder.png"), "backgrounds://")
        gleich(sb.datei_aufloesen("bgvideos://Advent\\Kerze.mp4"), str(vid / "Advent" / "Kerze.mp4"), "bgvideos:// mit Unterordner")
        gleich(sb.datei_aufloesen((vid / "Advent" / "Kerze.mp4").as_uri()), str(vid / "Advent" / "Kerze.mp4"), "file://")
        gleich(sb.datei_aufloesen("bgvideos://fehlt.mp4"), "", "bgvideos:// fehlt -> leer")
    finally:
        sb.sb_ordner = echt


def test_folien_vorschau(tmp: Path) -> None:
    print("\nSongBeamers Folienbilder (Thumbnails) einer PowerPoint")
    w = tmp / "Thumbs" / "Documents" / "Predigt.pptx"
    w.mkdir(parents=True)
    pptx = tmp / "Predigt's.pptx"
    (w / "Index.cfg").write_text("object DocThumbnailsInfo: TDocThumbnailsInfo\n  FileName = '"
                                 + str(pptx).replace("'", "''") + "'\nend\n", encoding="utf-8")
    for name in ("Page 502x377 1.png", "Page 100x75 1.png", "Page 502x377 2.png", "Page 502x377 10.png"):
        (w / name).write_bytes(b"x")
    gefunden = [p.name for p in sb.folien_vorschau(str(pptx), tmp / "Thumbs")]
    gleich(gefunden, ["Page 502x377 1.png", "Page 502x377 2.png", "Page 502x377 10.png"], "je Folie das groesste, nach Nummer")
    gleich(sb.folien_vorschau(str(tmp / "andere.pptx"), tmp / "Thumbs"), [], "andere Datei: keine")


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="sbplan_test_") as t:
        tmp = Path(t)
        test_dfm(tmp)
        test_sng(tmp)
        test_strophen()
        test_rechtschreibung()
        test_suche(tmp)
        test_schemata(tmp)
        test_folien_vorschau(tmp)
    test_echt()
    if "--bibliothek" in sys.argv:
        test_bibliothek()
    print(f"\n{'Alles in Ordnung' if not fehler else f'{fehler} FEHLER'}")
    sys.exit(1 if fehler else 0)


if __name__ == "__main__":
    main()
