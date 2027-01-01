"""Test Ton- und SongBeamer-Teil der Handy-App (pult_tabelle.py, mischer.py, sbteil.py) ohne Pult."""
from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path
import io
from types import SimpleNamespace

import mischer
import sbplan
import sbteil
from pult_tabelle import adressen, rueckwaerts

FEHLER = 0


def pruefe(ok: bool, text: str) -> None:
    global FEHLER
    print(("  ok     " if ok else "  FEHLER ") + text)
    FEHLER += 0 if ok else 1


class Pult:
    def __init__(self):
        self.aus = 1
        self.beobachter = []
        self.kurz: list[tuple[int, int, int]] = []  # (MIDI-Kanal, CC, Wert)
        self.lang: list[bytes] = []
        self.w = self

    def midiOutShortMsg(self, h, msg):
        self.kurz.append(((msg & 0x0F) + 1, (msg >> 8) & 0x7F, (msg >> 16) & 0x7F))
        return 0

    def _sysex(self, daten):
        self.lang.append(daten)
        return True

    def melden(self, schluessel, wert):
        for b in self.beobachter:
            b(schluessel, wert, b"")


mischer.ABFRAGE_ALLE_S = 1e9  # keine Abfrage im Hintergrund waehrend der Zaehlungen
mischer.SUMMEN_ABFRAGE_S = 1e9
VOLL = dict(mischer.BEKANNT)  # Lernen/Suchen (Abschnitte 2-4c) nur mit Fader und ON pruefen, die festen EQ-Adressen in 4d
mischer.BEKANNT = {p: VOLL[p] for p in ("fader", "on")}
mischer.ABFRAGE_WARTE_S = 0.05
mischer.SELBST_SUCHEN = False  # Adresssuche eigener Abschnitt (4c)
print("1. CC-Tabelle (Handbuch S. 157-172, Kirche 20.12.2026)")
pruefe(adressen(3)["fader_h"] == (1, 3) and adressen(3)["fader_l"] == (1, 35), "Fader Kanal 3 = CC 3/35 auf MIDI-Kanal 1")
pruefe(adressen(5)["on"] == (1, 68) and adressen(6)["on"] == (1, 69), "ON Kanal 5/6 = CC 68/69")
pruefe(adressen(8)["pan"] == (1, 102), "Pan Kanal 8 = CC 102 (96-101 frei)")
pruefe(adressen(25)["fader_h"] == (2, 1) and adressen(32)["on"] == (2, 71), "Kanal 25-32 auf MIDI-Kanal 2")
pruefe(adressen(17)["low_g_h"] == (3, 17) and adressen(17)["high_q"] == (9, 111) and adressen(17)["eq_on"] == (13, 111), "EQ Kanal 17")
pruefe(adressen(0) == {} and adressen(33) == {}, "nur Kanal 1-32")
r = rueckwaerts()
pruefe(len(r) == 32 * 23 and len(set(r)) == len(r), "keine doppelte Adresse")

print("2. Mitlesen")
pult = Pult()
tmp = Path(tempfile.mkdtemp())
mk = SimpleNamespace(pult=pult, verbunden=True, automatisch=True, soll=lambda: {"Kanzel": True},
                     kanaele=[{"name": "Kanzel", "kanal": "17"}, {"name": "Orgel", "kanal": "11"}, {"name": "Beamer", "kanal": ""}])
m = mischer.Mischer(mk, tmp / "mischer.json")
st = m.schnappschuss()
pruefe(len(pult.beobachter) == 1 and len(m.schnappschuss()["kanaele"]) == 3, "als Beobachter eingetragen (einmal)")
pruefe(st["kanaele"][0]["werte"] == {} and st["kanaele"][0]["automatik"] and not st["kanaele"][1]["automatik"],
       "anfangs unbekannt, Automatik markiert")
pruefe(st["kanaele"][2]["nr"] is None, "Kanal ohne Nummer: nr None")
pult.melden("cc:1:17", 102)
pult.melden("cc:1:49", 112)
pult.melden("cc:1:80", 127)
pult.melden("cc:3:17", 0x7F)  # Gain -0,1 dB = 0x3FFF
pult.melden("cc:3:49", 0x7F)
pult.melden("cc:3:80", 40)
w = m.schnappschuss()["kanaele"][0]["werte"]
pruefe(w.get("fader") == ((102 << 7 | 112) >> 4), f"Fader 14 bit -> 10 bit ({w.get('fader')})")
pruefe(w.get("on") == 1, "ON an")
pruefe(w.get("low_g") == -1 and w.get("low_f") == 40, "Gain mit Vorzeichen, Frequenz")

print("3. Senden")
pult.kurz.clear()
pruefe(m.setzen(17, "fader", 823), "Fader setzen")
h, l = (823 << 4) >> 7, (823 << 4) & 0x7F
pruefe(pult.kurz == [(1, 17, h), (1, 49, l)], f"Fader als CC 17/49 ({pult.kurz})")
pult.kurz.clear()
m.setzen(17, "low_g", -25)
v = -25 & 0x3FFF
pruefe(pult.kurz == [(3, 17, v >> 7), (3, 49, v & 0x7F)], "Gain -2,5 dB")
pult.kurz.clear()
m.setzen(17, "on", 0)
m.setzen(17, "eq_on", 1)
pruefe(pult.kurz == [(1, 80, 0), (13, 111, 127)], "ON aus, EQ an = 127")
pult.kurz.clear()
m.setzen(17, "fader", 5000)
pruefe(pult.kurz[0][2] == 127 and m.schnappschuss()["kanaele"][0]["werte"]["fader"] == 1023, "Grenze 1023")
pruefe(not m.setzen(40, "fader", 1) and not m.setzen(17, "quatsch", 1), "falscher Kanal/Parameter: nichts")
m.befehl({"aktion": "ton_setzen", "kanal": 11, "param": "pan", "wert": 63})
pruefe(m.schnappschuss()["kanaele"][1]["werte"].get("pan") == 63, "Befehl ton_setzen")
pult.aus = None
m.befehl({"aktion": "ton_setzen", "kanal": 11, "param": "pan", "wert": 10})
pruefe(m.schnappschuss()["meldung"]["fehler"], "Pult weg: Meldung statt stillem Fehler")
pult.aus = 1

print("4. Raum-Busse lernen und anwenden")
mischer.LERNEN_S = 0.3
m.befehl({"aktion": "ton_raum_lernen"})
for bus in (0x10, 0x11, 0x12, 0x13):  # Kanal 5 (Byte 04): Bus 1-4 aus und wieder an
    pult.melden("sx:43103e7f01" + f"{bus:02x}" + "0004", 0)
    pult.melden("sx:43103e7f01" + f"{bus:02x}" + "0004", 1)
time.sleep(0.8)
st = m.schnappschuss()
pruefe(st["raum_gelernt"] == 4, f"4 Schalter gelernt ({st['raum_gelernt']})")
pruefe((tmp / "mischer.json").exists(), "gespeichert")
pult.lang.clear()
m.befehl({"aktion": "ton_raum", "kanal": 17, "an": False})
pruefe(len(pult.lang) == 4 and all(b[-6] == 16 and b[-2] == 0 for b in pult.lang),
       "nur Stream: Kanal-Byte 16 (= Kanal 17), Wert 0")
