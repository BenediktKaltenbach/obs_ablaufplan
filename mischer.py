"""Ton-Teil der Handy-App: Fader, ON, Pan und EQ der Kanaele aus mischpult.json fernsteuern.

Spricht das 01V96 ueber die Werks-CC-Tabelle an (pult_tabelle.py), also ohne Lernen. Die Kanaele
sind dieselben wie im Reiter Mikros (Name + Pult-Kanal).

Zustand: Das Pult meldet einen Wert erst, wenn sich etwas aendert. Bis dahin ist er unbekannt
(None). Die App verstellt Werte nur relativ zum bekannten Stand (Feinregler). So wirkt eine
falsch angenommene Kodierung nur auf die Anzeige und nie als Sprung.

Stand abfragen: Die CC-Tabelle kennt keine Anfrage, und die SysEx-Adressen (Parameter Change,
Element/Parameter-Nummer) veroeffentlicht Yamaha nicht. Das Pult schickt aber zu jeder Bewegung
beides: Control Change UND Parameter Change (beides unter MIDI -> SETUP Tx an). Kommen beide fast
gleichzeitig fuer denselben Kanal, ist die Parameter-Change-Adresse dieses Parameters gefunden
(automatisch, je Parametertyp einmal; gespeichert in mischer.json). Danach fragt das Plugin
alle Kanaele mit Parameter Request ab. AM PULT PRUEFEN.

Bekannt (Projekt kryops/01v96-remote, MIT): Fader = Element 0x1C, ON = 0x1A, Kopf 43 10 3E 7F 01 <Element> 00.
Alles andere (EQ, Pan, ATT) sucht das Plugin einmal selbst (`adressen_suchen`, Nutzer 22.12.2026): Es fragt die
ganze Adresstabelle eines freien, stummen Kanals ab, verstellt dort je Parameter kurz einen Wert ueber die
CC-Tabelle, sieht, welche Adresse sich aendert, und stellt den alten Wert sofort wieder her. Adressen gelten fuer
alle Kanaele und werden gespeichert - die Suche laeuft also nur einmal. AM PULT PRUEFEN.

Raum-Busse (Bus 1-4 = Raum): Die Zuweisung steht nicht in der CC-Tabelle. Sie wird einmal
gelernt (am Pult an einem Kanal Bus 1-4 umschalten) und dann fuer alle Kanaele benutzt, indem
das Kanal-Byte der Parameter-Change-Meldung ersetzt wird. AM PULT PRUEFEN.
"""

from __future__ import annotations

import json
import os
import logging
import re
import threading
import time
from pathlib import Path

from pult_tabelle import BAENDER, adressen, rueckwaerts

log = logging.getLogger("liedfilter")

# 14-bit-Paare (grob/fein) und ihre 7-bit-Gegenstuecke
PAARE = {"fader": ("fader_h", "fader_l"), "att": ("att_h", "att_l"),
         **{f"{b}_g": (f"{b}_g_h", f"{b}_g_l") for b in BAENDER}}
EINZELN = ("on", "pan", "eq_on", *[f"{b}_{x}" for b in BAENDER for x in ("q", "f")])
GRENZEN = {"fader": (0, 1023), "pan": (0, 127), "on": (0, 1), "eq_on": (0, 1), "att": (-8191, 8191),
           **{f"{b}_g": (-180, 180) for b in BAENDER}, **{f"{b}_q": (0, 127) for b in BAENDER},
           **{f"{b}_f": (0, 127) for b in BAENDER}}
LERNEN_S = 30          # hoechstens so lange; mit 4 Schaltern eines Kanals frueher fertig
LERNEN_RUHE_S = 1.0    # so lange nach dem letzten neuen Schalter noch warten
RAUM_BUSSE = 4
# Summen-Fader (Nutzer, 25.12.2026): Bus 1-4 als EIN Regler „Raum“, Antippen zeigt Bus 1-8 und Aux 1-8 einzeln.
# Adressen aus kryops/01v96-remote: Bus-Fader Element 0x2B, Aux-Fader 0x39, Index = Nummer - 1, Daten wie beim
# Kanal-Fader (10 bit). AM PULT PRUEFEN. Bewusst ohne ON (Nutzer: „On/Off sollte gar nicht existieren“).
SUMMEN = {"bus": ("43103e7f012b00", 8), "aux": ("43103e7f013900", 8)}
SUMMEN_ABFRAGE_S = 20
# Monitor-Mix fuer die Band (Nutzer, 01.01.2027, monitor.html): Aux-Send je Kanal. Nach kryops/01v96-remote:
# Element 0x23, Parameter 3 x Aux - 1, Kanal-Byte = Kanal - 1, Daten wie beim Kanal-Fader (10 bit). AM PULT PRUEFEN.
# „Aus“ in der Monitor-App = Send auf −∞, der alte Wert wird gemerkt („an“ holt ihn zurueck). Die ON-Taste des
# Kanals bleibt unberuehrt: sie schaltet auch Stream und Raum.
SEND_KOPF = "43103e7f0123"
AUX_ANZAHL = 8
SEND_STANDARD = 623      # „an“ ohne gemerkten Wert: etwa −10 dB
SEND_ABFRAGE_S = 20
PAAR_FENSTER_S = 0.08   # CC und Parameter Change derselben Bewegung kommen so dicht hintereinander
PAAR_NOETIG = 2          # so oft dieselbe Zuordnung gesehen -> gilt
EQ_PARAMS = ("eq_on", *[f"{b}_{x}" for b in BAENDER for x in ("g", "f", "q")])
ABFRAGE_ALLE_S = 20  # nur Sicherheitsnetz: Bewegungen am Pult kommen sofort. Mehr waere zu viel MIDI
#                     (alle Kanaele x alle Werte ~ 1-2 s Leitung; das Pult soll fuer Mikro-Schalten frei bleiben)
# Feste Adressen: Parameter -> (Kopf, Versatz), Wert = Rohwert + Versatz. Am 01V96 der Kirche abgefragt und
# geprueft (22.12.2026): Werks-EQ liefert Rohwerte F 36/72/96/112 = 125 Hz/1/4/10 kHz (Index 31/67/91/107),
# Q 23 = 0,7, 41 = Low-Shelf, 42 = High-Shelf, Gain/ATT in 0,1 dB. Niemand muss dafuer etwas drehen oder suchen.
# Pegelanzeige je Kanal (Nutzer, 23.12.2026). Nach kryops/01v96-remote: Anfrage F0 43 30 3E 0D 21 00 00 00 00 20 F7
# (32 Kanaele), danach schickt das Pult etwa 10 s lang laufend Pegel; Kanal n (0-31) steht im Byte 9 + 2n der
# Meldung (mit F0 gezaehlt), Wert 0-32. Nur solange die App die Pegel abholt. AM PULT PRUEFEN.
PEGEL_ANFRAGE = bytes.fromhex("F043303E0D210000000020F7")
PEGEL_ERNEUERN_S = 8      # vor Ablauf der ~10 s neu anfragen
PEGEL_FRISCH_S = 1.5      # aeltere Pegel gelten als weg
PEGEL_ERSTES_BYTE = 9
PEGEL_MAX = 32
_EQ_KOPF = "43103e7f0120"
BEKANNT = {"fader": ("43103e7f011c00", 0), "on": ("43103e7f011a00", 0), "pan": ("43103e7f011b00", 63), "att": ("43103e7f011d00", 0),
           "eq_on": (_EQ_KOPF + "0f", 0),
           **{f"{b}_{x}": (_EQ_KOPF + nr, v) for b, nummern in
              {"low": ("01", "02", "03"), "lomid": ("05", "06", "07"), "himid": ("08", "09", "0a"), "high": ("0b", "0c", "0d")}.items()
              for x, nr, v in zip(("q", "f", "g"), nummern, (0, -5, 0))}}
# Diese Werte laufen nur ueber Parameter Change: Ihre Control Changes sind am Pult anders skaliert (die CC-Tabelle
# streckt den ganzen Bereich auf 0-127 bzw. 14 bit), daher kamen falsche EQ-Werte an. Ein CC loest nur Nachfragen aus.
NUR_PC = {"pan", "att", *(f"{b}_{x}" for b in BAENDER for x in "gfq"), "eq_on"}
Q_ERLAUBT = {"low": [*range(41), 41, 44], "lomid": [*range(41)], "himid": [*range(41)], "high": [*range(41), 42, 43]}  # 41/42 Shelf, 44 HPF, 43 LPF
NACHFRAGE_S = 0.25
STAND_SCHLUESSEL = {"appTeil", "appNeben", "appTeilen", "tonKanaele", "tonBreite", "tonBreiteBreit", "tonAuswahl", "tonAb", "tonGrob", "tonDetail",
                    "ablauf-reiter", "liveBild", "liveFps", "vorBild"}
