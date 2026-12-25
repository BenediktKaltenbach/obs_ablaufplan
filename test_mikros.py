"""Test der Mikro-Logik (mikros.py) mit einem nachgebauten Pult - ohne echtes 01V96.
Aufruf: .venv\\Scripts\\python.exe test_mikros.py"""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
from pathlib import Path

import mischpult
from ablauf import KATEGORIEN
from mikros import Mikros

fehler = 0


def pruefe(bedingung: bool, text: str) -> None:
    global fehler
    print(("  ok    " if bedingung else "  FEHLER ") + text)
    fehler += not bedingung


class FalschesPult:
    def __init__(self):
        self.beobachter = []
        self.zustand: dict[str, bool] = {}
        self.geschaltet: list[tuple[str, bool]] = []
        self.abgefragt: list[str] = []
        self.ein_name = "Yamaha 01V96-1"
        self.naechste_taste: str | None = None
        self.diagnose = None
        self.empfangen = 0
        self.aus = True
        self.werte: dict[str, int] = {}  # Fader u. ae.
        self.da = True  # False = USB-Kabel gezogen
        self.gelernt_als: list[str] = []

    def verbinden(self):
        if not self.da:
            self.diagnose = ("kein_midi", "")
            return False
        self.diagnose = None
        return True

    def noch_da(self):
        return self.da

    def getrennt(self):
        self.diagnose = ("getrennt", "10:23")

    def wert(self, k):
        return self.werte.get(k)

    def melde(self, k, w):  # beliebige Meldung vom Pult (User-Taste, Szene, Fader)
        self.empfangen += 1
        self.werte[k] = w
        for b in self.beobachter:
            b(k, w, b"")

    def schliessen(self):
        pass

    def schalten(self, k, an):
        self.geschaltet.append((k, an))
        self.zustand[k] = an
        return True

    def fader_setzen(self, k, anteil):
        self.fader_gesetzt = getattr(self, "fader_gesetzt", []) + [(k, anteil)]
        self.werte[k] = round(anteil * 127)
        return True

    def abfragen(self, k):
        self.abgefragt.append(k)
        return True

    def ist_an(self, k):
        return self.zustand.get(k)

    def lernen(self, warten_s, art="schalter"):
        time.sleep(0.2)
        self.gelernt_als.append(art)
        return self.naechste_taste

    def taste(self, k, an):  # jemand drueckt am Pult
        self.zustand[k] = an
        for b in self.beobachter:
            b(k, 127 if an else 0, b"")


def warte(bedingung, s=3.0):
    ende = time.monotonic() + s
    while time.monotonic() < ende:
        if bedingung():
            return True
        time.sleep(0.05)
    return False