pruefe(m.schnappschuss()["kanaele"][0]["raum"] is False, "Stand: nur Stream")
pult.melden("sx:43103e7f01100010", 1)
pult.melden("sx:43103e7f01110010", 1)
pruefe(m.schnappschuss()["kanaele"][0]["raum"] is True, "Meldung vom Pult: wieder Raum")
pult.lang.clear()
m.befehl({"aktion": "ton_abgleich"})
time.sleep(0.3)
pruefe(len(pult.lang) == 12 and all(b[2] == 0x30 for b in pult.lang), f"Abfrage (3n) fuer 2 Kanaele x (4 Busse + Fader + ON) ({len(pult.lang)})")
m2 = mischer.Mischer(mk, tmp / "mischer.json")
pruefe(len(m2.raum) == 4, "nach Neustart noch gelernt")
m.befehl({"aktion": "ton_raum_lernen"})
pult.melden("sx:43103e7f01100004", 0)
pult.melden("sx:43103e7f01100005", 0)
time.sleep(0.8)
pruefe(m.schnappschuss()["meldung"]["fehler"] and len(m.raum) == 4, "zwei Kanaele gedrueckt: nichts Neues gelernt")
pruefe("2 Kanälen" in m.schnappschuss()["lern_ergebnis"]["text"], "Ergebnis bleibt im Menue stehen")
m.befehl({"aktion": "ton_raum_lernen"})
pult.melden("sx:43103e7f01100004", 0)
st = m.schnappschuss()
pruefe(st["lernen_erkannt"] == 1 and st["lern_ergebnis"] is None, f"waehrend des Lernens: 1 erkannt ({st['lernen_erkannt']})")
time.sleep(0.8)
pruefe(m.schnappschuss()["lern_ergebnis"]["fehler"] and len(m.raum) == 4, "nur 1 Schalter: die 4 von vorher bleiben")
m.befehl({"aktion": "ton_raum_lernen"}); time.sleep(0.8)
pruefe("kam nichts an" in m.schnappschuss()["lern_ergebnis"]["text"], "nichts empfangen: klarer Hinweis")
mischer.LERNEN_S, mischer.LERNEN_RUHE_S = 30, 0.2
m.befehl({"aktion": "ton_raum_lernen"})
for bus in (0x10, 0x11, 0x12, 0x13):
    pult.melden("sx:43103e7f01" + f"{bus:02x}" + "0004", 0)
time.sleep(0.7)
st = m.schnappschuss()
pruefe(st["lernen"] == 0 and not st["lern_ergebnis"]["fehler"] and "Kanal 5" in st["lern_ergebnis"]["text"], "alle 4 da: sofort fertig")
_w = SimpleNamespace(pult=pult, verbunden=False, automatisch=False, kanaele=mk.kanaele)
_m = mischer.Mischer(_w, tmp / "weg.json"); _m.raum_lernen()
pruefe("nicht verbunden" in _m.lern_ergebnis["text"] and not _m.lernen_bis, "Pult nicht verbunden: sofort gesagt")

print("4b. Abfrage-Adressen automatisch lernen (CC + Parameter Change derselben Bewegung)")
m3 = mischer.Mischer(SimpleNamespace(pult=pult, verbunden=False, automatisch=False, kanaele=mk.kanaele), tmp / "m3.json")
m3._anmelden()
pruefe(m3.vorlagen.get("fader", {}).get("kopf") == "43103e7f011c00" and m3.vorlagen.get("on", {}).get("kopf") == "43103e7f011a00",
       "Fader und ON von Anfang an bekannt (kryops/01v96-remote)")
m3.vorlagen.pop("fader"); m3._kopf_param.pop("43103e7f011c00")  # Lernen trotzdem pruefen
FADER = "43103e7f011c00"


def fader_bewegen(kanal, wert10):
    v = wert10 << 4
    pult.melden(f"cc:1:{kanal}", v >> 7)
    pult.melden(f"cc:1:{kanal + 32}", v & 0x7F)
    pult.melden("sx:" + FADER + f"{kanal - 1:02x}", wert10)


fader_bewegen(17, 600)
pruefe("fader" not in m3.vorlagen, "einmal gesehen: noch nicht gelernt")
fader_bewegen(17, 610)
pruefe(m3.vorlagen.get("fader", {}).get("kopf") == FADER and m3.vorlagen["fader"]["versatz"] == 0, f"gelernt ({m3.vorlagen})")
pult.lang.clear()
m3.abgleich([17, 11])
pult.lang = [x for x in pult.lang if x.hex()[12:14] == "1c"]
pruefe(len(pult.lang) == 2 and pult.lang[0].hex() == "f04330" + FADER[4:] + "10f7", f"Anfrage je Kanal ({[x.hex() for x in pult.lang]})")
pult.melden("sx:" + FADER + "0a", 823)  # Antwort fuer Kanal 11
pruefe(m3.schnappschuss()["kanaele"][1]["werte"].get("fader") == 823, "Antwort setzt den Stand von Kanal 11")
pruefe(mischer.Mischer(mk, tmp / "m3.json").vorlagen.get("fader", {}).get("kopf") == FADER, "gespeichert")
# Szene abgerufen: viele Meldungen auf einmal -> nichts Falsches lernen
pult.melden("cc:1:80", 127)
pult.melden("sx:43103e7f011a0010", 1)
pult.melden("sx:43103e7f011b0010", 1)
pult.melden("cc:1:80", 0)
pult.melden("sx:43103e7f011a0010", 0)
pult.melden("sx:43103e7f011b0010", 0)
pruefe("pan" not in m3.vorlagen and m3.vorlagen["on"]["kopf"] == "43103e7f011a00", "mehrdeutig: nichts (Falsches) gelernt")
pult.melden("sx:43103e0d011c000a", 700)  # Modell-Byte 0D statt 7F: gleiche Adresse
pruefe(m3.schnappschuss()["kanaele"][1]["werte"].get("fader") == 700, "Meldung mit Modell-Byte 0D wird erkannt")

print("4c. Fehlende Adressen selbst suchen (nachgebautes Pult)")
mischer.SUCH_PAUSE_S, mischer.SUCH_ANTWORT_S, mischer.SUCH_STELLEN_S = 0, 0.05, 0.01
GEHEIM = {p: (0x40 + i, 0x02) for i, p in enumerate(mischer.SUCH_ZIELE)}  # ausgedachte Adressen des Pults
VERSATZ = {"low_f": 4}  # z. B. Frequenz-Index um 4 verschoben


class SimPult(Pult):
    """Antwortet auf Parameter Request, nimmt CC und Parameter Change an."""
    def __init__(self):
        super().__init__()
        self.tab = {}  # (Element, Parameter, Kanal-Byte) -> Rohwert
        for kb in range(32):
            self.tab[(0x1A, 0, kb)] = 1 if kb in (10, 16) else 0  # ON: nur 11 und 17 an
            self.tab[(0x1C, 0, kb)] = 600
            for (e, q) in GEHEIM.values():
                self.tab[(e, q, kb)] = 50 + kb
            self.tab[(0x10, 0, kb)] = 1  # Bus 1, nicht gesucht
        self.halb = {}

    def midiOutShortMsg(self, h, msg):
        super().midiOutShortMsg(h, msg)
        ch, cc, w = self.kurz[-1]
        ziel = rueckwaerts().get((ch, cc))
        if not ziel:
            return 0
        kanal, teil = ziel
        for param, (hh, ll) in mischer.PAARE.items():
            if teil in (hh, ll):
                self.halb[(kanal, teil)] = w
                if teil == ll and (kanal, hh) in self.halb:
                    wert = mischer._14_zu_wert(param, self.halb[(kanal, hh)], w)
                    break
                return 0
        else:
            param, wert = teil, (1 if w >= 64 else 0) if teil in ("on", "eq_on") else w
        if param in GEHEIM:
            e, q = GEHEIM[param]
            self.tab[(e, q, kanal - 1)] = (wert - VERSATZ.get(param, 0)) & ((1 << 28) - 1)
        return 0

    def _sysex(self, daten):
        self.lang.append(daten)
        art, e, q, kb = daten[2] & 0xF0, daten[6], daten[7], daten[8]
        if (e, q, kb) not in self.tab:
            return True
        if art == 0x30:
            w = self.tab[(e, q, kb)]
            self.melden("sx:" + bytes([0x43, 0x10, 0x3E, 0x0D, 0x01, e, q, kb]).hex(), w)
        elif art == 0x10:
            d = daten[9:13]
            self.tab[(e, q, kb)] = (d[0] << 21) | (d[1] << 14) | (d[2] << 7) | d[3]
        return True


