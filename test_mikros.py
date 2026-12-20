"""Test der Mikro-Logik (mikros.py) mit einem nachgebauten Pult - ohne echtes 01V96.
Aufruf: .venv\\Scripts\\python.exe test_mikros.py"""

from __future__ import annotations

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

    def verbinden(self):
        return True

    def schliessen(self):
        pass

    def schalten(self, k, an):
        self.geschaltet.append((k, an))
        self.zustand[k] = an
        return True

    def abfragen(self, k):
        self.abgefragt.append(k)
        return True

    def ist_an(self, k):
        return self.zustand.get(k)

    def lernen(self, warten_s):
        time.sleep(0.2)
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
            def punkt(self, k, t=""):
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

    print()
    print("Alles in Ordnung" if not fehler else f"{fehler} FEHLER")
    sys.exit(1 if fehler else 0)


if __name__ == "__main__":
    main()
