"""Mikrofone je Kategorie: welche Pult-Kanaele bei einem Ablaufpunkt an bzw. aus sein sollen.

- Kanal-Aliase ("Kanzel" = Kanal 17) pflegt man im Ablauf-Dock. Damit der Liedfilter einen
  Kanal schalten und mitlesen kann, wird er einmal "gelernt": im Dock "Lernen" klicken und am
  Pult die ON-Taste dieses Kanals druecken.
- Je Kategorie (Lied, Predigt, ...) gibt es eine Liste "an" und eine Liste "aus". Was in keiner
  steht, bleibt, wie es ist.
- Schalter "Mikros": automatisch = beim Punktwechsel schalten ("an" sofort, "aus" erst nach
  einigen Sekunden, damit kein Wort abgeschnitten wird); von Hand = nur warnen, wenn ein Kanal
  anders steht als die Kategorie verlangt.
- Gespeichert in mischpult.json (im Git-Repo: gilt fuer das Pult der Kirche, nicht je Rechner).
"""

from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path

log = logging.getLogger("liedfilter")

NEU_VERBINDEN_S = 20


class Mikros:
    def __init__(self, datei: Path, pult=None, kategorien: list[tuple[str, str]] | None = None):
        self.datei = Path(datei)
        self.pult = pult  # mischpult.Mischpult oder ein Ersatz fuer Tests
        self.kategorie_namen = dict(kategorien or [])
        self.lock = threading.RLock()
        self.kanaele: list[dict] = []  # {"name", "kanal", "midi"}
        self.kategorien: dict[str, dict[str, list[str]]] = {}  # kategorie -> {"an": [...], "aus": [...]}
        self.automatisch = False
        self.aus_verzoegerung_s = 3.0
        self.verbunden = False
        self.port = ""
        self.version = 0
        self.meldung: dict | None = None
        self._kategorie: str | None = None  # Kategorie des laufenden Punkts (None = keiner)
        self._punkt = ""
        self._aus_um: dict[str, float] = {}  # Alias -> wann ausschalten
        self._an_offen: list[str] = []  # sofort einzuschalten
        self._lernen: str | None = None
        self._lernen_bis = 0.0
        self._lauf = False
        self._wecker = threading.Event()
        self._versucht = 0.0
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
            self.kanaele = [{"name": str(k["name"]), "kanal": str(k.get("kanal", "")), "midi": str(k.get("midi", ""))}
                            for k in d.get("kanaele", []) if isinstance(k, dict) and k.get("name")]
            self.kategorien = {str(kat): {"an": [str(n) for n in v.get("an", [])], "aus": [str(n) for n in v.get("aus", [])]}
                               for kat, v in d.get("kategorien", {}).items() if isinstance(v, dict)}
            self.automatisch = bool(d.get("automatisch", False))
            self.aus_verzoegerung_s = float(d.get("aus_verzoegerung_s", 3.0))

    def speichern(self) -> None:
        with self.lock:
            daten = {"automatisch": self.automatisch, "aus_verzoegerung_s": self.aus_verzoegerung_s,
                     "kanaele": self.kanaele,
                     "kategorien": {k: v for k, v in self.kategorien.items() if v["an"] or v["aus"]}}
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

    def soll(self) -> dict[str, bool]:
        """Alias -> soll an (True) / aus (False) fuer den laufenden Punkt."""
        with self.lock:
            if self._kategorie is None:
                return {}
            z = self.kategorien.get(self._kategorie, {"an": [], "aus": []})
            # in der Reihenfolge der Kanalliste; steht ein Kanal in beiden, gilt "an"
            return {k["name"]: k["name"] in z["an"] for k in self.kanaele
                    if k["name"] in z["an"] or k["name"] in z["aus"]}

    def ist(self, name: str) -> bool | None:
        k = self._kanal(name)
        if not k or not k["midi"] or self.pult is None or not self.verbunden:
            return None
        return self.pult.ist_an(k["midi"])

    def warnungen(self) -> list[str]:
        """Kanaele, die anders stehen als der laufende Punkt verlangt (nur bekannte Zustaende)."""
        aus = []
        with self.lock:
            for name, an in self.soll().items():
                if name in self._aus_um or name in self._an_offen:
                    continue  # wird gleich geschaltet
                ist = self.ist(name)
                if ist is not None and ist != an:
                    aus.append(f"{name} ist {'aus' if an else 'an'} – sollte {'an' if an else 'aus'} sein")
        return aus

    # --- Ablauf ------------------------------------------------------------------
    def punkt(self, kategorie: str | None, text: str = "") -> None:
        """Vom Ablauf beim Punktwechsel (None = kein Punkt dran)."""
        with self.lock:
            self._kategorie, self._punkt = kategorie, text
            if not self.automatisch or kategorie is None:
                self._aus_um.clear()
                self._an_offen.clear()
                self.version += 1
                return
            jetzt = time.monotonic()
            for name, an in self.soll().items():
                if an:
                    self._aus_um.pop(name, None)
                    if name not in self._an_offen:
                        self._an_offen.append(name)
                else:
                    if name in self._an_offen:
                        self._an_offen.remove(name)
                    self._aus_um.setdefault(name, jetzt + self.aus_verzoegerung_s)
            self.version += 1
        self._wecker.set()

    # --- Faden: verbinden, schalten, lernen ---------------------------------------
    def start(self) -> None:
        if self.pult is None or self._lauf:
            return
        self._lauf = True
        self.pult.beobachter.append(self._pult_meldung)
        threading.Thread(target=self._schleife, name="mikros", daemon=True).start()

    def schliessen(self) -> None:
        self._lauf = False
        self._wecker.set()
        if self.pult is not None and self.verbunden:
            self.pult.schliessen()
            self.verbunden = False

    def _pult_meldung(self, schluessel: str, wert: int, roh: bytes) -> None:
        with self.lock:
            if any(k["midi"] == schluessel for k in self.kanaele):
                self.version += 1  # Zustand im Dock neu zeigen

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
        if not self.verbunden:
            if jetzt - self._versucht < NEU_VERBINDEN_S:
                return
            self._versucht = jetzt
            if not self.pult.verbinden():
                return
            with self.lock:
                self.verbunden = True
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

    def _lernen_lauf(self, name: str) -> None:
        schluessel = self.pult.lernen(20) if self.verbunden else None
        with self.lock:
            if self._lernen != name:
                return  # abgebrochen
            self._lernen = None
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

    # --- Befehle aus dem Dock -----------------------------------------------------
    def befehl(self, b: dict) -> None:
        a = b.get("aktion", "")
        name = str(b.get("name", "")).strip()
        geaendert = True
        with self.lock:
            if a == "mikro_auto":
                self.automatisch = bool(b.get("wert"))
                log.info("MIKROS: %s", "automatisch" if self.automatisch else "von Hand (nur Warnungen)")
                if self.automatisch:
                    threading.Thread(target=self.punkt, args=(self._kategorie, self._punkt), daemon=True).start()
            elif a == "mikro_verzoegerung":
                try:
                    self.aus_verzoegerung_s = max(0.0, min(30.0, float(b.get("wert", 3))))
                except (TypeError, ValueError):
                    pass
            elif a == "mikro_kanal_neu":
                if not name or self._kanal(name):
                    self._melden("Name fehlt oder ist schon vergeben", fehler=True)
                    return
                self.kanaele.append({"name": name, "kanal": str(b.get("kanal", "")).strip(), "midi": ""})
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
                    k["name"] = name
                if "kanal" in b:
                    k["kanal"] = str(b.get("kanal", "")).strip()
            elif a == "mikro_kanal_loeschen":
                self.kanaele = [k for k in self.kanaele if k["name"] != name]
                for z in self.kategorien.values():
                    for seite in ("an", "aus"):
                        z[seite] = [n for n in z[seite] if n != name]
            elif a == "mikro_vergessen":  # Gelerntes loeschen
                k = self._kanal(name)
                if k:
                    k["midi"] = ""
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
                if kat == self._kategorie and self.automatisch:
                    threading.Thread(target=self.punkt, args=(self._kategorie, self._punkt), daemon=True).start()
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
            return {
                "verbunden": self.verbunden, "port": self.port, "automatisch": self.automatisch,
                "verzoegerung": self.aus_verzoegerung_s, "lernen": self._lernen,
                "version": self.version,
                "kanaele": [{"name": k["name"], "kanal": k["kanal"], "gelernt": bool(k["midi"]),
                             "an": self.ist(k["name"]), "soll": soll.get(k["name"])}
                            for k in self.kanaele],
                "kategorien": {k: dict(v) for k, v in self.kategorien.items()},
                "warnungen": self.warnungen(),
                "ausstehend": [{"name": n, "in_s": max(0, round(t - jetzt))} for n, t in self._aus_um.items()],
                "meldung": self.meldung if self.meldung and time.time() - self.meldung["zeit"] < 8 else None,
            }