sim = SimPult()
vorher = dict(sim.tab)
m4 = mischer.Mischer(SimpleNamespace(pult=sim, verbunden=True, automatisch=False, kanaele=mk.kanaele), tmp / "m4.json")
m4._anmelden()
pruefe(len(m4.fehlende_adressen()) == len(mischer.SUCH_ZIELE), "anfangs fehlen EQ/Pan/ATT")
m4.adressen_suchen()
pruefe(m4.fehlende_adressen() == [], f"alle gefunden ({m4.suche})")
pruefe(all(m4.vorlagen[p]["kopf"] == bytes([0x43, 0x10, 0x3E, 0x7F, 0x01, *GEHEIM[p]]).hex() for p in GEHEIM), "richtige Adressen")
pruefe(m4.vorlagen["low_f"]["versatz"] == 4 and m4.vorlagen["high_g"]["versatz"] == 0, "Versatz erkannt")
pruefe(sim.tab == vorher, "alle Werte am Pult wieder wie vorher")
geaendert = {(ch, cc) for ch, cc, _ in sim.kurz}
kanaele_ber = {rueckwaerts()[x][0] for x in geaendert if x in rueckwaerts()}
pruefe(kanaele_ber == {32}, f"nur der freie, stumme Kanal 32 verstellt ({kanaele_ber})")
pruefe(mischer.Mischer(mk, tmp / "m4.json").fehlende_adressen() == [], "gespeichert: beim naechsten Start nicht nochmal")
m4.abgleich([17])
time.sleep(0.05)
w17 = m4.schnappschuss()["kanaele"][0]["werte"]
pruefe(w17.get("low_f") == 50 + 16 + 4 and w17.get("eq_on") == 1 and w17.get("high_q") == 66 and w17.get("fader") == 600 and w17.get("on") == 1,
       f"Abfrage liefert alles fuer Kanal 17 ({w17})")
# kein stummer freier Kanal: nichts verstellen
sim2 = SimPult()
for kb in range(32):
    sim2.tab[(0x1A, 0, kb)] = 1
m5 = mischer.Mischer(SimpleNamespace(pult=sim2, verbunden=True, automatisch=False, kanaele=mk.kanaele), tmp / "m5.json")
m5._anmelden()
m5.adressen_suchen()
pruefe(not sim2.kurz and "Kein freier Kanal" in m5.suche, "kein stummer Kanal: abgebrochen, nichts gesendet")
# belegte Kanaele: Bereiche und gelernte Tasten zaehlen mit (PC 25-26, Raum 27-29)
_mk = lambda pult, kan=mk.kanaele: SimpleNamespace(pult=pult, verbunden=True, automatisch=False, kanaele=kan)
_kan = [{"name": "PC", "kanal": "25-26"}, {"name": "Raum", "kanal": "27 – 29"}, {"name": "Band", "kanal": "1, 3/4"},
        {"name": "Alt", "kanal": "", "midi": "cc:2:71", "fader": "cc:2:6"}, {"name": "Leer", "kanal": "Stereo"}]
pruefe(mischer.Mischer(_mk(Pult(), _kan), tmp / "b.json")._belegte_kanaele() == {1, 3, 4, 25, 26, 27, 28, 29, 30, 32}, "Bereiche und gelernte Tasten sind belegt")
# Stereopaar wird ueber den ersten Kanal bedient, andere Bereiche nicht
pruefe([mischer.Mischer._nr({"kanal": x}) for x in ("25-26", "25 – 26", "25/26", "27-29", "26-27", "7", "", "31-32", "33-34")]
       == [25, 25, 25, None, None, 7, None, 31, None], "Stereopaar 25-26 ist Kanal 25, 27-29 nicht")
sim3 = SimPult()
m6 = mischer.Mischer(_mk(sim3, _kan), tmp / "m6.json"); m6._anmelden(); m6.adressen_suchen()
pruefe({rueckwaerts()[(c, n)][0] for c, n, _ in sim3.kurz} == {31}, "Suche nimmt nur den wirklich freien Kanal 31")


class TraegesPult(SimPult):
    """Aenderungen per CC zeigen sich erst nach ``spaet`` Abfragerunden; Zurueckstellen geht anfangs verloren."""
    def __init__(self, stumm_fuer=None, verlieren=0):
        super().__init__(); self.stumm_fuer, self.verlieren, self.alt = stumm_fuer, verlieren, {}

    def midiOutShortMsg(self, h, msg):
        davor = dict(self.tab); super().midiOutShortMsg(h, msg)
        if self.stumm_fuer:
            adr = GEHEIM[self.stumm_fuer]
            for x, w in self.tab.items():
                if x[:2] == adr and davor[x] != w:
                    self.alt.setdefault(x, [davor[x], 4])  # so viele Antworten zeigen noch den alten Wert
        return 0

    def _sysex(self, d):
        x = (d[6], d[7], d[8])
        if d[2] & 0xF0 == 0x30 and self.alt.get(x, [0, 0])[1] > 0:
            self.alt[x][1] -= 1
            self.melden("sx:" + bytes([0x43, 0x10, 0x3E, 0x0D, 0x01, *x]).hex(), self.alt[x][0]); return True
        if d[2] & 0xF0 == 0x10 and self.verlieren > 0:
            self.verlieren -= 1; return True
        return super()._sysex(d)


sim4 = TraegesPult(verlieren=3); vor = dict(sim4.tab)
m7 = mischer.Mischer(_mk(sim4), tmp / "m7.json"); m7._anmelden(); m7.adressen_suchen()
pruefe(sim4.tab == vor and "wieder wie vorher" in m7.suche, f"verlorenes Zurueckstellen wird nachgeholt ({m7.suche})")
sim5 = TraegesPult(stumm_fuer="att"); vor = dict(sim5.tab)
m8 = mischer.Mischer(_mk(sim5), tmp / "m8.json"); m8._anmelden(); m8.adressen_suchen()
pruefe("att" in m8.fehlende_adressen() and "pan" not in m8.fehlende_adressen() and "Bitte Kanal 32" in m8.suche,
       f"Aenderung nicht gesehen: abgebrochen und Hinweis ({m8.suche})")
pruefe({rueckwaerts()[(c, n)][1] for c, n, _ in sim5.kurz} == {"pan", "att_h", "att_l"}, "danach nichts weiter verstellt")


class WirdGebraucht(SimPult):
    def midiOutShortMsg(self, h, msg):
        super().midiOutShortMsg(h, msg); self.tab[(0x1A, 0, 31)] = 1  # jemand schaltet Kanal 32 ein
        return 0


sim6 = WirdGebraucht(); vor = {x: w for x, w in sim6.tab.items() if x[0] != 0x1A}
m9 = mischer.Mischer(_mk(sim6), tmp / "m9.json"); m9._anmelden(); m9.adressen_suchen()
pruefe(len(sim6.kurz) == 1 and "nicht mehr sicher aus" in m9.suche and {x: w for x, w in sim6.tab.items() if x[0] != 0x1A} == vor,
       f"Kanal wird eingeschaltet: sofort Schluss, alles zurueck ({len(sim6.kurz)})")

print("4d. Feste EQ-Adressen (Rohwerte vom Pult der Kirche, 22.12.2026)")
mischer.BEKANNT, mischer.NACHFRAGE_S = VOLL, 0.03


class KirchenPult(Pult):
    """Werks-EQ wie Kanal 7-16 am echten Pult; Kanal 17 wie abgefragt (Element 20h, Parameter 01-0F)."""
    def __init__(self):
        super().__init__()
        werk = [41, 36, 0, 1, 23, 72, 0, 23, 96, 0, 42, 112, 0, 1, 1]
        k17 = [44, 32, 0, 1, 0, 39, -18, 7, 96, 23, 7, 106, -17, 1, 1]
        self.tab = {(0x20, i + 1, kb): w for kb in range(32) for i, w in enumerate(k17 if kb == 16 else werk)}
        for kb in range(32):
            self.tab.update({(0x1A, 0, kb): 0, (0x1C, 0, kb): 823, (0x1B, 0, kb): 0, (0x1D, 0, kb): -150 if kb == 16 else 0})
        self.stumm = False

    def _sysex(self, d):
        self.lang.append(d)
        x = (d[6], d[7], d[8])
        if self.stumm or x not in self.tab:
            return True
        if d[2] & 0xF0 == 0x30:
            self.melden("sx:" + bytes([0x43, 0x10, 0x3E, 0x0D, 0x01, *x]).hex(), self.tab[x] & ((1 << 28) - 1))
        else:
            w = (d[9] << 21) | (d[10] << 14) | (d[11] << 7) | d[12]
            self.tab[x] = w - (1 << 28) if w >= 1 << 27 else w
        return True


