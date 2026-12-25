"""Mikrofone je Kategorie: welche Pult-Kanaele bei einem Ablaufpunkt an bzw. aus sein sollen.

- Kanal-Aliase ("Kanzel" = Kanal 17) pflegt man im Ablauf-Dock. Damit der Liedfilter einen
  Kanal schalten und mitlesen kann, wird er einmal "gelernt": im Dock "Lernen" klicken und am
  Pult die ON-Taste dieses Kanals druecken.
- Je Kategorie (Lied, Predigt, ...) gibt es eine Liste "an" und eine Liste "aus" (Standard).
  Ein Ablaufpunkt kann eigene Listen haben (im Dock am Punkt mit x / + geaendert, wie die Kamera);
  sonst gilt der Standard seiner Kategorie. Was in keiner Liste steht, bleibt, wie es ist.
  - An-Mikros (z. B. Kanzel): werden fuer den Punkt eingeschaltet, falls sie nicht schon an
    sind, und danach immer wieder aus - auch wenn sie vorher schon an waren (Nutzer, 24.12.2026).
    Ausnahme Video ("Film", z. B. PC-Ton): danach wie vorher.
  - Aus-Mikros (z. B. Raum-/Musikmikros waehrend der Predigt): werden fuer den Punkt
    ausgeschaltet und danach wieder an - wenn sie vorher an waren.
  - Folgt ein Punkt, der dasselbe will, bleibt das Mikro, wie es ist; zurueckgestellt wird erst,
    wenn kein Punkt es mehr verlangt. War der Zustand vorher unbekannt, gilt fuer An-Mikros
    "vorher aus", fuer Aus-Mikros "vorher an".
- Schalter "Mikros": automatisch = beim Punktwechsel schalten ("an" sofort, "aus" erst nach
  einigen Sekunden, damit kein Wort abgeschnitten wird); von Hand = nur warnen, wenn ein Kanal
  anders steht als der Punkt verlangt.
- Fader: je Kanal kann zusaetzlich der Fader gelernt werden ("Fader lernen", Fader bewegen und
  auf dem ueblichen Stand stehen lassen = "normal"). Steht er nahe -unendlich, obwohl das Mikro
  beim laufenden oder naechsten Punkt an sein soll, warnt das Dock; deutlich unter "normal" gibt
  einen leiseren Hinweis.
- Fernbedienung: zwei Tasten am Pult (gedacht: USER DEFINED KEYS 7 = Zurueck, 8 = Weiter) werden
  gelernt wie ON-Tasten und wirken wie die OBS-Hotkeys "Ablauf: Zurueck/Weiter".
- Pult-Szene: Das Pult meldet einen Szenenwechsel als Program Change. Steht es nicht auf der
  Soll-Szene (Standard 02), warnt das Dock. Den Stand beim Start kennt man erst nach dem ersten
  Szenenwechsel.
- Verbindung: wird alle 2 s geprueft; der Grund, warum keine Verbindung besteht (Kabel, Treiber,
  belegt ...), steht im Dock (mischpult.diagnose_text).
- Gespeichert in mischpult.json (im Git-Repo: gilt fuer das Pult der Kirche, nicht je Rechner).

AM ECHTEN PULT NOCH ZU PRUEFEN (Stand 21.12.2026, KIRCHENRECHNER_TODO.md Abschnitt 5):
Program-Change-Nummer <-> Szene (mischpult.szene_aus_programm), was die User-Tasten senden,
Fader-CC grob/fein, Erkennen eines gezogenen USB-Kabels.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path

log = logging.getLogger("liedfilter")

NEU_VERBINDEN_S = 20
NEU_VERBINDEN_NACH_TRENNUNG_S = 5   # nach einem gezogenen Kabel schneller wieder versuchen
PRUEFEN_S = 2                       # so oft nachsehen, ob das Pult noch da ist
TASTE_SPERRE_S = 0.4                # Doppelmeldungen einer Taste (Prellen) zusammenfassen
TASTEN = ("zurueck", "weiter")
FADER_UNTEN = 0.12        # Anteil des Faderwegs: darunter "nahe -unendlich" (verdaechtig)
FADER_DEUTLICH_UNTER = 0.30  # so viel (Anteil des Wegs) unter "normal" gibt einen Hinweis
# Video ("film"): die An-Mikros der Kategorie Film werden immer geschaltet (auch "von Hand"),
# ihr Fader geht auf FILM_FADER_ZIEL, wenn er bei FILM_FADER_MIN oder darunter steht.
FILM = "film"
FILM_FADER_MIN = 0.05
FILM_FADER_ZIEL = 0.24


def _fader_max(schluessel: str) -> int:
    """Wertebereich eines Fader-Schluessels: CC grob 0-127, Yamaha-Parameter (SysEx) 0-1023."""
    return 1023 if schluessel.startswith("sx:") else 127


def _bleibt_vorgabe(name: str) -> bool:
    """Nach dem Punkt anlassen? Voreinstellung: nur das Headset (Nutzer, 25.12.2026)."""
    return "headset" in name.casefold()


def _szene_aus(schluessel: str) -> int | None:
    from mischpult import szene_aus_programm
    try:
        return szene_aus_programm(int(schluessel.split(":")[2]))
    except (IndexError, ValueError):
        return None


class Mikros:
    def __init__(self, datei: Path, pult=None, kategorien: list[tuple[str, str]] | None = None):
        self.datei = Path(datei)
        self.pult = pult  # mischpult.Mischpult oder ein Ersatz fuer Tests
        self.kategorie_namen = dict(kategorien or [])
        self.lock = threading.RLock()
        self.kanaele: list[dict] = []  # {"name", "kanal", "midi"}
        self.kategorien: dict[str, dict[str, list[str]]] = {}  # kategorie -> {"an": [...], "aus": [...]}
        # Gruppen (z. B. "Band" -> [Gitarre, Bass, Gesang 1]): im Dock gemeinsam an Punkt/Kategorie hinzufuegen.
        # Nur eine Abkuerzung beim Eintragen; geschaltet werden weiter die einzelnen Mikros.
        self.gruppen: dict[str, list[str]] = {}
        self.automatisch = False
        self.aus_verzoegerung_s = 3.0
        self.verbunden = False
        self.port = ""
        self.version = 0
        self.meldung: dict | None = None
        self._kategorie: str | None = None  # Kategorie des laufenden Punkts (None = keiner)
        self._punkt = ""
        self._eigen: dict | None = None  # eigene Mikro-Listen des laufenden Punkts (None = Standard)
        self._naechste_eigen: dict | None = None
        self._vorher: dict[str, bool | None] = {}  # von uns umgestellte Mikros -> Zustand davor (zum Zurueckstellen; None = so lassen)
        self._aus_um: dict[str, float] = {}  # Alias -> wann ausschalten
        self._an_offen: list[str] = []  # sofort einzuschalten
        self._fader_offen: list[str] = []  # Video: Fader dieser Mikros pruefen (zu weit unten -> hochziehen)
        self._lernen: str | None = None   # Alias, "fader:<Alias>" oder "taste:<zurueck|weiter>"
        self._lernen_bis = 0.0
        self._lauf = False
        self._wecker = threading.Event()
        self._versucht = 0.0
        self._geprueft = 0.0
        self.getrennt_um: float | None = None  # time.time() einer Trennung waehrend des Betriebs
        # Fernbedienung, Szene, Fader
        self.tasten: dict[str, str] = {t: "" for t in TASTEN}  # aktion -> MIDI-Schluessel
        self.bei_taste = None  # bei_taste("weiter" | "zurueck"), gesetzt von liedfilter.py
        self._taste_zuletzt: dict[str, float] = {}
        self.szene_soll = 2
        self.szene_ist: int | None = None
        self._naechste: str | None = None  # Kategorie des naechsten Punkts
        self._vorab = False  # Lied mit H beendet: An-Mikros des naechsten Punkts schon an (Nutzer, 24.12.2026)
        self.laden()

    # --- Datei -----------------------------------------------------------------
    def laden(self) -> None:
        try:
            d = json.loads(self.datei.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError) as fehler:
            log.warning("Mikros: %s nicht gelesen: %s", self.datei.name, fehler)
            return
        with self.lock:
            self.kanaele = [{"name": str(k["name"]), "kanal": str(k.get("kanal", "")), "midi": str(k.get("midi", "")),
                             "fader": str(k.get("fader", "")),
                             "fader_normal": k["fader_normal"] if isinstance(k.get("fader_normal"), int) else None,
                             "bleibt": k["bleibt"] if isinstance(k.get("bleibt"), bool) else _bleibt_vorgabe(str(k["name"]))}
                            for k in d.get("kanaele", []) if isinstance(k, dict) and k.get("name")]
            self.kategorien = {str(kat): {"an": [str(n) for n in v.get("an", [])], "aus": [str(n) for n in v.get("aus", [])]}
                               for kat, v in d.get("kategorien", {}).items() if isinstance(v, dict)}
            namen = {k["name"] for k in self.kanaele}
            self.gruppen = {str(g): [str(n) for n in m if str(n) in namen]
                            for g, m in d.get("gruppen", {}).items() if isinstance(m, list)}
            self.automatisch = bool(d.get("automatisch", False))
            self.aus_verzoegerung_s = float(d.get("aus_verzoegerung_s", 3.0))
            tasten = d.get("tasten", {}) if isinstance(d.get("tasten"), dict) else {}
            self.tasten = {t: str(tasten.get(t, "")) for t in TASTEN}
            try:
                self.szene_soll = int(d.get("szene_soll", 2))
            except (TypeError, ValueError):
                pass

    def speichern(self) -> None:
        with self.lock:
            daten = {"automatisch": self.automatisch, "aus_verzoegerung_s": self.aus_verzoegerung_s,
                     "szene_soll": self.szene_soll,
                     "tasten": dict(self.tasten),
                     "kanaele": self.kanaele,
                     "kategorien": {k: v for k, v in self.kategorien.items() if v["an"] or v["aus"]},
                     "gruppen": self.gruppen}
        try:
            neu = self.datei.with_suffix(".tmp")
            neu.write_text(json.dumps(daten, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            neu.replace(self.datei)
        except OSError as fehler:
            log.warning("Mikros nicht gespeichert: %s", fehler)

    # --- Hilfen ------------------------------------------------------------------
    def _kanal(self, name: str) -> dict | None:
        return next((k for k in self.kanaele if k["name"] == name), None)

    def _melden(self, text: str, fehler: bool = False) -> None:
        self.meldung = {"text": text, "fehler": fehler, "zeit": time.time()}
        self.version += 1

    def zuordnung(self, kategorie: str | None, eigen: dict | None = None) -> dict[str, list[str]]:
        """Welche Mikros ein Punkt an / aus haben will: eigene Listen des Punkts, sonst der
        Standard seiner Kategorie. Nur Kanaele, die es gibt, in der Reihenfolge der Kanalliste;
        steht ein Kanal in beiden Listen, gilt "an".
        Hat ``eigen`` eine ``basis`` (Standard der Kategorie beim Aendern), zaehlt nur, was am Punkt
        davon abweicht: Spaetere Aenderungen an der Kategorie kommen auch dort an."""
        basis = eigen.get("basis") if eigen is not None else None
        if basis is not None:
            def stand(listen: dict, n: str) -> str | None:
                return next((s for s in ("an", "aus") if n in listen.get(s, [])), None)
            kat = self.kategorien.get(kategorie, {})
            z = {"an": [], "aus": []}
            for n in (k["name"] for k in self.kanaele):
                s = stand(eigen, n)
                if s == stand(basis, n):  # am Punkt nicht geaendert
                    s = stand(kat, n)
                if s:
                    z[s].append(n)
        elif eigen is not None:
            z = {"an": list(eigen.get("an", [])), "aus": list(eigen.get("aus", []))}
        elif kategorie is None:
            return {"an": [], "aus": []}
        else:
            z = self.kategorien.get(kategorie, {"an": [], "aus": []})
        namen = [k["name"] for k in self.kanaele]
        an = [n for n in namen if n in z["an"]]
        return {"an": an, "aus": [n for n in namen if n in z["aus"] and n not in an]}

    def soll(self) -> dict[str, bool]:
        """Alias -> soll an (True) / aus (False) fuer den laufenden Punkt."""
        with self.lock:
            if self._kategorie is None and self._eigen is None:
                return {}
            z = self.zuordnung(self._kategorie, self._eigen)
            soll = {**{n: True for n in z["an"]}, **{n: False for n in z["aus"]}}
            if self._vorab and (self._naechste is not None or self._naechste_eigen is not None):
                # nach H am Liedende: wer als Naechstes spricht, ist schon zu hoeren, sobald er anfaengt;
                # die Aus-Liste des naechsten Punkts wartet bis zum Punktwechsel
                for n in self.zuordnung(self._naechste, self._naechste_eigen)["an"]:
                    soll[n] = True
            return soll

    def naechste_an(self) -> list[str]:
        """An-Mikros des naechsten Punkts (Ton-Teil der App: gestrichelt, Nutzer 24.12.2026)."""
        with self.lock:
            if self._naechste is None and self._naechste_eigen is None:
                return []
            return list(self.zuordnung(self._naechste, self._naechste_eigen)["an"])

    def ist(self, name: str) -> bool | None:
        k = self._kanal(name)
        if not k or not k["midi"] or self.pult is None or not self.verbunden:
            return None
        return self.pult.ist_an(k["midi"])

    def fader_stand(self, name: str) -> dict | None:
        """Stellung des gelernten Faders: anteil (0..1), normal (0..1 oder None), unten (nahe
        -unendlich), tief (deutlich unter normal). None = nicht gelernt oder noch nicht gemeldet."""
        k = self._kanal(name)
        if not k or not k.get("fader") or self.pult is None or not self.verbunden:
            return None
        w = self.pult.wert(k["fader"])
        if w is None:
            return None
        hoechst = _fader_max(k["fader"])
        anteil = max(0.0, min(1.0, w / hoechst))
        normal = k["fader_normal"] / hoechst if k.get("fader_normal") is not None else None
        unten = anteil <= FADER_UNTEN
        tief = (not unten and normal is not None and normal - anteil >= FADER_DEUTLICH_UNTER)
        return {"anteil": round(anteil, 3), "normal": None if normal is None else round(normal, 3),
                "unten": unten, "tief": tief}

    def fader_unten(self, name: str) -> bool | None:
        """Steht der gelernte Fader nahe -unendlich? None = nicht gelernt oder Stellung unbekannt."""
        f = self.fader_stand(name)
        return None if f is None else f["unten"]

    def _fader_warnung(self, name: str, vorab: str = "") -> str | None:
        f = self.fader_stand(name)
        if f is None or not (f["unten"] or f["tief"]):
            return None
        stand = f"{round(f['anteil'] * 100)} %" + (f", normal {round(f['normal'] * 100)} %" if f["normal"] is not None else "")
        if vorab:
            return f"Als Nächstes {vorab}: {name}-Fader steht {'fast ganz unten' if f['unten'] else 'tief'} ({stand})"
        if f["unten"]:
            return f"{name}: Fader fast ganz unten ({stand}) – das Mikro ist kaum zu hören"
        return f"{name}: Fader deutlich unter dem normalen Stand ({stand})"

    def warnungen(self) -> list[str]:
        """Kanaele, die anders stehen als der laufende Punkt verlangt (nur bekannte Zustaende),
        und verdaechtige Fader bei Mikros, die jetzt oder beim naechsten Punkt an sein sollen."""
        aus = []
        with self.lock:
            for name, an in self.soll().items():
                if name in self._aus_um or name in self._an_offen:
                    continue  # wird gleich geschaltet
                ist = self.ist(name)
                if an and self.automatisch and not (self._kanal(name) or {}).get("midi"):
                    aus.append(f"{name} soll an sein, ist aber nicht gelernt – bitte am Pult einschalten")
                if ist is not None and ist != an:
                    aus.append(f"{name} ist {'aus' if an else 'an'} – sollte {'an' if an else 'aus'} sein")
            jetzt = [n for n, an in self.soll().items() if an]
            for name in jetzt:
                if w := self._fader_warnung(name):
                    aus.append(w)
            if self._naechste is not None or self._naechste_eigen is not None:
                vorab = self.kategorie_namen.get(self._naechste, self._naechste or "")
                for name in self.zuordnung(self._naechste, self._naechste_eigen)["an"]:
                    if name not in jetzt and (w := self._fader_warnung(name, vorab or "der nächste Punkt")):
                        aus.append(w)
        return aus

    def eingerichtet(self) -> bool:
        """Wird das Pult hier ueberhaupt benutzt (etwas gelernt)? Sonst keine roten Hinweise oben."""
        return any(k["midi"] or k.get("fader") for k in self.kanaele) or any(self.tasten.values())

    def hinweise(self) -> list[dict]:
        """Wichtige Pult-Hinweise fuer oben im Dock: Verbindung weg, falsche Szene."""
        from mischpult import diagnose_text
        aus = []
        with self.lock:
            if not self.verbunden and (self.getrennt_um is not None or self.eingerichtet()):
                d = getattr(self.pult, "diagnose", None) if self.pult is not None else None
                text = diagnose_text(*d) if d else "Pult nicht verbunden."
                aus.append({"text": "Mischpult: " + text, "rot": True})
            elif self.verbunden and self.szene_ist is not None and self.szene_ist != self.szene_soll:
                aus.append({"text": f"Pult steht auf Szene {self.szene_ist:02d} statt {self.szene_soll:02d}.",
                            "rot": False})
        return aus

    # --- Ablauf ------------------------------------------------------------------
    def punkt(self, kategorie: str | None, text: str = "", naechste: str | None = None,
              eigen: dict | None = None, naechste_eigen: dict | None = None, vorab: bool = False) -> None:
        """Vom Ablauf beim Punktwechsel (kategorie None und eigen None = kein Punkt dran).
        eigen = eigene Mikro-Listen des Punkts ({"an": [...], "aus": [...]}, None = Standard der
        Kategorie); naechste/naechste_eigen = dasselbe fuer den naechsten offenen Punkt (Fader vorab).
        vorab: dessen An-Mikros schon jetzt einschalten (Lied mit H beendet)."""
        with self.lock:
            if vorab and not self._vorab:
                log.info("MIKROS: Lied zu Ende (H) – Mikros für den nächsten Punkt schon an")
            self._kategorie, self._punkt, self._naechste, self._vorab = kategorie, text, naechste, vorab
            self._eigen, self._naechste_eigen = eigen, naechste_eigen
            self._umstellen()
            self.version += 1
        self._wecker.set()

    def _film_fader(self) -> None:
        """Video: Fader der Film-Mikros hochziehen, wenn sie (fast) ganz unten stehen."""
        with self.lock:
            namen, self._fader_offen = self._fader_offen, []
        for name in namen:
            with self.lock:
                k = self._kanal(name)
                schluessel = (k or {}).get("fader", "")
            if not schluessel:
                continue
            f = self.fader_stand(name)
            if f is None:
                log.info("MIKROS: Fader '%s' – Stellung unbekannt (seit dem Start nicht bewegt), nicht gesetzt", name)
                continue
            if f["anteil"] > FILM_FADER_MIN:
                continue
            ok = getattr(self.pult, "fader_setzen", lambda *_: False)(schluessel, FILM_FADER_ZIEL)
            log.info("MIKROS: Fader '%s' stand bei %d %% – auf %d %% gestellt%s", name, round(f["anteil"] * 100),
                     round(FILM_FADER_ZIEL * 100), "" if ok else " - FEHLGESCHLAGEN")
            with self.lock:
                self.version += 1

    def _planen(self, name: str, an: bool, jetzt: float) -> None:
        if an:
            self._aus_um.pop(name, None)
            if name not in self._an_offen:
                self._an_offen.append(name)
        else:
            if name in self._an_offen:
                self._an_offen.remove(name)
            self._aus_um.setdefault(name, jetzt + self.aus_verzoegerung_s)

    def _umstellen(self) -> None:
        """Schalten fuer den laufenden Punkt planen und zurueckstellen, was kein Punkt mehr will
        (unter Sperre)."""
        film = self._kategorie == FILM and self._eigen is None
        if not self.automatisch and not film and not self._vorher:
            self._aus_um.clear()
            self._an_offen.clear()
            return  # von Hand: der Mensch entscheidet - nur ein Video schaltet trotzdem (s. u.)
        jetzt = time.monotonic()
        # von Hand: nur die Mikros von "Film" (Video laeuft), danach zurueck wie vorher
        soll = self.soll() if self.automatisch or film else {}
        if film:
            for name, an in soll.items():
                if an and name not in self._fader_offen:
                    self._fader_offen.append(name)
        for name, an in soll.items():
            ist = self.ist(name)
            if name not in self._vorher:
                # Zustand vor dem Punkt merken; unbekannt: An-Mikro war aus, Aus-Mikro war an.
                # Steht noch ein Schalten aus (Punkte schnell nacheinander), zaehlt dessen Ziel: sonst galt ein Mikro,
                # das gerade ausgehen sollte, als "vorher an" und blieb danach an (24.12.2026)
                offen = False if name in self._aus_um else True if name in self._an_offen else ist
                self._vorher[name] = (not an) if offen is None else offen
            if an and not film:
                # Mikro eines Punkts: danach immer aus (Nutzer, 24.12.2026) - ausser "nach dem Punkt anlassen"
                # (z. B. Headset, Nutzer 25.12.2026): dann lassen, wie es ist
                self._vorher[name] = None if (self._kanal(name) or {}).get("bleibt") else False
            elif not an and self._vorher[name] is None:
                self._vorher[name] = ist is not False  # jetzt ausdruecklich aus: danach wie bei jedem Aus-Mikro
            if ist != an or name in self._aus_um or name in self._an_offen:
                self._planen(name, an, jetzt)
        for name in [n for n in self._vorher if n not in soll]:
            zurueck = self._vorher.pop(name)
            if self._kanal(name) is None or zurueck is None:
                continue
            ist = self.ist(name)
            if ist != zurueck or name in self._aus_um or name in self._an_offen:
                log.info("MIKROS: %s nach dem Punkt wieder %s", name, "an" if zurueck else "aus")
                self._planen(name, zurueck, jetzt)

    # --- Faden: verbinden, schalten, lernen ---------------------------------------
    def start(self) -> None:
        if self.pult is None or self._lauf:
            return
        self._lauf = True
        self.pult.beobachter.append(self._pult_meldung)
        if hasattr(self.pult, "mitleser"):
            self.pult.mitleser.append((self, self._mitlesen))
        threading.Thread(target=self._schleife, name="mikros", daemon=True).start()

    def schliessen(self) -> None:
        self._lauf = False
        self._wecker.set()
        if self.pult is not None and self.verbunden:
            self.pult.schliessen()
            self.verbunden = False

    def _mitlesen(self, schluessel: str, wert: int) -> None:
        """Der Ton-Teil hat etwas geschaltet oder abgefragt: im Dock gleich zeigen."""
        with self.lock:
            if any(schluessel in (k["midi"], k.get("fader")) for k in self.kanaele):
                self.version += 1

    def _pult_meldung(self, schluessel: str, wert: int, roh: bytes) -> None:
        aktion = None
        with self.lock:
            if self._lernen:
                return  # waehrend des Lernens loest keine Taste etwas aus
            taste = next((t for t, s in self.tasten.items() if s and s == schluessel), None)
            if taste is not None:
                jetzt = time.monotonic()
                if wert > 0 and jetzt - self._taste_zuletzt.get(taste, 0) > TASTE_SPERRE_S:
                    self._taste_zuletzt[taste] = jetzt
                    aktion = taste
            elif schluessel.startswith("pc:"):
                szene = _szene_aus(schluessel)
                if szene is not None and szene != self.szene_ist:
                    self.szene_ist = szene
                    log.info("PULT: Szene %02d aufgerufen%s", szene,
                             "" if szene == self.szene_soll else f" (Soll: {self.szene_soll:02d})")
                    self.version += 1
            if any(k["midi"] == schluessel or k.get("fader") == schluessel for k in self.kanaele):
                self.version += 1  # Zustand im Dock neu zeigen
        if aktion and self.bei_taste is not None:
            log.info("PULT: Taste '%s'", aktion)
            self.bei_taste(aktion)

    def _schleife(self) -> None:
        while self._lauf:
            self._wecker.wait(0.25)
            self._wecker.clear()
            if not self._lauf:
                return
            try:
                self._schritt()
            except Exception as fehler:  # nie den Faden verlieren
                log.warning("Mikros: %s", fehler)

    def _schritt(self) -> None:
        jetzt = time.monotonic()
        if self.verbunden and jetzt - self._geprueft >= PRUEFEN_S:
            self._geprueft = jetzt
            if not self.pult.noch_da():  # USB-Kabel gezogen, Pult aus
                self.pult.getrennt()
                with self.lock:
                    self.verbunden = False
                    self.getrennt_um = time.time()
                    self.szene_ist = None  # nach dem Wiederverbinden unbekannt
                    self._lernen = None
                    self.version += 1
                log.warning("PULT: Verbindung verloren")
                self._versucht = jetzt
                return
        if not self.verbunden:
            warten = NEU_VERBINDEN_NACH_TRENNUNG_S if self.getrennt_um else NEU_VERBINDEN_S
            if jetzt - self._versucht < warten:
                return
            self._versucht = jetzt
            alt = getattr(self.pult, "diagnose", None)
            ok = self.pult.verbinden()
            if not ok:
                if getattr(self.pult, "diagnose", None) != alt:
                    with self.lock:
                        self.version += 1  # neuer Grund -> Dock neu zeigen
                return
            with self.lock:
                if self.getrennt_um is not None:
                    log.info("PULT: wieder verbunden")
                    self._melden("Mischpult wieder verbunden")
                self.verbunden = True
                self.getrennt_um = None
                self.port = getattr(self.pult, "ein_name", "")
                self.version += 1
                gelernt = [k["midi"] for k in self.kanaele if k["midi"]]
            for m in gelernt:  # Zustand erfragen (geht nur bei SysEx-Kanaelen)
                self.pult.abfragen(m)
        with self.lock:
            an = [n for n in self._an_offen]
            self._an_offen.clear()
            aus = [n for n, t in self._aus_um.items() if t <= jetzt]
            for n in aus:
                del self._aus_um[n]
            ziele = [(n, True) for n in an] + [(n, False) for n in aus]
            midi = {n: (self._kanal(n) or {}).get("midi", "") for n, _ in ziele}
        for name, wert in ziele:
            if not midi[name]:
                log.info("MIKROS: '%s' nicht gelernt - nicht geschaltet", name)
                continue
            ok = self.pult.schalten(midi[name], wert)
            log.info("MIKROS: %s %s%s", name, "an" if wert else "aus", "" if ok else " - FEHLGESCHLAGEN")
            with self.lock:
                self.version += 1
                if not ok:
                    self._melden(f"{name} konnte nicht {'ein' if wert else 'aus'}geschaltet werden", fehler=True)
        self._film_fader()

    def _lernen_lauf(self, name: str) -> None:
        schluessel = self.pult.lernen(20) if self.verbunden else None
        with self.lock:
            if self._lernen != name:
                return  # abgebrochen
            self._lernen = None
            if schluessel and (schluessel in self.tasten.values()
                               or any(k.get("fader") == schluessel for k in self.kanaele)):
                self._melden(f"„{name}“: diese Meldung ist schon als Taste oder Fader gelernt", fehler=True)
                return
            k = self._kanal(name)
            if not schluessel or k is None:
                self._melden(f"„{name}“: keine Taste am Pult erkannt" if self.verbunden
                             else "Pult nicht verbunden – Lernen geht nicht", fehler=True)
                return
            for anderer in self.kanaele:  # eine Taste gehoert zu genau einem Alias
                if anderer is not k and anderer["midi"] == schluessel:
                    anderer["midi"] = ""
                    self._melden(f"Taste war „{anderer['name']}“ zugeordnet – jetzt „{name}“")
            k["midi"] = schluessel
            if not self.meldung or time.time() - self.meldung["zeit"] > 1:
                self._melden(f"„{name}“ gelernt")
            log.info("MIKROS: '%s' gelernt (%s)", name, schluessel)
        self.speichern()

    def _fader_lernen_lauf(self, name: str) -> None:
        marke = "fader:" + name
        schluessel = self.pult.lernen(20, art="fader") if self.verbunden else None
        with self.lock:
            if self._lernen != marke:
                return
            self._lernen = None
            k = self._kanal(name)
            if not schluessel or k is None:
                self._melden(f"„{name}“: keine Faderbewegung erkannt" if self.verbunden
                             else "Pult nicht verbunden – Lernen geht nicht", fehler=True)
                return
            if schluessel == k["midi"] or schluessel in self.tasten.values():
                self._melden(f"„{name}“: das war keine Faderbewegung (Taste?) – nochmal", fehler=True)
                return
            for anderer in self.kanaele:
                if anderer is not k and anderer.get("fader") == schluessel:
                    anderer["fader"] = ""
                    self._melden(f"Fader war „{anderer['name']}“ zugeordnet – jetzt „{name}“")
            k["fader"] = schluessel
            k["fader_normal"] = self.pult.wert(schluessel)  # dort stehen lassen = normaler Stand
            if not self.meldung or time.time() - self.meldung["zeit"] > 1:
                self._melden(f"Fader „{name}“ gelernt")
            log.info("MIKROS: Fader '%s' gelernt (%s)", name, schluessel)
        self.speichern()

    def _taste_lernen_lauf(self, aktion: str) -> None:
        marke = "taste:" + aktion
        schluessel = self.pult.lernen(20, art="taste") if self.verbunden else None
        namen = {"zurueck": "Zurück", "weiter": "Weiter"}
        with self.lock:
            if self._lernen != marke:
                return
            self._lernen = None
            if not schluessel:
                self._melden(f"{namen[aktion]}-Taste: nichts vom Pult gekommen. Sendet die Taste MIDI? "
                             "(Pult: UTILITY → USER DEFINED KEYS)" if self.verbunden
                             else "Pult nicht verbunden – Lernen geht nicht", fehler=True)
                return
            if any(k["midi"] == schluessel or k.get("fader") == schluessel for k in self.kanaele):
                self._melden("Diese Taste schaltet schon ein Mikro – bitte eine andere nehmen", fehler=True)
                return
            for andere in TASTEN:
                if andere != aktion and self.tasten[andere] == schluessel:
                    self.tasten[andere] = ""
            self.tasten[aktion] = schluessel
            self._melden(f"{namen[aktion]}-Taste gelernt")
            log.info("PULT: Taste '%s' gelernt (%s)", aktion, schluessel)
        self.speichern()

    # --- Befehle aus dem Dock -----------------------------------------------------
    def befehl(self, b: dict) -> None:
        a = b.get("aktion", "")
        name = str(b.get("name", "")).strip()
        geaendert = True
        with self.lock:
            if a == "mikro_auto":
                self.automatisch = bool(b.get("wert"))
                if not self.automatisch:  # von Hand: nichts mehr zurueckstellen (ein Video plant neu)
                    self._aus_um.clear()
                    self._an_offen.clear()
                    self._vorher.clear()
                log.info("MIKROS: %s", "automatisch" if self.automatisch else "von Hand (nur Warnungen)")
                self._umstellen()
            elif a == "mikro_verzoegerung":
                try:
                    self.aus_verzoegerung_s = max(0.0, min(30.0, float(b.get("wert", 3))))
                except (TypeError, ValueError):
                    pass
            elif a == "mikro_kanal_neu":
                if not name or self._kanal(name):
                    self._melden("Name fehlt oder ist schon vergeben", fehler=True)
                    return
                self.kanaele.append({"name": name, "kanal": str(b.get("kanal", "")).strip(), "midi": "", "fader": "", "fader_normal": None,
                                     "bleibt": _bleibt_vorgabe(name)})
            elif a == "mikro_kanal_aendern":
                k = self._kanal(str(b.get("alt", "")))
                if k is None:
                    return
                if name and name != k["name"]:
                    if self._kanal(name):
                        self._melden(f"„{name}“ gibt es schon", fehler=True)
                        return
                    for z in self.kategorien.values():  # Umbenennen auch in den Kategorien
                        for seite in ("an", "aus"):
                            z[seite] = [name if n == k["name"] else n for n in z[seite]]
                    for g in self.gruppen.values():  # und in den Gruppen
                        g[:] = [name if n == k["name"] else n for n in g]
                    if k["name"] in self._vorher:
                        self._vorher[name] = self._vorher.pop(k["name"])
                    k["name"] = name
                if "kanal" in b:
                    k["kanal"] = str(b.get("kanal", "")).strip()
            elif a == "mikro_kanal_loeschen":
                self.kanaele = [k for k in self.kanaele if k["name"] != name]
                self._vorher.pop(name, None)
                for z in self.kategorien.values():
                    for seite in ("an", "aus"):
                        z[seite] = [n for n in z[seite] if n != name]
                for g in self.gruppen.values():
                    g[:] = [n for n in g if n != name]
            elif a == "mikro_bleibt":  # nach dem Punkt anlassen (statt ausschalten)
                k = self._kanal(name)
                if k is None:
                    return
                k["bleibt"] = bool(b.get("wert"))
                log.info("MIKROS: %s nach dem Punkt %s", name, "anlassen" if k["bleibt"] else "ausschalten")
                self._umstellen()
            elif a == "mikro_vergessen":  # Gelerntes loeschen
                k = self._kanal(name)
                if k:
                    k["midi"] = ""
            elif a == "mikro_fader_vergessen":
                k = self._kanal(name)
                if k:
                    k["fader"], k["fader_normal"] = "", None
            elif a == "mikro_fader_normal":  # jetzigen Stand als normal merken
                k = self._kanal(name)
                w = self.pult.wert(k["fader"]) if k and k.get("fader") and self.pult is not None else None
                if w is None:
                    self._melden("Faderstand unbekannt – Fader einmal bewegen", fehler=True)
                    return
                k["fader_normal"] = w
                self._melden(f"„{name}“: normaler Faderstand gemerkt ({round(100 * w / _fader_max(k['fader']))} %)")
            elif a == "mikro_fader_lernen":
                if self._kanal(name) is None:
                    return
                if not self.verbunden:
                    self._melden("Pult nicht verbunden – Lernen geht nicht", fehler=True)
                    return
                self._lernen = "fader:" + name
                threading.Thread(target=self._fader_lernen_lauf, args=(name,), daemon=True).start()
                geaendert = False
            elif a == "mikro_taste_lernen":
                aktion = str(b.get("wert", ""))
                if aktion not in TASTEN:
                    return
                if not self.verbunden:
                    self._melden("Pult nicht verbunden – Lernen geht nicht", fehler=True)
                    return
                self._lernen = "taste:" + aktion
                threading.Thread(target=self._taste_lernen_lauf, args=(aktion,), daemon=True).start()
                geaendert = False
            elif a == "mikro_taste_vergessen":
                aktion = str(b.get("wert", ""))
                if aktion in TASTEN:
                    self.tasten[aktion] = ""
            elif a == "mikro_szene_soll":
                try:
                    self.szene_soll = max(0, min(99, int(b.get("wert"))))
                except (TypeError, ValueError):
                    return
            elif a == "mikro_lernen":
                if self._kanal(name) is None:
                    return
                if not self.verbunden:
                    self._melden("Pult nicht verbunden – Lernen geht nicht", fehler=True)
                    return
                self._lernen = name
                threading.Thread(target=self._lernen_lauf, args=(name,), daemon=True).start()
                geaendert = False
            elif a == "mikro_lernen_abbrechen":
                self._lernen = None
                geaendert = False
            elif a == "mikro_zuordnung":  # Kategorie x Kanal: "an" / "aus" / ""
                kat, wert = str(b.get("kategorie", "")), str(b.get("wert", ""))
                if self._kanal(name) is None or (self.kategorie_namen and kat not in self.kategorie_namen):
                    return
                z = self.kategorien.setdefault(kat, {"an": [], "aus": []})
                for seite in ("an", "aus"):
                    if name in z[seite]:
                        z[seite].remove(name)
                if wert in ("an", "aus"):
                    z[wert].append(name)
                if kat == self._kategorie and self._eigen is None:
                    self._umstellen()
            elif a == "mikro_gruppe_neu":
                if not name or name in self.gruppen:
                    self._melden("Gruppenname fehlt oder ist schon vergeben", fehler=True)
                    return
                self.gruppen[name] = []
            elif a == "mikro_gruppe_mitglied":  # Mikro in Gruppe an/aus
                g, mikro = self.gruppen.get(str(b.get("gruppe", ""))), str(b.get("mikro", ""))
                if g is None or self._kanal(mikro) is None:
                    return
                if mikro in g:
                    g.remove(mikro)
                else:
                    g.append(mikro)
            elif a == "mikro_gruppe_loeschen":
                if self.gruppen.pop(name, None) is None:
                    return
            elif a == "mikro_schalten":  # Probe-Knopf im Dock
                k = self._kanal(name)
                if k and k["midi"] and self.verbunden:
                    threading.Thread(target=self.pult.schalten, args=(k["midi"], bool(b.get("wert"))),
                                     daemon=True).start()
                geaendert = False
            else:
                return
            self.version += 1
        if geaendert:
            self.speichern()
        self._wecker.set()

    # --- Anzeige -----------------------------------------------------------------
    def schnappschuss(self) -> dict:
        with self.lock:
            jetzt = time.monotonic()
            soll = self.soll()
            from mischpult import diagnose_text
            d = getattr(self.pult, "diagnose", None) if self.pult is not None else None
            return {
                "verbunden": self.verbunden, "port": self.port, "automatisch": self.automatisch,
                "verzoegerung": self.aus_verzoegerung_s, "lernen": self._lernen,
                "version": self.version,
                "diagnose": None if self.verbunden or not d else diagnose_text(*d),
                "senden": bool(getattr(self.pult, "aus", None)) if self.verbunden else None,
                # noch nichts empfangen: normal, bis jemand am Pult etwas drueckt (sonst Tx pruefen)
                "etwas_empfangen": bool(getattr(self.pult, "empfangen", 0)) if self.verbunden else None,
                "hinweise": self.hinweise(),
                "szene": {"ist": self.szene_ist, "soll": self.szene_soll},
                "tasten": {t: bool(s) for t, s in self.tasten.items()},
                "kanaele": [{"name": k["name"], "kanal": k["kanal"], "gelernt": bool(k["midi"]), "bleibt": bool(k.get("bleibt")),
                             "an": self.ist(k["name"]), "soll": soll.get(k["name"]),
                             "fader_gelernt": bool(k.get("fader")), "fader": self.fader_stand(k["name"])}
                            for k in self.kanaele],
                "kategorien": {k: dict(v) for k, v in self.kategorien.items()},
                "gruppen": {g: list(m) for g, m in self.gruppen.items()},
                "warnungen": self.warnungen(),
                "ausstehend": [{"name": n, "in_s": max(0, round(t - jetzt))} for n, t in self._aus_um.items()],
                "meldung": self.meldung if self.meldung and time.time() - self.meldung["zeit"] < 8 else None,
            }
