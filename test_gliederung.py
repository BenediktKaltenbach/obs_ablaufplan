"""Test fuer gliederung.py: eingerueckte Details in Ablaufplaenen.

    .venv\\Scripts\\python.exe test_gliederung.py            alles (mit KI, wenn Ollama laeuft)
    .venv\\Scripts\\python.exe test_gliederung.py --ohne-ki  ohne die echten KI-Anfragen

Zum Schluss: echte Ablaeufe (.docx) aus den Ablauf-Ordnern als Baum, und - wenn Ollama mit
llama3.1:8b erreichbar ist - die Entscheidungen der KI fuer alle Ablaeufe mit Einrueckungen.
"""

from __future__ import annotations

import json
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

import ablauf as ab
import gliederung as gl
import ki

NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
KOPF = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'

fehler = 0


def pruefe(bedingung: bool, text: str) -> None:
    global fehler
    print(("  ok    " if bedingung else "  FEHLER ") + text)
    fehler += not bedingung


def absatz(text: str, ind: str = "", style: str = "", num: tuple[int, int] | None = None) -> str:
    """Ein Word-Absatz. Im Text: "\\t" = Tab, "\\n" = weicher Zeilenumbruch."""
    ppr = ""
    if style:
        ppr += f'<w:pStyle w:val="{style}"/>'
    if num:
        ppr += f'<w:numPr><w:ilvl w:val="{num[1]}"/><w:numId w:val="{num[0]}"/></w:numPr>'
    if ind:
        ppr += f"<w:ind {ind}/>"
    laeufe = []
    for n, zeile in enumerate(text.split("\n")):
        if n:
            laeufe.append("<w:r><w:br/></w:r>")
        for m, stueck in enumerate(zeile.split("\t")):
            if m:
                laeufe.append("<w:r><w:tab/></w:r>")
            if stueck:
                laeufe.append(f'<w:r><w:t xml:space="preserve">{escape(stueck)}</w:t></w:r>')
    return f'<w:p>{f"<w:pPr>{ppr}</w:pPr>" if ppr else ""}{"".join(laeufe)}</w:p>'


def schreibe_docx(pfad: Path, absaetze: list[str], styles: str = "", numbering: str = "") -> None:
    dokument = f'{KOPF}<w:document {NS}><w:body>{"".join(absaetze)}</w:body></w:document>'
    with zipfile.ZipFile(pfad, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   f'{KOPF}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="xml" ContentType="application/xml"/></Types>')
        z.writestr("word/document.xml", dokument)
        if styles:
            z.writestr("word/styles.xml", f"{KOPF}<w:styles {NS}>{styles}</w:styles>")
        if numbering:
            z.writestr("word/numbering.xml", f"{KOPF}<w:numbering {NS}>{numbering}</w:numbering>")


def baum(eintraege: list[dict]) -> list[tuple[int, str]]:
    return [(e["ebene"], e["text"]) for e in eintraege]


def ki_attrappe(antworten: list, aufrufe: list):
    """Ersetzt ki._anfrage: gibt nacheinander die Antworten zurueck (dict -> JSON-Inhalt,
    str -> roher Inhalt, Exception -> wird geworfen) und merkt sich die Anfragen."""
    def anfrage(pfad, daten, timeout, adresse=ki.ADRESSE):
        aufrufe.append({"pfad": pfad, "daten": daten, "timeout": timeout})
        a = antworten.pop(0)
        if isinstance(a, Exception):
            raise a
        return {"message": {"content": a if isinstance(a, str) else json.dumps(a)}}
    return anfrage