kp = KirchenPult()
(tmp / "alt.json").write_text(json.dumps({"vorlagen": {"low_g": {"kopf": "43103e7f012003", "versatz": 240}}}), encoding="utf-8")
m10 = mischer.Mischer(_mk(kp, [{"name": "Pult", "kanal": "17"}, {"name": "K7", "kanal": "7"}, {"name": "K7b", "kanal": "7"}]), tmp / "alt.json")
m10._anmelden()
pruefe(m10.fehlende_adressen() == [], "nichts zu suchen, nichts zu drehen")
m10.abgleich(m10._alle_kanaele())
w17, w7 = (m10.schnappschuss()["kanaele"][i]["werte"] for i in (0, 1))
pruefe([w7[f"{b}_f"] for b in ("low", "lomid", "himid", "high")] == [31, 67, 91, 107], "Werks-EQ: 125 Hz, 1k, 4k, 10k")
pruefe([round(21.2 * 2 ** (i / 12)) for i in (31, 67, 91, 107)] == [127, 1016, 4066, 10245], "Index passt zur Frequenz (auf die Stufe genau)")
pruefe([w7[f"{b}_g"] for b in ("low", "lomid", "himid", "high")] == [0] * 4 and w7["att"] == 0 and w7["pan"] == 63, "Werks-EQ: 0 dB (alter falscher Versatz zaehlt nicht)")
pruefe([w7[f"{b}_q"] for b in ("low", "lomid", "himid", "high")] == [41, 23, 23, 42], "Q: Shelf, 0,7, 0,7, Shelf")
pruefe(w17["low_q"] == 44 and w17["lomid_g"] == -18 and w17["high_g"] == -17 and w17["att"] == -150, "Kanal 17: HPF, -1,8 dB, -1,7 dB, ATT -15 dB")
st = m10.schnappschuss()["abfrage"]
pruefe(st["gefragt"] == 34 and st["antworten"] == 34 and st["kanaele"] == 2 and not st["ohne"], f"Ergebnis der Abfrage ({st})")
kp.kurz.clear()
m10.setzen(7, "low_g", -35); m10.setzen(7, "high_f", 100); m10.setzen(7, "low_q", 43); m10.setzen(7, "att", -60); m10.setzen(7, "eq_on", 0)
pruefe([kp.tab[(0x20, q, 6)] for q in (3, 0x0C, 1, 0x0F)] == [-35, 105, 44, 0] and kp.tab[(0x1D, 0, 6)] == -60 and not kp.kurz,
       "Setzen: genaue Rohwerte per Parameter Change, kein Control Change")
kp.tab[(0x20, 3, 6)] = 25  # am Pult gedreht: der CC-Wert ist anders skaliert, zaehlt nur als Anlass
kp.melden("cc:3:7", 72); kp.melden("cc:3:39", 5)
time.sleep(0.15)
pruefe(m10.schnappschuss()["kanaele"][1]["werte"]["low_g"] == 25, "am Pult gedreht: echter Wert wird nachgefragt")
kp.stumm = True
m10.abgleich([7])
st = m10.schnappschuss()["abfrage"]
pruefe(st["antworten"] == 0 and st["ohne"] == [7], "Pult antwortet nicht: steht im Ergebnis")

print("4e. Szene laden, Gruppen, Ansicht merken")
mischer.SZENE_WARTE_S = 0.01


class SzenenPult(KirchenPult):
    """Program Change laedt eine Szene (rx an) oder wird ignoriert."""
    rx = True

    def midiOutShortMsg(self, h, msg):
        if msg & 0xF0 == 0xC0:
            self.programm = (msg >> 8) & 0x7F
            if self.rx:
                self.tab[(0x1C, 0, 16)] = 500
            return 0
        return super().midiOutShortMsg(h, msg)


sp = SzenenPult()
mks = _mk(sp, [{"name": "Pult", "kanal": "17"}, {"name": "Orgel", "kanal": "11"}])
mks.szene_ist, mks.szene_soll, mks.gruppen = None, 2, {"Band": ["Pult", "Orgel"]}
m11 = mischer.Mischer(mks, tmp / "sz.json"); m11._anmelden()
m11.befehl({"aktion": "ton_szene_name", "nr": 5, "name": "Konzert"})
pruefe(m11.szene_laden(5) and sp.programm == 4 and mks.szene_ist == 5, "Szene 5 = Programmbyte 4, als aktuell gemerkt")
pruefe("geladen" in m11.meldung["text"] and "Konzert" in m11.meldung["text"] and not m11.meldung["fehler"], m11.meldung["text"])
sp.rx = False
m11.szene_laden(0)
pruefe(sp.programm == 99 and m11.meldung["fehler"] and "Rx" in m11.meldung["text"] and mks.szene_ist == 5, "nichts geaendert: Hinweis, Szene bleibt")
sp.programm = None
pruefe(not m11.szene_laden(100) and sp.programm is None, "ungueltige Nummer: nichts gesendet")
m11.befehl({"aktion": "ton_setzen_mehrere", "werte": [{"kanal": 17, "param": "on", "wert": 1}, {"kanal": 11, "param": "fader", "wert": 700}, {"quatsch": 1}]})
st = m11.schnappschuss()
pruefe(st["kanaele"][0]["werte"]["on"] == 1 and st["kanaele"][1]["werte"]["fader"] == 700 and st["gruppen"] == {"Band": ["Pult", "Orgel"]}, "Gruppe: mehrere Werte auf einmal")
m11.befehl({"aktion": "ton_app_stand", "daten": {"tonAb": "3", "boese": "x", "tonBreite": 5, "tonBreiteBreit": "12"}})
neu = mischer.Mischer(mks, tmp / "sz.json")
pruefe(neu.app_stand == {"tonAb": "3", "tonBreiteBreit": "12"} and neu.szenen == {5: "Konzert"}, "Ansicht und Szenennamen gespeichert, Unbekanntes verworfen")

print("5. SongBeamer-Teil")
songs = tmp / "Songs"
songs.mkdir()
lied = songs / "Lied.sng"
lied.write_text("#Title=Testlied\n#VerseOrder=Vers 1,Refrain,Vers 2,Refrain\n---\nVers 1\nEins a\nEins b\n---\nRefrain\nKehr\n"
                "---\nVers 2\nZwei\n---\nZwei weiter\n", encoding="utf-8")
f = sbplan.folien_mit_text(lied)
pruefe([(x["teil"], x["nr"]) for x in f] == [("Vers 1", 1), ("Refrain", 1), ("Vers 2", 1), ("Vers 2", 2), ("Refrain", 1)],
       "Folgen nach VerseOrder")
pruefe(f[0]["zeilen"] == ["Eins a", "Eins b"] and f[3]["zeilen"] == ["Zwei weiter"], "Text je Folie")
plan = [{"nr": 0, "caption_anzeige": "Testlied", "typ": "lied", "datei": str(lied), "datei_roh": "Lied.sng", "existiert": True,
         "vers_order": None, "vers_stop": None},
        {"nr": 1, "caption_anzeige": "Bild", "typ": "bild", "datei": "", "datei_roh": "x.jpg", "existiert": False,
         "vers_order": None, "vers_stop": None}]
sbplan.aktueller_plan = lambda: (None, plan)


class SB:
    def __init__(self):
        self.gesendet = []
        self.z = {"verbunden": True, "datei": "Lied.sng", "typ": "lied", "seite": 3, "schwarz": False, "hintergrund": False}

    def zustand(self):
        return dict(self.z)

    def senden(self, a, p=""):
        self.gesendet.append((a, p))
        return True


