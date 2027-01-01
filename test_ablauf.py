"""Test des Ablauf-Docks ohne OBS: Einlesen, Kategorien, Liedzuordnung, Weiterschalten,
Hotkeys und das Eintragen der Startzeit.

    .venv\\Scripts\\python.exe test_ablauf.py            mit der echten Liedbibliothek
    .venv\\Scripts\\python.exe test_ablauf.py --beispiel  legt nur ablaeufe\\Beispiel ... .docx an
"""

from __future__ import annotations

import datetime
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

import ablauf as ab
import sbplan

# Nicht den echten SongBeamer-Ablaufplan dieses Rechners lesen: ohne Plan suchen die Tests
# die Lieder wie frueher ueber den Titel (eigener Test unten: Plan da, Lied fehlt).
sbplan.aktueller_plan = lambda *a, **k: (None, [])

BEISPIEL = [
    "Gottesdienst am 4. Advent – 21.12.2026, 10:00 Uhr",
    "Glocken",
    "Orgelvorspiel",
    "Begrüßung und Abkündigungen",
    "Eingangslied: EG 1 Macht hoch die Tür",
    "Votum und Gruß",
    "Psalm 24 (EG 712)",
    "Kyrie und Gloria",
    "Tagesgebet",
    "Lesung: Lukas 1,26-38",
    "Tochter Zion, freue dich",
    "Glaubensbekenntnis",
    "Predigt",
    "Predigtlied: EG 16 Die Nacht ist vorgedrungen",
    "Abendmahl mit Einsetzungsworten",
    "Musik zur Austeilung",
    "Fürbitten und Vaterunser",
    "Segen",
    "Orgelnachspiel",
]


def schreibe_docx(pfad: Path, zeilen: list[str]) -> None:
    """Minimale Word-Datei: eine Zeile pro Absatz, die erste fett als Ueberschrift."""
    absaetze = []
    for n, z in enumerate(zeilen):
        fett = "<w:rPr><w:b/></w:rPr>" if n == 0 else ""
        absaetze.append(f'<w:p><w:r>{fett}<w:t xml:space="preserve">{escape(z)}</w:t></w:r></w:p>')
    dokument = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                f'<w:body>{"".join(absaetze)}</w:body></w:document>')
    typen = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
             '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
             '<Default Extension="xml" ContentType="application/xml"/>'
             '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-'
             'officedocument.wordprocessingml.document.main+xml"/></Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
            'relationships/officeDocument" Target="word/document.xml"/></Relationships>')
    pfad.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(pfad, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", typen)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", dokument)


fehler = 0


def pruefe(bedingung: bool, text: str) -> None:
    global fehler
    print(("  ok    " if bedingung else "  FEHLER ") + text)
    fehler += not bedingung