def main() -> None:
    print("1) MIDI-Meldungen erkennen")
    pruefe(mischpult.meldung_schluessel(bytes([0xB0, 68, 127])) == ("cc:1:68", 127), "Control Change Kanal 1, CC 68")
    sx = bytes.fromhex("F0 43 10 3E 7F 01 1A 00 05 00 00 00 01 F7")
    k = mischpult.meldung_schluessel(sx)
    pruefe(k is not None and k[1] == 1 and k[0].startswith("sx:43103e7f011a0005"), f"Yamaha Parameter Change -> {k}")
    pruefe(mischpult.meldung_schluessel(bytes([0xF8])) is None, "Clock wird ignoriert")

    with tempfile.TemporaryDirectory() as tmp:
        datei = Path(tmp) / "mischpult.json"
        pult = FalschesPult()
        m = Mikros(datei, pult, KATEGORIEN)
        m.aus_verzoegerung_s = 0.6
        m.start()
        pruefe(warte(lambda: m.verbunden), "verbindet mit dem Pult")

        print("2) Aliase pflegen")
        m.befehl({"aktion": "mikro_kanal_neu", "name": "Kanzel", "kanal": "17"})
        m.befehl({"aktion": "mikro_kanal_neu", "name": "Chor", "kanal": "5"})
        m.befehl({"aktion": "mikro_kanal_neu", "name": "Altar", "kanal": "18"})
        m.befehl({"aktion": "mikro_kanal_neu", "name": "Kanzel", "kanal": "3"})
        pruefe([k["name"] for k in m.kanaele] == ["Kanzel", "Chor", "Altar"], "drei Aliase, doppelter Name abgelehnt")
        pruefe(m.meldung and m.meldung["fehler"], "Meldung bei doppeltem Namen")

        print("3) Lernen")
        pult.naechste_taste = "cc:1:68"
        m.befehl({"aktion": "mikro_lernen", "name": "Kanzel"})
        pruefe(m.schnappschuss()["lernen"] == "Kanzel", "Dock zeigt: ON-Taste druecken")
        pruefe(warte(lambda: m._kanal("Kanzel")["midi"] == "cc:1:68"), "Kanzel gelernt")
        for name, taste in (("Chor", "cc:1:69"), ("Altar", "cc:1:70")):
            pult.naechste_taste = taste
            m.befehl({"aktion": "mikro_lernen", "name": name})
            warte(lambda: m._kanal(name)["midi"] == taste)
        pult.naechste_taste = "cc:1:68"  # Kanzel-Taste nochmal fuer Altar
        m.befehl({"aktion": "mikro_lernen", "name": "Altar"})
        pruefe(warte(lambda: m._kanal("Altar")["midi"] == "cc:1:68") and m._kanal("Kanzel")["midi"] == "",
               "eine Taste gehoert nur zu einem Alias")
        pult.naechste_taste = "cc:1:70"
        m.befehl({"aktion": "mikro_lernen", "name": "Altar"})
        warte(lambda: m._kanal("Altar")["midi"] == "cc:1:70")
        pult.naechste_taste = "cc:1:68"
        m.befehl({"aktion": "mikro_lernen", "name": "Kanzel"})
        warte(lambda: m._kanal("Kanzel")["midi"] == "cc:1:68")
        pult.naechste_taste = None
        m.befehl({"aktion": "mikro_lernen", "name": "Chor"})
        pruefe(warte(lambda: m._lernen is None) and m.meldung["fehler"] and m._kanal("Chor")["midi"] == "cc:1:69",
               "keine Taste gedrueckt: Meldung, Gelerntes bleibt")

        print("4) Zuordnung je Kategorie")
        for kat, name, wert in (("predigt", "Kanzel", "an"), ("predigt", "Chor", "aus"),
                                ("lied", "Kanzel", "aus"), ("lied", "Chor", "an"), ("liturgie", "Altar", "an")):
            m.befehl({"aktion": "mikro_zuordnung", "kategorie": kat, "name": name, "wert": wert})
        m.befehl({"aktion": "mikro_zuordnung", "kategorie": "gibtsnicht", "name": "Chor", "wert": "an"})
        pruefe(m.kategorien["predigt"] == {"an": ["Kanzel"], "aus": ["Chor"]} and "gibtsnicht" not in m.kategorien,
               "Predigt: Kanzel an, Chor aus; unbekannte Kategorie abgelehnt")
        m.befehl({"aktion": "mikro_kanal_aendern", "alt": "Kanzel", "name": "Kanzelmikro"})
        pruefe(m.kategorien["predigt"]["an"] == ["Kanzelmikro"] and m.kategorien["lied"]["aus"] == ["Kanzelmikro"],
               "Umbenennen gilt auch in den Kategorien")
        m.befehl({"aktion": "mikro_kanal_aendern", "alt": "Kanzelmikro", "name": "Kanzel"})

        print("5) Von Hand: nur warnen")
        pult.zustand.update({"cc:1:68": False, "cc:1:69": True})
        m.punkt("predigt", "Predigt")
        time.sleep(0.8)
        pruefe(pult.geschaltet == [], "nichts geschaltet")
        w = m.warnungen()
        pruefe(w == ["Kanzel ist aus – sollte an sein", "Chor ist an – sollte aus sein"], f"Warnungen: {w}")
        pult.taste("cc:1:68", True)
        pult.taste("cc:1:69", False)
        pruefe(m.warnungen() == [], "nach Druecken am Pult: keine Warnung")
        m.punkt("pult", "Lesung")
        pruefe(m.warnungen() == [], "Kategorie ohne Zuordnung: keine Warnung")

        print("6) Automatisch: an sofort, aus verzoegert")
        m.befehl({"aktion": "mikro_auto", "wert": True})
        pult.geschaltet.clear()
        m.punkt("lied", "Lied")  # Chor an, Kanzel aus
        pruefe(warte(lambda: ("cc:1:69", True) in pult.geschaltet, 0.5), "Chor sofort an")
        pruefe(("cc:1:68", False) not in pult.geschaltet, "Kanzel noch nicht aus")
        pruefe(m.schnappschuss()["ausstehend"][0]["name"] == "Kanzel", "Dock zeigt: Kanzel geht gleich aus")
        pruefe(m.warnungen() == [], "keine Warnung, solange das Ausschalten ansteht")
        pruefe(warte(lambda: ("cc:1:68", False) in pult.geschaltet, 2), "Kanzel nach der Verzoegerung aus")

        pult.geschaltet.clear()
        m.punkt("predigt", "Predigt")  # Kanzel an, Chor aus (verzoegert)
        time.sleep(0.2)
        m.punkt("lied", "Predigtlied")  # schnell weiter: Chor soll an bleiben
        time.sleep(1.0)
        pruefe(("cc:1:69", False) not in pult.geschaltet,
               f"schneller Wechsel: Chor wird nicht ausgeschaltet ({pult.geschaltet})")

        print("6b) Lied mit H beendet: Mikros des naechsten Punkts schon an")
        m.punkt("lied", "Lied", "predigt")
        pruefe(m.naechste_an() == ["Kanzel"], f"App zeigt gestrichelt: Kanzel kommt als Naechstes ({m.naechste_an()})")
        time.sleep(0.8)
        pult.geschaltet.clear()
        m.punkt("lied", "Lied", "predigt", vorab=True)  # H am Liedende
        pruefe(warte(lambda: ("cc:1:68", True) in pult.geschaltet, 0.5), "Kanzel (naechster Punkt) bei H sofort an")
        time.sleep(0.8)
        pruefe(("cc:1:69", False) not in pult.geschaltet and m.soll()["Chor"],
               f"Chor (Lied) bleibt an bis zum Punktwechsel ({pult.geschaltet})")
        m.punkt("lied", "Lied", "predigt")  # doch noch eine Folie nach H
        pruefe(warte(lambda: ("cc:1:68", False) in pult.geschaltet, 2), "danach wieder eine Folie: Kanzel wieder aus")
        m.punkt("lied", "Lied", "predigt", vorab=True)
        warte(lambda: pult.zustand.get("cc:1:68") is True, 1)
        pult.geschaltet.clear()
        m.punkt("predigt", "Predigt", None)  # B: naechster Punkt
        time.sleep(0.3)
        pruefe(("cc:1:68", True) not in pult.geschaltet and pult.zustand.get("cc:1:68") is True,
               "Punktwechsel: Kanzel ist schon an, nichts doppelt")
        pruefe(warte(lambda: ("cc:1:69", False) in pult.geschaltet, 2), "Chor nach dem Lied aus")

        m.punkt(None)
        pruefe(m.soll() == {} and m.warnungen() == [], "kein Punkt dran: nichts verlangt")

        print("7) Speichern und Laden")
        m.befehl({"aktion": "mikro_verzoegerung", "wert": 4})
        m2 = Mikros(datei, None, KATEGORIEN)
        pruefe([k["name"] for k in m2.kanaele] == ["Kanzel", "Chor", "Altar"] and m2.automatisch
               and m2.aus_verzoegerung_s == 4 and m2.kategorien["liturgie"]["an"] == ["Altar"]
               and m2._kanal("Chor")["midi"] == "cc:1:69", "alles aus mischpult.json wieder da")
        m.befehl({"aktion": "mikro_kanal_loeschen", "name": "Chor"})
        pruefe(all("Chor" not in z["an"] + z["aus"] for z in m.kategorien.values()), "Loeschen entfernt auch die Zuordnung")
        m.schliessen()

        print("8) Ablauf meldet Punktwechsel")
        import ablauf as ab
        a = ab.Ablauf(Path(tmp), Path(tmp) / "stand.json", {})
        gemeldet = []

        class Zeuge:
            def punkt(self, k, t="", naechste=None, **_):
                gemeldet.append(k)

            def schnappschuss(self):
                return {}

            def befehl(self, b):
                gemeldet.append(b["aktion"])

        a.mikros = Zeuge()
        a.punkte = [{"text": "Predigt", "kategorie": "predigt", "kamera": "", "erledigt": False, "titel": []},
                    {"text": "Lied", "kategorie": "lied", "kamera": "", "erledigt": False, "titel": []}]
        with a.lock:
            a._setze_aktuell(0, "Test")
            a._geaendert(speichern=False)
            a._geaendert(speichern=False)
            a._setze_aktuell(1, "Test")
            a._geaendert(speichern=False)
        a.befehl({"aktion": "mikro_auto", "wert": True})
        pruefe(gemeldet == ["predigt", "lied", "mikro_auto"], f"Ablauf meldet je Wechsel einmal ({gemeldet})")

        # --- Stand 21.12.2026: Tasten, Szene, Fader, Verbindung ---------------------------
        import mikros as mk
        mk.PRUEFEN_S, mk.NEU_VERBINDEN_NACH_TRENNUNG_S = 0.2, 0.3
        pult = FalschesPult()
        m = Mikros(Path(tmp) / "pult2.json", pult, KATEGORIEN)
        gedrueckt: list[str] = []
        m.bei_taste = gedrueckt.append
        m.start()
        warte(lambda: m.verbunden)
        m.befehl({"aktion": "mikro_kanal_neu", "name": "Kanzel", "kanal": "17"})
        pult.naechste_taste = "cc:1:68"
        m.befehl({"aktion": "mikro_lernen", "name": "Kanzel"})
        warte(lambda: m._kanal("Kanzel")["midi"] == "cc:1:68")

        print("9) Tasten am Pult (User-Tasten 7/8)")
        pruefe(m.hinweise() == [], "verbunden, Szene unbekannt: kein Hinweis oben")
        pult.naechste_taste = "cc:1:90"
        m.befehl({"aktion": "mikro_taste_lernen", "wert": "zurueck"})
        pruefe(m.schnappschuss()["lernen"] == "taste:zurueck", "Dock zeigt: Taste druecken")
        pruefe(warte(lambda: m.tasten["zurueck"] == "cc:1:90") and pult.gelernt_als[-1] == "taste",
               "Zurueck-Taste gelernt (Lernart 'taste')")
        pult.naechste_taste = "pc:1:50"  # eine User-Taste, die einen Program Change sendet
        m.befehl({"aktion": "mikro_taste_lernen", "wert": "weiter"})
        pruefe(warte(lambda: m.tasten["weiter"] == "pc:1:50"), "Weiter-Taste gelernt (Program Change)")
        pult.naechste_taste = "cc:1:68"  # die ON-Taste der Kanzel
        m.befehl({"aktion": "mikro_taste_lernen", "wert": "weiter"})
        pruefe(warte(lambda: m._lernen is None) and m.tasten["weiter"] == "pc:1:50" and m.meldung["fehler"],
               "ON-Taste eines Mikros wird nicht als Weiter-Taste genommen")
        pult.melde("cc:1:90", 127)
        pult.melde("cc:1:90", 0)    # Loslassen
        pult.melde("cc:1:90", 127)  # geprellt
        pruefe(gedrueckt == ["zurueck"], f"Druecken = einmal Zurueck, Loslassen/Prellen nicht ({gedrueckt})")
        time.sleep(0.5)
        pult.melde("pc:1:50", 127)
        pruefe(gedrueckt == ["zurueck", "weiter"] and m.szene_ist is None,
               "Weiter-Taste wirkt und gilt nicht als Szenenwechsel")
        pult.melde("cc:1:68", 127)
        pruefe(gedrueckt == ["zurueck", "weiter"], "ON-Taste loest keine Ablauf-Taste aus")
        m2 = Mikros(Path(tmp) / "pult2.json", None, KATEGORIEN)
        pruefe(m2.tasten == {"zurueck": "cc:1:90", "weiter": "pc:1:50"}, "Tasten werden gespeichert")

        print("10) Pult-Szene (Soll 02)")
        pruefe(mischpult.szene_aus_programm(1) == 2 and mischpult.szene_aus_programm(99) == 0
               and mischpult.szene_aus_programm(120) is None, "Program Change -> Szene (Werkseinstellung)")
        pult.melde("pc:1:1", 127)
        pruefe(m.szene_ist == 2 and m.hinweise() == [], "Szene 02: kein Hinweis")
        pult.melde("pc:1:4", 127)
        h = m.hinweise()
        pruefe(m.szene_ist == 5 and len(h) == 1 and "Szene 05 statt 02" in h[0]["text"] and not h[0]["rot"],
               f"Szene 05: gelber Hinweis ({h})")
        m.befehl({"aktion": "mikro_szene_soll", "wert": 5})
        pruefe(m.hinweise() == [] and Mikros(Path(tmp) / "pult2.json", None, KATEGORIEN).szene_soll == 5,
               "Soll-Szene im Dock aenderbar und gespeichert")
        m.befehl({"aktion": "mikro_szene_soll", "wert": 2})

        print("11) Fader ganz unten")
        pruefe(mischpult.fader_schluessel(["cc:1:35", "cc:1:3", "cc:1:35", "cc:1:3"]) == "cc:1:3",
               "Faderfahrt (grob/fein): der grobe CC wird gelernt")
        pult.naechste_taste = "cc:1:3"
        m.befehl({"aktion": "mikro_fader_lernen", "name": "Kanzel"})
        pruefe(warte(lambda: m._kanal("Kanzel")["fader"] == "cc:1:3") and pult.gelernt_als[-1] == "fader",
               "Kanzel-Fader gelernt")
        m.befehl({"aktion": "mikro_zuordnung", "kategorie": "predigt", "name": "Kanzel", "wert": "an"})
        m.punkt("predigt", "Predigt")
        pruefe(m.warnungen() == [], "Faderstellung unbekannt: keine Warnung")
        pult.melde("cc:1:3", 0)
        pult.zustand["cc:1:68"] = True
        pruefe(m.warnungen() == ["Kanzel: Fader fast ganz unten (0 %) – das Mikro ist kaum zu hören"], f"{m.warnungen()}")
        pult.melde("cc:1:3", 90)
        pruefe(m.warnungen() == [], "Fader hoch: keine Warnung")
        pult.melde("cc:1:3", 0)
        m.punkt("lied", "Lied", "predigt")
        pruefe(m.warnungen() == ["Als Nächstes Predigt: Kanzel-Fader steht fast ganz unten (0 %)"], f"vorab: {m.warnungen()}")
        m.punkt("lied", "Lied", "lied")
        pruefe(m.warnungen() == [], "naechster Punkt braucht die Kanzel nicht: keine Warnung")

        print("12) Verbindung weg und wieder da")
        pult.da = False
        pruefe(warte(lambda: not m.verbunden), "gezogenes Kabel wird bemerkt")
        h = m.hinweise()
        pruefe(len(h) == 1 and h[0]["rot"] and "USB-Kabel herausgezogen" in h[0]["text"], f"roter Hinweis oben: {h}")
        pruefe(m.szene_ist is None, "Szene nach der Trennung wieder unbekannt")
        pruefe("USB" in (m.schnappschuss()["diagnose"] or ""), "Dock nennt den Grund")
        pult.da = True
        pruefe(warte(lambda: m.verbunden, 3) and m.hinweise() == [] and "wieder verbunden" in m.meldung["text"],
               "verbindet sich selbst wieder")
        m.schliessen()

        leer = Mikros(Path(tmp) / "leer.json", FalschesPult(), KATEGORIEN)
        leer.pult.da = False
        leer.pult.verbinden()
        pruefe(leer.hinweise() == [], "Rechner ohne eingerichtetes Pult (Laptop): kein roter Hinweis oben")
        for art, info in (("belegt", "Yamaha 01V96-1"), ("kein_midi", ""), ("treiber", "Yamaha USB-MIDI")):
            pruefe(len(mischpult.diagnose_text(art, info)) > 30, f"Klartext '{art}': {mischpult.diagnose_text(art, info)[:60]} …")
        echt = mischpult.Mischpult()
        ok = echt.verbinden()
        print(f"        (dieser Rechner: {'verbunden' if ok else mischpult.diagnose_text(*echt.diagnose)})")
        if ok:
            echt.schliessen()

        print("13) Ablauf: Pult-Taste wirkt wie der OBS-Hotkey")
        a = ab.Ablauf(Path(tmp), Path(tmp) / "stand2.json", {})
        a.punkte = [{"text": "Lesung", "kategorie": "pult", "kamera": "", "erledigt": False, "titel": []},
                    {"text": "Predigt", "kategorie": "predigt", "kamera": "", "erledigt": False, "titel": []}]
        with a.lock:
            a._setze_aktuell(1, "Test")
        threading.Thread(target=a.taste, args=("zurueck",)).start()
        time.sleep(0.1)
        a.hotkeys_pruefen()
        pruefe(a.aktuell == 0, "Zurueck-Taste: einen Punkt zurueck")
        gemeldet.clear()
        a.mikros = Zeuge()
        a.mikros.punkt = lambda k, t="", naechste=None, **_: gemeldet.append((k, naechste))
        with a.lock:
            a._geaendert(speichern=False)
        pruefe(gemeldet == [("pult", "predigt")], f"Mikros erfahren auch den naechsten Punkt ({gemeldet})")
        vorab_gemeldet = []
        a.mikros.punkt = lambda k, t="", naechste=None, vorab=False, **_: vorab_gemeldet.append((k, naechste, vorab))
        with a.lock:
            a.punkte.insert(1, {"text": "Lied: Tochter Zion", "kategorie": "lied", "kamera": "", "erledigt": False,
                                "titel": [], "sb": {"datei": "C:/Lieder/Tochter Zion.sng"}})
            a._setze_aktuell(1, "Test")
            a._geaendert(speichern=False)
            a._abgeblendet = "tochter zion.sng"  # H am Liedende (Weiter oder in SongBeamer)
            a._geaendert(speichern=False)
            a._abgeblendet = None  # danach doch noch eine Folie
            a._geaendert(speichern=False)
        pruefe([x[2] for x in vorab_gemeldet][-3:] == [False, True, False] and vorab_gemeldet[-2][1] == "predigt",
               f"Ablauf meldet 'vorab' nach H am Lied, nach einer neuen Folie nicht mehr ({vorab_gemeldet})")

        print("13b) Nur Godi: Mikros, die im Ablauf vorkommen")
        mg = Mikros(Path(tmp) / "godi.json", None, ab.MIKRO_KATEGORIEN)
        for name in ("Kanzel", "Chor", "Orgel", "Beamer"):
            mg.befehl({"aktion": "mikro_kanal_neu", "name": name})
        mg.befehl({"aktion": "mikro_zuordnung", "kategorie": "predigt", "name": "Kanzel", "wert": "an"})
        mg.befehl({"aktion": "mikro_zuordnung", "kategorie": "predigt", "name": "Chor", "wert": "aus"})
        mg.befehl({"aktion": "mikro_zuordnung", "kategorie": "lied", "name": "Chor", "wert": "an"})
        mg.befehl({"aktion": "mikro_zuordnung", "kategorie": "film", "name": "Beamer", "wert": "an"})
        ag = ab.Ablauf(Path(tmp), Path(tmp) / "stand_godi.json", {})
        ag.mikros = mg
        ag.punkte = [{"text": "Predigt", "kategorie": "predigt", "kamera": "", "erledigt": False, "titel": []},
                     {"text": "Musik", "kategorie": "pult", "kamera": "", "erledigt": False, "titel": [],
                      "mikros": {"an": ["Orgel"], "aus": []}}]
        pruefe(ag.relevante_mikros() == ["Kanzel", "Orgel"], f"Predigt + eigenes Mikro am Punkt ({ag.relevante_mikros()})")
        (Path(tmp) / "Film.mp4").write_bytes(b"x")
        with ag.lock:
            ag.punkte[1]["medien"] = [{"datei": str(Path(tmp) / "Film.mp4"), "vorschlag": False}]
            ag.version += 1
        pruefe(ag.relevante_mikros() == ["Beamer", "Kanzel", "Orgel"], f"Video am Punkt: Mikros von Film dazu ({ag.relevante_mikros()})")

        # --- Stand 21.12.2026 abends: An-/Aus-Mikros, zurueckstellen, eigene Listen je Punkt ----------
        print("14) An-Mikros und Aus-Mikros, danach zurueck wie vorher")
        pult = FalschesPult()
        m = Mikros(Path(tmp) / "pult3.json", pult, KATEGORIEN)
        m.aus_verzoegerung_s = 0.3
        m.start()
        warte(lambda: m.verbunden)
        for name, taste in (("Kanzel", "cc:1:68"), ("Chor", "cc:1:69"), ("Orgel", "cc:1:71")):
            m.befehl({"aktion": "mikro_kanal_neu", "name": name})
            pult.naechste_taste = taste
            m.befehl({"aktion": "mikro_lernen", "name": name})
            warte(lambda: m._kanal(name)["midi"] == taste)
        for name, wert in (("Kanzel", "an"), ("Chor", "aus"), ("Orgel", "aus")):
            m.befehl({"aktion": "mikro_zuordnung", "kategorie": "predigt", "name": name, "wert": wert})
        m.befehl({"aktion": "mikro_zuordnung", "kategorie": "pult", "name": "Kanzel", "wert": "an"})
        m.befehl({"aktion": "mikro_auto", "wert": True})
        pult.zustand.update({"cc:1:68": False, "cc:1:69": True, "cc:1:71": False})  # Orgel ist schon aus
        pult.geschaltet.clear()
        m.punkt("predigt", "Predigt")
        pruefe(warte(lambda: ("cc:1:68", True) in pult.geschaltet, 0.5), "Kanzel (an-Mikro) sofort an")
        pruefe(warte(lambda: ("cc:1:69", False) in pult.geschaltet, 1.5), "Chor (aus-Mikro) nach der Verzoegerung aus")
        pruefe(not any(k == "cc:1:71" for k, _ in pult.geschaltet), "Orgel war schon aus: nicht geschaltet")
        pult.geschaltet.clear()
        m.punkt("lied", "Lied")  # Lied verlangt nichts: zurueck wie vor der Predigt
        pruefe(warte(lambda: ("cc:1:69", True) in pult.geschaltet, 0.5), "danach: Chor wieder an")
        pruefe(warte(lambda: ("cc:1:68", False) in pult.geschaltet, 1.5), "danach: Kanzel wieder aus")
        time.sleep(0.4)
        pruefe(not any(k == "cc:1:71" for k, _ in pult.geschaltet), "Orgel bleibt aus (war vorher aus)")

        pult.zustand["cc:1:68"] = True  # Kanzel war schon vor dem Punkt an
        pult.geschaltet.clear()
        m.punkt("predigt", "Predigt")
        time.sleep(0.5)
        m.punkt("lied", "Lied")
        time.sleep(0.6)
        pruefe(pult.zustand["cc:1:68"] is False, f"Kanzel war vorher schon an: geht danach trotzdem aus ({pult.geschaltet})")
        m.punkt("film", "Video")
        m.kategorien["film"] = {"an": ["Kanzel"], "aus": []}
        pult.zustand["cc:1:68"] = True
        m.punkt("film", "Video 2")
        time.sleep(0.2)
        m.punkt("lied", "Lied")
        time.sleep(0.6)
        pruefe(pult.zustand["cc:1:68"] is True, "Video: PC-Ton war vorher an und bleibt an")
        m.kategorien["film"] = {"an": [], "aus": []}

        pult.zustand["cc:1:68"] = False
        pult.geschaltet.clear()
        m.punkt("predigt", "Predigt")
        warte(lambda: ("cc:1:68", True) in pult.geschaltet, 0.5)
        m.punkt("pult", "Fürbitten")  # will auch die Kanzel: bleibt an; Chor wieder an
        time.sleep(0.6)
        pruefe(("cc:1:68", False) not in pult.geschaltet and ("cc:1:69", True) in pult.geschaltet,
               f"Folgepunkt will die Kanzel auch: bleibt an, Chor zurueck ({pult.geschaltet})")
        m.punkt("sonstiges", "Segen")
        pruefe(warte(lambda: ("cc:1:68", False) in pult.geschaltet, 1.5), "erst danach: Kanzel aus")

        pult.zustand["cc:1:68"] = False  # Punkte schnell nacheinander: Kanzel will gerade ausgehen, wird aber wieder gebraucht
        m.punkt("pult", "Begrüßung")
        warte(lambda: pult.zustand["cc:1:68"], 0.5)
        m.punkt("lied", "Lied")
        m.punkt("pult", "Gebet")
        time.sleep(0.5)
        pruefe(pult.zustand["cc:1:68"] is True, "schnell weiter: Kanzel bleibt für den neuen Punkt an")
        m.punkt("lied", "Lied")
        pruefe(warte(lambda: pult.zustand["cc:1:68"] is False, 1.5), "schnell weiter: danach geht sie trotzdem aus")

        print("15) Eigene Mikros am Punkt (wie die Kamera)")
        pult.geschaltet.clear()
        pult.zustand.update({"cc:1:68": False, "cc:1:69": True})
        m.punkt("predigt", "Predigt", eigen={"an": [], "aus": ["Chor"]})
        time.sleep(0.6)
        pruefe(("cc:1:69", False) in pult.geschaltet and not any(k == "cc:1:68" for k, _ in pult.geschaltet),
               f"Punkt ohne Kanzel: nur Chor aus ({pult.geschaltet})")
        pruefe(m.zuordnung("predigt") == {"an": ["Kanzel"], "aus": ["Chor", "Orgel"]}
               and m.zuordnung("predigt", {"an": ["Orgel"], "aus": []}) == {"an": ["Orgel"], "aus": []},
               "Standard der Kategorie vs. eigene Liste")
        m.punkt(None)
        pruefe(warte(lambda: ("cc:1:69", True) in pult.geschaltet, 0.5), "Ablauf vorbei: zurueck wie vorher")
        m.befehl({"aktion": "mikro_auto", "wert": False})

        a = ab.Ablauf(Path(tmp), Path(tmp) / "stand3.json", {})
        a.mikros = m
        a.datei = "test.txt"
        a.punkte = [{"text": "Predigt", "kategorie": "predigt", "kamera": "", "erledigt": False, "titel": []},
                    {"text": "Lied", "kategorie": "lied", "kamera": "", "erledigt": False, "titel": []}]
        s = a.schnappschuss()["punkte"][0]
        pruefe(s["mikros"] == {"an": ["Kanzel"], "aus": ["Chor", "Orgel"]} and not s["mikros_eigen"],
               "Dock zeigt am Punkt den Standard der Kategorie")
        a.befehl({"nr": a.nr, "aktion": "ablauf_mikro", "index": 0, "name": "Orgel", "wert": ""})  # x
        a.befehl({"nr": a.nr, "aktion": "ablauf_mikro", "index": 0, "name": "Orgel", "wert": "an"})  # + Orgel an
        a.befehl({"nr": a.nr, "aktion": "ablauf_mikro", "index": 1, "name": "Chor", "wert": "aus"})
        s = a.schnappschuss()["punkte"]
        pruefe(s[0]["mikros"] == {"an": ["Kanzel", "Orgel"], "aus": ["Chor"]} and s[0]["mikros_eigen"]
               and s[1]["mikros"] == {"an": [], "aus": ["Chor"]}, f"x und + am Punkt: {s[0]['mikros']}, {s[1]['mikros']}")
        pruefe(m.zuordnung("predigt") == {"an": ["Kanzel"], "aus": ["Chor", "Orgel"]}, "Standard bleibt unveraendert")
        a.befehl({"aktion": "mikro_kanal_aendern", "alt": "Orgel", "name": "Orgelmikro"})
        pruefe(a.punkte[0]["mikros"]["an"] == ["Kanzel", "Orgelmikro"], "Umbenennen gilt auch am Punkt")
        a.befehl({"aktion": "mikro_kanal_aendern", "alt": "Orgelmikro", "name": "Orgel"})
        gemerkt = json.loads((a.listen_ordner / "test.txt.json").read_text(encoding="utf-8"))
        pruefe({s: gemerkt["punkte"][0]["mikros"][s] for s in ("an", "aus")} == {"an": ["Kanzel", "Orgel"], "aus": ["Chor"]},
               "eigene Mikros werden in der Liste gemerkt")
        gemeldet.clear()
        m.punkt = lambda k, t="", naechste=None, vorab=False, **kw: gemeldet.append((k, kw))
        with a.lock:
            a._setze_aktuell(0, "Test")
            a._geaendert(speichern=False)
        pruefe(gemeldet and {k: {s: v[s] for s in ("an", "aus")} for k, v in gemeldet[-1][1].items()} == {"eigen": {"an": ["Kanzel", "Orgel"], "aus": ["Chor"]},
                                                "naechste_eigen": {"an": [], "aus": ["Chor"]}},
               f"Ablauf gibt die eigenen Listen weiter ({gemeldet[-1:]})")
        # Standard der Kategorie aendert sich spaeter: kommt auch an geaenderten Punkten an (22.12.2026)
        import ablauf as _ab
        vorher = {s: list(m.kategorien["predigt"][s]) for s in ("an", "aus")}
        a.befehl({"nr": a.nr, "aktion": "ablauf_mikro", "index": 0, "name": "Kanzel", "wert": ""})  # x
        m.kategorien["predigt"] = {"an": ["Kanzel"], "aus": ["Orgel"]}
        z = a.schnappschuss()["punkte"][0]["mikros"]
        pruefe(z == {"an": ["Orgel"], "aus": []}, f"am Punkt Geaendertes bleibt, aus der Kategorie Entferntes geht ({z})")
        m.kategorien["predigt"] = {"an": ["Kanzel", "Chor"], "aus": []}
        z = a.schnappschuss()["punkte"][0]["mikros"]
        pruefe(sorted(z["an"]) == ["Chor", "Orgel"], f"neues Mikro der Kategorie kommt am Punkt an ({z})")
        gelesen = _ab._mikro_listen(json.loads(json.dumps(a.punkte[0]["mikros"])))
        pruefe(m.zuordnung("predigt", gelesen) == z, "nach Speichern und Laden gleich")
        pruefe(m.zuordnung("predigt", {"an": [], "aus": []}) == {"an": [], "aus": []}, "alte Listen ohne basis gelten wie bisher")
        m.kategorien["predigt"] = vorher
        a.befehl({"nr": a.nr, "aktion": "ablauf_mikros_standard", "index": 0})
        pruefe(not a.schnappschuss()["punkte"][0]["mikros_eigen"], "↺: wieder Standard der Kategorie")
        del m.punkt

        print("16) Fader: normaler Stand, nahe -unendlich")
        pult.melde("cc:1:3", 100)
        pult.naechste_taste = "cc:1:3"
        m.befehl({"aktion": "mikro_fader_lernen", "name": "Kanzel"})
        pruefe(warte(lambda: m._kanal("Kanzel")["fader"] == "cc:1:3") and m._kanal("Kanzel")["fader_normal"] == 100,
               "beim Lernen gilt der Stand als normal")
        m.punkt("predigt", "Predigt")
        pult.melde("cc:1:3", 90)
        pruefe(m.fader_stand("Kanzel")["tief"] is False and not any("Fader" in w for w in m.warnungen()),
               "etwas unter normal: kein Hinweis")
        pult.melde("cc:1:3", 50)
        w = [w for w in m.warnungen() if "Fader" in w]
        pruefe(w == ["Kanzel: Fader deutlich unter dem normalen Stand (39 %, normal 79 %)"], f"deutlich darunter: {w}")
        pult.melde("cc:1:3", 12)
        w = [w for w in m.warnungen() if "Fader" in w]
        pruefe(len(w) == 1 and "fast ganz unten (9 %" in w[0], f"nahe -unendlich (unter 12 %): {w}")
        m.befehl({"aktion": "mikro_fader_normal", "name": "Kanzel"})
        pruefe(m._kanal("Kanzel")["fader_normal"] == 12, "„normal“-Knopf merkt den jetzigen Stand")
        m.schliessen()

        print("17) Dock-Befehle kommen über das Bedienfeld (HTTP) an")
        import socket
        import urllib.request
        import panel as pn
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        p = pn.starte_panel(port)
        m4 = Mikros(Path(tmp) / "pult4.json", FalschesPult(), KATEGORIEN)
        a4 = ab.Ablauf(Path(tmp), Path(tmp) / "stand4.json", {})
        a4.mikros = m4
        p.ablauf = a4

        def senden(b):
            r = urllib.request.Request(f"http://127.0.0.1:{port}/befehl", data=json.dumps(b).encode(),
                                       headers={"X-Liedfilter": "1", "Content-Type": "application/json"})
            urllib.request.urlopen(r, timeout=3).read()

        senden({"aktion": "mikro_kanal_neu", "name": "Kanzel", "kanal": "17"})
        pruefe([k["name"] for k in m4.kanaele] == ["Kanzel"], "„+ Hinzufügen“ im Dock legt das Mikro an (ohne Pult)")
        senden({"aktion": "mikro_zuordnung", "kategorie": "predigt", "name": "Kanzel", "wert": "an"})
        pruefe(m4.kategorien.get("predigt", {}).get("an") == ["Kanzel"], "Zuordnung je Kategorie über das Dock")
        p.server.shutdown()

        print("18) Film: feste Mikros, solange ein Video läuft (z. B. PC-Ton)")
        m5 = Mikros(Path(tmp) / "pult5.json", FalschesPult(), ab.MIKRO_KATEGORIEN)
        for n in ("Kanzel", "PC-Ton"):
            m5.befehl({"aktion": "mikro_kanal_neu", "name": n})
        m5.befehl({"aktion": "mikro_zuordnung", "kategorie": "film", "name": "PC-Ton", "wert": "an"})
        m5.befehl({"aktion": "mikro_zuordnung", "kategorie": "film", "name": "Kanzel", "wert": "aus"})
        m5.befehl({"aktion": "mikro_zuordnung", "kategorie": "pult", "name": "Kanzel", "wert": "an"})
        pruefe(m5.kategorien["film"] == {"an": ["PC-Ton"], "aus": ["Kanzel"]}, "„Film“ im Dock einstellbar")
        a5 = ab.Ablauf(Path(tmp), Path(tmp) / "stand5.json", {})
        a5.mikros = m5
        a5.punkte = [{"text": "Begrüßung mit Video", "kategorie": "pult", "kamera": "", "erledigt": False,
                      "titel": [], "medien": []}]
        a5.aktuell = 0
        with a5.lock:
            a5._mikros_melden()
        pruefe(m5.soll() == {"Kanzel": True}, f"vorher: Mikros des Punkts {m5.soll()}")
        with a5.lock:
            a5._video_laeuft = True
            a5._mikros_melden()
        pruefe(m5.soll() == {"PC-Ton": True, "Kanzel": False}, f"Video läuft: PC-Ton an, Kanzel aus {m5.soll()}")
        with a5.lock:
            a5._video_laeuft = False
            a5._mikros_melden()
        pruefe(m5.soll() == {"Kanzel": True}, "Video zu Ende: wieder die Mikros des Punkts")
        m5.schliessen()

        print("18b) Nach dem Punkt anlassen (Headset voreingestellt)")
        (Path(tmp) / "pult7.json").write_text(json.dumps({"kanaele": [
            {"name": "Headset", "midi": "cc:1:84"}, {"name": "Kanzel", "midi": "cc:1:82"}]}), encoding="utf-8")  # alte Datei
        pult7 = FalschesPult()
        m7 = Mikros(Path(tmp) / "pult7.json", pult7, ab.MIKRO_KATEGORIEN)
        pruefe([k["bleibt"] for k in m7.kanaele] == [True, False], "alte Datei: Headset bleibt an, andere gehen aus")
        m7.aus_verzoegerung_s, m7.automatisch = 0, True
        m7.kategorien = {"predigt": {"an": ["Headset", "Kanzel"], "aus": []}, "film": {"an": [], "aus": ["Headset"]},
                         "abendmahl": {"an": [], "aus": ["Headset"]}}
        m7.start()
        zu = lambda **soll: warte(lambda: all(pult7.zustand.get({"H": "cc:1:84", "K": "cc:1:82"}[n]) is w for n, w in soll.items()), 2)
        pult7.zustand.update({"cc:1:84": False, "cc:1:82": False})
        pruefe(warte(lambda: m7.verbunden, 2), "verbunden")
        m7.punkt("predigt", "Predigt")
        pruefe(zu(H=True, K=True), "Predigt: beide an")
        m7.punkt("lied", "Lied")
        pruefe(zu(K=False) and pult7.zustand["cc:1:84"], "danach: Kanzel aus, Headset bleibt an")
        m7.punkt("film", "Video")
        pruefe(zu(H=False), "Video will es aus haben: aus")
        m7.punkt("lied", "Lied")
        pruefe(zu(H=True), "Video zu Ende: wieder an")
        m7.punkt("predigt", "Predigt"); zu(H=True, K=True)
        m7.punkt("abendmahl", "Abendmahl")
        pruefe(zu(H=False, K=False), "naechster Punkt will es aus haben: aus")
        m7.punkt("predigt", "Predigt"); zu(H=True, K=True)
        pult7.taste("cc:1:84", False)  # am Pult von Hand aus
        m7.punkt("lied", "Lied"); zu(K=False); time.sleep(0.4)
        pruefe(pult7.zustand["cc:1:84"] is False, "von Hand ausgeschaltet: geht danach nicht von selbst wieder an")
        m7.punkt("predigt", "Predigt"); zu(H=True, K=True)
        m7.befehl({"aktion": "mikro_bleibt", "name": "Headset", "wert": False})
        m7.befehl({"aktion": "mikro_bleibt", "name": "Kanzel", "wert": True})
        m7.punkt("lied", "Lied")
        pruefe(zu(H=False) and pult7.zustand["cc:1:82"], "umgestellt waehrend des Punkts: gilt sofort")
        m7.schliessen()
        m8 = Mikros(Path(tmp) / "pult7.json", FalschesPult(), ab.MIKRO_KATEGORIEN)
        pruefe([k["bleibt"] for k in m8.kanaele] == [False, True], "Einstellung bleibt nach Neustart (auch Headset: ausschalten)")

        print("19) Video schaltet auch bei 'von Hand'; Fader <= 5 % geht auf 24 %")
        pult6 = FalschesPult()
        m6 = Mikros(Path(tmp) / "pult6.json", pult6, ab.MIKRO_KATEGORIEN)
        for n in ("Kanzel", "PC"):
            m6.befehl({"aktion": "mikro_kanal_neu", "name": n})
        with m6.lock:
            m6._kanal("Kanzel")["midi"] = "cc:1:80"
            m6._kanal("PC").update(midi="cc:2:64", fader="cc:2:1")
            m6.aus_verzoegerung_s = 0
        m6.befehl({"aktion": "mikro_zuordnung", "kategorie": "film", "name": "PC", "wert": "an"})
        m6.befehl({"aktion": "mikro_zuordnung", "kategorie": "pult", "name": "Kanzel", "wert": "an"})
        m6.befehl({"aktion": "mikro_auto", "wert": False})
        pult6.zustand = {"cc:2:64": False, "cc:1:80": False}
        pult6.werte["cc:2:1"] = 4  # ca. 3 %
        m6.start()
        m6.punkt("pult", "Begrüßung")
        time.sleep(0.5)
        pruefe(pult6.geschaltet == [], "von Hand: normaler Punkt schaltet nichts")
        m6.punkt("film", "Video: Begrüßung")
        pruefe(warte(lambda: ("cc:2:64", True) in pult6.geschaltet), f"von Hand: Video schaltet PC an {pult6.geschaltet}")
        pruefe(warte(lambda: getattr(pult6, "fader_gesetzt", []) == [("cc:2:1", 0.24)]),
               "Fader stand bei 3 %: auf 24 % gestellt")
        m6.punkt("pult", "Begrüßung")
        pruefe(warte(lambda: pult6.geschaltet[-1] == ("cc:2:64", False)), "Video zu Ende: PC zurück auf aus")
        pruefe(("cc:1:80", True) not in pult6.geschaltet, "Kanzel bleibt von Hand")
        pult6.werte["cc:2:1"] = 60  # ca. 47 %
        m6.punkt("film", "Video 2")
        warte(lambda: pult6.geschaltet[-1] == ("cc:2:64", True))
        time.sleep(0.5)
        pruefe(len(pult6.fader_gesetzt) == 1, "Fader höher als 5 %: bleibt, wo er ist")
        m6.schliessen()

        print("Gruppen (z. B. Band)")
        g = Mikros(Path(tmp) / "gruppen.json", None, KATEGORIEN)
        for n in ("Gitarre", "Bass", "Kanzel"):
            g.befehl({"aktion": "mikro_kanal_neu", "name": n})
        g.befehl({"aktion": "mikro_gruppe_neu", "name": "Band"})
        g.befehl({"aktion": "mikro_gruppe_mitglied", "gruppe": "Band", "mikro": "Gitarre"})
        g.befehl({"aktion": "mikro_gruppe_mitglied", "gruppe": "Band", "mikro": "Bass"})
        g.befehl({"aktion": "mikro_gruppe_mitglied", "gruppe": "Band", "mikro": "Unbekannt"})
        pruefe(g.schnappschuss()["gruppen"] == {"Band": ["Gitarre", "Bass"]}, "Gruppe mit zwei Mikros")
        g.befehl({"aktion": "mikro_kanal_aendern", "alt": "Bass", "name": "E-Bass"})
        g.befehl({"aktion": "mikro_kanal_loeschen", "name": "Gitarre"})
        pruefe(g.gruppen == {"Band": ["E-Bass"]}, "Umbenennen/Löschen zieht in der Gruppe nach")
        pruefe(Mikros(Path(tmp) / "gruppen.json", None, KATEGORIEN).gruppen == {"Band": ["E-Bass"]}, "Gruppe gespeichert")
        g.befehl({"aktion": "mikro_gruppe_neu", "name": "Band"})
        pruefe(g.meldung and g.meldung["fehler"], "doppelter Name abgelehnt")
        g.befehl({"aktion": "mikro_gruppe_loeschen", "name": "Band"})
        pruefe(g.gruppen == {} and g._kanal("E-Bass"), "Gruppe gelöscht, Mikros bleiben")

    print()
    print("Alles in Ordnung" if not fehler else f"{fehler} FEHLER")
    sys.exit(1 if fehler else 0)


if __name__ == "__main__":
    main()