sb = SB()
t = sbteil.SbTeil(sb)
s = t.schnappschuss()
pruefe(s["aktuell"] == 0 and s["titel"] == "Testlied" and len(s["folien"]) == 5 and s["seite"] == 3, "laufendes Lied mit Folien")
pruefe([p["ok"] for p in s["plan"]] == [True, False], "Plan mit fehlender Datei")
t.befehl({"aktion": "sb_seite", "seite": 2})
t.befehl({"aktion": "sb_h"})
t.befehl({"aktion": "sb_b"})
t.befehl({"aktion": "sb_laden", "nr": 0})
t.befehl({"aktion": "sb_laden", "nr": 1})  # fehlt: nichts
t.befehl({"aktion": "sb_seite", "seite": "x"})
pruefe(sb.gesendet == [("Presenter_SetPage", "2"), ("Presenter_BGOnly", ""), ("Presenter_Black", ""), ("LoadItem", str(lied))],
       f"Befehle an SongBeamer ({sb.gesendet})")
# Lied aus der App hinzufuegen: sofort hinten in der Liste (SongBeamer schreibt Autosave.col erst spaeter),
# laeuft es, kommen seine Folien; steht es dann in der Plan-Datei, nicht doppelt
neu = lied.parent / "Neues Lied.sng"
neu.write_text("#Title=Neues Lied\n---\nVers 1\nNeu eins\n", encoding="utf-8")
sb.gesendet.clear()
t.befehl({"aktion": "sb_hinzufuegen", "datei": str(neu)})
s = t.schnappschuss()
pruefe(sb.gesendet == [("AddItemIfNotExists", str(neu))], f"Hinzufuegen gesendet ({sb.gesendet})")
pruefe([(p["titel"], p["neu"]) for p in s["plan"]][-1] == ("Neues Lied", True), "hinzugefuegt sofort in der Liste")
sb.z["datei"] = "Neues Lied.sng"
s = t.schnappschuss()
pruefe(s["aktuell"] == 2 and [x["zeilen"] for x in s["folien"]] == [["Neu eins"]], "hinzugefuegtes Lied laeuft: Folien da")
t.befehl({"aktion": "sb_hinzufuegen", "datei": str(neu)})
pruefe(len(sb.gesendet) == 1, "schon drin: nicht nochmal senden")
plan.append({"nr": 2, "caption_anzeige": "Neues Lied", "typ": "lied", "datei": str(neu), "datei_roh": "Neues Lied.sng",
             "existiert": True, "vers_order": None, "vers_stop": None})
s = t.schnappschuss()
pruefe([p["titel"] for p in s["plan"]] == ["Testlied", "Bild", "Neues Lied"] and not s["plan"][2]["neu"],
       "steht es in der Plan-Datei: nicht doppelt")
plan.pop()
# Bild/PowerPoint aus der App: zeigen = LoadItem (nicht in den Plan), anhaengen = AddItemIfNotExists + sofort in der Liste
sb.gesendet.clear()
t.befehl({"aktion": "sb_medium", "datei": r"C:\M\Krippe.jpg", "zeigen": True})
t.befehl({"aktion": "sb_medium", "datei": r"C:\M\Folien.pptx", "zeigen": False})
t.befehl({"aktion": "sb_medium", "datei": "", "zeigen": True})
pruefe(sb.gesendet == [("LoadItem", r"C:\M\Krippe.jpg"), ("AddItemIfNotExists", r"C:\M\Folien.pptx")],
       f"Medium zeigen/anhaengen ({sb.gesendet})")
pruefe([(p["titel"], p["typ"]) for p in t.schnappschuss()["plan"]][-1] == ("Folien", "praesentation"), "PowerPoint sofort in der Liste")
t._dazu.clear()
sb.z["datei"] = "x.jpg"
pruefe(sbteil.SbTeil(sb).schnappschuss()["folien"] == [], "Bild: keine Folien")
pruefe(sbteil.SbTeil(None).schnappschuss()["verbunden"] is False, "ohne SongBeamer")

# Hintergrund des Lieds: relativ zum Hintergrund-Ordner, sonst Standard; verkleinert als JPEG
from PIL import Image
hg = lied.parent / "hg"; (hg / "Wolken").mkdir(parents=True, exist_ok=True)
Image.new("RGB", (1920, 1080), (40, 90, 160)).save(hg / "Wolken" / "Blau.jpg")
Image.new("RGB", (800, 450), (0, 0, 0)).save(hg / "Standard.png")
sb.z["datei"] = "Lied.sng"
roh = lied.read_text(encoding="utf-8")
lied.write_text("#BackgroundImage=Wolken\\Blau.jpg\n" + roh, encoding="utf-8")
t = sbteil.SbTeil(sb, hintergrund_ordner=hg, standard="Standard.png")
s = t.schnappschuss()
pruefe(bool(s["bild"]) and len(s["folien"]) == 5, "Hintergrund gefunden, Folien unverändert")
j = t.hintergrund_jpeg()
with Image.open(__import__("io").BytesIO(j)) as b:
    pruefe(b.format == "JPEG" and b.width == sbteil.BILD_BREITE and abs(b.getpixel((10, 10))[2] - 160) < 20, "verkleinertes JPEG")
lied.write_text("#BackgroundImage=fehlt.jpg\n" + roh, encoding="utf-8")
pruefe(t.schnappschuss()["bild"] and t._bild.name == "Standard.png", "fehlender Hintergrund -> Standard")
lied.write_text(roh, encoding="utf-8")
pruefe(not sbteil.SbTeil(sb, hintergrund_ordner=hg, standard="color://$000000").schnappschuss()["bild"], "Farbe statt Bild: kein Bild")
# SongBeamer "immer Standardhintergrund" (Song.ForceDefaultBackground): Bild des Lieds zaehlt nicht
import einstellungen as _e
_t = sbteil.SbTeil(sb, hintergrund_ordner=hg, standard="Standard.png", nur_standard=True)
_eigen = hg / "Wolken" / "Blau.jpg"
pruefe(_t._finden("Wolken\\Blau.jpg", "x.sng") == hg / "Standard.png", "Standard erzwungen: Bild des Lieds zaehlt nicht")
_t = sbteil.SbTeil(sb, hintergrund_ordner=hg, standard="Standard.png", nur_standard=False)
pruefe(_t._finden("Wolken\\Blau.jpg", "x.sng") == _eigen, "nicht erzwungen: Bild des Lieds gilt")
_k = hg / "SBConfig.test"
for _roh, _soll in ((b"\x09", True), (b"\x08", False), (b"\x07", None)):
    _k.write_bytes(b"xx\x1bSong.ForceDefaultBackground" + _roh + b"\x04Song")
    pruefe(_e.songbeamer_schalter("Song.ForceDefaultBackground", _k) is _soll, f"SBConfig {_roh!r} -> {_soll}")
pruefe(_e.songbeamer_schalter("Song.Fehlt", _k) is None, "Schalter fehlt: None")
sb.z["datei"] = "x.jpg"
pruefe(t.schnappschuss()["bild"] == "" and t.hintergrund_jpeg() is None, "kein Lied: kein Hintergrund")
# laufendes Bild/PowerPoint/Video aus dem Plan: in der App zeigen bzw. bedienen
plan[1].update({"datei": str(hg / "Wolken" / "Blau.jpg"), "existiert": True})
sb.z["datei"] = "Blau.jpg"
_s = t.schnappschuss()
_j = t.hintergrund_jpeg()
pruefe(_s["medium"] == {"typ": "bild", "datei": "Blau.jpg"} and _s["bild"] != "" and _j is not None
       and Image.open(io.BytesIO(_j)).width == 1280, f"laufendes Bild gross ({_s['medium']})")
