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

Raum-Busse (Bus 1-4 = Raum): Die Zuweisung steht nicht in der CC-Tabelle. Sie wird einmal
gelernt (am Pult an einem Kanal Bus 1-4 umschalten) und dann fuer alle Kanaele benutzt, indem
das Kanal-Byte der Parameter-Change-Meldung ersetzt wird. AM PULT PRUEFEN.
"""

from __future__ import annotations

import json
import logging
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
LERNEN_S = 15
PAAR_FENSTER_S = 0.08   # CC und Parameter Change derselben Bewegung kommen so dicht hintereinander
PAAR_NOETIG = 2          # so oft dieselbe Zuordnung gesehen -> gilt
ABFRAGE_ALLE_S = 20  # nur Sicherheitsnetz: Bewegungen am Pult kommen sofort. Mehr waere zu viel MIDI
#                     (alle Kanaele x alle Werte ~ 1-2 s Leitung; das Pult soll fuer Mikro-Schalten frei bleiben)
SZENE_WARTE_S = 1.0  # nach Szenenaufruf am Pult so bald neu abfragen      # Ton-Teil offen: hoechstens so oft alles abfragen


def _14_zu_wert(param: str, h: int, l: int) -> int:
    v = (h << 7) | l
    if param == "fader":
        return v >> 4  # 10 bit (0-1023), links ausgerichtet - AM PULT PRUEFEN
    return v - 16384 if v >= 8192 else v  # Gain/ATT mit Vorzeichen, 0,1 dB - AM PULT PRUEFEN


def _wert_zu_14(param: str, w: int) -> tuple[int, int]:
    v = (w << 4) if param == "fader" else (w & 0x3FFF)
    return (v >> 7) & 0x7F, v & 0x7F


class Mischer:
    def __init__(self, mikros, datei: Path | None = None, obs=None):
        self.mikros = mikros  # mikros.Mikros (Kanaele, pult, verbunden)
        self.obs = obs        # obs_ton.ObsTon oder None
        self.obs_quellen: list[str] = []  # OBS-Audioquellen, die als Kanal erscheinen
        self.speicher: dict[str, dict] = {}  # gemerkte Ton-Einstellungen: Name -> {"zeit", "kanaele": {id: {param: wert}}}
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
        self.raum_kanal_byte = -1     # Position des Kanal-Bytes im Kopf (vom Ende), siehe _lernen_auswerten
        self.lernen_bis = 0.0
        self._gelernt: list[tuple[str, int]] = []
        self.meldung: dict | None = None
        self.version = 0
        self._laden()
        self._angemeldet = None

    # --- Datei -------------------------------------------------------------------
    def _laden(self) -> None:
        try:
            d = json.loads(self.datei.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        self.raum = [r for r in d.get("raum", []) if isinstance(r, dict) and r.get("kopf")]
        self.vorlagen = {str(k): {"kopf": str(v["kopf"]), "versatz": int(v.get("versatz", 0))}
                         for k, v in d.get("vorlagen", {}).items() if isinstance(v, dict) and v.get("kopf")}
        self._kopf_param = {v["kopf"]: k for k, v in self.vorlagen.items()}
        self.obs_quellen = [str(n) for n in d.get("obs_quellen", []) if n]
        self.speicher = {str(k): v for k, v in d.get("speicher", {}).items()
                         if isinstance(v, dict) and isinstance(v.get("kanaele"), dict)}

    def _speichern(self) -> None:
        try:
            self.datei.write_text(json.dumps({"raum": self.raum, "vorlagen": self.vorlagen, "obs_quellen": self.obs_quellen,
                                              "speicher": self.speicher}, ensure_ascii=False, indent=1), encoding="utf-8")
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
            self._angemeldet = p

    def meldung_vom_pult(self, schluessel: str, wert: int, roh: bytes = b"") -> None:
        if schluessel.startswith("cc:"):
            _, ch, cc = schluessel.split(":")
            ziel = self._rueck.get((int(ch), int(cc)))
            if ziel:
                self._setze_roh(ziel[0], ziel[1], wert)
        elif schluessel.startswith("sx:"):
            self._sysex_meldung(schluessel[3:], wert)
        elif schluessel.startswith("pc:"):
            # Szene am Pult aufgerufen: alle Werte springen, ohne einzelne Meldungen -> gleich neu abfragen
            # (kurz warten, bis das Pult die Szene geladen hat)
            self._abgefragt = time.monotonic() - ABFRAGE_ALLE_S + SZENE_WARTE_S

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
        return p.w.midiOutShortMsg(p.aus, (0xB0 | (ch - 1)) | (cc << 8) | ((wert & 0x7F) << 16)) == 0

    def setzen(self, kanal: int, param: str, wert: int) -> bool:
        """Wert absolut senden (Fader 0-1023, Gain in 0,1 dB, Q/F/Pan 7 bit, on/eq_on 0/1)."""
        adr = adressen(kanal)
        if not adr or param not in GRENZEN:
            return False
        lo, hi = GRENZEN[param]
        wert = max(lo, min(hi, int(wert)))
        if param in PAARE:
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
                passend = {x[1][:-1].hex(): x for x in self._sx_neu if abs(x[0] - t) <= PAAR_FENSTER_S and x[1][-1] == kanal - 1}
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
            return
        try:
            b = bytes.fromhex(kopf)
        except ValueError:
            return
        if len(b) < 5:
            return
        param = self._kopf_param.get(b[:-1].hex())
        if param:  # bekannte Adresse (auch Antwort auf eine Anfrage): Wert uebernehmen
            v = self._mit_vorzeichen(wert) + self.vorlagen[param]["versatz"]
            lo, hi = GRENZEN.get(param, (-(1 << 27), 1 << 27))
            with self.lock:
                self.werte.setdefault(b[-1] + 1, {})[param] = max(lo, min(hi, v))
                self.version += 1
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
        with self.lock:
            self._gelernt = []
            self.lernen_bis = time.monotonic() + LERNEN_S
        threading.Thread(target=self._lernen_auswerten, daemon=True).start()

    def _lernen_auswerten(self) -> None:
        time.sleep(LERNEN_S + 0.2)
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
        if not koepfe or len(kanaele) != 1:
            self._melden("Nichts Eindeutiges gelernt. Bitte an EINEM Kanal Bus 1–4 umschalten.", True)
            return
        with self.lock:
            self.raum = [{"kopf": k, "an": 1} for k in koepfe]
            self.version += 1
        self._speichern()
        self._melden(f"Gelernt: {len(koepfe)} Raum-Schalter. Bitte am Pult prüfen.")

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
        with self.lock:
            koepfe = [v["kopf"] for v in self.vorlagen.values()] + [r["kopf"] for r in self.raum]
            self._abgefragt = time.monotonic()
        n = 0
        for k in kanaele:
            for h in koepfe:
                kopf = bytearray(bytes.fromhex(h) + bytes([k - 1]))
                kopf[1] = 0x30 | (kopf[1] & 0x0F)
                n += bool(p._sysex(b"\xF0" + bytes(kopf) + b"\xF7"))
                time.sleep(0.002)  # USB-MIDI nicht ueberfahren
        return n

    def _alle_kanaele(self) -> list[int]:
        return [k for k in (self._nr(x) for x in self._kanal_liste()) if k]

    def bei_bedarf_abfragen(self) -> None:
        """Ton-Teil wird angesehen: hoechstens alle ABFRAGE_ALLE_S alles abfragen (im Hintergrund)."""
        if (self.vorlagen or self.raum) and time.monotonic() - self._abgefragt > ABFRAGE_ALLE_S:
            self._abgefragt = time.monotonic()
            threading.Thread(target=self.abgleich, args=(self._alle_kanaele(),), daemon=True).start()

    def _raum_stand(self, kanal: int) -> bool | None:
        w = self.werte.get(kanal, {})
        stand = [w.get(f"raum{i}") for i in range(len(self.raum))]
        if not self.raum or any(s is None for s in stand):
            return None
        return any(stand)

    # --- Ton-Einstellungen merken / laden -------------------------------------------
    MERKEN = ("fader", "on", "pan", "att", "eq_on", *[f"{b}_{x}" for b in BAENDER for x in ("g", "f", "q")])

    def _jetzt_alles(self) -> dict[str, dict[str, int]]:
        """Alle bekannten Werte der gezeigten Kanaele: {"pult:17": {...}, "obs:Focusrite": {...}}."""
        erg: dict[str, dict[str, int]] = {}
        with self.lock:
            for k in self._kanal_liste():
                nr = self._nr(k)
                if nr:
                    w = {p: v for p, v in self.werte.get(nr, {}).items() if p in self.MERKEN}
                    if w:
                        erg[f"pult:{nr}"] = w
        obs = self.obs
        if obs is not None:
            for n in self.obs_quellen:
                st = obs.stand.get(n, {})
                w = {}
                if "db" in st:
                    w["obs_vol"] = max(-600, min(0, round(st["db"] * 10)))
                if "stumm" in st:
                    w["on"] = 0 if st["stumm"] else 1
                if w:
                    erg[f"obs:{n}"] = w
        return erg

    def merken(self, name: str) -> int:
        alles = self._jetzt_alles()
        if not alles:
            return 0
        with self.lock:
            self.speicher[name] = {"zeit": time.strftime("%d.%m.%Y %H:%M"), "kanaele": alles}
            self.version += 1
        self._speichern()
        return sum(len(w) for w in alles.values())

    def laden(self, name: str, nur: list[str] | None = None) -> int:
        """Gemerkte Werte setzen, die anders sind als jetzt. nur = Kanal-Ids (sonst alle)."""
        eintrag = self.speicher.get(name)
        if not eintrag:
            return 0
        jetzt, n = self._jetzt_alles(), 0
        for kid, werte in eintrag["kanaele"].items():
            if nur is not None and kid not in nur:
                continue
            art, _, wer = kid.partition(":")
            for param, wert in werte.items():
                if jetzt.get(kid, {}).get(param) == wert:
                    continue
                if art == "pult" and wer.isdigit():
                    n += bool(self.setzen(int(wer), param, wert))
                elif art == "obs" and self.obs is not None:
                    if param == "obs_vol":
                        self.obs.setzen(wer, db=wert / 10)
                    elif param == "on":
                        self.obs.setzen(wer, stumm=not wert)
                    n += 1
        return n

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
        if a == "ton_merken":
            name = str(b.get("name", "")).strip()[:60]
            if name:
                n = self.merken(name)
                self._melden(f"„{name}“ gemerkt ({n} Werte)" if n else "Noch keine Werte bekannt – nichts gemerkt", not n)
            return
        if a == "ton_laden":
            name = str(b.get("name", ""))
            nur = b.get("kanaele")
            n = self.laden(name, [str(x) for x in nur] if isinstance(nur, list) else None)
            self._melden(f"„{name}“ geladen: {n} Werte geändert" if n else f"„{name}“: alles stand schon so")
            return
        if a == "ton_speicher_loeschen":
            with self.lock:
                self.speicher.pop(str(b.get("name", "")), None)
                self.version += 1
            self._speichern()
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
        elif a == "ton_raum":
            if not self.raum_setzen(kanal, bool(b.get("an"))):
                self._melden("Raum-Schalter noch nicht gelernt oder Pult nicht erreichbar", True)
        elif a == "ton_raum_lernen":
            self.raum_lernen()
        elif a == "ton_raum_vergessen":
            with self.lock:
                self.raum = []
                self.version += 1
            self._speichern()
        elif a == "ton_abgleich":
            threading.Thread(target=self.abgleich, args=(self._alle_kanaele(),), daemon=True).start()

    @staticmethod
    def _nr(k: dict) -> int | None:
        try:
            n = int(str(k.get("kanal", "")).strip())
        except ValueError:
            return None
        return n if 1 <= n <= 32 else None

    def _kanal_liste(self) -> list[dict]:
        m = self.mikros
        return list(getattr(m, "kanaele", []) or []) if m is not None else []

    def schnappschuss(self) -> dict:
        self._anmelden()
        if getattr(self.mikros, "verbunden", False):
            self.bei_bedarf_abfragen()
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
                                "automatik": soll.get(k["name"]) is not None, "art": "pult"})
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
            return {"verbunden": bool(getattr(m, "verbunden", False)), "kanaele": kanaele,
                    "obs": None if self.obs is None else {"verbunden": self.obs.verbunden, "alle": list(self.obs.alle)},
                    "speicher": [{"name": n, "zeit": v.get("zeit", ""), "kanaele": sorted(v["kanaele"]),
                                  "werte": sum(len(w) for w in v["kanaele"].values())}
                                 for n, v in sorted(self.speicher.items())],
                    "raum_gelernt": len(self.raum), "abfragbar": sorted(self.vorlagen), "lernen": max(0, round(self.lernen_bis - time.monotonic())),
                    "version": self.version,
                    "meldung": self.meldung if self.meldung and time.time() - self.meldung["zeit"] < 8 else None}