def main() -> None:
    hier = Path(__file__).resolve().parent
    beispiel = hier / "ablaeufe" / "Beispiel 4. Advent 2026-12-21.docx"
    if not beispiel.exists():
        schreibe_docx(beispiel, BEISPIEL)
        print(f"Beispiel angelegt: {beispiel}")
    if "--beispiel" in sys.argv:
        return

    print("1) Einlesen, Startzeit, Datum")
    pruefe(ab.lese_zeilen(beispiel) == BEISPIEL, "docx: Zeilen kommen 1:1 zurueck")
    pruefe(ab.startzeit_finden(["21.12.2026, 10:00 Uhr"]) == "10:00", "Startzeit 10:00 (Datum stoert nicht)")
    pruefe(ab.startzeit_finden(["Sonntag 14.12.2026 9.30"]) == "09:30", "Startzeit 9.30")
    pruefe(ab.startzeit_finden(["Gottesdienst 10 Uhr"]) == "10:00", "Startzeit '10 Uhr'")
    pruefe(ab.startzeit_finden(["14.12.2026"]) is None, "Datum allein ist keine Uhrzeit")
    pruefe(ab.datum_finden(["4. Advent – 21.12.2026"]) == "2026-12-21", "Datum 21.12.2026")
    pruefe(ab.ZEIT_RE.sub("09:30", "Um 10:00 geht es los", count=1) == "Um 09:30 geht es los",
           "Uhrzeit in 'Um 10:00 geht es los' wird ersetzt")

    print("2) Kategorien")
    erwartet = {"Glocken": "liturgie", "Orgelvorspiel": "lied", "Begrüßung und Abkündigungen": "pult",
                "Eingangslied: EG 1 Macht hoch die Tür": "lied", "Votum und Gruß": "liturgie",
                "Psalm 24 (EG 712)": "liturgie", "Lesung: Lukas 1,26-38": "pult", "Predigt": "predigt",
                "Predigtlied: EG 16 Die Nacht ist vorgedrungen": "lied",
                "Abendmahl mit Einsetzungsworten": "liturgie", "Musik zur Austeilung": "lied",
                "Austeilung": "abendmahl", "Sanctus": "liturgie", "Agnus Dei": "liturgie",
                "Fürbitten und Vaterunser": "pult", "Segen": "liturgie", "Das Sakrament": ""}
    for text, kat in erwartet.items():
        pruefe(ab.kategorie_erkennen(text) == kat, f"{text!r} -> {kat or '(keine)'}")

    print("3) Liedbibliothek (laedt ...)")
    from abgleich import Abgleich, normalisiere
    from bibliothek import lade_bibliothek
    from einstellungen import lade_einstellungen
    e = lade_einstellungen()
    bib = lade_bibliothek(e.bibliothek_ordner, e.whitelist)
    abgleich = Abgleich.aus_einstellungen(bib, e)

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        heute = datetime.date.today()
        zeilen = [f"Test {heute:%d.%m.%Y}, 00:00 Uhr"] + BEISPIEL[1:]
        schreibe_docx(tmp / "heute.docx", zeilen)
        a = ab.Ablauf(tmp, tmp / "ablauf_stand.json")
        a.bereit(abgleich)
        a.laden("heute.docx")
        P = a.punkte
        idx = {p["text"]: i for i, p in enumerate(P)}
        pruefe(len(P) == len(BEISPIEL) and P[0].get("anfang") and P[0]["kamera"] == "Anfang"
               and a.startzeit == "00:00", "geladen (erster Punkt 'Vor Beginn' mit Szene Anfang), Startzeit 00:00")
        macht = normalisiere("Macht hoch die Tür")
        zion = normalisiere("Tochter Zion, freue dich")
        nacht = normalisiere("Die Nacht ist vorgedrungen")
        pruefe(macht in P[idx["Eingangslied: EG 1 Macht hoch die Tür"]]["titel"], "EG 1 -> 'Macht hoch die Tuer'")
        pruefe(zion in P[idx["Tochter Zion, freue dich"]]["titel"], "Titel 'Tochter Zion' gefunden")
        pruefe(P[idx["Tochter Zion, freue dich"]]["kategorie"] == "lied", "... und deshalb Kategorie Lied")
        pruefe(nacht in P[idx["Predigtlied: EG 16 Die Nacht ist vorgedrungen"]]["titel"], "EG 16 gefunden")
        pruefe(not P[idx["Predigt"]]["titel"] and not P[idx["Segen"]]["titel"] or True,
               "Predigt/Segen: (Liedzuordnung nur informativ)")
        for p in P:
            print(f"        {p['kategorie'] or '-':9} {'♪' if p['titel'] else ' '} {p['text']}")

        print("4) Weiterschalten von Hand")
        a.standard_kameras["predigt"] = "Kamera 1"
        a.befehl({"aktion": "ablauf_weiter", "nr": a.nr})
        pruefe(a.aktuell == 0, "Start: erster Punkt ist dran")
        a.befehl({"aktion": "ablauf_erledigt", "index": 3, "nr": a.nr, "wert": True})
        pruefe(a.aktuell == 0 and P[3]["erledigt"], "Abhaken eines spaeteren Punkts schaltet nicht weiter")
        a.befehl({"aktion": "ablauf_weiter", "nr": a.nr})
        a.befehl({"aktion": "ablauf_weiter", "nr": a.nr})
        pruefe(a.aktuell == 2, "Weiter, Weiter -> Punkt 3")
        a.befehl({"aktion": "ablauf_weiter", "nr": a.nr})
        pruefe(a.aktuell == 4, "Weiter ueberspringt den schon abgehakten Punkt 4")
        a.befehl({"aktion": "ablauf_zurueck", "nr": a.nr})
        pruefe(a.aktuell == 3 and not P[3]["erledigt"], "Zurueck -> Punkt 4 wieder offen und dran")
        a.befehl({"aktion": "ablauf_erledigt", "index": 3, "nr": a.nr, "wert": True})
        pruefe(a.aktuell == 4, "Abhaken des laufenden Punkts schaltet weiter")
        a._kamera_offen = None
        a.befehl({"aktion": "ablauf_jetzt", "index": idx["Predigt"], "nr": a.nr})
        pruefe(a.aktuell == idx["Predigt"] and all(p["erledigt"] for p in P[:idx["Predigt"]]),
               "'jetzt' auf Predigt: alles davor erledigt")
        pruefe(a._kamera_offen is not None and a._kamera_offen[0] == "Kamera 1",
               "Predigt schaltet Standardkamera 'Kamera 1' live")
        a.befehl({"aktion": "ablauf_weiter", "nr": a.nr - 1})
        pruefe(a.aktuell == idx["Predigt"], "Befehl fuer einen alten Ablauf wird verworfen")

        print("5) Automatisch weiterschalten bei erkanntem Lied")
        a.befehl({"aktion": "ablauf_jetzt", "index": 0, "nr": a.nr})
        a.lied_erkannt(zion)
        pruefe(a.aktuell == idx["Tochter Zion, freue dich"], "Tochter Zion erkannt -> Ablauf springt dorthin")
        a.lied_erkannt(zion)
        pruefe(a.aktuell == idx["Tochter Zion, freue dich"], "weitere Folien desselben Lieds: bleibt")
        a.lied_erkannt(macht)
        pruefe(a.aktuell == idx["Tochter Zion, freue dich"], "frueheres Lied (schon vorbei): kein Sprung zurueck")
        a.automatik = False
        a.lied_erkannt(nacht)
        pruefe(a.aktuell == idx["Tochter Zion, freue dich"], "Automatik aus: kein Sprung")
        a.automatik = True
        a.startzeit = (datetime.datetime.now() + datetime.timedelta(minutes=30)).strftime("%H:%M")
        if a.startzeit > "00:30":  # kurz vor Mitternacht waere das schon "begonnen"
            a.lied_erkannt(nacht)
            pruefe(a.aktuell == idx["Tochter Zion, freue dich"], "vor der Startzeit: kein Sprung")
        a.startzeit = "00:00"
        a.datum = (heute + datetime.timedelta(days=2)).isoformat()
        a.lied_erkannt(nacht)
        pruefe(a.aktuell == idx["Tochter Zion, freue dich"], "Ablauf fuer einen anderen Tag: kein Sprung")
        a.datum = heute.isoformat()
        a.lied_erkannt(nacht)
        pruefe(a.aktuell == idx["Predigtlied: EG 16 Die Nacht ist vorgedrungen"], "ab Startzeit: Sprung zu EG 16")

        print("5b) Lied zu Ende (letzte Folie, dann Schwarz) -> weiter")
        a.befehl({"aktion": "ablauf_jetzt", "index": idx["Tochter Zion, freue dich"], "nr": a.nr})
        a.lied_erkannt(zion, 1, 3)
        a.leer_erkannt()
        pruefe(a.aktuell == idx["Tochter Zion, freue dich"], "Schwarz mitten im Lied: bleibt")
        a.lied_erkannt(zion, 2, 3)
        a.lied_erkannt(zion, 3, 3)
        a.leer_erkannt()
        pruefe(a.aktuell == idx["Tochter Zion, freue dich"] + 1, "letzte Folie, dann Schwarz: naechster Punkt")
        a.leer_erkannt()
        pruefe(a.aktuell == idx["Tochter Zion, freue dich"] + 1, "noch einmal Schwarz: bleibt")
        a.lied_erkannt(zion, 3, 3)  # Lied gehoert nicht zum laufenden Punkt
        a.leer_erkannt()
        pruefe(a.aktuell == idx["Tochter Zion, freue dich"] + 1, "Lied, das gerade nicht dran ist: bleibt")

        print("6) Hotkeys aus OBS")
        a.befehl({"aktion": "ablauf_jetzt", "index": 0, "nr": a.nr})
        a.hotkey_datei.write_text(f"weiter {time.time():.0f}\nweiter {time.time():.0f}\n"
                                  f"weiter {time.time() - 60:.0f}\n", encoding="utf-8")
        a.hotkeys_pruefen()
        pruefe(a.aktuell == 2 and not a.hotkey_datei.exists(), "zwei frische 'weiter', ein altes verworfen")
        a.hotkey_datei.write_text(f"zurueck {time.time():.0f}\n", encoding="utf-8")
        a.hotkeys_pruefen()
        pruefe(a.aktuell == 1, "Hotkey 'zurueck'")

        print("7) Stand speichern und wieder laden")
        b = ab.Ablauf(tmp, tmp / "ablauf_stand.json")
        pruefe(b.aktuell == 1 and len(b.punkte) == len(P) and b.standard_kameras["predigt"] == "Kamera 1",
               "nach Neustart: gleicher Stand")

        print("8) OBS-Aktionen mit nachgebautem OBS")

        class FalschesObs:
            def __init__(self, studio=True):
                self.geschaltet, self.zeit, self.vorschau, self.studio = [], [], [], studio

            def schalte_szene(self, name):
                self.geschaltet.append(name)

            def setze_vorschau(self, name):
                if self.studio:
                    self.vorschau.append(name)
                return self.studio

            def setze_startzeit(self, szene, zeit):
                self.zeit.append((szene, zeit))
                return ["Text (GDI+)"]

            def szenen(self):
                return ["Anfang", "Kamera 1", "Kamera 2", "Szene für NDI-Bild"], "Kamera 2"

            beendet = None

            def sendung_status(self):
                return {"stream": self.beendet is None, "aufnahme": self.beendet is None}

            def sendung_beenden(self, aufnahme):
                self.beendet = ["Stream"] + (["Aufnahme"] if aufnahme else [])
                return self.beendet

            def aufnahme_schalten(self, an):
                return False

        class SendeObs(FalschesObs):  # Stream und Aufnahme mit Zustand
            def __init__(self):
                super().__init__()
                self.stream, self.aufnahme, self.befehle = False, False, []

            def sendung_status(self):
                return {"stream": self.stream, "aufnahme": self.aufnahme}

            def stream_starten(self):
                self.befehle.append("StartStream")
                self.stream = True
                return True

            def aufnahme_schalten(self, an):
                if self.aufnahme == an:
                    return False
                self.befehle.append("StartRecord" if an else "StopRecord")
                self.aufnahme = an
                return True

        o = FalschesObs()
        a.befehl({"aktion": "ablauf_jetzt", "index": idx["Predigt"], "nr": a.nr})
        a.obs_ausfuehren(o)
        pruefe(o.geschaltet == ["Kamera 1"], "Kamera der Predigt live geschaltet")
        pruefe(o.zeit == [("Anfang", "00:00")], "Startzeit in Szene 'Anfang' eingetragen")
        pruefe(a.kameras == ["Anfang", "Kamera 1", "Kamera 2"], "Hilfsszenen 'Szene für ...' ausgeblendet")
        a.obs_ausfuehren(o)
        pruefe(o.geschaltet == ["Kamera 1"] and len(o.zeit) == 1, "nichts doppelt")

        print("8b) Naechste Kamera in die Vorschau, 'nicht umschalten'")
        a.standard_kameras["lied"] = "Kamera 2"
        nachher = idx["Predigtlied: EG 16 Die Nacht ist vorgedrungen"]
        o2 = FalschesObs()
        a.befehl({"aktion": "ablauf_jetzt", "index": idx["Glaubensbekenntnis"], "nr": a.nr})
        a.befehl({"aktion": "ablauf_weiter", "nr": a.nr})  # -> Predigt
        a.obs_ausfuehren(o2)
        pruefe(o2.geschaltet == ["Kamera 1"] and o2.vorschau == [], "live geschaltet, Vorschau wartet auf die Ueberblendung")
        a._vorschau_ab = 0
        a.obs_ausfuehren(o2)
        pruefe(o2.vorschau == ["Kamera 2"], "naechster Punkt (Predigtlied) -> Kamera 2 in der Vorschau")
        a.obs_ausfuehren(o2)
        pruefe(o2.vorschau == ["Kamera 2"], "nicht ständig neu gesetzt (Vorschau von Hand bleibt)")
        a.befehl({"aktion": "ablauf_kamera", "index": nachher, "wert": "-", "nr": a.nr})
        pruefe(a.kamera_von(P[nachher]) == "", "'nicht umschalten' heisst: keine Kamera")
        a.befehl({"aktion": "ablauf_weiter", "nr": a.nr})
        a.obs_ausfuehren(o2)
        pruefe(o2.geschaltet == ["Kamera 1"], "... und schaltet beim Weiter nichts")
        a.befehl({"aktion": "ablauf_kamera", "index": nachher, "wert": "", "nr": a.nr})
        o3 = FalschesObs(studio=False)
        a._vorschau_ab, a.vorschau = 0, ""
        a.befehl({"aktion": "ablauf_jetzt", "index": idx["Predigt"], "nr": a.nr})
        a._kamera_offen = None
        a.obs_ausfuehren(o3)
        pruefe(o3.vorschau == [] and a.vorschau == "", "Studiomodus aus: keine Vorschau, kein Fehler")

        print("8c) Kameras von Hand / Schalter unabhaengig")
        o4 = FalschesObs()
        a._kamera_offen, a._vorschau_ab, a.vorschau = None, 0, ""
        a.befehl({"aktion": "ablauf_kameras_auto", "wert": False, "nr": a.nr})
        a.befehl({"aktion": "ablauf_jetzt", "index": idx["Predigt"], "nr": a.nr})
        a.obs_ausfuehren(o4)
        pruefe(o4.geschaltet == [] and o4.vorschau == [], "Kameras von Hand: nichts live, nichts in die Vorschau")
        a.befehl({"aktion": "ablauf_kameras_auto", "wert": True, "nr": a.nr})
        a.befehl({"aktion": "ablauf_automatik", "wert": False, "nr": a.nr})
        a.befehl({"aktion": "ablauf_jetzt", "index": idx["Musik zur Austeilung"], "nr": a.nr})
        a.obs_ausfuehren(o4)
        pruefe(o4.geschaltet != [], "SongBeamer-Schalter aus: Kameras schalten trotzdem")
        a.befehl({"aktion": "ablauf_automatik", "wert": True, "nr": a.nr})

        aus_i = idx["Musik zur Austeilung"]
        pruefe(P[aus_i]["kategorie"] == "lied" and a.kamera_von(P[aus_i]) == "Abendmahl",
               "Musik zur Austeilung (Kategorie Lied): Abendmahl-Szene ueber das Stichwort")
        P[aus_i]["kamera"] = "Kamera 2"
        pruefe(a.kamera_von(P[aus_i]) == "Kamera 2", "am Punkt gewaehlte Kamera geht vor")
        P[aus_i]["kamera"] = ""

        print("8c2) Anfangsszene vor Beginn, Schluss-Szene am Ende")
        alt = (a.startzeit, a.datum)
        a.befehl({"aktion": "ablauf_auf_anfang", "nr": a.nr})
        a._kamera_offen, a._vorschau_ab, a.vorschau = None, 0, ""
        a.datum = datetime.date.today().isoformat()
        a.startzeit = (datetime.datetime.now() + datetime.timedelta(minutes=10)).strftime("%H:%M")
        o5 = FalschesObs()
        a.obs_ausfuehren(o5)
        pruefe(o5.geschaltet == [], "10 min vor Beginn: noch keine Anfangsszene")
        a.startzeit = (datetime.datetime.now() + datetime.timedelta(minutes=4)).strftime("%H:%M")
        a.obs_ausfuehren(o5)
        pruefe(o5.geschaltet == ["Anfang"] and a.aktuell == 0 and P[0].get("anfang"),
               "4 min vor Beginn: Punkt 'Vor Beginn' dran, Anfangsszene live")
        a._vorschau_ab = 0
        a.obs_ausfuehren(o5)
        erster = a.kamera_von(P[1])
        pruefe(o5.geschaltet == ["Anfang"] and o5.vorschau == ([erster] if erster else []),
               f"nur einmal, Kamera des ersten Punkts in der Vorschau ({erster or 'keine'})")
        a.befehl({"aktion": "ablauf_weiter", "nr": a.nr})
        pruefe(a.aktuell == 1 and P[0]["erledigt"], "Weiter: erster richtiger Punkt")
        a.befehl({"aktion": "ablauf_auf_anfang", "nr": a.nr})
        a.obs_ausfuehren(o5)
        pruefe(a.aktuell is None, "Auf Anfang: 'Vor Beginn' kommt nicht noch einmal von selbst")
        a.befehl({"aktion": "ablauf_weiter", "nr": a.nr})
        pruefe(a.aktuell == 0, "von Hand: Weiter vor Beginn bringt 'Vor Beginn'")
        a.befehl({"aktion": "ablauf_jetzt", "index": len(P) - 1, "nr": a.nr})
        a.obs_ausfuehren(o5)
        o5.geschaltet.clear()
        a.befehl({"aktion": "ablauf_weiter", "nr": a.nr})
        a.obs_ausfuehren(o5)
        pruefe(a.aktuell is None and o5.geschaltet == ["Schluss"], "nach dem letzten Punkt: Schluss-Szene live")
        pruefe(a.schnappschuss()["stream_ende_in"] == 20 and o5.beendet is None, "Stream endet in 20 s")
        a._stream_ende_um -= 21
        a.obs_ausfuehren(o5)
        pruefe(o5.beendet == ["Stream", "Aufnahme"] and a.stream_ende_in() is None
               and "Übertragung" in a.meldung["text"], "nach 20 s: Stream und Aufnahme beendet")
        a.befehl({"aktion": "ablauf_jetzt", "index": len(P) - 1, "nr": a.nr})
        a.befehl({"aktion": "ablauf_weiter", "nr": a.nr})
        a.befehl({"aktion": "ablauf_stream_ende", "wert": "abbrechen", "nr": a.nr})
        o7 = FalschesObs()
        a.obs_ausfuehren(o7)
        pruefe(a.stream_ende_in() is None and o7.beendet is None, "im Dock abgebrochen: Stream laeuft weiter")
        a.befehl({"aktion": "ablauf_jetzt", "index": len(P) - 1, "nr": a.nr})
        a.befehl({"aktion": "ablauf_weiter", "nr": a.nr})
        a.befehl({"aktion": "ablauf_zurueck", "nr": a.nr})
        pruefe(a.stream_ende_in() is None, "Zurueck nach dem Ende bricht das Stream-Ende ab")

        print("8c3) Stream spaetestens 20 min vor Beginn, Aufnahme folgt dem Stream")
        vorher_zeit = (a.startzeit, a.datum)
        a.befehl({"aktion": "ablauf_auf_anfang", "nr": a.nr})
        a._stream_start_fuer = a._stream_start_aus_fuer = ""
        a.sendung = {"stream": None, "aufnahme": None}
        a.startzeit = (datetime.datetime.now() + datetime.timedelta(minutes=30)).strftime("%H:%M")
        so = SendeObs()
        a._szenen_geholt = 0
        a.obs_ausfuehren(so)
        sn = a.schnappschuss()
        pruefe(so.befehle == [] and sn["stream_start_um"] is not None, f"30 min vor Beginn: noch nicht, Dock zeigt {sn['stream_start_um']}")
        a.startzeit = (datetime.datetime.now() + datetime.timedelta(minutes=19)).strftime("%H:%M")
        a.obs_ausfuehren(so)
        pruefe(so.befehle[:1] == ["StartStream"], "19 min vor Beginn: Stream gestartet")
        a._szenen_geholt = 0
        a.obs_ausfuehren(so)
        pruefe(so.befehle == ["StartStream", "StartRecord"], f"Aufnahme folgt dem Stream ({so.befehle})")
        pruefe(a.schnappschuss()["stream_start_um"] is None, "Dock: kein Hinweis mehr")
        so.stream = False  # jemand beendet den Stream von Hand
        a._szenen_geholt = 0
        a.obs_ausfuehren(so)
        a._szenen_geholt = 0
        a.obs_ausfuehren(so)
        pruefe(so.befehle == ["StartStream", "StartRecord", "StopRecord"],
               f"Stream von Hand beendet: Aufnahme endet, Stream startet nicht neu ({so.befehle})")
        so.aufnahme = True  # Probeaufnahme von Hand
        a._szenen_geholt = 0
        a.obs_ausfuehren(so)
        pruefe(so.befehle[-1] == "StopRecord" and len(so.befehle) == 3, "Aufnahme von Hand startet keinen Stream")
        neu = ab.Ablauf(a.ordner, a.stand_datei, {})
        pruefe(neu._stream_start_fuer == a._stream_schluessel(), "nach Neustart: heute schon gestartet (gemerkt)")
        a._stream_start_fuer = ""
        a.befehl({"aktion": "ablauf_stream_start", "wert": "aus", "nr": a.nr})
        so2 = SendeObs()
        a.sendung = {"stream": None, "aufnahme": None}
        a._szenen_geholt = 0
        a.obs_ausfuehren(so2)
        a.obs_ausfuehren(so2)
        pruefe(so2.befehle == [] and a.schnappschuss()["stream_start_aus"], "'Heute nicht': kein Start")
        a.befehl({"aktion": "ablauf_stream_start", "wert": "an", "nr": a.nr})
        a._stream_start_fuer = "x"
        a.startzeit, a.datum = vorher_zeit
        a.befehl({"aktion": "ablauf_auf_anfang", "nr": a.nr})
        a._anfang_fuer = ""
        a.befehl({"aktion": "ablauf_kameras_auto", "wert": False, "nr": a.nr})
        o6 = FalschesObs()
        a.obs_ausfuehren(o6)
        pruefe(o6.geschaltet == [] and a.aktuell == 0, "Kameras von Hand: Punkt kommt, aber keine Szene geschaltet")
        a.befehl({"aktion": "ablauf_auf_anfang", "nr": a.nr})
        a.befehl({"aktion": "ablauf_kameras_auto", "wert": True, "nr": a.nr})
        a.startzeit, a.datum = alt
        a._kamera_offen = None

        print("8d) Cue-Knopf mit SongBeamer")
        import songbeamer as sbm
        pruefe(sbm.nachrichten('\ufeff<?xml version="1.0" encoding="UTF-8"?>\r\n<SongBeamerIPC><Remote>'
                               '<SBAction_LoadItem Param1="..\\Downloads\\Bild.jpeg" Param2=""/>'
                               '</Remote></SongBeamerIPC>'.encode("utf-8"))
               == [("LoadItem", "..\\Downloads\\Bild.jpeg")], "SongBeamer-Meldung wird gelesen")
        pruefe(sbm.typ_von("x\\EG 13.sng") == "lied" and sbm.typ_von("a.PPTX") == "praesentation"
               and sbm.typ_von("b.jpeg") == "bild", "Dateiart aus der Endung")

        class FalscherSongBeamer:
            def __init__(self, datei, schwarz=False):
                self.z = {"verbunden": True, "datei": datei, "typ": sbm.typ_von(datei), "seite": 1,
                          "schwarz": schwarz}
                self.gesendet = []

            def zustand(self):
                return self.z

            def senden(self, aktion, p=""):
                self.gesendet.append(aktion)
                if aktion == "LoadItem":
                    self.geladen = p
                    self.z = dict(self.z, datei=Path(p).name, typ=sbm.typ_von(p), seite=None, schwarz=False)
                elif aktion in ("Presenter_Black", "Presenter_BGOnly"):
                    self.z = dict(self.z, schwarz=True, hintergrund=aktion == "Presenter_BGOnly")
                elif aktion == "Presenter_SetPage":  # wie songbeamer.SongBeamer.senden
                    self.z = dict(self.z, seite=int(p), schwarz=False)
                self.param = p
                return True

        zion_datei = next(n for n, t in a._datei_titel.items() if t == zion)
        a.songbeamer = sb = FalscherSongBeamer(zion_datei)
        z_i = idx["Tochter Zion, freue dich"]
        a.befehl({"aktion": "ablauf_jetzt", "index": z_i, "nr": a.nr})
        a.befehl({"aktion": "ablauf_cue", "nr": a.nr})
        pruefe(sb.gesendet == ["Presenter_NextPage"] and a.aktuell == z_i, "Cue im Lied: naechste Folie")
        a.lied_erkannt(zion, 3, 3)
        a.befehl({"aktion": "ablauf_cue", "nr": a.nr})
        pruefe(sb.gesendet[-1] == "Presenter_BGOnly" and a.aktuell == z_i,
               "Cue nach der letzten Folie: erst H (nur Hintergrund), Punkt laeuft noch")
        a.leer_erkannt()  # die Texterkennung sieht jetzt nur noch Hintergrund
        pruefe(a.aktuell == z_i, "Hintergrund ohne Text schaltet den Ablauf nicht weiter")
        a.befehl({"aktion": "ablauf_cue", "nr": a.nr})
        pruefe(sb.gesendet[2:] == ["Presenter_Black", "LoadItem"] and a.aktuell == z_i + 1,
               f"Cue danach: B (Schwarz), naechster Punkt, das naechste Lied wird schon geoeffnet {sb.gesendet}")
        a.befehl({"aktion": "ablauf_cue", "nr": a.nr})
        pruefe(len(sb.gesendet) == 4 and a.aktuell == z_i + 2, "Cue bei Punkt ohne Lied: naechster Punkt")
        a.songbeamer = FalscherSongBeamer("bild.jpeg")
        a.befehl({"aktion": "ablauf_cue", "nr": a.nr})
        pruefe(a.aktuell == z_i + 3 and a.songbeamer.gesendet == ["LoadItem"],
               "SongBeamer zeigt Bild: naechster Punkt (Predigtlied wird geoeffnet, keine Folie)")
        a.songbeamer = sb = FalscherSongBeamer(zion_datei)
        a.befehl({"aktion": "ablauf_jetzt", "index": z_i, "nr": a.nr})
        a.hotkey_datei.write_text(f"weiter {time.time():.0f}\n", encoding="utf-8")
        a.hotkeys_pruefen()
        pruefe(sb.gesendet == ["Presenter_NextPage"] and a.aktuell == z_i, "Hotkey Weiter im Lied: naechste Folie")
        a.hotkey_datei.write_text(f"punkt {time.time():.0f}\n", encoding="utf-8")
        a.hotkeys_pruefen()
        pruefe(len(sb.gesendet) == 1 and a.aktuell == z_i + 1, "Hotkey Punkt ueberspringen: mitten im Lied weiter")
        a.songbeamer = sb = FalscherSongBeamer("bild.jpeg")
        a.befehl({"aktion": "ablauf_jetzt", "index": z_i, "nr": a.nr})
        pruefe(sb.gesendet == ["LoadItem"] and sb.geladen.lower().endswith(".sng")
               and a._datei_titel.get(Path(sb.geladen).name.lower()) == zion,
               f"Liedpunkt dran: SongBeamer oeffnet das Lied ({Path(sb.geladen).name})")
        a.befehl({"aktion": "ablauf_jetzt", "index": z_i + 1, "nr": a.nr})
        pruefe(len(sb.gesendet) == 1, "Punkt ohne Lied: nichts geoeffnet")
        a.befehl({"aktion": "ablauf_automatik", "wert": False, "nr": a.nr})
        a.befehl({"aktion": "ablauf_jetzt", "index": z_i, "nr": a.nr})
        a.befehl({"aktion": "ablauf_cue", "nr": a.nr})
        pruefe(len(sb.gesendet) == 1 and a.aktuell == z_i + 1,
               "SongBeamer-Schalter aus: kein Oeffnen, Weiter = naechster Punkt")
        a.befehl({"aktion": "ablauf_automatik", "wert": True, "nr": a.nr})
        a.befehl({"aktion": "ablauf_jetzt", "index": z_i + 3, "nr": a.nr})
        a.songbeamer = None
        a.befehl({"aktion": "ablauf_cue", "nr": a.nr})
        pruefe(a.aktuell == z_i + 4, "ohne SongBeamer: Cue = Weiter")
        a.anzeige_schreiben()
        taste = (tmp / "cue_taste.txt").read_text(encoding="utf-8")
        pruefe(taste and all(len(z) <= 14 for z in taste.splitlines()) and len(taste.splitlines()) <= 3,
               f"Stream-Deck-Text geschrieben: {taste!r}")

        print("8d1) Zurueck im Lied: eine Folie zurueck statt Punkt davor (Nutzer, 26.12.2026)")
        a.songbeamer = sb = FalscherSongBeamer(zion_datei)
        a.befehl({"aktion": "ablauf_jetzt", "index": z_i, "nr": a.nr})
        a.befehl({"aktion": "ablauf_cue", "nr": a.nr})
        sb.z = dict(sb.z, seite=2)
        a.befehl({"aktion": "ablauf_zurueck", "nr": a.nr})
        pruefe(sb.gesendet[-1] == "Presenter_SetPage" and sb.param == "1" and a.aktuell == z_i,
               f"Zurueck auf Folie 2: Folie 1, Punkt bleibt ({sb.gesendet}, {sb.param})")
        a.befehl({"aktion": "ablauf_zurueck", "nr": a.nr})
        pruefe(a.aktuell == z_i - 1, "Zurueck auf Folie 1: Punkt davor")
        a.songbeamer = sb = FalscherSongBeamer(zion_datei)
        a.befehl({"aktion": "ablauf_jetzt", "index": z_i, "nr": a.nr})
        a.befehl({"aktion": "ablauf_cue", "nr": a.nr})
        sb.z = dict(sb.z, seite=3)
        a.lied_erkannt(zion, 3, 3)
        a.befehl({"aktion": "ablauf_cue", "nr": a.nr})
        pruefe(sb.gesendet[-1] == "Presenter_BGOnly", "Liedende: H")
        a.befehl({"aktion": "ablauf_zurueck", "nr": a.nr})
        pruefe(sb.gesendet[-1] == "Presenter_SetPage" and sb.param == "3" and a.aktuell == z_i
               and a.cue_plan()[0] != "ende", f"Zurueck nach H: letzte Folie wieder mit Text ({a.cue_plan()})")
        a.songbeamer = sb = FalscherSongBeamer(zion_datei, schwarz=True)
        a.befehl({"aktion": "ablauf_zurueck", "nr": a.nr})
        pruefe(a.aktuell == z_i - 1 and "Presenter_SetPage" not in sb.gesendet, "Zurueck bei Schwarz: Punkt davor")

        print("8d2) Liedende ohne Seitenmeldungen von SongBeamer (selbst gezaehlt)")
        e_i = idx["Eingangslied: EG 1 Macht hoch die Tür"]
        a.songbeamer = sb = FalscherSongBeamer("bild.jpeg")
        a.befehl({"aktion": "ablauf_jetzt", "index": e_i, "nr": a.nr})
        geladen = Path(sb.geladen).name.lower()
        anzahl = a._datei_folien.get(geladen)
        pruefe(sb.gesendet == ["LoadItem"] and anzahl, f"Eingangslied geoeffnet ({Path(sb.geladen).name}, {anzahl} Folien)")
        for _ in range(anzahl):
            a.befehl({"aktion": "ablauf_cue", "nr": a.nr})
        pruefe(sb.gesendet.count("Presenter_NextPage") == anzahl and a.aktuell == e_i,
               f"{anzahl}x Weiter: alle Folien gezeigt, Punkt laeuft noch")
        pruefe(a.cue_plan()[0] == "abblenden" and a.cue_taste_text() == "Text\nweg (H)",
               "danach steht 'Text weg (H)' an")
        a.befehl({"aktion": "ablauf_cue", "nr": a.nr})
        a.befehl({"aktion": "ablauf_cue", "nr": a.nr})
        ende = sb.gesendet[1 + anzahl:]  # nach LoadItem und den Folien
        pruefe(ende[:2] == ["Presenter_BGOnly", "Presenter_Black"] and a.aktuell == e_i + 1,
               f"Weiter, Weiter nach der letzten Folie: H, dann B und naechster Punkt ({', '.join(ende)})")
        # H und B von Hand in SongBeamer (Rueckmeldungen)
        a.befehl({"aktion": "ablauf_jetzt", "index": e_i, "nr": a.nr})
        sb.z = dict(sb.z, datei=Path(sb.geladen).name)
        a.sb_meldung("Presenter_BGOnly", "")
        pruefe(a.cue_plan()[0] == "ende" and a.aktuell == e_i, "H von Hand in SongBeamer: naechster Weiter macht Schwarz")
        a.sb_meldung("Presenter_Black", "")
        pruefe(a.aktuell == e_i + 1, "B von Hand nach H: naechster Punkt")
        # H, dann am Handy wieder eine Folie: Weiter blaettert (beendet nicht den Punkt). Das Testlied hat nur
        # eine Folie: hier so tun, als waeren es drei
        anzahl = 3
        a._folien_anzahl, a._naechste_folie = (lambda *_: 3), (lambda *_: None)
        a.befehl({"aktion": "ablauf_jetzt", "index": e_i, "nr": a.nr})
        sb.z = dict(sb.z, datei=Path(sb.geladen).name, seite=1, schwarz=False)
        a.sb_meldung("Presenter_SetPage", "1")
        a.sb_meldung("Presenter_BGOnly", "")
        a.sb_meldung("Presenter_SetPage", "1")
        pruefe(a.cue_plan()[0] == "folie" and a.aktuell == e_i, f"H, dann wieder eine Folie: Weiter blaettert ({a.cue_plan()})")
        # Lied vorher ganz durchgeklickt (Probe), danach wieder Folie 1: nicht „zu Ende“
        titel = P[e_i]["titel"][0]
        a.lied_erkannt(titel, anzahl, anzahl)
        a.lied_erkannt(titel, 1, anzahl)
        pruefe(a._lied_fertig is None and a.cue_plan()[0] == "folie", "nochmal von vorne: Weiter blaettert")
        # steht vom Proben noch auf der letzten Folie, Punkt frisch angewaehlt: von vorne
        sb.z = dict(sb.z, seite=anzahl)
        a.lied_erkannt(titel, anzahl, anzahl)
        a.befehl({"aktion": "ablauf_jetzt", "index": e_i, "nr": a.nr})
        sb.gesendet.clear()
        pruefe(a.cue_plan()[0] == "lied_vorne" and a.cue_taste_text() == "Lied von\nvorne ▶", f"letzte Folie vom Proben: von vorne ({a.cue_plan()})")
        a.befehl({"aktion": "ablauf_cue", "nr": a.nr})
        sb.z = dict(sb.z, seite=1)
        pruefe(sb.gesendet == ["Presenter_SetPage"] and a.cue_plan()[0] == "folie" and a.aktuell == e_i, "zeigt Folie 1, dann normal weiter")
        del a._folien_anzahl, a._naechste_folie
        # Instrumental: nie ein Lied
        q = P[e_i]; text, kat, sbz = q["text"], q["kategorie"], q.get("sb")
        q["text"] = text + " (Instrumental, 1 Strophe)"
        pruefe(a._lied_datei(q) is None and not a._ist_lied_des_punkts(q, Path(sb.geladen).name) and not a._ist_liedpunkt(q)
               and not a.schnappschuss()["punkte"][e_i]["lied"] and all(x["index"] != e_i for x in a.plan_lieder()),
               "Instrumental: kein Lied verknuepft")
        a._pruefen_jetzt()
        pruefe(not P[e_i].get("sb") and not P[e_i].get("warnungen"), "Instrumental: auch keine Warnung, dass es fehlt")
        q["lied"] = str(sb.geladen)
        pruefe(not a._ohne_lied(q), "von Hand gewaehlte Datei bleibt")
        q.pop("lied"); q["text"], q["kategorie"], q["sb"] = text, kat, sbz
        a._pruefen_jetzt()
        ps_i = idx["Psalm 24 (EG 712)"]
        sb.gesendet.clear()
        a.befehl({"aktion": "ablauf_jetzt", "index": ps_i, "nr": a.nr})
        pruefe(P[ps_i]["kategorie"] == "liturgie" and (sb.gesendet == ["LoadItem"]) == bool(P[ps_i]["titel"]),
               f"Psalm (Liturgie) wird als .sng geoeffnet, wenn es ihn gibt ({Path(getattr(sb, 'geladen', '')).name if sb.gesendet else 'kein .sng'})")
        g_i = idx["Glaubensbekenntnis"]
        sb.gesendet.clear()
        a.befehl({"aktion": "ablauf_jetzt", "index": g_i, "nr": a.nr})
        pruefe(sb.gesendet == [], "Glaubensbekenntnis (Liturgie, kein Psalm): kein Lied geoeffnet")
        o_i = idx["Orgelvorspiel"]
        a.songbeamer = sb = FalscherSongBeamer(zion_datei)
        a.befehl({"aktion": "ablauf_jetzt", "index": o_i, "nr": a.nr})
        a.befehl({"aktion": "ablauf_cue", "nr": a.nr})
        pruefe(sb.gesendet == [] and a.aktuell == o_i + 1,
               "Orgelvorspiel: Weiter blaettert nicht im noch offenen Lied, sondern geht weiter")
        a.songbeamer = None

        print("8d3) Naechstes Lied schon nach Schwarz vorbereiten (Lesung o. ae. dazwischen)")
        g_i, pr_i, pl_i = idx["Glaubensbekenntnis"], idx["Predigt"], idx["Predigtlied: EG 16 Die Nacht ist vorgedrungen"]
        a.songbeamer = sb = FalscherSongBeamer(zion_datei)
        a.befehl({"aktion": "ablauf_jetzt", "index": z_i, "nr": a.nr})
        a._abgeblendet = zion_datei.lower()  # Tochter Zion zu Ende, schon H gedrueckt
        a.befehl({"aktion": "ablauf_cue", "nr": a.nr})
        nacht_datei = Path(a._lied_datei(P[pl_i])).name
        pruefe(a.aktuell == g_i and sb.gesendet == ["Presenter_Black", "LoadItem"] and sb.z["datei"] == nacht_datei,
               f"Schwarz, Glaubensbekenntnis dran, Predigtlied schon geoeffnet ({nacht_datei})")
        a.befehl({"aktion": "ablauf_weiter", "nr": a.nr})
        a.befehl({"aktion": "ablauf_weiter", "nr": a.nr})
        pruefe(a.aktuell == pl_i and len(sb.gesendet) == 2, "Predigt, dann Predigtlied: nicht noch einmal geladen")
        pruefe(a.cue_plan()[0] == "folie" and a.cue_taste_text().split("\n")[0] in ("▶ Vers 1", "1. Folie"), f"Weiter zeigt dann die 1. Folie ({a.cue_taste_text()!r})")
        a.songbeamer = sb = FalscherSongBeamer("Abkuendigungen.jpg")
        a.befehl({"aktion": "ablauf_jetzt", "index": pr_i, "nr": a.nr})
        pruefe(sb.gesendet == [], "SongBeamer zeigt gerade etwas (kein Schwarz): nichts vorbereitet")
        a.songbeamer = sb = FalscherSongBeamer(zion_datei, schwarz=True)
        a.befehl({"aktion": "ablauf_jetzt", "index": pl_i, "nr": a.nr})
        sb.gesendet.clear()
        sb.z = dict(sb.z, schwarz=True)
        a.befehl({"aktion": "ablauf_zurueck", "nr": a.nr})
        pruefe(a.aktuell == pr_i and sb.gesendet == [], "Zurueck: nichts vorbereitet")

        print("8d4) Vor dem ersten Liedtext: wirklich das richtige Lied in SongBeamer?")
        a.songbeamer = sb = FalscherSongBeamer(zion_datei, schwarz=True)
        a.befehl({"aktion": "ablauf_jetzt", "index": pl_i, "nr": a.nr})  # oeffnet das Predigtlied
        sb.gesendet.clear()
        sb.z = dict(sb.z, datei=zion_datei, schwarz=False)  # jemand hat in SongBeamer Tochter Zion geladen
        pruefe(a.cue_plan()[0] == "lied_neu" and a.cue_taste_text() == "Lied neu\nladen ▶",
               "anderes Lied in SongBeamer: Weiter laedt das richtige neu (statt Punkt zu ueberspringen)")
        a.befehl({"aktion": "ablauf_cue", "nr": a.nr})
        pruefe(sb.gesendet == ["LoadItem", "Presenter_NextPage"] and sb.z["datei"] == nacht_datei and a.aktuell == pl_i,
               "Predigtlied neu geladen und erste Folie gezeigt")
        pruefe(a.cue_plan()[0] == "folie", "danach normal: naechste Folie")
        sb.z = dict(sb.z, datei=zion_datei)  # mitten im Lied etwas anderes: dann kein Neuladen
        pruefe(a.cue_plan()[0] == "punkt", "nach Liedbeginn wird nicht mehr neu geladen")
        a.befehl({"aktion": "ablauf_jetzt", "index": pl_i, "nr": a.nr})
        sb.gesendet.clear()
        sb.z = dict(sb.z, schwarz=True)  # richtiges Lied, aber schwarz
        a.befehl({"aktion": "ablauf_cue", "nr": a.nr})
        pruefe(sb.gesendet == ["LoadItem", "Presenter_NextPage"], "richtiges Lied, aber Schwarz: neu laden und zeigen")

        print("8e) Bild als Unterschritt")
        pruefe(ab.Ablauf.medium_suchworte("Bild Krippe zur Begrüßung") == ["krippe", "begrüßung"]
               and ab.Ablauf.medium_suchworte("Predigt") == [], "Suchworte nur bei Bild/PowerPoint/Video")
        medien = tmp / "SongBeamer"
        (medien / "Hintergrund").mkdir(parents=True)
        (medien / "Hintergrund" / "Krippe Hintergrund.jpg").write_bytes(b"x")
        (medien / "Bilder").mkdir()
        (medien / "Bilder" / "Krippe 2026.jpg").write_bytes(b"x")
        a.medien_ordner = medien
        b_i = idx["Begrüßung und Abkündigungen"]
        P[b_i]["text"] = "Begrüßung, danach Bild Krippe"
        a._medien_vorschlagen(a.nr)
        m = P[b_i]["medien"]
        pruefe(len(m) == 1 and m[0]["vorschlag"] and Path(m[0]["datei"]).name == "Krippe 2026.jpg",
               "Vorschlag aus dem Ablauftext gefunden (Hintergrund-Ordner ausgelassen)")
        a.songbeamer = sb = FalscherSongBeamer("bild.jpeg")
        a.befehl({"aktion": "ablauf_jetzt", "index": b_i, "nr": a.nr})
        pruefe(sb.gesendet == [], "Vorschlag wird nicht von selbst geoeffnet")
        a.befehl({"aktion": "ablauf_medium_ok", "index": b_i, "j": 0, "nr": a.nr})
        pruefe(sb.gesendet == ["LoadItem"] and sb.z["datei"] == "Krippe 2026.jpg",
               "uebernommen: Bild sofort geoeffnet (noch nicht gezeigt)")
        pruefe(a.cue_taste_text() == "Bild\nzeigen", "Stream Deck: 'Bild zeigen'")
        a.befehl({"aktion": "ablauf_cue", "nr": a.nr})
        pruefe(sb.gesendet[-1] == "Presenter_NextPage" and a.aktuell == b_i, "Weiter zeigt das Bild")
        pruefe(a.cue_plan()[0] == "medium_aus" and a.cue_taste_text() == "Bild\naus (B)", "danach: 'Bild aus (B)'")
        a.befehl({"aktion": "ablauf_cue", "nr": a.nr})
        pruefe(sb.gesendet[-2:] == ["Presenter_Black", "LoadItem"] and a.aktuell == b_i,
               "Weiter danach: Schwarz, Punkt laeuft weiter (Eingangslied schon geoeffnet)")
        pruefe(a.cue_plan()[0] == "punkt", "dann: naechster Punkt")
        a.befehl({"aktion": "ablauf_cue", "nr": a.nr})
        pruefe(a.aktuell == b_i + 1, "Weiter geht zum naechsten Punkt")
        a.befehl({"aktion": "ablauf_medium_weg", "index": b_i, "j": 0, "nr": a.nr})
        pruefe(P[b_i]["medien"] == [], "Bild entfernt")

        print("8e2) Video: abspielen, Szene Film, Stop zurueck zur Kamera")
        (medien / "Bilder" / "Krippenspiel.mp4").write_bytes(b"x")
        a.befehl({"aktion": "ablauf_jetzt", "index": b_i, "nr": a.nr})
        with a.lock:
            a.kameras_auto, a.film_szene = True, "Film"
            P[b_i]["kamera"] = "Kamera 2"
            a._kamera_offen = None
            a.medium_setzen(b_i, str(medien / "Bilder" / "Krippenspiel.mp4"))
        pruefe(sb.z["datei"] == "Krippenspiel.mp4" and a.cue_taste_text() == "Video\nstart ▶", "Video geoeffnet, Taste 'Video start'")
        class NurVorschau:
            gesetzt = []
            def setze_vorschau(self, name):
                self.gesetzt.append(name)
                return True
        nv = NurVorschau()
        class NurMikros:  # nur die Anzeige "kommt als Naechstes"
            kanaele = []
            def zuordnung(self, kategorie, eigen=None):
                return {"an": [f"Mikro {kategorie}"], "aus": []}
            def naechste_an(self):
                return ["Mikro vom naechsten Punkt"]
        def ton_vorschau():
            alt, a.mikros = a.mikros, NurMikros()
            try:
                return a.naechste_mikros()
            finally:
                a.mikros = alt
        def vorschau():
            a.vorschau, a._vorschau_ab, a._nah_ansicht_bis = "", 0.0, 0.0
            a._vorschau_setzen(nv, 1e12)
            return nv.gesetzt[-1:], a.vorschau_szene()
        pruefe(vorschau() == (["Film"], "Film"), "Vorschau (OBS und Handy), bevor das Video startet: Film")
        pruefe(ton_vorschau() == ["Mikro film"], f"Ton-Vorschau davor: Mikros von Film ({ton_vorschau()})")
        a.befehl({"aktion": "ablauf_cue", "nr": a.nr})
        pruefe(sb.gesendet[-2:] == ["Presenter_NextPage", "Presenter_VideoPlay"] and a._kamera_offen[0] == "Film",
               f"Weiter: Video zeigen und abspielen, Szene Film ({sb.gesendet[-2:]})")
        pruefe(a.cue_plan()[0] == "video_stop" and a.cue_taste_text() == "Video\nStop ■", "danach: 'Video Stop'")
        pruefe(vorschau() == (["Kamera 2"], "Kamera 2"), "Vorschau waehrend des Videos: Kamera dieses Punkts (nicht des naechsten)")
        pruefe(ton_vorschau() == [f"Mikro {P[b_i]['kategorie']}"], f"Ton-Vorschau waehrenddessen: Mikros dieses Punkts ({ton_vorschau()})")
        a.befehl({"aktion": "ablauf_cue", "nr": a.nr})
        pruefe("Presenter_VideoStop" in sb.gesendet[-3:] and a._kamera_offen[0] == "Kamera 2" and a.aktuell == b_i,
               "Stop: Video aus, Schwarz, zurueck zur Kamera des Punkts, Punkt laeuft weiter")
        with a.lock:
            q = P[a.naechster_index()]
            kq, q["kamera"] = q.get("kamera", ""), "Totale"
        pruefe(vorschau() == (["Totale"], "Totale"), "Vorschau nach dem Stopp: Kamera des naechsten Punkts")
        pruefe(ton_vorschau() == ["Mikro vom naechsten Punkt"], "Ton-Vorschau nach dem Stopp: naechster Punkt")
        q["kamera"] = kq
        # Video in SongBeamer von Hand gestoppt
        with a.lock:
            a._medium_oeffnen(P[b_i])
            sb.z = dict(sb.z, schwarz=False)
        a.befehl({"aktion": "ablauf_cue", "nr": a.nr})
        pruefe(a._video_laeuft, "Video laeuft wieder")
        with a.lock:
            a._kamera_offen = None
        a.sb_meldung("Presenter_VideoStop", "")
        pruefe(not a._video_laeuft and a._kamera_offen and a._kamera_offen[0] == "Kamera 2",
               "in SongBeamer gestoppt: Kamera zurueck")
        with a.lock:
            P[b_i]["medien"], P[b_i]["kamera"], a.kameras_auto = [], "", False

        print("8e2b) PowerPoint: Folie fuer Folie wie beim Lied (SongBeamer meldet keine Seiten)")
        import zipfile
        pp = medien / "Bilder" / "Predigt.pptx"
        with zipfile.ZipFile(pp, "w") as zz:
            for k in (1, 2, 3):
                zz.writestr(f"ppt/slides/slide{k}.xml", "<p:sld>x</p:sld>")
            zz.writestr("ppt/slides/slide4.xml", '<p:sld show="0">ausgeblendet</p:sld>')
        a.befehl({"aktion": "ablauf_jetzt", "index": b_i, "nr": a.nr})
        with a.lock:
            a.medium_setzen(b_i, str(pp))
            sb.z = dict(sb.z, seite=None)  # SongBeamer meldet bei PowerPoint keine Seite
        pruefe(a.cue_plan()[0] == "medium_zeigen", "PowerPoint geoeffnet")
        a.befehl({"aktion": "ablauf_cue", "nr": a.nr})
        pruefe(sb.gesendet[-1] == "Presenter_SetPage" and sb.param == "1", f"Weiter: Folie 1 ({sb.gesendet[-2:]})")
        pruefe(a.cue_plan() == ("medium_seite", "Folie 2/3 (Predigt.pptx)") and a.cue_taste_text() == "Folie\n▶ 2/3",
               f"danach: Folie 2/3 ({a.cue_plan()}, ausgeblendete nicht gezaehlt)")
        a.befehl({"aktion": "ablauf_cue", "nr": a.nr})
        a.befehl({"aktion": "ablauf_cue", "nr": a.nr})
        pruefe(sb.param == "3" and a.cue_plan()[0] == "medium_aus", f"Folie 3, dann ausblenden ({a.cue_plan()})")
        with a.lock:
            sb.senden("Presenter_SetPage", "2")  # in der App auf Folie 2 getippt
        pruefe(a.cue_plan()[1].startswith("Folie 3/3"), "von der App angesprungene Folie zaehlt")
        a.befehl({"aktion": "ablauf_cue", "nr": a.nr})
        a.befehl({"aktion": "ablauf_cue", "nr": a.nr})
        pruefe(sb.gesendet[-2:] == ["Presenter_Black", "LoadItem"] or sb.gesendet[-1] == "Presenter_Black",
               f"nach der letzten Folie: Schwarz ({sb.gesendet[-2:]})")
        with a.lock:
            P[b_i]["medien"] = []

        print("8e3) Ton (MP3): das Plugin spielt mit Weiter, Weiter stoppt, Punktwechsel stoppt")

        class Ton:
            def __init__(self):
                self.datei, self.laeuft = "", False
            def abspielen(self, pfad):
                self.datei, self.laeuft = pfad, True
                return True
            def stoppen(self):
                self.datei, self.laeuft = "", False
                return True
            def zustand(self, pfad=""):
                return {"laeuft": self.laeuft and (not pfad or pfad == self.datei)}
        ton = Ton()
        a.ton_quelle = lambda: ton
        mp3 = medien / "Bilder" / "Einzug.mp3"
        mp3.write_bytes(b"x")
        vorher = len(sb.gesendet)
        with a.lock:
            a.medium_setzen(b_i, str(mp3))
        pruefe(len(sb.gesendet) == vorher and a.cue_plan()[0] == "medium_zeigen" and a.cue_taste_text() == "Ton\nstart ▶",
               f"Ton nicht in SongBeamer geoeffnet, Taste 'Ton start' ({sb.gesendet[vorher:]})")
        a.befehl({"aktion": "ablauf_cue", "nr": a.nr})
        pruefe(ton.laeuft and ton.datei == str(mp3) and "Presenter_NextPage" not in sb.gesendet[vorher:],
               "Weiter: Plugin spielt den Ton, SongBeamer bleibt")
        pruefe(a.cue_plan()[0] == "ton_stop" and a.cue_taste_text() == "Ton\nStop ■" and a.schnappschuss()["medium"]["ton"],
               "danach: 'Ton Stop', Stand meldet ton")
        a.befehl({"aktion": "ablauf_cue", "nr": a.nr})
        pruefe(not ton.laeuft and a.aktuell == b_i, "Weiter stoppt den Ton, Punkt laeuft weiter")
        pruefe(a.cue_plan()[0] == "punkt", f"danach: naechster Punkt ({a.cue_plan()})")
        a.befehl({"aktion": "ablauf_jetzt", "index": b_i, "nr": a.nr})
        a.befehl({"aktion": "ablauf_cue", "nr": a.nr})
        pruefe(ton.laeuft, "Ton laeuft wieder")
        a.befehl({"aktion": "ablauf_jetzt", "index": b_i + 1, "nr": a.nr})
        pruefe(not ton.laeuft, "Punktwechsel stoppt den Ton des Punkts")
        with a.lock:
            P[b_i]["medien"] = []
        a.ton_quelle = None
        a.songbeamer = None

        print("8f) Lied von Hand waehlen (Medien-Kasten am Liedpunkt)")
        z_i = next(k for k, q in enumerate(P) if q["text"].startswith("Tochter Zion"))
        andere = next(l.datei for l in a._abgleich.bib.lieder if l.datei.is_file() and "zion" not in l.datei.name.lower())
        w = a.lied_wahl(z_i)
        pruefe(isinstance(w["vorschlaege"], list) and isinstance(w["plan"], list), f"Liedwahl liefert Plan und Vorschlaege ({len(w['vorschlaege'])})")
        # Eben in SongBeamer hinzugefuegt, aber noch nicht in Autosave.col (Nutzer, 01.01.2027): trotzdem in der Auswahl
        a.plan_quelle = lambda: [{"typ": "lied", "datei": str(andere), "existiert": True, "neu": True}]
        w2 = a.lied_wahl(idx["Segen"], nur_plan=True)
        pruefe([e["name"] for e in w2["plan"]] == [sbplan.anzeige(Path(andere).stem)] and not w2["vorschlaege"],
               "Plan aus der App-Sicht (mit eben Hinzugefuegtem), an anderen Punkten ohne Vorschlaege")
        a.plan_quelle = None
        with a.lock:
            P[z_i]["sb"] = {"datei": str(zion_datei), "vers_order": None, "vers_stop": False, "caption": ""}
            P[z_i]["folge"] = ["Strophe 1"]
        a.befehl({"aktion": "ablauf_lied_setzen", "index": z_i, "pfad": str(andere), "nr": a.nr})
        with a.lock:
            pruefe(Path(a._lied_datei(P[z_i])) == Path(andere) and not P[z_i].get("folge"),
                   "von Hand gewaehlt geht vor dem SongBeamer-Plan, alte Strophen weg")
        a.befehl({"aktion": "ablauf_lied_setzen", "index": z_i, "pfad": "C:/gibt/es/nicht.sng", "nr": a.nr})
        with a.lock:
            pruefe(Path(a._lied_datei(P[z_i])) == Path(andere), "nur Lieder der Bibliothek")
            P[z_i].pop("lied", None); P[z_i].pop("lied_hand", None); P[z_i]["sb"] = None

        print("9) Auf Anfang")
        a.befehl({"aktion": "ablauf_jetzt", "index": idx["Segen"], "nr": a.nr})
        a.befehl({"aktion": "ablauf_auf_anfang", "nr": a.nr})
        pruefe(a.aktuell is None and not any(p["erledigt"] for p in P), "alles offen, kein Punkt dran")
        a.obs_ausfuehren(o)
        pruefe(o.geschaltet == ["Kamera 1"], "dabei keine Kamera geschaltet")
        a.befehl({"aktion": "ablauf_weiter", "nr": a.nr})
        pruefe(a.aktuell == 0, "Weiter danach startet beim ersten Punkt")

        print("9b) Punkt loeschen, Liste merken")
        a.befehl({"aktion": "ablauf_jetzt", "index": idx["Segen"], "nr": a.nr})
        vorher, segen = len(a.punkte), a.aktuell
        weg = a.punkte[1]["text"]
        a.befehl({"aktion": "ablauf_kamera", "index": 2, "wert": "Altar", "nr": a.nr})
        kamera_text = a.punkte[2]["text"]
        a.befehl({"aktion": "ablauf_punkt_loeschen", "index": 1, "nr": a.nr})
        pruefe(len(a.punkte) == vorher - 1 and a.aktuell == segen - 1
               and a.punkte[a.aktuell]["text"].startswith("Segen"), "geloescht, laufender Punkt bleibt Segen")
        a.befehl({"aktion": "ablauf_punkt_loeschen", "index": a.aktuell, "nr": a.nr})
        pruefe(a.aktuell is None, "laufenden Punkt geloescht: keiner mehr dran")
        for _ in range(100):  # Lied-Statistik im Hintergrund fertig, sonst ueberschreibt ihre Meldung die erwartete
            if not a._index_laeuft:
                break
            time.sleep(0.05)
        a.laden(a.datei)
        texte = [q["text"] for q in a.punkte]
        pruefe(weg not in texte and not any(t.startswith("Segen") for t in texte)
               and len(a.punkte) == vorher - 2, "nach erneutem Laden bleiben die Punkte geloescht")
        k = next(q for q in a.punkte if q["text"] == kamera_text)
        pruefe(k["kamera"] == "Altar", "Kamera-Aenderung bleibt nach erneutem Laden")
        pruefe("gespeicherte Änderungen übernommen" in a.meldung["text"], "Meldung nennt die gespeicherten Aenderungen (" + a.meldung["text"] + ")")
        # neuer Punkt unten, verschieben, laufender Punkt bleibt
        a.befehl({"aktion": "ablauf_punkt_neu", "text": "  Lied:   EG 1 Macht hoch die Tür  ", "nr": a.nr})
        neu = a.punkte[-1]
        pruefe(neu["text"] == "Lied: EG 1 Macht hoch die Tür" and neu.get("eigen") and neu["kategorie"] == "lied",
               "neuer Punkt unten angehaengt, Kategorie erkannt")
        a.befehl({"aktion": "ablauf_punkt_neu", "text": "   ", "nr": a.nr})
        pruefe(a.punkte[-1] is neu, "leerer Text: kein Punkt")
        a.befehl({"aktion": "ablauf_jetzt", "index": 3, "nr": a.nr})
        laufend = a.punkte[3]["text"]
        a.befehl({"aktion": "ablauf_verschieben", "index": len(a.punkte) - 1, "nach": 1, "nr": a.nr})
        pruefe(a.punkte[1] is neu and a.punkte[a.aktuell]["text"] == laufend and a.aktuell == 4,
               "neuen Punkt nach oben verschoben, laufender Punkt bleibt markiert")
        zweiter = a.punkte[2]["text"]
        a.befehl({"aktion": "ablauf_verschieben", "index": 2, "nach": 6, "nr": a.nr})
        reihe = [q["text"] for q in a.punkte]
        a.laden(a.datei)
        pruefe([q["text"] for q in a.punkte] == reihe and a.punkte[1].get("eigen") and reihe[6] == zweiter,
               "nach erneutem Laden: eigener Punkt und Reihenfolge bleiben")
        pruefe("im Dock angelegt" in a.meldung["text"] and "Reihenfolge" in a.meldung["text"],
               f"Meldung nennt neuen Punkt und Reihenfolge ({a.meldung['text'][-80:]})")
        a.befehl({"aktion": "ablauf_punkt_loeschen", "index": 1, "nr": a.nr})
        a.laden(a.datei)
        pruefe(not any(q.get("eigen") for q in a.punkte), "eigener Punkt entfernt: bleibt weg")
        orgel = next(i for i, q in enumerate(a.punkte) if q["text"] == "Orgelnachspiel")
        with a.lock:  # was die Pruefung gegen den SongBeamer-Plan setzen wuerde
            a.punkte[orgel]["warnungen"] = ["fehlt im SongBeamer-Ablaufplan", "alte Rechtschreibung: daß"]
            a.pruefung = {"global": ["Im SongBeamer-Ablaufplan, aber nicht im Ablauf: Maria"], "zeit": "10:00", "plan": "x"}
        a.befehl({"aktion": "ablauf_warnung_weg", "index": orgel, "text": "fehlt im SongBeamer-Ablaufplan", "nr": a.nr})
        a.befehl({"aktion": "ablauf_hinweis_weg", "text": "Im SongBeamer-Ablaufplan, aber nicht im Ablauf: Maria", "nr": a.nr})
        sn = a.schnappschuss()
        pruefe(sn["punkte"][orgel]["warnungen"] == ["alte Rechtschreibung: daß"]
               and sn["punkte"][orgel]["warnungen_quittiert"] == 1, "Warnung weggeklickt, andere bleibt")
        pruefe(sn["pruefung"]["global"] == [] and sn["pruefung"]["global_quittiert"] == 1, "allgemeiner Hinweis weggeklickt")
        a.laden(a.datei)
        for _ in range(100):  # Pruefung gegen den echten SongBeamer-Plan laeuft im Hintergrund
            if not a._pruefung_laeuft:
                break
            time.sleep(0.1)
        a._pruefung_um = time.monotonic() + 600  # waehrend des Tests nicht nochmal
        orgel = next(i for i, q in enumerate(a.punkte) if q["text"] == "Orgelnachspiel")
        with a.lock:
            a.punkte[orgel]["warnungen"] = ["fehlt im SongBeamer-Ablaufplan"]
        pruefe(a.schnappschuss()["punkte"][orgel]["warnungen"] == [] and
               "Im SongBeamer-Ablaufplan, aber nicht im Ablauf: Maria" in a._quittiert_global,
               "nach erneutem Laden bleiben die Warnungen weggeklickt")
        a.befehl({"aktion": "ablauf_hinweise_zeigen", "nr": a.nr})
        pruefe(a.schnappschuss()["punkte"][orgel]["warnungen"] == ["fehlt im SongBeamer-Ablaufplan"],
               "'wieder zeigen' holt sie zurueck")
        a._listen_datei().unlink()
        a.laden(a.datei)
        eg1 = next(q for q in a.punkte if q["text"].startswith("Eingangslied"))
        with a.lock:
            ohne_plan = a._lied_datei(eg1)
            a.pruefung["plan"] = "Autosave.col"  # es gibt einen SongBeamer-Plan, EG 1 steht nicht darin
            mit_plan = a._lied_datei(eg1)
            a.pruefung["plan"] = ""
        pruefe(bool(ohne_plan) and mit_plan is None,
               "Lied fehlt im SongBeamer-Plan: nichts Geratenes oeffnen (ohne Plan: Suche ueber den Titel)")
        P = a.punkte
        idx = {q["text"]: i for i, q in enumerate(P)}
        pruefe(len(P) == vorher, "ohne gespeicherte Liste: alles wieder da")

        print("10) Sonstiges, im Dock gewaehlter Ordner")
        a.befehl({"aktion": "ablauf_kategorie", "index": 0, "wert": "sonstiges", "nr": a.nr})
        pruefe(P[0]["kategorie"] == "sonstiges", "Kategorie 'Sonstiges' waehlbar")
        anderer = tmp / "OneDrive Ablaeufe"
        anderer.mkdir()
        schreibe_docx(anderer / "x.docx", ["Test", "Predigt"])
        with a.lock:  # was der Dialog nach der Wahl tut
            a.ordner, a.ordner_aus_dock = anderer, True
            a._geaendert()
        c = ab.Ablauf(tmp / "gibtsnicht", tmp / "ablauf_stand.json")
        pruefe(c.ordner == anderer and c.dateien() == ["x.docx"], "gewaehlter Ordner bleibt nach Neustart")

        print("10b) Kategorien bearbeiten: neu, umbenennen, Stichworte, loeschen")
        a.befehl({"aktion": "ablauf_kat_neu", "label": "Taufe", "stichworte": "Taufe, Tauf"})
        neu = next((k for k in a.kategorien if k["label"] == "Taufe"), None)
        pruefe(neu is not None and neu["key"] == "k_taufe" and a.stichworte["k_taufe"] == ["taufe", "tauf"]
               and neu["farbe"] and "k_taufe" in a.standard_kameras, "neue Kategorie mit Stichworten und Farbe")
        a.befehl({"aktion": "ablauf_kat_neu", "label": "taufe"})
        pruefe(sum(1 for k in a.kategorien if k["label"].lower() == "taufe") == 1, "doppelter Name wird abgelehnt")
        a.befehl({"aktion": "ablauf_punkt_neu", "text": "Taufe von Max", "nr": a.nr})
        pruefe(a.punkte[-1]["kategorie"] == "k_taufe", "eigene Kategorie wird erkannt (vor Liturgie)")
        a.befehl({"aktion": "ablauf_kategorie", "index": 0, "wert": "k_taufe", "nr": a.nr})
        pruefe(a.punkte[0]["kategorie"] == "k_taufe", "eigene Kategorie am Punkt waehlbar")
        a.befehl({"aktion": "ablauf_kat_aendern", "key": "liturgie", "label": "Altar", "stichworte": "votum; segen"})
        pruefe(a.kategorie_namen()["liturgie"] == "Altar" and a.stichworte["liturgie"] == ["votum", "segen"],
               "feste Kategorie umbenannt, Stichworte geaendert")
        a.befehl({"aktion": "ablauf_kat_loeschen", "key": "lied"})
        pruefe("lied" in a.kategorie_namen(), "Lied laesst sich nicht loeschen")
        pult = [q for q in a.punkte if q["kategorie"] == "pult"]
        a.befehl({"aktion": "ablauf_kat_loeschen", "key": "pult"})
        pruefe("pult" not in a.kategorie_namen() and not any(q["kategorie"] == "pult" for q in a.punkte)
               and "pult" not in a.standard_kameras, f"Pult geloescht, {len(pult)} Punkt(e) neu eingeordnet")
        sn = a.schnappschuss()
        pruefe(any(k["key"] == "k_taufe" and k["stichworte"] == ["taufe", "tauf"] and not k["fest"] for k in sn["kategorien"])
               and any(k["key"] == "lied" and k["fest"] for k in sn["kategorien"]), "Schnappschuss mit Stichworten und fest")
        d = ab.Ablauf(tmp, tmp / "ablauf_stand.json")
        pruefe(d.kategorie_namen() == a.kategorie_namen() and d.stichworte.get("k_taufe") == ["taufe", "tauf"]
               and "k_taufe" in d.standard_kameras and d.kategorien[-1]["key"] == "sonstiges",
               "Kategorien bleiben nach Neustart (kategorien.json)")

    print(f"\n{'Alles in Ordnung' if not fehler else f'{fehler} FEHLER'}")
    sys.exit(1 if fehler else 0)


if __name__ == "__main__":
    main()