plan[1].update({"datei": "", "existiert": False})
sb.z["datei"] = "Lied.sng"
pruefe(t.schnappschuss()["medium"] is None, "Lied: kein Medium")
# PowerPoint: Folien-Kacheln aus SongBeamers Vorschaubildern
_pp = hg / "Predigt.pptx"; _pp.write_bytes(b"x")
_alt_fv = sbteil.sbplan.folien_vorschau
sbteil.sbplan.folien_vorschau = lambda d: [hg / "Wolken" / "Blau.jpg", hg / "Standard.png"] if d == str(_pp) else []
plan[1].update({"datei": str(_pp), "existiert": True, "typ": "praesentation"})
sb.z["datei"] = "Predigt.pptx"
_s = t.schnappschuss()
pruefe(_s["medium"]["folien"] == 2 and _s["medium"].get("k") and t.folie_jpeg(1) and t.folie_jpeg(2)
       and t.folie_jpeg(3) is None, f"PowerPoint-Folien ({_s['medium']})")
sbteil.sbplan.folien_vorschau = _alt_fv
plan[1].update({"datei": "", "existiert": False, "typ": "bild"})
sb.z["datei"] = "Lied.sng"
sb.gesendet.clear()
t.befehl({"aktion": "sb_video_start"}); t.befehl({"aktion": "sb_video_stop"})
pruefe(sb.gesendet == [("Presenter_VideoPlay", ""), ("Presenter_VideoStop", "")], f"Video start/stopp ({sb.gesendet})")
# Audio: spielt das Plugin selbst (SongBeamer hat keinen Fernbefehl dafuer, 24.12.2026)
import tonspieler
_mci = []
def _fake_mci(b):
    _mci.append(b)
    return {"mode": "playing", "position": "83000", "length": "1547000"}.get(b.split()[-1], "")
_mp3 = hg / "Oh Happy Day.mp3"; _mp3.write_bytes(b"x")
t._ton = tonspieler.Tonspieler(mci=_fake_mci)
plan[1].update({"datei": str(_mp3), "existiert": True, "typ": "audio"})
sb.z["datei"] = "Oh Happy Day.mp3"
_s = t.schnappschuss()
sb.gesendet.clear()
pruefe(_s["medium"]["typ"] == "audio" and _s["ton"] is None and t.befehl({"aktion": "sb_video_start"}) and not sb.gesendet
       and any(b.startswith(f'open "{_mp3}"') for b in _mci) and "play regie_ton" in _mci, f"Audio: Plugin spielt selbst ({_mci})")
_ton = t.schnappschuss()["ton"]
pruefe(_ton["laeuft"] and _ton["pos_s"] == 83 and _ton["dauer_s"] == 1547 and _ton["pfad_gleich"], f"Audio: Position ({_ton})")
plan[1].update({"datei": "", "existiert": False, "typ": "bild"})
sb.z["datei"] = "Lied.sng"
_ton = t.schnappschuss()["ton"]
pruefe(_ton["laeuft"] and not _ton["pfad_gleich"] and t.befehl({"aktion": "sb_ton_stop"}) and "close regie_ton" in _mci
       and t.schnappschuss()["ton"] is None, "Audio läuft weiter, wenn SongBeamer wechselt; Stopp über die Leiste")

print("6. OBS-Audioquellen als Kanal")
import obs_ton


class ObsClient:
    gesendet = []
    offen = 0

    def __init__(self):
        ObsClient.offen += 1
        self.vol = {"Focusrite": -6.0, "Desktop-Audio": -20.0}
        self.stumm = {"Focusrite": False, "Desktop-Audio": True}

    def send(self, typ, daten=None, raw=False):
        ObsClient.gesendet.append((typ, daten))
        n = (daten or {}).get("inputName")
        if typ == "GetInputList":
            return {"inputs": [{"inputName": "Focusrite"}, {"inputName": "Desktop-Audio"}, {"inputName": "Logo"}]}
        if typ == "GetInputVolume":
            if n == "Logo":
                raise RuntimeError("kein Ton")
            return {"inputVolumeDb": self.vol[n]}
        if typ == "GetInputMute":
            return {"inputMuted": self.stumm[n]}
        if typ == "SetInputVolume":
            self.vol[n] = daten["inputVolumeDb"]
        if typ == "SetInputMute":
            self.stumm[n] = daten["inputMuted"]
        return {}

    def disconnect(self):
        ObsClient.offen -= 1


obs_ton.LEERLAUF_S = 0.6
obs_ton.TAKT_S = 0.05
ot = obs_ton.ObsTon(ObsClient)
m4 = mischer.Mischer(mk, tmp / "m4.json", obs=ot)
m4.schnappschuss()
time.sleep(0.4)
st = m4.schnappschuss()
pruefe(st["obs"]["alle"] == ["Focusrite", "Desktop-Audio"], f"Audioquellen erkannt, Bild-Quelle nicht ({st['obs']['alle']})")
m4.befehl({"aktion": "ton_obs_quelle", "name": "Focusrite", "an": True})
m4.schnappschuss()  # die App fragt laufend; erst dann wird die neue Quelle abgefragt
time.sleep(0.3)
k = [x for x in m4.schnappschuss()["kanaele"] if x["art"] == "obs"]
pruefe(len(k) == 1 and k[0]["werte"] == {"obs_vol": -60, "on": 1}, f"Kanal Focusrite: -6,0 dB, an ({k})")
m4.befehl({"aktion": "ton_setzen", "obs": "Focusrite", "param": "obs_vol", "wert": -125})
m4.befehl({"aktion": "ton_setzen", "obs": "Focusrite", "param": "on", "wert": 0})
time.sleep(0.3)
pruefe(("SetInputVolume", {"inputName": "Focusrite", "inputVolumeDb": -12.5}) in ObsClient.gesendet
       and ("SetInputMute", {"inputName": "Focusrite", "inputMuted": True}) in ObsClient.gesendet, "an OBS gesendet")
m4.befehl({"aktion": "ton_setzen", "obs": "Focusrite", "param": "obs_vol", "wert": -600})
time.sleep(0.3)
pruefe(("SetInputVolume", {"inputName": "Focusrite", "inputVolumeDb": -100.0}) in ObsClient.gesendet, "ganz unten = -unendlich")
pruefe(mischer.Mischer(mk, tmp / "m4.json").obs_quellen == ["Focusrite"], "Auswahl gespeichert")
time.sleep(1.2)
pruefe(ObsClient.offen == 0, "Verbindung nach Leerlauf zu")

print("6a. Pegel der OBS-Quellen")


class PegelClient:
    offen = 0

    def __init__(self, melden):
        PegelClient.offen += 1
        self.melden = melden
        self.worker = SimpleNamespace(is_alive=lambda: True)
        self.base_client = SimpleNamespace(ws=SimpleNamespace(close=self.zu))

    def zu(self):
        PegelClient.offen -= 1


pc = []
ot2 = obs_ton.ObsTon(ObsClient, lambda melden: pc.append(PegelClient(melden)) or pc[-1])
m4b = mischer.Mischer(SimpleNamespace(pult=None, verbunden=False, automatisch=False, kanaele=[]), tmp / "m4.json", obs=ot2)
m4b.schnappschuss(); m4b.pegel_stand(); time.sleep(0.3); m4b.schnappschuss()
pruefe(PegelClient.offen == 1, "Pegel-Verbindung nur bei Bedarf offen")
laut = [{"inputName": "Focusrite", "inputLevelsMul": [[0.01, 0.1, 0.1], [0.01, 0.05, 0.05]]}, {"inputName": "Desktop-Audio", "inputLevelsMul": [[1, 1, 1]]}]
pc[0].melden(laut)
p = m4b.pegel_stand()
pruefe(p["pegel"] is None and list(p["obs"]) == ["Focusrite"] and abs(p["obs"]["Focusrite"] - 40 / 60) < 0.01, f"-20 dB = 2/3 der Skala, auch ohne Pult ({p['obs']})")
pc[0].melden([{"inputName": "Focusrite", "inputLevelsMul": []}])
pruefe(0.5 < m4b.pegel_stand()["obs"]["Focusrite"] <= 0.67, "faellt sanft ab")
ot2.stand["Focusrite"]["stumm"] = True
pruefe(m4b.pegel_stand()["obs"]["Focusrite"] == 0.0, "stumm = kein Pegel")
time.sleep(1.4)
pruefe(PegelClient.offen == 0 and ObsClient.offen == 0, "ohne Zuschauer beide Verbindungen zu")