SUCH_ELEMENTE = range(0x00, 0x80)   # Parameter Request ueber alle Elemente ...
SUCH_PARAMETER = range(0x00, 0x10)  # ... und Parameter-Bytes eines Kanals (2048 Anfragen, ~5 s, nur einmal)
SUCH_ZIELE = {"pan": (20, 100), "att": (-60, -120), "eq_on": (1, 0),
              **{f"{b}_g": (60, -60) for b in BAENDER}, **{f"{b}_f": (40, 80) for b in BAENDER},
              **{f"{b}_q": (20, 60) for b in BAENDER}}
SUCH_PAUSE_S = 0.002
SUCH_ANTWORT_S = 0.4   # so lange auf Antworten warten (Tabelle: 1 s)
SUCH_STELLEN_S = 0.15  # nach dem Verstellen kurz warten
SUCH_ZURUECK_VERSUCHE = 4
SELBST_SUCHEN = True   # Tests schalten das ab
ABFRAGE_WARTE_S = 1.0  # so lange auf die letzten Antworten warten
SZENE_WARTE_S = 1.0  # nach Szenenaufruf am Pult so bald neu abfragen      # Ton-Teil offen: hoechstens so oft alles abfragen


def _norm(kopf: str) -> str:
    """Kopf ohne Kanal-Byte vereinheitlichen: Geraetenummer (1n) und Modell-Byte (0D oder 7F) egal."""
    try:
        b = bytearray(bytes.fromhex(kopf))
    except ValueError:
        return kopf
    if len(b) >= 4 and b[0] == 0x43:
        b[1], b[3] = 0x10, 0x7F
    return b.hex()


def _roh_bytes(wert: int) -> bytes:
    """28-bit-Rohwert -> 4 Datenbytes zu 7 bit (wie in der Meldung)."""
    wert &= (1 << 28) - 1
    return bytes([(wert >> 21) & 0x7F, (wert >> 14) & 0x7F, (wert >> 7) & 0x7F, wert & 0x7F])


def _14_zu_wert(param: str, h: int, l: int) -> int:
    v = (h << 7) | l
    if param == "fader":
        return v >> 4  # 10 bit (0-1023), links ausgerichtet - AM PULT PRUEFEN
    return v - 16384 if v >= 8192 else v  # Gain/ATT mit Vorzeichen, 0,1 dB - AM PULT PRUEFEN


def _wert_zu_14(param: str, w: int) -> tuple[int, int]:
    v = (w << 4) if param == "fader" else (w & 0x3FFF)
    return (v >> 7) & 0x7F, v & 0x7F


def _stand_pruefen(d) -> dict[str, str]:
    """Ansicht der App: nur bekannte Schluessel, nur kurze Texte."""
    if not isinstance(d, dict):
        return {}
    return {k: v for k, v in d.items() if k in STAND_SCHLUESSEL and isinstance(v, str) and len(v) <= 8000}