def test_einlesen(tmp: Path) -> None:
    print("1) docx: Einzug direkt (w:ind)")
    p = tmp / "ind.docx"
    schreibe_docx(p, [
        absatz("Gottesdienst 3. Advent 14.12.2026, 10:00 Uhr"),
        absatz("Begrüßung"),
        absatz("Predigt"),
        absatz("Pfarrerin N. N.", ind='w:left="709"'),
        absatz("Text: Jes 40,1-11", ind='w:start="720"'),
        absatz("Gedanken zum Text", ind='w:left="1418"'),
        absatz("Lied EG 11"),
        absatz("Einzug erste Zeile", ind='w:firstLine="709"'),
        absatz("Haengend, zaehlt wie links-haengend", ind='w:left="1000" w:hanging="300"'),
    ])
    g = gl.lese_gliederung(p)
    pruefe([e["text"] for e in g] == ab.lese_zeilen(p), "Texte wie ablauf.lese_zeilen")
    pruefe(baum(g) == [(0, "Gottesdienst 3. Advent 14.12.2026, 10:00 Uhr"), (0, "Begrüßung"), (0, "Predigt"),
                       (1, "Pfarrerin N. N."), (1, "Text: Jes 40,1-11"), (2, "Gedanken zum Text"),
                       (0, "Lied EG 11"), (1, "Einzug erste Zeile"),
                       (1, "Haengend, zaehlt wie links-haengend")],
           f"Ebenen 0/1/2 aus w:left, w:start, w:firstLine, w:hanging: {baum(g)}")

    print("2) docx: Nummerierung/Aufzaehlung (numbering.xml, ilvl) und Formatvorlagen")
    numbering = ('<w:abstractNum w:abstractNumId="5">'
                 '<w:lvl w:ilvl="0"><w:numFmt w:val="decimal"/><w:pPr><w:ind w:left="360" w:hanging="360"/></w:pPr></w:lvl>'
                 '<w:lvl w:ilvl="1"><w:numFmt w:val="bullet"/><w:pPr><w:ind w:left="1080" w:hanging="360"/></w:pPr></w:lvl>'
                 '</w:abstractNum>'
                 '<w:abstractNum w:abstractNumId="6"><w:lvl w:ilvl="0"><w:numFmt w:val="bullet"/></w:lvl></w:abstractNum>'
                 '<w:num w:numId="1"><w:abstractNumId w:val="5"/></w:num>'
                 '<w:num w:numId="2"><w:abstractNumId w:val="6"/></w:num>')
    styles = ('<w:docDefaults><w:pPrDefault><w:pPr><w:spacing w:after="160"/></w:pPr></w:pPrDefault></w:docDefaults>'
              '<w:style w:type="paragraph" w:default="1" w:styleId="Standard"><w:name w:val="Normal"/></w:style>'
              '<w:style w:type="paragraph" w:styleId="Detail"><w:basedOn w:val="Standard"/>'
              '<w:pPr><w:ind w:left="1077"/></w:pPr></w:style>'
              '<w:style w:type="paragraph" w:styleId="DetailKursiv"><w:basedOn w:val="Detail"/></w:style>'
              '<w:style w:type="paragraph" w:styleId="Listenabsatz"><w:basedOn w:val="Standard"/>'
              '<w:pPr><w:ind w:left="720"/><w:numPr><w:numId w:val="1"/></w:numPr></w:pPr></w:style>')
    p = tmp / "num.docx"
    schreibe_docx(p, [
        absatz("Gottesdienst am Sonntag 7.12.2026 9.30"),
        absatz("Eingangsteil", num=(1, 0)),
        absatz("Lied EG 1", num=(1, 1)),
        absatz("Begrüßung", num=(1, 1)),
        absatz("Predigt", style="Listenabsatz"),          # Nummer ueber die Vorlage, ilvl 0
        absatz("Hinweis aus Vorlage", style="DetailKursiv"),  # Einzug ueber basedOn-Kette
        absatz("Aufzaehlung ohne Einzugsangabe", num=(2, 0)),  # Word-Standard 720 -> Ebene 1
        absatz("Segen", num=(1, 0)),
    ], styles=styles, numbering=numbering)
    g = gl.lese_gliederung(p)
    pruefe([e["text"] for e in g] == ab.lese_zeilen(p), "Texte wie ablauf.lese_zeilen")
    pruefe(baum(g)[1:] == [(0, "Eingangsteil"), (2, "Lied EG 1"), (2, "Begrüßung"), (0, "Predigt"),
                           (2, "Hinweis aus Vorlage"), (1, "Aufzaehlung ohne Einzugsangabe"), (0, "Segen")],
           f"Ebenen aus numbering ilvl, pStyle und basedOn: {baum(g)[1:]}")

    print("3) docx: fuehrende Tabs/Leerzeichen, weicher Umbruch, getippte Spiegelstriche")
    p = tmp / "tab.docx"
    schreibe_docx(p, [
        absatz("Gottesdienst 21.12.2026 10 Uhr"),
        absatz("Fürbitten"),
        absatz("\tLektor: N. N."),
        absatz("\t\tWir bitten dich für alle, die heute allein sind."),
        absatz("  zwei Leerzeichen sind keine Einrueckung"),
        absatz("Predigt\nmit weichem Umbruch, gleiche Ebene"),
        absatz("Abendmahl", ind='w:left="0"'),
        absatz("eingerueckt\nmit Umbruch", ind='w:left="720"'),
        absatz("- Spiegelstrich"),
        absatz("Vater\tunser"),
    ])
    g = gl.lese_gliederung(p)
    pruefe([e["text"] for e in g] == ab.lese_zeilen(p), "Texte wie ablauf.lese_zeilen (Tabs -> Leerzeichen)")
    pruefe(baum(g)[1:] == [(0, "Fürbitten"), (2, "Lektor: N. N."),
                           (3, "Wir bitten dich für alle, die heute allein sind."),
                           (0, "zwei Leerzeichen sind keine Einrueckung"), (0, "Predigt"),
                           (0, "mit weichem Umbruch, gleiche Ebene"), (0, "Abendmahl"), (2, "eingerueckt"),
                           (2, "mit Umbruch"), (1, "- Spiegelstrich"), (0, "Vater unser")],
           f"Tabs, Leerzeichen, Umbruch, Spiegelstrich: {baum(g)[1:]}")

    print("4) txt: Tabs und Leerzeichen")
    p = tmp / "plan.txt"
    p.write_text("Gottesdienst 28.12.2026, 10:00 Uhr\n\nBegrüßung\nLesung\n\tLektorin N. N.\n"
                 "    Lk 2,1-20\nLied: EG 37\n        Strophen 1-4\nSegen\n- Notiz\n", encoding="utf-8")
    g = gl.lese_gliederung(p)
    pruefe([e["text"] for e in g] == ab.lese_zeilen(p), "Texte wie ablauf.lese_zeilen")
    pruefe(baum(g)[1:] == [(0, "Begrüßung"), (0, "Lesung"), (2, "Lektorin N. N."), (2, "Lk 2,1-20"),
                           (0, "Lied: EG 37"), (3, "Strophen 1-4"), (0, "Segen"), (1, "- Notiz")],
           f"Tab = 4 Leerzeichen, Spiegelstrich = kleiner Einzug: {baum(g)[1:]}")
    p.write_text("\tUeberschrift eingerueckt\n\tPunkt A\n\t\tDetail\n\tPunkt B\n", encoding="cp1252")
    g = gl.lese_gliederung(p)
    pruefe(baum(g) == [(0, "Ueberschrift eingerueckt"), (0, "Punkt A"), (1, "Detail"), (0, "Punkt B")],
           "Ebene 0 = Einrueckung der Hauptpunkte, nicht absolut (cp1252)")
    pruefe(gl.lese_gliederung(tmp / "plan.txt")[0]["ebene"] == 0, "Ueberschrift Ebene 0")