print("6b. Ansichten (Layout) und EQ-Vorlagen – kein Szenenspeicher")
m4.befehl({"aktion": "ton_ansicht_merken", "name": "Band", "daten": {"reihe": ["Kanzel", "Focusrite"], "aus": ["Altar"], "breite": "4"}})
pruefe(m4.schnappschuss()["ansichten"]["Band"] == {"reihe": ["Kanzel", "Focusrite"], "aus": ["Altar"], "breite": "4"}, "Ansicht gemerkt")
pruefe("Band" in mischer.Mischer(mk, tmp / "m4.json").ansichten, "Ansicht bleibt nach Neustart")
m4.befehl({"aktion": "ton_ansicht_loeschen", "name": "Band"})
pruefe(m4.schnappschuss()["ansichten"] == {}, "Ansicht gelöscht")
mp = mischer.Mischer(mk, tmp / "m5.json")
mp.werte[17] = {"fader": 700, "on": 1, "low_g": 30}
mp.befehl({"aktion": "ton_eq_merken", "name": "Sprache", "kanal": 17})
pruefe(mp.eq_vorlagen == {}, "halb bekannter EQ wird nicht gemerkt")
eq = {p: 10 for p in mischer.EQ_PARAMS}; eq["eq_on"] = 1
mp.werte[17] = {"fader": 700, **eq}
mp.befehl({"aktion": "ton_eq_merken", "name": "Sprache", "kanal": 17})
pruefe(mp.eq_vorlagen.get("Sprache") == eq, "EQ-Vorlage gemerkt (ohne Fader)")
mp.werte[18] = {"fader": 500, **eq, "low_g": -30}
pruefe(mp.eq_anwenden("Sprache", 18) == 1 and mp.werte[18]["fader"] == 500, "auf anderen Kanal: nur der abweichende EQ-Wert, Fader bleibt")
# global ueber den gemeinsamen Ordner (OneDrive): zwei Rechner sehen dieselben Vorlagen
_gem = tmp / "OneDrive" / "Regie-Plugin"; _gem.mkdir(parents=True)
mp.gemeinsam = lambda: _gem
mp.eq_abgleichen(sofort=True)
pruefe(json.loads((_gem / "eq_vorlagen.json").read_text(encoding="utf-8"))["vorlagen"] == {"Sprache": eq},
       "bisherige Vorlagen wandern in den gemeinsamen Ordner")
rechner2 = mischer.Mischer(mk, tmp / "rechner2.json"); rechner2.gemeinsam = lambda: _gem
pruefe(rechner2.schnappschuss()["eq_vorlagen"] == {"Sprache": eq}, "anderer Rechner sieht die Vorlage")
rechner2.werte[3] = {**eq, "low_g": -60}
rechner2.befehl({"aktion": "ton_eq_merken", "name": "Gesang", "kanal": 3})
time.sleep(0.05)
mp.eq_abgleichen(sofort=True)
pruefe(set(mp.eq_vorlagen) == {"Sprache", "Gesang"}, f"Vorlage vom anderen Rechner kommt an ({sorted(mp.eq_vorlagen)})")
mp.befehl({"aktion": "ton_eq_loeschen", "name": "Sprache"})
rechner2.eq_abgleichen(sofort=True)
pruefe(set(rechner2.eq_vorlagen) == {"Gesang"}, "Löschen gilt auch auf dem anderen Rechner")
pruefe(set(mischer.Mischer(mk, tmp / "m5.json").eq_vorlagen) == {"Gesang"}, "lokale Kopie für ohne OneDrive")

print("7. Abhoeren")
import abhoeren


def quelle():
    for i in range(10000):
        yield bytes([i % 256]) * (abhoeren.BLOCK * 4)
        time.sleep(0.005)


abhoeren.LEERLAUF_S = 0.3
ab = abhoeren.Abhoeren(quelle=quelle)
pruefe(ab.bereit() == "", "mit Quelle bereit")
pruefe("nicht eingerichtet" in abhoeren.Abhoeren("").bereit(), "ohne Geraet: aus (nie Raum-Lautsprecher raten)")
h1, h2 = ab.hoeren(), ab.hoeren()
b1, b2 = next(h1), next(h2)
pruefe(len(b1) == abhoeren.BLOCK * 4 and len(b2) == len(b1), "zwei Hoerer bekommen Bloecke")
h1.close(); h2.close()
time.sleep(0.8)
pruefe(not ab._faden.is_alive(), "niemand hoert mehr: Aufnahme beendet")


def kaputt():
    raise RuntimeError("Ausgabegerät „CABLE“ nicht gefunden")
    yield b""


ab2 = abhoeren.Abhoeren(quelle=kaputt)
_tw = SimpleNamespace(geraet_fest="", geraet_name="", quelle="")
_ot = SimpleNamespace(gewuenscht=["Glocken"], stand={}, gefragt=[], anfragen=lambda n: _ot.gefragt.append(n))
ab3 = abhoeren.Abhoeren(waechter=_tw, obs=_ot)
pruefe("noch nicht" in ab3.bereit(), "ohne Geraet: OBS-Tonquelle noch unbekannt")
_tw.quelle, _tw.geraet_name = "Pult", "Analogue 1 + 2"
pruefe(ab3.bereit() == "" and ab3.info() == {"art": "eingang", "quelle": "Pult"}, "Eingang der OBS-Quelle wird benutzt, nichts einzurichten")
pruefe(ab3._lautstaerke() == 1 and ab3._lautstaerke() == 1 and _ot.gefragt == [["Glocken", "Pult"]], "Lautstaerke unbekannt: unveraendert, OBS nur ab und zu gefragt")
_ot.stand["Pult"] = {"db": -20.0, "stumm": False}
pruefe(abs(ab3._lautstaerke() - 0.1) < 1e-9, "-20 dB in OBS: ein Zehntel")
_ot.stand["Pult"]["stumm"] = True
pruefe(ab3._lautstaerke() == 0, "stumm in OBS: still")
pruefe(list(ab2.hoeren()) == [] and "CABLE" in ab2.fehler, "Fehler kommt an, Hoerer endet")

print("8. Pegelanzeige")
import mischpult
_pp = Pult(); _pm = mischer.Mischer(SimpleNamespace(pult=_pp, verbunden=True, automatisch=False, kanaele=[]), tmp / "pegel.json")
_pm._anmelden()
pruefe(_pm.pegel_stand() == {"pegel": None, "max": 32, "obs": {}} and _pp.lang == [mischer.PEGEL_ANFRAGE], "erste Abholung fragt beim Pult an, noch keine Pegel")
_pm.pegel_stand()
pruefe(len(_pp.lang) == 1, "nicht bei jeder Abholung neu anfragen")
_meldung = bytes([0xF0, 0x43, 0x10, 0x3E, 0x0D, 0x21, 0, 0, 0] + [x for n in range(32) for x in (min(32, n), 0)] + [0xF7])
pruefe(mischpult.meldung_schluessel(_meldung) == ("pegel", 0), "Pegel-Meldung hat einen festen Schluessel (sonst waechst die Liste)")
pruefe(mischpult.meldung_schluessel(bytes.fromhex("F043103E7F011C0010000000067FF7"))[0].startswith("sx:"), "Fader-Meldung bleibt Parameter Change")
for b in _pp.beobachter:
    b("pegel", 0, _meldung)
_st = _pm.pegel_stand()["pegel"]
pruefe(_st is not None and len(_st) == 32 and _st[0] == 0 and _st[5] == 5 and _st[31] == 31, "Pegel je Kanal gelesen")
_pm._pegel_zeit -= 5
pruefe(_pm.pegel_stand()["pegel"] is None, "alte Pegel gelten als weg")
_pm._pegel_angefragt -= 10
_pm.pegel_stand()
pruefe(len(_pp.lang) == 2, "nach 8 s erneut angefragt (das Pult schickt nur ~10 s)")