class Mischer:
    def __init__(self, mikros, datei: Path | None = None, obs=None):
        self.mikros = mikros  # mikros.Mikros (Kanaele, pult, verbunden)
        self.obs = obs        # obs_ton.ObsTon oder None
        self.obs_quellen: list[str] = []  # OBS-Audioquellen, die als Kanal erscheinen
        # Pult-Szenen: nur laden (Program Change), nie speichern; hier stehen bloss die Namen dazu
        self.szenen: dict[int, str] = {}
        self.szene_laedt: int | None = None
        self._pc_gesehen = 0  # Program Changes vom Pult (Bestaetigung eines Szenenwechsels)
        self.app_stand: dict[str, str] = {}  # zuletzt benutzte Ansicht der App (fuer neue Geraete/Adressen)
        self.ansichten: dict[str, dict] = {}   # Name -> {"reihe": [...], "aus": [...], "breite": "auto"}
        self.eq_vorlagen: dict[str, dict] = {}  # Name -> {"eq_on": 1, "low_g": ..., ...}
        # EQ-Vorlagen gelten ueberall (Nutzer, 23.12.2026): alle Kanaele, alle Geraete und - ueber den gemeinsamen
        # Ordner (OneDrive <Ablauf-Ordner>\Regie-Plugin\eq_vorlagen.json) - alle Rechner. Ohne ihn: nur mischer.json.
        self.gemeinsam = None  # Funktion -> Path | None (Ablauf.gemeinsam), von liedfilter.py gesetzt
        self._eq_mtime: float | None = None
        self._eq_geprueft = 0.0
        self.datei = Path(datei) if datei else Path(__file__).with_name("mischer.json")
        self.lock = threading.RLock()
        self.werte: dict[int, dict[str, int]] = {}      # Pult-Kanal -> Parameter -> Wert
        self._halb: dict[tuple[int, str], int] = {}     # (Kanal, "fader_h") -> 7 bit
        self._rueck = rueckwaerts()
        self.vorlagen: dict[str, dict] = {}  # Parameter -> {"kopf": hex ohne Kanal-Byte, "versatz": int}
        self._kopf_param: dict[str, str] = {}
        self._cc_neu: list[tuple[float, int, str]] = []      # (Zeit, Kanal, Parameter)
        self._sx_neu: list[tuple[float, bytes, int]] = []    # (Zeit, Kopf mit Kanal-Byte, Wert)
        self._kandidaten: dict[tuple[str, str], list[int]] = {}  # (Parameter, Kopf) -> beobachtete Versaetze
        self._abgefragt = 0.0
        self.raum: list[dict] = []    # gelernte Bus-Vorlagen: {"kopf": hex ohne Kanal-Byte, "an": Wert}
        self.summen: dict[tuple[str, int], int] = {}  # ("bus"|"aux", 1-8) -> Fader 0-1023, vom Pult gemeldet
        self._summen_gefragt = 0.0
        self.sends: dict[tuple[int, int], int] = {}        # (Aux 1-8, Pult-Kanal) -> Send 0-1023, vom Pult gemeldet
        self.send_vorher: dict[tuple[int, int], int] = {}  # „aus“ in der Monitor-App: Wert davor
        self._sends_gefragt: dict[int, float] = {}
        self.raum_kanal_byte = -1     # Position des Kanal-Bytes im Kopf (vom Ende), siehe _lernen_auswerten
        self.lernen_bis = 0.0
        self._gelernt: list[tuple[str, int]] = []
        self._gelernt_um = 0.0
        self.lern_ergebnis: dict | None = None  # {"text", "fehler"} des letzten Lernens, bleibt im Menue stehen
        self.meldung: dict | None = None
        self.version = 0
        self._fang: dict[tuple[str, int], int] | None = None  # waehrend der Adresssuche: (Kopf, Kanal-Byte) -> Rohwert
        self.suche = ""            # "" | "laeuft" | Ergebnis-Text
        self._gesucht = False      # einmal je Start von selbst
        self._laden()
        for param, (kopf, versatz) in BEKANNT.items():  # geht vor frueher Gelerntem (dessen Versatz war falsch)
            self.vorlagen[param] = {"kopf": kopf, "versatz": versatz}
        self._nachfragen_laeuft: set[tuple[int, str]] = set()
        self._offen: set[tuple[str, int]] | None = None  # laufende Abfrage: noch ohne Antwort
        self._abgleich_lock = threading.Lock()
        self.abfrage: dict | None = None  # Ergebnis der letzten Abfrage (fuers Menue)
        self._kopf_param = {v["kopf"]: k for k, v in self.vorlagen.items()}
        self._angemeldet = None
        self.pegel: list[int] = []        # je Pult-Kanal 1-32 (Index 0 = Kanal 1)
        self._pegel_zeit = 0.0
        self._pegel_angefragt = 0.0

    # --- Datei -------------------------------------------------------------------
    def _laden(self) -> None:
        try:
            d = json.loads(self.datei.read_text(encoding="utf-8"))
        except OSError:
            return
        except ValueError:
            # kaputt (z. B. Strom weg beim Schreiben): beiseitelegen statt beim naechsten Speichern leer zu ueberschreiben
            ziel = self.datei.with_name(self.datei.name + ".kaputt-" + time.strftime("%Y%m%d-%H%M%S"))
            try:
                self.datei.replace(ziel)
                log.warning("Mischer: %s war nicht lesbar - aufgehoben als %s", self.datei.name, ziel.name)
            except OSError:
                pass
            return
        self.raum = [r for r in d.get("raum", []) if isinstance(r, dict) and r.get("kopf")]
        self.vorlagen = {str(k): {"kopf": _norm(str(v["kopf"])), "versatz": int(v.get("versatz", 0))}
                         for k, v in d.get("vorlagen", {}).items() if isinstance(v, dict) and v.get("kopf")}
        self._kopf_param = {v["kopf"]: k for k, v in self.vorlagen.items()}
        self.obs_quellen = [str(n) for n in d.get("obs_quellen", []) if n]
        self.szenen = {int(k): str(v) for k, v in d.get("szenen", {}).items() if str(k).isdigit() and int(k) <= 99}
        self.app_stand = _stand_pruefen(d.get("app_stand"))
        self.ansichten = {str(k): v for k, v in d.get("ansichten", {}).items() if isinstance(v, dict)}
        self.eq_vorlagen = {str(k): {p: int(w) for p, w in v.items() if p in EQ_PARAMS}
                            for k, v in d.get("eq_vorlagen", {}).items() if isinstance(v, dict)}
        for k, v in (d.get("send_vorher") or {}).items():
            try:
                a, n = (int(x) for x in str(k).split(":"))
                self.send_vorher[(a, n)] = max(1, min(1023, int(v)))
            except (TypeError, ValueError):
                continue

    def _speichern(self) -> None:
        try:
            neu = self.datei.with_suffix(".tmp")  # erst ganz schreiben, dann ersetzen: nie eine halbe Datei
            neu.write_text(json.dumps({"raum": self.raum, "vorlagen": self.vorlagen, "obs_quellen": self.obs_quellen,
                                              "ansichten": self.ansichten, "eq_vorlagen": self.eq_vorlagen,
                                              "szenen": {str(k): v for k, v in sorted(self.szenen.items())},
                                              "send_vorher": {f"{a}:{n}": v for (a, n), v in sorted(self.send_vorher.items())},
                                              "app_stand": self.app_stand}, ensure_ascii=False, indent=1), encoding="utf-8")
            neu.replace(self.datei)
        except OSError as fehler:
            log.warning("Mischer: %s nicht gespeichert: %s", self.datei.name, fehler)

    # --- Pult --------------------------------------------------------------------
    @property
    def pult(self):
        return getattr(self.mikros, "pult", None)

    def _anmelden(self) -> None:
        """Beim Pult als Beobachter eintragen (einmal; das Pult-Objekt bleibt dasselbe)."""
        p = self.pult
        if p is not None and self._angemeldet is not p:
            p.beobachter.append(self.meldung_vom_pult)
            if hasattr(p, "mitleser"):
                p.mitleser.append((self, self._mitlesen))
            self._angemeldet = p

    def _mitlesen(self, schluessel: str, wert: int) -> None:
        """Die Mikro-Automatik hat ON oder Fader geschaltet: gleich zeigen, nicht erst bei der naechsten Abfrage."""
        if schluessel.startswith("cc:"):
            _, ch, cc = schluessel.split(":")
            ziel = self._rueck.get((int(ch), int(cc)))
            if ziel and ziel[1] in ("on", "fader_h", "fader_l"):
                self._setze_roh(ziel[0], ziel[1], wert)

    def meldung_vom_pult(self, schluessel: str, wert: int, roh: bytes = b"") -> None:
        if schluessel.startswith("cc:"):
            _, ch, cc = schluessel.split(":")
            ziel = self._rueck.get((int(ch), int(cc)))
            if ziel:
                teil = next((p for p, hl in PAARE.items() if ziel[1] in hl), ziel[1])
                if self._nur_pc(teil):
                    self._nachfragen(ziel[0], teil)
                else:
                    self._setze_roh(ziel[0], ziel[1], wert)
        elif schluessel == "pegel":
            self._pegel_melden(roh)
        elif schluessel.startswith("sx:"):
            self._sysex_meldung(schluessel[3:], wert)
        elif schluessel.startswith("pc:"):
            # Szene am Pult aufgerufen: alle Werte springen, ohne einzelne Meldungen -> gleich neu abfragen
            # (kurz warten, bis das Pult die Szene geladen hat)
            self._pc_gesehen += 1
            self._abgefragt = time.monotonic() - ABFRAGE_ALLE_S + SZENE_WARTE_S

    @staticmethod
    def _nur_pc(param: str) -> bool:
        return param in NUR_PC and param in BEKANNT

    def _nachfragen(self, kanal: int, param: str) -> None:
        """Den echten Wert gleich beim Pult erfragen (kurz gesammelt, damit Drehen nicht flutet)."""
        with self.lock:
            if (kanal, param) in self._nachfragen_laeuft:
                return
            self._nachfragen_laeuft.add((kanal, param))

        def los() -> None:
            with self.lock:
                self._nachfragen_laeuft.discard((kanal, param))
            p = self.pult
            if p is not None and getattr(p, "aus", None):
                self._anfrage(self.vorlagen[param]["kopf"], kanal - 1)
        t = threading.Timer(NACHFRAGE_S, los)
        t.daemon = True
        t.start()

    def _setze_roh(self, kanal: int, teil: str, wert: int) -> None:
        with self.lock:
            for param, (h, l) in PAARE.items():
                if teil in (h, l):
                    self._halb[(kanal, teil)] = wert
                    gh, gl = self._halb.get((kanal, h)), self._halb.get((kanal, l), 0)
                    if gh is not None:
                        self.werte.setdefault(kanal, {})[param] = _14_zu_wert(param, gh, gl)
                    break
            else:
                param = teil
                self.werte.setdefault(kanal, {})[teil] = (1 if wert >= 64 else 0) if teil in ("on", "eq_on") else wert
            self.version += 1
            if param not in self.vorlagen and not any(c[1:] == (kanal, param) for c in self._cc_neu):
                self._cc_neu.append((time.monotonic(), kanal, param))  # grob/fein: eine Bewegung
        self._paaren()

    def _senden_cc(self, ch: int, cc: int, wert: int) -> bool:
        p = self.pult
        if p is None or not getattr(p, "aus", None):
            return False
        ok = p.w.midiOutShortMsg(p.aus, (0xB0 | (ch - 1)) | (cc << 8) | ((wert & 0x7F) << 16)) == 0
        if ok and hasattr(p, "merken"):
            p.merken(f"cc:{ch}:{cc}", wert & 0x7F, self)
        return ok

    def setzen(self, kanal: int, param: str, wert: int) -> bool:
        """Wert absolut senden (Fader 0-1023, Gain in 0,1 dB, Q/F/Pan 7 bit, on/eq_on 0/1)."""
        adr = adressen(kanal)
        if not adr or param not in GRENZEN:
            return False
        lo, hi = GRENZEN[param]
        wert = max(lo, min(hi, int(wert)))
        if self._nur_pc(param):
            if param.endswith("_q"):  # nur Stufen, die es am Pult gibt
                wert = min(Q_ERLAUBT[param[:-2]], key=lambda q: abs(q - wert))
            elif param.endswith("_f"):
                wert = min(119, wert)
            elif param == "att":
                wert = max(-960, min(120, wert))
            elif param == "pan":
                wert = min(126, wert)
            p, v = self.pult, self.vorlagen[param]
            ok = p is not None and bool(getattr(p, "aus", None)) and self._aendern(v["kopf"], kanal - 1, wert - v["versatz"])
            if ok:
                self._nachfragen(kanal, param)  # zeigen, was das Pult wirklich genommen hat
        elif param in PAARE:
            h, l = _wert_zu_14(param, wert)
            ok = self._senden_cc(*adr[PAARE[param][0]], h) and self._senden_cc(*adr[PAARE[param][1]], l)
            if ok:
                with self.lock:
                    self._halb[(kanal, PAARE[param][0])], self._halb[(kanal, PAARE[param][1])] = h, l
        else:
            ok = self._senden_cc(*adr[param], 127 if (param in ("on", "eq_on") and wert) else wert)
        if ok:
            with self.lock:
                self.werte.setdefault(kanal, {})[param] = wert
                self.version += 1
        return ok

    def summen_stand(self) -> dict:
        """Fuer die App: Raum (Fader = der hoechste von Bus 1-4) und alle Bus-/Aux-Summen einzeln (None = unbekannt)."""
        with self.lock:
            einzeln = [{"typ": t, "nr": i, "fader": self.summen.get((t, i))} for t, (_, n) in SUMMEN.items() for i in range(1, n + 1)]
        raum = [e["fader"] for e in einzeln if e["typ"] == "bus" and e["nr"] <= RAUM_BUSSE and e["fader"] is not None]
        return {"raum": max(raum) if raum else None, "einzeln": einzeln}

    def summe_setzen(self, typ: str, nr: int, wert: int) -> bool:
        """Eine Summe setzen; typ "raum": Bus 1-4 um denselben Betrag (Abstand bleibt, ganz unten bleibt unten,
        unbekannte bekommen den Wert selbst)."""
        p = self.pult
        if p is None or not getattr(p, "aus", None):
            return False
        wert = max(0, min(1023, int(wert)))
        if typ == "raum":
            with self.lock:
                alt = {i: self.summen.get(("bus", i)) for i in range(1, RAUM_BUSSE + 1)}
            bekannt = [v for v in alt.values() if v is not None]
            d = wert - max(bekannt) if bekannt else 0
            neu = {("bus", i): (wert if v is None else v if v == 0 and d > 0 else max(0, min(1023, v + d))) for i, v in alt.items()}
        elif typ in SUMMEN and 1 <= nr <= SUMMEN[typ][1]:
            neu = {(typ, nr): wert}
        else:
            return False
        ok = True
        for (t, i), v in neu.items():
            ok &= self._aendern(SUMMEN[t][0], i - 1, v)
        if ok:
            with self.lock:
                self.summen.update(neu)
                self.version += 1
        return ok

    def summen_abfragen(self) -> None:
        """Stand aller Bus-/Aux-Summen beim Pult erfragen (hoechstens alle SUMMEN_ABFRAGE_S, nur wenn die App schaut)."""
        p = self.pult
        if p is None or not getattr(p, "aus", None) or time.monotonic() - self._summen_gefragt < SUMMEN_ABFRAGE_S:
            return
        self._summen_gefragt = time.monotonic()
        for kopf, n in SUMMEN.values():
            for i in range(n):
                b = bytearray(bytes.fromhex(kopf) + bytes([i]))
                b[1] = 0x30 | (b[1] & 0x0F)
                p._sysex(b"\xF0" + bytes(b) + b"\xF7")
                time.sleep(0.002)

    # --- Monitor-Mix (Aux-Sends) ----------------------------------------------------
    @staticmethod
    def _send_kopf(aux: int) -> str:
        return SEND_KOPF + f"{3 * aux - 1:02x}"

    def send_setzen(self, aux: int, kanal: int, wert: int) -> bool:
        p = self.pult
        if not (1 <= aux <= AUX_ANZAHL and 1 <= kanal <= 32) or p is None or not getattr(p, "aus", None):
            return False
        wert = max(0, min(1023, int(wert)))
        if not self._aendern(self._send_kopf(aux), kanal - 1, wert):
            return False
        with self.lock:
            self.sends[(aux, kanal)] = wert
            weg = self.send_vorher.pop((aux, kanal), None) if wert > 0 else None
            self.version += 1
        if weg is not None:
            self._speichern()
        return True

    def send_an(self, aux: int, kanal: int, an: bool) -> bool:
        """An/Aus der Monitor-App: aus = −∞ und den Wert merken, an = gemerkten Wert zurueck."""
        with self.lock:
            ist = self.sends.get((aux, kanal))
            ziel = self.send_vorher.get((aux, kanal), SEND_STANDARD) if an else 0
        if an and ist:
            return True  # schon an
        if not an and ist == 0:
            return True
        if not self.send_setzen(aux, kanal, ziel):
            return False
        if not an and ist:
            with self.lock:
                self.send_vorher[(aux, kanal)] = ist
            self._speichern()
        return True

    def sends_abfragen(self, aux: int, kanaele: list[int] | None = None, sofort: bool = False) -> None:
        """Sends eines Aux beim Pult erfragen (hoechstens alle SEND_ABFRAGE_S, nur solange die Monitor-App schaut)."""
        p = self.pult
        if not 1 <= aux <= AUX_ANZAHL or p is None or not getattr(p, "aus", None):
            return
        if not sofort and time.monotonic() - self._sends_gefragt.get(aux, 0.0) < SEND_ABFRAGE_S:
            return
        self._sends_gefragt[aux] = time.monotonic()
        for k in (kanaele if kanaele is not None else self._alle_kanaele()):
            self._anfrage(self._send_kopf(aux), k - 1)

    def monitor_stand(self, aux: int, relevant: list[str] | None = None, namen: dict | None = None) -> dict:
        """Fuer die Monitor-App: nur Pult-Kanaele, mit Send, gemerktem „aus“ und ob sie im Gottesdienst vorkommen."""
        self._anmelden()
        aux = max(1, min(AUX_ANZAHL, int(aux)))
        rel = set(relevant or [])
        kanaele, gesehen = [], set()
        for k in self._kanal_liste():
            nr = self._nr(k)
            if not nr or nr in gesehen:  # zwei Namen fuer denselben Kanal: einmal
                continue
            gesehen.add(nr)
            with self.lock:
                send = self.sends.get((aux, nr))
                gemerkt = (aux, nr) in self.send_vorher
            kanaele.append({"name": k["name"], "anzeige": (namen or {}).get(k["name"]) or k["name"], "nr": nr,
                            "send": send, "gemerkt": gemerkt, "relevant": k["name"] in rel})
        if getattr(self.mikros, "verbunden", False):
            threading.Thread(target=self.sends_abfragen, args=(aux, [x["nr"] for x in kanaele]), daemon=True).start()
        return {"verbunden": bool(getattr(self.mikros, "verbunden", False)), "aux": aux, "aux_anzahl": AUX_ANZAHL,
                "kanaele": kanaele, "godi": relevant is not None, "version": self.version,
                "meldung": self.meldung if self.meldung and time.time() - self.meldung["zeit"] < 8 else None}

    # --- Raum (Bus 1-4) ----------------------------------------------------------
    @staticmethod
    def _mit_vorzeichen(w: int) -> int:
        return w - (1 << 28) if w >= (1 << 27) else w

    def _paaren(self) -> None:
        """CC und Parameter Change derselben Bewegung zusammenbringen (siehe Kopf der Datei)."""
        neu_gelernt = False
        with self.lock:
            jetzt = time.monotonic()
            self._cc_neu = [c for c in self._cc_neu if jetzt - c[0] < 1]
            self._sx_neu = [x for x in self._sx_neu if jetzt - x[0] < 1]
            for eintrag in list(self._cc_neu):
                t, kanal, param = eintrag
                passend = {_norm(x[1][:-1].hex()): x for x in self._sx_neu if abs(x[0] - t) <= PAAR_FENSTER_S and x[1][-1] == kanal - 1}
                if not passend:
                    continue
                self._cc_neu.remove(eintrag)
                if len(passend) != 1:
                    continue  # mehrdeutig (z. B. Szene abgerufen): nichts lernen
                kopf, sx = next(iter(passend.items()))
                self._sx_neu.remove(sx)  # jede Meldung zaehlt nur einmal
                sx_wert = sx[2]
                if self._kopf_param.get(kopf, param) != param:
                    continue
                cc_wert = self.werte.get(kanal, {}).get(param, 0)
                gesehen = self._kandidaten.setdefault((param, kopf), [])
                gesehen.append(cc_wert - self._mit_vorzeichen(sx_wert))
                if len(gesehen) >= PAAR_NOETIG:
                    versatz = max(set(gesehen), key=gesehen.count)
                    self.vorlagen[param] = {"kopf": kopf, "versatz": versatz}
                    self._kopf_param[kopf] = param
                    self.version += 1
                    neu_gelernt = True
                    log.info("Mischer: Abfrage fuer %s gelernt (%s, Versatz %d)", param, kopf, versatz)
        if neu_gelernt:
            self._speichern()

    def _sysex_meldung(self, kopf: str, wert: int) -> None:
        if time.monotonic() < self.lernen_bis and wert in (0, 1):
            with self.lock:
                if all(k != kopf for k, _ in self._gelernt):
                    self._gelernt.append((kopf, wert))
                    self._gelernt_um = time.monotonic()
                    self.version += 1
            return
        try:
            b = bytes.fromhex(kopf)
        except ValueError:
            return
        if len(b) < 5:
            return
        nk = _norm(b[:-1].hex())
        typ = next((t for t, (h, n) in SUMMEN.items() if _norm(h) == nk and b[-1] < n), None)
        if typ:  # Bus-/Aux-Summe (auch Antwort auf eine Anfrage)
            with self.lock:
                self.summen[(typ, b[-1] + 1)] = max(0, min(1023, wert))
                self.version += 1
            return
        if self._offen is not None:
            with self.lock:
                if self._offen is not None:
                    self._offen.discard((nk, b[-1]))
        if self._fang is not None:
            with self.lock:
                if self._fang is not None:
                    self._fang[(nk, b[-1])] = wert
        if len(b) == 8 and nk.startswith(SEND_KOPF) and (b[6] + 1) % 3 == 0 and 1 <= (b[6] + 1) // 3 <= AUX_ANZAHL:
            with self.lock:  # Aux-Send (Monitor-Mix), auch Antwort auf eine Anfrage
                self.sends[((b[6] + 1) // 3, b[-1] + 1)] = max(0, min(1023, wert))
                self.version += 1
            return
        param = self._kopf_param.get(nk)
        if param:  # bekannte Adresse (auch Antwort auf eine Anfrage): Wert uebernehmen
            v = self._mit_vorzeichen(wert) + self.vorlagen[param]["versatz"]
            lo, hi = GRENZEN.get(param, (-(1 << 27), 1 << 27))
            with self.lock:
                neu = self.werte.setdefault(b[-1] + 1, {})[param] = max(lo, min(hi, v))
                self.version += 1
            if param == "on" and "on" in adressen(b[-1] + 1) and hasattr(self.pult, "merken"):
                ch, cc = adressen(b[-1] + 1)["on"]
                self.pult.merken(f"cc:{ch}:{cc}", 127 if neu else 0, self)  # auch die Mikro-Automatik weiss es dann
            return
        with self.lock:
            self._sx_neu.append((time.monotonic(), b, wert))
        self._paaren()
        k = self._raum_kanal(kopf)
        if k is not None:
            with self.lock:
                self.werte.setdefault(k[0], {})[f"raum{k[1]}"] = wert
                self.version += 1

    def _raum_kanal(self, kopf: str) -> tuple[int, int] | None:
        """Kopf einer Meldung -> (Pult-Kanal, Nummer der Vorlage), wenn er zu einer Raum-Vorlage passt."""
        try:
            b = bytes.fromhex(kopf)
        except ValueError:
            return None
        for i, r in enumerate(self.raum):
            if b[:-1].hex() == r["kopf"]:
                return b[-1] + 1, i
        return None

    def raum_lernen(self) -> None:
        if not getattr(self.mikros, "verbunden", True):
            self._lern_fertig("Mischpult nicht verbunden – so kommt vom Pult nichts an.", True)
            return
        with self.lock:
            if self.lernen_bis:  # laeuft schon: nicht doppelt auswerten
                return
            self._gelernt = []
            self.lern_ergebnis = None
            self.lernen_bis = time.monotonic() + LERNEN_S
            self.version += 1
        threading.Thread(target=self._lernen_auswerten, daemon=True).start()

    def _lernen_auswerten(self) -> None:
        while time.monotonic() < self.lernen_bis:
            time.sleep(0.1)
            with self.lock:
                n, k = self._lern_stand()
                if n >= RAUM_BUSSE and k == 1 and time.monotonic() - self._gelernt_um > LERNEN_RUHE_S:
                    break
        with self.lock:
            gesehen = list(self._gelernt)
            self.lernen_bis = 0.0
        # Parameter Change: 43 1n 3E <Modell> <Adresse> <Element> <Parameter> <Kanal>; Kanal = letztes Byte
        koepfe: dict[str, int] = {}
        kanaele: set[int] = set()
        for kopf, _w in gesehen:
            b = bytes.fromhex(kopf)
            koepfe.setdefault(b[:-1].hex(), b[-1])
            kanaele.add(b[-1])
        if not koepfe:
            self._lern_fertig("Vom Pult kam nichts an. Am Pult prüfen: MIDI → SETUP, Parameter Change Tx an? Dann noch einmal.", True)
            return
        if len(kanaele) != 1:
            self._lern_fertig(f"Es kamen Schalter von {len(kanaele)} Kanälen an. Bitte nur an EINEM Kanal Bus 1–4 umschalten.", True)
            return
        if len(koepfe) < RAUM_BUSSE and len(self.raum) > len(koepfe):
            self._lern_fertig(f"Nur {len(koepfe)} von {RAUM_BUSSE} Schaltern erkannt – ich behalte die {len(self.raum)} von vorher.", True)
            return
        with self.lock:
            self.raum = [{"kopf": k, "an": 1} for k in koepfe]
            self.version += 1
        self._speichern()
        n, kanal = len(koepfe), next(iter(kanaele)) + 1
        if n == RAUM_BUSSE:
            self._lern_fertig(f"Fertig: alle {n} Bus-Schalter erkannt (an Kanal {kanal}). Gilt jetzt für alle Kanäle.")
        else:
            self._lern_fertig(f"{n} statt {RAUM_BUSSE} Schalter erkannt (an Kanal {kanal}). Bitte noch einmal, wenn der Raum an Bus 1–4 hängt.", True)

    def _lern_stand(self) -> tuple[int, int]:
        """(verschiedene Schalter, verschiedene Kanaele) des laufenden Lernens."""
        return len({k[:-2] for k, _ in self._gelernt}), len({k[-2:] for k, _ in self._gelernt})

    def _lern_fertig(self, text: str, fehler: bool = False) -> None:
        self.lern_ergebnis = {"text": text, "fehler": fehler}
        log.info("Mischer: Raum-Busse lernen: %s", text)
        self._melden(text, fehler)

    def raum_setzen(self, kanal: int, an: bool) -> bool:
        """Kanal auf alle Raum-Busse legen (an) oder davon nehmen (nur Stream)."""
        p = self.pult
        if p is None or not getattr(p, "aus", None) or not self.raum or not 1 <= kanal <= 32:
            return False
        ok = True
        for i, r in enumerate(self.raum):
            kopf = bytes.fromhex(r["kopf"]) + bytes([kanal - 1])
            ok = p._sysex(b"\xF0" + kopf + bytes([0, 0, 0, r["an"] if an else 0]) + b"\xF7") and ok
            if ok:
                with self.lock:
                    self.werte.setdefault(kanal, {})[f"raum{i}"] = r["an"] if an else 0
        with self.lock:
            self.version += 1
        return ok

    def abgleich(self, kanaele: list[int]) -> int:
        """Stand beim Pult erfragen (Parameter Request) fuer alles mit bekannter Adresse:
        automatisch gelernte Parameter (Fader, ON, EQ ...) und die Raum-Busse."""
        p = self.pult
        if p is None or not getattr(p, "aus", None):
            return 0
        kanaele = list(dict.fromkeys(kanaele))  # zwei Namen fuer denselben Kanal: nur einmal fragen
        with self._abgleich_lock:
            with self.lock:
                koepfe = [v["kopf"] for v in self.vorlagen.values()] + [r["kopf"] for r in self.raum]
                self._abgefragt = time.monotonic()
                self._offen = {(_norm(h), k - 1) for k in kanaele for h in koepfe}
                gesamt = len(self._offen)
            n = 0
            for k in kanaele:
                for h in koepfe:
                    kopf = bytearray(bytes.fromhex(h) + bytes([k - 1]))
                    kopf[1] = 0x30 | (kopf[1] & 0x0F)
                    n += bool(p._sysex(b"\xF0" + bytes(kopf) + b"\xF7"))
                    time.sleep(0.002)  # USB-MIDI nicht ueberfahren
            bis = time.monotonic() + ABFRAGE_WARTE_S
            while self._offen and time.monotonic() < bis:
                time.sleep(0.02)
            with self.lock:
                offen, self._offen = self._offen or set(), None
                self.abfrage = {"zeit": time.strftime("%H:%M:%S"), "kanaele": len(kanaele), "gefragt": gesamt,
                                "antworten": gesamt - len(offen), "ohne": sorted({kb + 1 for _, kb in offen})}
                self.version += 1
        return n

    def _suchen_dann_abfragen(self) -> None:
        self.adressen_suchen()
        self.abgleich(self._alle_kanaele())

    def _alle_kanaele(self) -> list[int]:
        return [k for k in (self._nr(x) for x in self._kanal_liste()) if k]

    def _belegte_kanaele(self) -> set[int]:
        """Alle benutzten Pult-Kanaele fuer die Adresssuche: auch Bereiche ("27-29", "25/26") und
        Kanaele, die nur ueber eine gelernte Taste/einen gelernten Fader bekannt sind."""
        belegt, cc = set(), rueckwaerts()
        for k in self._kanal_liste():
            for a, b in re.findall(r"(\d+)(?:\s*(?:-|–|bis)\s*(\d+))?", str(k.get("kanal", ""))):
                von, bis = sorted((int(a), int(b or a)))
                belegt.update(range(max(1, von), min(32, bis) + 1))
            for s in ("midi", "fader"):
                m = re.fullmatch(r"cc:(\d+):(\d+)", str(k.get(s) or ""))
                if m and (int(m[1]), int(m[2])) in cc:
                    belegt.add(cc[(int(m[1]), int(m[2]))][0])
        return belegt

    # --- Adressen einmal selbst suchen (siehe Kopf der Datei) ---------------------------------
    def _anfrage(self, kopf: str, kanal_byte: int) -> bool:
        p = self.pult
        b = bytearray(bytes.fromhex(kopf) + bytes([kanal_byte]))
        b[1] = 0x30 | (b[1] & 0x0F)
        ok = bool(p._sysex(b"\xF0" + bytes(b) + b"\xF7"))
        time.sleep(SUCH_PAUSE_S)
        return ok

    def _aendern(self, kopf: str, kanal_byte: int, roh: int) -> bool:
        b = bytes.fromhex(kopf) + bytes([kanal_byte]) + _roh_bytes(roh)
        return bool(self.pult._sysex(b"\xF0" + b + b"\xF7"))

    def _fangen(self, anfragen: list[tuple[str, int]], warten_s: float | None = None) -> dict[tuple[str, int], int]:
        with self.lock:
            self._fang = {}
        for kopf, kb in anfragen:
            self._anfrage(kopf, kb)
        time.sleep(SUCH_ANTWORT_S if warten_s is None else warten_s)
        with self.lock:
            f, self._fang = self._fang or {}, None
        return f

    def _zurueckstellen(self, original: dict[str, int], kb: int) -> list[str]:
        """Probe-Kanal ganz neu abfragen und jede Abweichung auf den alten Wert stellen, bis alles stimmt.
        Rueckgabe: Adressen, die danach noch abweichen oder nicht antworten (leer = alles wie vorher)."""
        rest = list(original)
        for versuch in range(SUCH_ZURUECK_VERSUCHE):
            f = self._fangen([(kopf, kb) for kopf in rest], warten_s=SUCH_ANTWORT_S * (versuch + 1))
            rest = [kopf for kopf in rest if f.get((kopf, kb)) != original[kopf]]
            if not rest:
                break
            for kopf in rest:
                if (kopf, kb) in f:
                    self._aendern(kopf, kb, original[kopf])
        return rest

    def fehlende_adressen(self) -> list[str]:
        return [p for p in SUCH_ZIELE if p not in self.vorlagen]

    def adressen_suchen(self) -> None:
        """Einmal: fehlende Abfrage-Adressen auf einem freien, stummen Kanal finden (siehe Kopf der Datei)."""
        p = self.pult
        if p is None or not getattr(p, "aus", None):
            self.suche = "Pult nicht verbunden."
            return
        self.suche = "laeuft"
        self.version += 1
        original: dict[str, int] = {}  # Stand des Probe-Kanals vor dem ersten Verstellen
        verstellt = False
        unklar: list[str] = []         # verstellt, aber keine Aenderung gesehen: alter Wert unbekannt
        k = kb = 0
        text = ""
        try:
            belegt = self._belegte_kanaele()
            frei = [k for k in range(1, 33) if k not in belegt]
            on, fader = self.vorlagen["on"]["kopf"], self.vorlagen["fader"]["kopf"]
            # nur ON aus zaehlt: ein heruntergezogener Fader waere ueber Pre-Fader-Aux (Monitore) noch zu hoeren
            stand = self._fangen([(on, k - 1) for k in frei] + [(fader, k - 1) for k in frei])
            stumm = [k for k in frei if stand.get((on, k - 1)) == 0]
            if not stand:
                self.suche = "Das Pult antwortet nicht auf Abfragen (MIDI → SETUP: Parameter Change Rx/Tx an?)."
                return
            if not stumm:
                self.suche = "Kein freier Kanal mit ON aus – Suche abgebrochen, nichts verstellt. Einen unbenutzten Kanal am Pult ausschalten, dann „Adressen suchen“."
                return
            k = stumm[-1]
            kb = k - 1
            alle = self._fangen([(_norm(bytes([0x43, 0x10, 0x3E, 0x7F, 0x01, e, q]).hex()), kb)
                                 for e in SUCH_ELEMENTE for q in SUCH_PARAMETER], warten_s=SUCH_ANTWORT_S * 2.5)
            tabelle = {kopf: w for (kopf, b), w in alle.items() if b == kb and kopf not in self._kopf_param}
            log.info("Mischer: Adresssuche auf Kanal %d, %d Adressen", k, len(tabelle))
            if not tabelle:
                self.suche = "Das Pult nennt keine weiteren Adressen – nichts verstellt."
                return
            original = dict(tabelle)
            gefunden = []
            abbruch = ""
            for param in self.fehlende_adressen():
                if self._fangen([(on, kb)]).get((on, kb)) != 0:  # jemand braucht den Kanal (oder Pult weg)
                    abbruch = f" Abgebrochen: Kanal {k} ist nicht mehr sicher aus."
                    break
                gesehen = False
                for nr, ziel in enumerate(SUCH_ZIELE[param]):
                    if not self.setzen(k, param, ziel):
                        break
                    verstellt = True
                    time.sleep(SUCH_STELLEN_S)
                    for warten in (1, 3):  # nichts gesehen: einmal laenger warten, bevor der zweite Wert kommt
                        neu = self._fangen([(kopf, kb) for kopf in tabelle], warten_s=SUCH_ANTWORT_S * warten)
                        anders = {kopf: w for (kopf, b), w in neu.items() if b == kb and kopf in tabelle and w != tabelle[kopf]}
                        if anders:
                            break
                    if nr and len(anders) == 1:  # koennte die spaete Antwort auf den ersten Wert sein: nachfragen
                        kopf = next(iter(anders))
                        anders[kopf] = self._fangen([(kopf, kb)], warten_s=SUCH_ANTWORT_S * 3).get((kopf, kb), anders[kopf])
                    for kopf in anders:  # alten Wert sofort zurueck
                        self._aendern(kopf, kb, tabelle[kopf])
                    if len(anders) == 1:
                        kopf, w = next(iter(anders.items()))
                        with self.lock:
                            self.vorlagen[param] = {"kopf": kopf, "versatz": ziel - self._mit_vorzeichen(w)}
                            self._kopf_param[kopf] = param
                            self.version += 1
                        tabelle.pop(kopf)
                        gefunden.append(param)
                        log.info("Mischer: Adresse fuer %s gefunden (%s)", param, kopf)
                    if anders:
                        gesehen = True
                        break  # gefunden oder mehrdeutig: naechster Parameter
                if not gesehen:
                    # Antwort zu spaet oder Wert ausserhalb der Tabelle: erst aufraeumen, dann nicht weiter
                    # verstellen (sonst landet die Aenderung beim naechsten Parameter)
                    unklar.append(param)
                    abbruch = f" Abgebrochen bei {param}: Das Pult zeigt die Änderung nicht."
                    break
            if gefunden:
                self._speichern()
            rest = self.fehlende_adressen()
            text = (f"{len(gefunden)} Adressen gefunden (Probe-Kanal {k})."
                    + (f" Nicht gefunden: {', '.join(rest)}." if rest else "") + abbruch)
            self._abgefragt = 0.0  # gleich alles abfragen
        except Exception as fehler:
            log.warning("Mischer: Adresssuche: %s", fehler)
            text = f"Adresssuche abgebrochen: {fehler}."
        finally:
            if verstellt:  # immer zum Schluss: ganzen Kanal mit dem Stand von vorher vergleichen
                try:
                    offen = self._zurueckstellen(original, kb)
                except Exception as fehler:
                    log.warning("Mischer: Adresssuche, Zurueckstellen: %s", fehler)
                    offen = list(original)
                if offen or unklar:
                    text += f" ⚠ Bitte Kanal {k} am Pult prüfen (EQ, Pan, ATT): Ich weiß nicht sicher, ob alles wieder wie vorher steht."
                    log.warning("Mischer: Adresssuche: Kanal %d nicht sicher zurueckgestellt (%d Adressen offen, unklar: %s)",
                                k, len(offen), ", ".join(unklar) or "-")
                else:
                    text += f" Kanal {k} steht wieder wie vorher (nachgeprüft)."
            if text:
                self.suche = text
            with self.lock:
                self._fang = None
                self.version += 1

    def kanaele_an(self) -> set[str]:
        """Namen der Kanaele, die laut Pult gerade an sind; getrennt = keine (der Stand waere alt)."""
        if not getattr(self.mikros, "verbunden", False):
            return set()
        kanaele = [(k["name"], self._nr(k)) for k in self._kanal_liste()]
        with self.lock:
            return {name for name, nr in kanaele if nr and self.werte.get(nr, {}).get("on") == 1}

    def stand_holen(self) -> None:
        """Einmal alle Kanaele beim Pult erfragen (nur bekannte Adressen, stellt nie etwas um)."""
        if self.vorlagen or self.raum:
            self.abgleich(self._alle_kanaele())

    def bei_bedarf_abfragen(self) -> None:
        """Ton-Teil wird angesehen: hoechstens alle ABFRAGE_ALLE_S alles abfragen (im Hintergrund).
        Fehlen noch Adressen, einmal je Start vorher selbst suchen."""
        if SELBST_SUCHEN and not self._gesucht and self.fehlende_adressen() and getattr(self.pult, "aus", None):
            self._gesucht = True
            self._abgefragt = time.monotonic()
            threading.Thread(target=self._suchen_dann_abfragen, daemon=True).start()
            return
        if self.suche == "laeuft":
            return
        if (self.vorlagen or self.raum) and time.monotonic() - self._abgefragt > ABFRAGE_ALLE_S:
            self._abgefragt = time.monotonic()
            threading.Thread(target=self.abgleich, args=(self._alle_kanaele(),), daemon=True).start()

    def _raum_stand(self, kanal: int) -> bool | None:
        w = self.werte.get(kanal, {})
        stand = [w.get(f"raum{i}") for i in range(len(self.raum))]
        if not self.raum or any(s is None for s in stand):
            return None
        return any(stand)

    # --- Pult-Szenen ----------------------------------------------------------------
    def szene_laden(self, nr: int) -> bool:
        """Szene am Pult aufrufen (Program Change, Werkszuordnung wie mischpult.szene_aus_programm) und
        nachsehen, ob sich etwas geaendert hat. Das Pult muss Program Change empfangen (Rx)."""
        with self.lock:
            p = self.pult
            if self.szene_laedt is not None or not 0 <= nr <= 99 or p is None or not getattr(p, "aus", None):
                return False
            self.szene_laedt = nr
            self.version += 1
        try:
            kanaele = self._alle_kanaele()
            self.abgleich(kanaele)
            vorher, gesehen = {k: dict(self.werte.get(k, {})) for k in kanaele}, self._pc_gesehen
            programm = 99 if nr == 0 else nr - 1
            if p.w.midiOutShortMsg(p.aus, 0xC0 | (programm << 8)) != 0:
                self._melden("Szene nicht gesendet – Pult nicht erreichbar", True)
                return False
            log.info("Mischer: Szene %02d aufgerufen", nr)
            time.sleep(SZENE_WARTE_S)
            self.abgleich(kanaele)
            anders = sum(self.werte.get(k, {}).get(x) != w for k in kanaele for x, w in vorher[k].items())
            name = f"Szene {nr:02d}" + (f" „{self.szenen[nr]}“" if nr in self.szenen else "")
            if anders or self._pc_gesehen != gesehen:
                if hasattr(self.mikros, "szene_ist"):
                    self.mikros.szene_ist = nr
                self._melden(f"{name} geladen ({anders} Werte anders)")
            elif self.abfrage and self.abfrage["antworten"]:
                self._melden(f"{name} aufgerufen, aber am Pult hat sich nichts geändert. Entweder stand alles schon so, "
                             "oder am Pult ist MIDI → SETUP → Program Change Rx aus.", True)
            else:
                self._melden(f"{name} aufgerufen – das Pult antwortet nicht, bitte dort nachsehen", True)
            return True
        finally:
            with self.lock:
                self.szene_laedt = None
                self.version += 1

    # --- EQ-Vorlagen (z. B. "Sprache"): EQ eines Kanals merken, auf einen Kanal anwenden ---------
    def _eq_datei(self) -> Path | None:
        try:
            o = self.gemeinsam() if self.gemeinsam else None
        except Exception:
            o = None
        return Path(o) / "eq_vorlagen.json" if o else None

    def eq_abgleichen(self, sofort: bool = False) -> None:
        """Gemeinsame Datei lesen, wenn ein anderer Rechner sie geaendert hat (hoechstens alle 5 s).
        Gibt es sie noch nicht, kommen die hier gemerkten Vorlagen hinein."""
        jetzt = time.monotonic()
        if not sofort and jetzt - self._eq_geprueft < 5:
            return
        self._eq_geprueft = jetzt
        d = self._eq_datei()
        if d is None:
            return
        try:
            mtime = d.stat().st_mtime
        except OSError:
            if self.eq_vorlagen:
                self._eq_schreiben()
            return
        if mtime == self._eq_mtime:
            return
        try:
            roh = json.loads(d.read_text(encoding="utf-8"))
        except (OSError, ValueError) as fehler:
            log.warning("Mischer: %s nicht lesbar: %s", d, fehler)
            return
        neu = {str(k): {p: int(w) for p, w in v.items() if p in EQ_PARAMS}
               for k, v in roh.get("vorlagen", {}).items() if isinstance(v, dict)}
        with self.lock:
            self._eq_mtime = mtime
            if neu != self.eq_vorlagen:
                self.eq_vorlagen = neu
                self.version += 1
        self._speichern()  # lokale Kopie, falls der gemeinsame Ordner mal fehlt

    def _eq_schreiben(self) -> None:
        d = self._eq_datei()
        if d is None:
            return
        try:
            tmp = d.with_suffix(".tmp")
            tmp.write_text(json.dumps({"version": 1, "vorlagen": self.eq_vorlagen}, ensure_ascii=False, indent=1),
                           encoding="utf-8")
            os.replace(tmp, d)
            self._eq_mtime = d.stat().st_mtime
        except OSError as fehler:
            log.warning("Mischer: %s nicht gespeichert: %s", d, fehler)

    def _eq_aendern(self, aenderung) -> None:
        """Erst den Stand der anderen Rechner holen, dann aendern, dann beide Dateien schreiben."""
        self.eq_abgleichen(sofort=True)
        with self.lock:
            aenderung(self.eq_vorlagen)
            self.version += 1
        self._eq_schreiben()
        self._speichern()

    def eq_merken(self, name: str, kanal: int) -> int:
        with self.lock:
            w = {p: v for p, v in self.werte.get(kanal, {}).items() if p in EQ_PARAMS}
        if len(w) < len(EQ_PARAMS):
            return 0  # unvollstaendig: lieber nichts merken als eine halbe Vorlage
        self._eq_aendern(lambda v: v.__setitem__(name, w))
        return len(w)

    def eq_anwenden(self, name: str, kanal: int) -> int:
        """Nur Werte setzen, die anders sind als jetzt."""
        vorlage = self.eq_vorlagen.get(name, {})
        jetzt = dict(self.werte.get(kanal, {}))
        return sum(bool(self.setzen(kanal, p, w)) for p, w in vorlage.items() if jetzt.get(p) != w)

    # --- Befehle / Anzeige -------------------------------------------------------
    def _melden(self, text: str, fehler: bool = False) -> None:
        with self.lock:
            self.meldung = {"text": text, "fehler": fehler, "zeit": time.time()}
            self.version += 1

    def befehl(self, b: dict) -> None:
        self._anmelden()
        a = str(b.get("aktion", ""))
        try:
            kanal = int(b.get("kanal", 0))
        except (TypeError, ValueError):
            kanal = 0
        if a == "ton_ansicht_merken":  # Layout der App (Reihenfolge, ausgeblendet, Breite) fuer alle Geraete
            name, d = str(b.get("name", "")).strip()[:60], b.get("daten")
            if name and isinstance(d, dict):
                with self.lock:
                    self.ansichten[name] = {"reihe": [str(x) for x in d.get("reihe", [])][:200],
                                            "aus": [str(x) for x in d.get("aus", [])][:200],
                                            "breite": str(d.get("breite", "auto"))[:8]}
                    self.version += 1
                self._speichern()
                self._melden(f"Ansicht „{name}“ gemerkt")
            return
        if a == "ton_ansicht_loeschen":
            with self.lock:
                self.ansichten.pop(str(b.get("name", "")), None)
                self.version += 1
            self._speichern()
            return
        if a == "ton_eq_merken":
            name = str(b.get("name", "")).strip()[:60]
            if name and kanal:
                n = self.eq_merken(name, kanal)
                self._melden(f"EQ-Vorlage „{name}“ gemerkt" if n else "EQ dieses Kanals noch nicht ganz bekannt – erst abfragen", not n)
            return
        if a == "ton_eq_anwenden":
            name = str(b.get("name", ""))
            if kanal and name in self.eq_vorlagen:
                n = self.eq_anwenden(name, kanal)
                self._melden(f"EQ „{name}“ auf Kanal {kanal}: {n} Werte geändert" if n else f"EQ stand schon auf „{name}“")
            return
        if a == "ton_eq_loeschen":
            name = str(b.get("name", ""))
            self._eq_aendern(lambda v: v.pop(name, None))
            return
        if a == "ton_obs_quelle":  # OBS-Audioquelle als Kanal zeigen / weglassen
            name = str(b.get("name", ""))[:200]
            with self.lock:
                if b.get("an") and name and name not in self.obs_quellen:
                    self.obs_quellen.append(name)
                elif not b.get("an"):
                    self.obs_quellen = [n for n in self.obs_quellen if n != name]
                self.version += 1
            self._speichern()
            return
        if a in ("ton_szene_laden", "ton_szene_name"):
            try:
                nr = int(b.get("nr"))
            except (TypeError, ValueError):
                return
            if not 0 <= nr <= 99:
                return
            if a == "ton_szene_laden":
                if not getattr(self.pult, "aus", None):
                    self._melden("Pult nicht verbunden – Szene nicht geladen", True)
                else:
                    threading.Thread(target=self.szene_laden, args=(nr,), daemon=True).start()
                return
            name = str(b.get("name", "")).strip()[:40]
            with self.lock:
                if name:
                    self.szenen[nr] = name
                else:
                    self.szenen.pop(nr, None)
                self.version += 1
            self._speichern()
            return
        if a == "ton_app_stand":
            neu = _stand_pruefen(b.get("daten"))
            if neu and neu != self.app_stand:
                self.app_stand = neu
                self._speichern()
            return
        if a == "ton_setzen_mehrere":  # Gruppe: mehrere Kanaele auf einmal
            ok = True
            for x in (b.get("werte") if isinstance(b.get("werte"), list) else [])[:64]:
                try:
                    ok &= self.setzen(int(x["kanal"]), str(x["param"]), int(x["wert"]))
                except (KeyError, TypeError, ValueError):
                    continue
            if not ok:
                self._melden("Pult nicht erreichbar – nicht alles gesendet", True)
            return
        if a == "ton_setzen":
            try:
                wert = int(b.get("wert"))
            except (TypeError, ValueError):
                return
            if b.get("obs"):  # OBS-Quelle: Lautstaerke in 0,1 dB (-600 = -unendlich) oder an/aus
                if self.obs is None:
                    return
                param = str(b.get("param", ""))
                if param == "obs_vol":
                    self.obs.setzen(str(b["obs"]), db=wert / 10)
                elif param == "on":
                    self.obs.setzen(str(b["obs"]), stumm=not wert)
                return
            if not self.setzen(kanal, str(b.get("param", "")), wert):
                self._melden("Pult nicht erreichbar – nichts gesendet", True)
        elif a == "ton_summe":  # Summen-Fader: typ raum (Bus 1-4 zusammen), bus oder aux
            try:
                wert, nr = int(b.get("wert")), int(b.get("nr") or 0)
            except (TypeError, ValueError):
                return
            if not self.summe_setzen(str(b.get("typ", "")), nr, wert):
                self._melden("Pult nicht erreichbar – nichts gesendet", True)
        elif a in ("ton_send", "ton_send_an"):  # Monitor-Mix: Aux-Send eines Kanals
            try:
                aux, wert = int(b.get("aux", 0)), int(b.get("wert", 0))
            except (TypeError, ValueError):
                return
            ok = self.send_setzen(aux, kanal, wert) if a == "ton_send" else self.send_an(aux, kanal, bool(b.get("an")))
            if not ok:
                self._melden("Pult nicht erreichbar – nichts gesendet", True)
        elif a == "ton_raum":
            if not self.raum_setzen(kanal, bool(b.get("an"))):
                self._melden("Raum-Schalter noch nicht gelernt oder Pult nicht erreichbar", True)
        elif a == "ton_raum_lernen":
            self.raum_lernen()
        elif a == "ton_raum_vergessen":
            with self.lock:
                self.raum = []
                self.lern_ergebnis = None
                self.version += 1
            self._speichern()
        elif a == "ton_adressen_suchen":
            if self.suche != "laeuft":
                self._gesucht = True
                threading.Thread(target=self._suchen_dann_abfragen, daemon=True).start()
        elif a == "ton_abgleich":
            threading.Thread(target=self.abgleich, args=(self._alle_kanaele(),), daemon=True).start()

    @staticmethod
    def _nr(k: dict) -> int | None:
        """Pult-Kanal eines Eintrags. Ein Stereopaar („25-26“, am Pult fest gekoppelt: ungerade + naechster)
        wird ueber seinen ersten Kanal bedient; andere Bereiche haben keinen einzelnen Kanal."""
        text = str(k.get("kanal", "")).strip()
        paar = re.fullmatch(r"(\d+)\s*(?:-|–|/|bis)\s*(\d+)", text)
        if paar and int(paar[1]) % 2 == 1 and int(paar[2]) == int(paar[1]) + 1:
            text = paar[1]
        try:
            n = int(text)
        except ValueError:
            return None
        return n if 1 <= n <= 32 else None

    def _kanal_liste(self) -> list[dict]:
        m = self.mikros
        return list(getattr(m, "kanaele", []) or []) if m is not None else []

    # --- Pegel -----------------------------------------------------------------------
    def _pegel_melden(self, roh: bytes) -> None:
        werte = [roh[i] for i in range(PEGEL_ERSTES_BYTE, len(roh) - 1, 2)][:32]
        if werte:
            self.pegel = [min(PEGEL_MAX, w) for w in werte]
            self._pegel_zeit = time.monotonic()

    def pegel_stand(self) -> dict:
        """Fuer /ton/pegel (die App holt mehrmals je Sekunde): bei Bedarf beim Pult anfragen, letzte Pegel geben."""
        jetzt = time.monotonic()
        p = self.pult
        if getattr(p, "aus", None) and jetzt - self._pegel_angefragt > PEGEL_ERNEUERN_S:
            self._pegel_angefragt = jetzt
            try:
                p._sysex(PEGEL_ANFRAGE)
            except Exception as fehler:
                log.debug("Pegel-Anfrage: %s", fehler)
        frisch = jetzt - self._pegel_zeit < PEGEL_FRISCH_S
        try:
            obs = self.obs.pegel() if self.obs is not None and hasattr(self.obs, "pegel") else {}
        except Exception as fehler:
            log.debug("OBS-Pegel: %s", fehler)
            obs = {}
        return {"pegel": list(self.pegel) if frisch else None, "max": PEGEL_MAX, "obs": obs}  # obs: Name -> 0..1

    def schnappschuss(self) -> dict:
        self._anmelden()
        self.eq_abgleichen()
        if getattr(self.mikros, "verbunden", False):
            self.bei_bedarf_abfragen()
            if time.monotonic() - self._summen_gefragt >= SUMMEN_ABFRAGE_S:
                threading.Thread(target=self.summen_abfragen, daemon=True).start()
        m = self.mikros
        soll = {}
        try:
            soll = m.soll() if m is not None and m.automatisch else {}
        except Exception:
            soll = {}
        with self.lock:
            kanaele = []
            for k in self._kanal_liste():
                nr = self._nr(k)
                kanaele.append({"name": k["name"], "kanal": k.get("kanal", ""), "nr": nr,
                                "werte": dict(self.werte.get(nr, {})) if nr else {},
                                "raum": self._raum_stand(nr) if nr else None,
                                "automatik": soll.get(k["name"]) is not None, "art": "pult",
                                "bleibt": k.get("bleibt")})  # None = kein Mikro der Automatik
            obs = self.obs
            if obs is not None:  # auch ohne gewaehlte Quellen: die Liste fuer das Menue
                obs.anfragen(self.obs_quellen)
            for n in self.obs_quellen:
                st = obs.stand.get(n, {}) if obs is not None else {}
                werte = {}
                if "db" in st:
                    werte["obs_vol"] = max(-600, min(0, round(st["db"] * 10)))
                if "stumm" in st:
                    werte["on"] = 0 if st["stumm"] else 1
                kanaele.append({"name": n, "kanal": "OBS", "nr": None, "art": "obs", "werte": werte, "raum": None,
                                "automatik": False, "fehlt": obs is not None and bool(obs.alle) and n not in obs.alle})
            return {"verbunden": bool(getattr(m, "verbunden", False)), "kanaele": kanaele, "summen": self.summen_stand(),
                    "obs": None if self.obs is None else {"verbunden": self.obs.verbunden, "alle": list(self.obs.alle)},
                    "ansichten": self.ansichten, "eq_vorlagen": self.eq_vorlagen,
                    "gruppen": {str(g): list(n) for g, n in (getattr(m, "gruppen", None) or {}).items()},
                    "szenen": [{"nr": n, "name": t} for n, t in sorted(self.szenen.items())],
                    "szene": {"ist": getattr(m, "szene_ist", None), "soll": getattr(m, "szene_soll", None), "laedt": self.szene_laedt},
                    "app_stand": self.app_stand,
                    "raum_gelernt": len(self.raum), "abfragbar": sorted(self.vorlagen), "lernen": max(0, round(self.lernen_bis - time.monotonic())),
                    "lernen_erkannt": self._lern_stand()[0] if self.lernen_bis else 0, "lern_ergebnis": self.lern_ergebnis,
                    "fehlt": self.fehlende_adressen(), "suche": self.suche, "abfrage": self.abfrage,
                    "abfrage_laeuft": self._offen is not None,
                    "version": self.version,
                    "meldung": self.meldung if self.meldung and time.time() - self.meldung["zeit"] < 8 else None}