PLAN = [
    {"text": "Gottesdienst 1. Advent 30.11.2026, 10:00 Uhr", "ebene": 0},
    {"text": "Glocken", "ebene": 0},
    {"text": "Eingangsteil", "ebene": 0},
    {"text": "Lied EG 1 Macht hoch die Tür", "ebene": 1},
    {"text": "Votum und Gruß", "ebene": 1},
    {"text": "Predigt", "ebene": 0},
    {"text": "Pfarrerin N. N.", "ebene": 1},
    {"text": "Bitte das Mikrofon am Pult benutzen, da die Kanzel nicht beleuchtet ist.", "ebene": 1},
    {"text": "Feier des Abendmahls", "ebene": 0},
    {"text": "Präfation", "ebene": 1},
    {"text": "Sanctus", "ebene": 1},
    {"text": "Einsetzungsworte", "ebene": 1},
    {"text": "Brot und Kelch zeigen", "ebene": 2},
    {"text": "Austeilung im Kreis", "ebene": 1},
    {"text": "Liturgie", "ebene": 0},
    {"text": "Christe, du Lamm Gottes", "ebene": 1},
    {"text": "Segen", "ebene": 0},
]


# Nachgebildet nach dem Aufbau des Ablaufs vom 20.12.2026 (ohne Namen), mit Einrueckungen,
# wie sie in Word-Ablaeufen vorkommen. Erwartung je Gruppe (was ein Mensch waehlen wuerde):
PLAN_NACHGEBILDET = [{"text": t.strip(), "ebene": (len(t) - len(t.lstrip())) // 4} for t in """\
Gottesdienst 4. Advent 20.12.2026, 10:00 Uhr
Vor Beginn
Eingang: Tut mir auf die schöne Pforte (Orgel & Bläser)
Begrüßung
    Pfarrerin N. N.
Votum
Psalm 24 im Wechsel gesprochen
    Antiphon davor und danach: Macht hoch die Tür, 1. Zeile
Macht hoch die Tür EG 1, Str. 1-5
    Bläservorspiel
Bußgebet
    Herr, wir kommen zu dir mit allem, was uns bedrückt und was uns von dir trennt. Erbarme dich.
Lesungen
    AT-Lesung: Jes 40 (Lektorin N. N.)
    Tochter Zion EG 13
    NT-Lesung: Röm 15
Predigt
    Text: Lk 1,26-38
    Bitte das Mikrofon am Pult benutzen.
Musik
    Dvorak: Gloria in excelsis (Chor)
    Böhmisches Wintermärchen (Bläser)
Fürbittengebet
    Antwortgesang: NL 11 Christus, dein Licht
    Sprecher: N. N. und N. N.
Abendmahl
    Präfation
    Sanctus EG 185.1
    Einsetzungsworte
    Agnus Dei
    Austeilung (Orgel)
Segen
""".splitlines()]
ERWARTET_NACHGEBILDET = {"Begrüßung": "ein_punkt", "Psalm 24 im Wechsel gesprochen": "ein_punkt",
                         "Macht hoch die Tür EG 1, Str. 1-5": "ein_punkt", "Bußgebet": "ein_punkt",
                         "Lesungen": "unterpunkte", "Predigt": "ein_punkt", "Musik": "unterpunkte",
                         "Fürbittengebet": "ein_punkt|beide", "Abendmahl": "beide"}


def test_punkte() -> None:
    print("5) Heuristik ohne KI (modell=None) und Abendmahl-Regel")
    info: dict = {}
    P = gl.punkte_bilden(PLAN, None, info=info)
    zeilen, details = gl.als_zeilen(P)
    pruefe(zeilen == ["Gottesdienst 1. Advent 30.11.2026, 10:00 Uhr", "Glocken", "Eingangsteil",
                      "Lied EG 1 Macht hoch die Tür", "Votum und Gruß", "Predigt", "Feier des Abendmahls",
                      "Präfation", "Sanctus", "Einsetzungsworte", "Brot und Kelch zeigen", "Austeilung im Kreis",
                      "Liturgie", "Christe, du Lamm Gottes", "Segen"], f"Punkte: {zeilen}")
    pruefe(P[0]["grund"] == "ueberschrift" and P[0]["text"] == PLAN[0]["text"], "Ueberschrift bleibt vorn")
    i = zeilen.index("Predigt")
    pruefe(details == {i: ["Pfarrerin N. N.", PLAN[7]["text"]]}, "Predigt: Name und Hinweis werden Notizen")
    pruefe(P[i]["entscheidung"] == "ein_punkt" and P[i]["quelle"] == "regel" and P[i]["grund"] == "heuristik",
           "Predigt: ein_punkt per Heuristik")
    e = zeilen.index("Eingangsteil")
    pruefe(P[e]["entscheidung"] == "beide" and P[e]["unterpunkte"] == ["Lied EG 1 Macht hoch die Tür", "Votum und Gruß"]
           and P[e + 1]["gruppe"] == "Eingangsteil" and P[e + 1]["ebene"] == 1,
           "Eingangsteil mit Lied: beide (Heuristik)")
    a = zeilen.index("Feier des Abendmahls")
    pruefe(all(P[k]["grund"] == "abendmahl" for k in range(a, a + 6)), "Abendmahl: alle Zeilen Punkte, auch Ebene 2")
    l = zeilen.index("Liturgie")
    pruefe(P[l]["grund"] == "abendmahl" and P[l + 1]["text"] == "Christe, du Lamm Gottes",
           "Kind mit Abendmahl-Wort (Lamm Gottes) teilt auch die Gruppe")
    pruefe(not info["ki"] and info["dauer_s"] == 0, "ohne Modell keine KI-Anfrage")
    pruefe(gl.sieht_wie_programmpunkt_aus("Orgel") and gl.sieht_wie_programmpunkt_aus("NL 38 Es wird nicht immer dunkel sein")
           and not gl.sieht_wie_programmpunkt_aus("Wir beten für alle, die Musik machen.")
           and not gl.sieht_wie_programmpunkt_aus("Lektorin N. N.")
           and gl.sieht_wie_programmpunkt_aus("Bläservorspiel Str. 1-3"),
           "Heuristik: Programmpunkt vs. Satz/Name")
    pruefe(gl.ist_abendmahl("PRAEFATION") and gl.ist_abendmahl("Präfation") and gl.ist_abendmahl("Agnus Dei")
           and not gl.ist_abendmahl("Abkündigungen"), "Abendmahl-Woerter (gross/klein, Umlaute)")

    print("6) KI-Antwort (Attrappe): ein_punkt / unterpunkte / beide, eine Anfrage")
    original = ki._anfrage
    try:
        aufrufe: list = []
        ki._anfrage = ki_attrappe([{"gruppen": [{"nr": 1, "entscheidung": "unterpunkte"},
                                                {"nr": 2, "entscheidung": "beide"}]}], aufrufe)
        info = {}
        P = gl.punkte_bilden(PLAN, "llama3.1:8b", info=info)
        zeilen, details = gl.als_zeilen(P)
        pruefe(len(aufrufe) == 1, "genau eine Anfrage fuer alle Gruppen")
        d = aufrufe[0]["daten"]
        inhalt = d["messages"][1]["content"]
        pruefe(d["keep_alive"] == 0 and d["format"] == gl.SCHEMA and d["model"] == "llama3.1:8b"
               and d["stream"] is False, "keep_alive 0, JSON-Schema, Modell")
        pruefe("Gruppe 1: Eingangsteil" in inhalt and "Gruppe 2: Predigt" in inhalt and "Abendmahl" not in inhalt
               and "Lamm Gottes" not in inhalt and "Ueberschrift des Ablaufs: Gottesdienst 1. Advent" in inhalt,
               "Abendmahl-Gruppen gehen nicht an die KI")
        pruefe("Eingangsteil" not in zeilen and zeilen[2:4] == ["Lied EG 1 Macht hoch die Tür", "Votum und Gruß"]
               and P[2]["quelle"] == "ki" and P[2]["entscheidung"] == "unterpunkte", "unterpunkte: Hauptpunkt entfaellt")
        i = zeilen.index("Predigt")
        pruefe(zeilen[i + 1:i + 3] == ["Pfarrerin N. N.", PLAN[7]["text"]] and P[i]["entscheidung"] == "beide"
               and P[i]["quelle"] == "ki", "beide: Hauptpunkt und Unterzeilen")
        pruefe(info["ki"] and not info["fehler"], "info: KI benutzt, kein Fehler")

        aufrufe.clear()
        ki._anfrage = ki_attrappe([{"gruppen": [{"nr": 1, "entscheidung": "ein_punkt"},
                                                {"nr": 2, "entscheidung": "ein_punkt"}]}], aufrufe)
        abend = [{"text": "Kopf", "ebene": 0}, {"text": "Abendmahl", "ebene": 0}, {"text": "Einsetzungsworte", "ebene": 1},
                 {"text": "Austeilung", "ebene": 1}]
        P = gl.punkte_bilden(abend, "llama3.1:8b")
        pruefe(gl.als_zeilen(P)[0] == ["Kopf", "Abendmahl", "Einsetzungsworte", "Austeilung"] and not aufrufe,
               "nur Abendmahl-Gruppen: keine KI-Anfrage, alle Punkte")
        ki._anfrage = ki_attrappe([{"gruppen": [{"nr": 1, "entscheidung": "ein_punkt"},
                                                {"nr": 2, "entscheidung": "ein_punkt"}]}], aufrufe)
        P = gl.punkte_bilden(PLAN, "llama3.1:8b")
        zeilen, details = gl.als_zeilen(P)
        pruefe("Einsetzungsworte" in zeilen and "Christe, du Lamm Gottes" in zeilen
               and details.get(zeilen.index("Eingangsteil")) == ["Lied EG 1 Macht hoch die Tür", "Votum und Gruß"],
               "ein_punkt: Unterzeilen werden Notizen; Abendmahl bleibt geteilt")

        print("7) ungueltige KI-Antworten -> Heuristik")
        heur = gl.als_zeilen(gl.punkte_bilden(PLAN, None))
        for name, antwort in [("kein JSON", "das ist kein json"),
                              ("falsches Wort", {"gruppen": [{"nr": 1, "entscheidung": "vielleicht"},
                                                             {"nr": 2, "entscheidung": "egal"}]}),
                              ("falsche Nummern", {"gruppen": [{"nr": 7, "entscheidung": "beide"}]}),
                              ("leer", {}),
                              ("Zeitueberschreitung", TimeoutError("timed out")),
                              ("Verbindung", ConnectionRefusedError("refused"))]:
            ki._anfrage = ki_attrappe([antwort], [])
            info = {}
            P = gl.punkte_bilden(PLAN, "llama3.1:8b", info=info)
            pruefe(gl.als_zeilen(P) == heur and info["fehler"] and all(p["quelle"] == "regel" for p in P),
                   f"{name}: wie Heuristik ({info['fehler']})")
        ki._anfrage = ki_attrappe([{"gruppen": [{"nr": 2, "entscheidung": "beide"}]}], [])
        info = {}
        P = gl.punkte_bilden(PLAN, "llama3.1:8b", info=info)
        quellen = {p["text"]: p["quelle"] for p in P}
        pruefe(quellen["Predigt"] == "ki" and quellen["Eingangsteil"] == "regel" and "unvollstaendig" in info["fehler"],
               "teilweise Antwort: Rest per Heuristik")
    finally:
        ki._anfrage = original
    info = {}
    t = time.monotonic()
    P = gl.punkte_bilden(PLAN, "llama3.1:8b", adresse="http://127.0.0.1:9", info=info)
    pruefe(gl.als_zeilen(P) == heur and info["fehler"] and time.monotonic() - t < 10,
           f"Ollama nicht erreichbar: Heuristik ({info['fehler'][:50]})")

    print("8) Sonderfaelle")
    pruefe(gl.punkte_bilden([]) == [], "leere Liste")
    P = gl.punkte_bilden([{"text": "Kopf", "ebene": 0}, {"text": "eingerueckt ohne Hauptpunkt", "ebene": 1},
                          {"text": "Punkt", "ebene": 0}])
    pruefe(gl.als_zeilen(P)[0] == ["Kopf", "eingerueckt ohne Hauptpunkt", "Punkt"],
           "eingerueckte Zeile direkt nach der Ueberschrift wird eigener Punkt")
    P = gl.punkte_bilden([{"text": "Kopf", "ebene": 0}, {"text": "Lesung", "ebene": 0},
                          {"text": "Lied EG 1", "ebene": 2}, {"text": "Strophe 1-3", "ebene": 3},
                          {"text": "Psalm 23", "ebene": 1}])
    pruefe(gl.als_zeilen(P) == (["Kopf", "Lesung", "Lied EG 1", "Psalm 23"], {2: ["Strophe 1-3"]}),
           "tiefere Zeilen haengen am Unterpunkt davor (als Notiz)")


def echte_ablaeufe() -> list[Path]:
    """Alle Ablauf-.docx wie im Dock: Ablauf-Ordner, SongBeamer-Ordner (JJMMTT*.docx), Beispiel."""
    hier = Path(__file__).resolve().parent
    dateien: list[Path] = []
    for od in sorted(Path.home().glob("OneDrive - *")):  # OneDrive der Gemeinde, egal wie sie heisst
        if (od / "Abläufe als doxc").is_dir():
            dateien += sorted((od / "Abläufe als doxc").glob("*.docx"))
        for ordner in (od / "SongBeamer", od / "Dokumente" / "SongBeamer"):
            if ordner.is_dir():
                dateien += sorted(p for p in ordner.glob("*.docx") if ab.DATUM_DATEI_RE.match(p.name))
    dateien += sorted((hier / "ablaeufe").glob("*.docx"))
    return [p for p in dateien if not p.name.startswith("~$")]


def echte_pruefen() -> None:
    print("9) echte Ablaeufe (nur lesen)")
    dateien = echte_ablaeufe()
    mit_einrueckung = []
    for p in dateien:
        try:
            g = gl.lese_gliederung(p)
        except Exception as f:  # kaputte Datei: melden, nicht abbrechen
            print(f"  {p.name}: nicht lesbar ({f})")
            continue
        pruefe([e["text"] for e in g] == ab.lese_zeilen(p), f"{p.name}: {len(g)} Zeilen, Texte wie lese_zeilen")
        ebenen = sorted({e["ebene"] for e in g[1:]})
        print(f"      Ebenen: {ebenen}")
        for e in g:
            print(f"      {'  ' * e['ebene']}{e['ebene']} {e['text'][:70]}")
        if any(e["ebene"] > 0 for e in g[1:]):
            mit_einrueckung.append((p, g))
    if not dateien:
        print("  (keine Ablauf-.docx gefunden)")
    print(f"  {len(dateien)} Ablaeufe, davon {len(mit_einrueckung)} mit eingerueckten Zeilen")

    if "--ohne-ki" in sys.argv:
        return
    modelle = ki.modelle()
    if not modelle or "llama3.1:8b" not in modelle:
        print(f"  KI: Ollama/llama3.1:8b nicht erreichbar ({modelle}) - nur Heuristik")
    faelle = [(p.name, g) for p, g in mit_einrueckung] or [("synthetischer Ablauf (PLAN)", PLAN)]
    for name, g in faelle:
        print(f"  {name}")
        heur: dict = {}
        gl.punkte_bilden(g, None, info=heur)
        for text, art, grund in heur["gruppen"]:
            print(f"      Heuristik  {art:11} ({grund:9}) {text[:60]}")
        if modelle and "llama3.1:8b" in modelle:
            info: dict = {}
            P = gl.punkte_bilden(g, "llama3.1:8b", timeout=180, info=info)
            for text, art, grund in info["gruppen"]:
                print(f"      KI         {art:11} ({grund:9}) {text[:60]}")
            print(f"      KI: {info['dauer_s']} s, Fehler: {info['fehler']}")
            pruefe(all(p["grund"] == "abendmahl" for p in P if gl.ist_abendmahl(p["gruppe"] or "")),
                   "Abendmahl auch mit KI immer geteilt")


def main() -> None:
    with tempfile.TemporaryDirectory() as t:
        test_einlesen(Path(t))
    test_punkte()
    echte_pruefen()
    print(f"\n{'Alles in Ordnung' if not fehler else f'{fehler} FEHLER'}")
    sys.exit(1 if fehler else 0)


if __name__ == "__main__":
    main()