print("9. Mikro-Automatik und Ton-Teil sehen denselben Stand")
_mp = mischpult.Mischpult(); _mp.aus = 1
_mp.w = SimpleNamespace(midiOutShortMsg=lambda h, m: 0)
_ms = mischer.Mischer(SimpleNamespace(pult=_mp, verbunden=True, automatisch=False, kanaele=[]), tmp / "gemeinsam.json")
_ms._anmelden()
_mp.schalten("cc:1:84", True)
pruefe(_ms.werte.get(21, {}).get("on") == 1, "Automatik schaltet Kanal 21 an: Ton-Teil zeigt es sofort")
_mp.schalten("cc:1:84", False)
pruefe(_ms.werte[21]["on"] == 0, "... und aus")
_ms.setzen(21, "on", 1)
pruefe(_mp.ist_an("cc:1:84") is True, "in der App eingeschaltet: die Automatik weiss es")
_ms.setzen(21, "on", 0)
pruefe(_mp.ist_an("cc:1:84") is False, "in der App ausgeschaltet: die Automatik weiss es")
_ms._sysex_meldung(_ms.vorlagen["on"]["kopf"] + "10", 1)
pruefe(_mp.ist_an("cc:1:80") is True and _ms.werte[17]["on"] == 1, "Antwort auf eine Abfrage (Kanal 17 an) kennt auch die Automatik")
_mp.fader_setzen("cc:1:21", 0.5)
pruefe(abs(_ms.werte[21].get("fader", 0) - 512) <= 2, f"Fader der Automatik im Ton-Teil sofort ({_ms.werte[21].get('fader')})")

print("12. Summen-Fader: Raum = Bus 1-4 zusammen, Bus/Aux einzeln, ohne ON (Nutzer, 25.12.2026)")
_ps = Pult()
_mk = SimpleNamespace(pult=_ps, verbunden=True, automatisch=False, soll=lambda: {}, kanaele=[])
_su = mischer.Mischer(_mk, tmp / "summen.json")
pruefe(_su.schnappschuss()["summen"]["raum"] is None, "Stand anfangs unbekannt")
mischer.SUMMEN_ABFRAGE_S = 0
_su.summen_abfragen()
mischer.SUMMEN_ABFRAGE_S = 1e9
pruefe(len(_ps.lang) == 16 and all(b[2] == 0x30 and b[6] in (0x2B, 0x39) for b in _ps.lang), f"Abfrage Bus 1-8 + Aux 1-8 ({len(_ps.lang)})")
for i, v in enumerate((800, 600, 0, 700)):  # Pult meldet Bus 1-4 (Bus 3 ganz unten)
    _ps.melden(f"sx:43103e7f012b00{i:02x}", v)
_ps.melden("sx:43103e7f013900" + "02", 300)  # Aux 3
st = _su.schnappschuss()["summen"]
pruefe(st["raum"] == 800 and next(e for e in st["einzeln"] if e["typ"] == "aux" and e["nr"] == 3)["fader"] == 300, "Meldungen kommen an")
_ps.lang.clear()
_su.befehl({"aktion": "ton_summe", "typ": "raum", "wert": 900})
neu = {(b[8], (b[11] << 7) | b[12]) for b in _ps.lang}
pruefe(neu == {(0, 900), (1, 700), (2, 0), (3, 800)}, f"Raum hoch: alle um denselben Betrag, ganz unten bleibt unten ({sorted(neu)})")
_ps.lang.clear()
_su.befehl({"aktion": "ton_summe", "typ": "aux", "nr": 3, "wert": 512})
pruefe(len(_ps.lang) == 1 and _ps.lang[0][6] == 0x39 and _ps.lang[0][8] == 2, "Aux 3 einzeln")
_ps.lang.clear()
_su.befehl({"aktion": "ton_summe", "typ": "bus", "nr": 9, "wert": 512})
_su.befehl({"aktion": "ton_summe", "typ": "on", "nr": 1, "wert": 0})
pruefe(not _ps.lang, "Bus 9 und ON gibt es nicht")

print("13. Monitor-Mix: Aux-Sends je Kanal (Nutzer, 01.01.2027)")
_pm = Pult()
_mm = mischer.Mischer(SimpleNamespace(pult=_pm, verbunden=True, automatisch=False, soll=lambda: {},
                                      kanaele=[{"name": "Gitarre", "kanal": "5"}, {"name": "Gesang", "kanal": "6"},
                                               {"name": "Gesang 2", "kanal": "6"}, {"name": "PC", "kanal": "25-26"},
                                               {"name": "Beamer", "kanal": ""}]), tmp / "monitor.json")
st = _mm.monitor_stand(1, ["Gesang"], {"Gitarre": "Solo"})
pruefe([k["nr"] for k in st["kanaele"]] == [5, 6, 25], f"nur Pult-Kanäle, jeder einmal, Paar über den ersten ({[k['nr'] for k in st['kanaele']]})")
pruefe(st["kanaele"][0]["anzeige"] == "Solo" and st["kanaele"][1]["relevant"] and not st["kanaele"][0]["relevant"], "Name für heute, im Gottesdienst")
time.sleep(0.1)
pruefe(sorted((b[7], b[8]) for b in _pm.lang) == [(2, 4), (2, 5), (2, 24)] and all(b[2] == 0x30 and b[6] == 0x23 for b in _pm.lang),
       "Abfrage: Element 0x23, Parameter 2 = Aux 1, je Kanal")
_pm.lang.clear()
_mm.monitor_stand(1)
time.sleep(0.1)
pruefe(not _pm.lang, "nicht bei jedem Blick neu abfragen")
_pm.melden("sx:43103e7f0123" + "05" + "04", 700)   # Aux 2, Kanal 5
_pm.melden("sx:43103e7f0123" + "03" + "04", 500)   # Parameter 3: kein Send-Pegel
pruefe(_mm.sends == {(2, 5): 700}, f"Meldung vom Pult: Aux 2 Kanal 5 ({_mm.sends})")
_mm.befehl({"aktion": "ton_send", "aux": 2, "kanal": 6, "wert": 823})
b = _pm.lang[-1]
pruefe(b[6:9] == bytes([0x23, 5, 5]) and (b[11] << 7 | b[12]) == 823, "Send setzen: richtige Adresse, Wert")
_mm.befehl({"aktion": "ton_send_an", "aux": 2, "kanal": 5, "an": False})
pruefe(_mm.sends[(2, 5)] == 0 and _mm.send_vorher[(2, 5)] == 700, "Aus: −∞, alter Wert gemerkt")
pruefe(mischer.Mischer(_mm.mikros, tmp / "monitor.json").send_vorher.get((2, 5)) == 700, "gemerkt auch nach Neustart")
st = _mm.monitor_stand(2)
pruefe(next(k for k in st["kanaele"] if k["nr"] == 5)["gemerkt"], "bleibt in der Liste (gemerkt)")
_mm.befehl({"aktion": "ton_send_an", "aux": 2, "kanal": 5, "an": True})
pruefe(_mm.sends[(2, 5)] == 700 and (2, 5) not in _mm.send_vorher, "An: alter Wert zurück")
_mm.befehl({"aktion": "ton_send_an", "aux": 3, "kanal": 6, "an": True})
pruefe(_mm.sends[(3, 6)] == mischer.SEND_STANDARD, "An ohne gemerkten Wert: etwa −10 dB")
n = len(_pm.lang)
_mm.befehl({"aktion": "ton_send", "aux": 9, "kanal": 5, "wert": 1})
_mm.befehl({"aktion": "ton_send", "aux": 1, "kanal": 33, "wert": 1})
pruefe(len(_pm.lang) == n, "Aux 9 / Kanal 33 gibt es nicht")
pruefe(not _pm.kurz, "kein Control Change: ON und Fader des Kanals bleiben")

print()
print("FEHLER:", FEHLER)
sys.exit(1 if FEHLER else 0)
