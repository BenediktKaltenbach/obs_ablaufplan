"""Abgleich des erkannten Folientexts mit der Liedbibliothek.

Gestufte Suche, damit auch bei tausenden Liedern nur wenig verglichen wird:

  Stufe 1  Anfangswoerter des erkannten Texts  <->  Anfang jedes Lieds
  Stufe 2  (nur wenn Stufe 1 nichts findet)    <->  Anfang jeder Folie
  Stufe 3  Volltext gegen alle Folien - nur wenn Stufe 1/2 nichts gefunden
           haben ODER ein erlaubtes Lied gefunden haben. Dann wird bestaetigt,
           dass der Text wirklich passt und kein nicht erlaubtes Lied genauso
           gut passt (gemeinsame Refrains, doppelte Dateien ...).

Finden Stufe 1/2 nur nicht erlaubte Lieder, ist das Ergebnis sofort "aus" -
die teure Stufe 3 ist dann unnoetig.

Im Zustand "an" fragt die Steuerung zuerst nur das laufende Lied ab
(passt_zu_lied), das ist der haeufigste und billigste Fall.
"""

from __future__ import annotations

import re
import time
import unicodedata
from dataclasses import dataclass

from rapidfuzz import fuzz, process

from bibliothek import Bibliothek

_ERSETZUNGEN = str.maketrans({"ß": "ss", "ä": "ae", "ö": "oe", "ü": "ue"})
# Ab diesem ratio gelten zwei Folien als derselbe Text (andere Schreibung, ein
# anderes Wort - etwa dieselbe Strophe in zwei Liederbuechern). Bei gleichem
# Liedtitel reicht weniger, weil Ausgaben die Folien oft anders aufteilen.
GLEICHER_TEXT = 90
GLEICHER_TEXT_GLEICHER_TITEL = 80
VORAUSWAHL_ZEICHEN = 400  # so viel Text passt hoechstens auf eine Folie


def normalisiere(text: str) -> str:
    t = text.lower().translate(_ERSETZUNGEN)
    t = unicodedata.normalize("NFKD", t)
    t = "".join(c for c in t if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def aehnlichkeit(erkannt: str, folie: str) -> float:
    """0-100. Vertraegt Zusatztext auf der Folie (Titel, Copyright-Zeile),
    aber nicht, wenn eine kurze Folie nur zufaellig in einem langen Text steckt."""
    wert = fuzz.ratio(erkannt, folie)
    kurz, lang = sorted((len(erkannt), len(folie)))
    if lang and kurz / lang >= 0.6:
        wert = max(wert, fuzz.partial_ratio(erkannt, folie))
    return wert


@dataclass
class Treffer:
    folie: int  # globaler Folienindex
    lied: int
    wert: float


@dataclass
class Entscheidung:
    erlaubt: bool
    grund: str
    stufe: str
    woerter: int
    bester_erlaubt: Treffer | None = None
    bester_andere: Treffer | None = None
    dauer_ms: float = 0.0


class Abgleich:
    def __init__(self, bib: Bibliothek, mindest_aehnlichkeit=85.0, abstand=8.0,
                 mindest_woerter=4, anfangswoerter=6, mindest_im_lied=70.0):
        self.bib = bib
        self.min = mindest_aehnlichkeit
        self.min_im_lied = mindest_im_lied
        self.abstand = abstand
        self.min_woerter = mindest_woerter
        self.n = anfangswoerter

        self.folie_lied: list[int] = []
        self.folie_nr: list[int] = []  # Nummer innerhalb des Lieds
        self.folien_text: list[str] = []
        self.folien_anfang: list[str] = []
        self.lied_folien: list[list[int]] = []
        self.lied_anfang: list[str] = []
        self.titel_norm = [normalisiere(l.titel) for l in bib.lieder]
        for li, lied in enumerate(bib.lieder):
            idx = []
            for fi, folie in enumerate(lied.folien):
                norm = normalisiere(folie)
                if not norm:
                    continue
                idx.append(len(self.folien_text))
                self.folie_lied.append(li)
                self.folie_nr.append(fi)
                self.folien_text.append(norm)
                self.folien_anfang.append(" ".join(norm.split()[: self.n]))
            self.lied_folien.append(idx)
            self.lied_anfang.append(self.folien_anfang[idx[0]] if idx else "")
        self.folien_kopf = [t[:VORAUSWAHL_ZEICHEN] for t in self.folien_text]

    @classmethod
    def aus_einstellungen(cls, bib: Bibliothek, e) -> "Abgleich":
        return cls(bib, e.mindest_aehnlichkeit, e.abstand_zur_konkurrenz,
                   e.mindest_woerter_zum_einschalten, e.anfangswoerter,
                   e.mindest_aehnlichkeit_im_lied)

    # --- Hilfen ----------------------------------------------------------
    def titel(self, lied: int) -> str:
        return self.bib.lieder[lied].titel

    def erlaubt(self, lied: int) -> bool:
        return self.bib.erlaubt[lied]

    def gleicher_text(self, folie_a: int, folie_b: int) -> bool:
        """Zwei Folien mit (fast) gleichem Text - etwa dasselbe Lied in zwei Dateien
        oder Liederbuechern. Gleicher Text kann nicht zugleich frei und geschuetzt
        sein, daher ist so eine Folie kein Konkurrent."""
        wert = fuzz.ratio(self.folien_text[folie_a], self.folien_text[folie_b])
        if wert >= GLEICHER_TEXT:
            return True
        return (wert >= GLEICHER_TEXT_GLEICHER_TITEL and
                self.titel_norm[self.folie_lied[folie_a]] == self.titel_norm[self.folie_lied[folie_b]])

    # --- Zustand "an": passt die neue Folie noch zum laufenden Lied? -------
    def passt_zu_lied(self, text: str, lied: int, letzte_folie: int | None) -> Treffer | None:
        norm = normalisiere(text)
        if not norm:
            return None
        folien = self.lied_folien[lied]
        # Erwartet: die naechste Folie. Danach alle anderen (Refrain-Wiederholung,
        # Folien in anderer Reihenfolge, zurueckblaettern).
        reihenfolge = folien
        if letzte_folie is not None and letzte_folie + 1 in folien:
            reihenfolge = [letzte_folie + 1] + [f for f in folien if f != letzte_folie + 1]
        # Hier wird nur gegen die Folien EINES Lieds verglichen - fremder Text
        # erreicht dabei erfahrungsgemaess nur 30-50 %, daher die mildere Schwelle.
        for f in reihenfolge:
            wert = aehnlichkeit(norm, self.folien_text[f])
            if wert >= self.min_im_lied:
                return Treffer(f, lied, wert)
        return None

    # --- Zustand "aus" oder fremde Folie: volle gestufte Suche ------------
    def klassifiziere(self, text: str) -> Entscheidung:
        start = time.perf_counter()
        norm = normalisiere(text)
        woerter = norm.split()
        if not woerter:
            return Entscheidung(False, "kein Text", "-", 0)
        anfang = " ".join(woerter[: self.n])

        kandidaten: list[int] = []
        stufe = "3 Volltext"
        treffer = process.extract(anfang, self.lied_anfang, scorer=fuzz.ratio,
                                  score_cutoff=self.min, limit=40)
        if treffer:
            stufe = "1 Liedanfang"
            kandidaten = [self.lied_folien[i][0] for _, _, i in treffer]
        else:
            # grosszuegiges Limit: gleiche Folienanfaenge ("Halleluja, Halleluja ...")
            # kommen in grossen Bibliotheken dutzendfach vor
            treffer = process.extract(anfang, self.folien_anfang, scorer=fuzz.ratio,
                                      score_cutoff=self.min, limit=60)
            if treffer:
                stufe = "2 Folienanfang"
                kandidaten = [i for _, _, i in treffer]

        if kandidaten and not any(self.erlaubt(self.folie_lied[f]) for f in kandidaten):
            # Sofort "aus" nur, wenn die Folie auch im Volltext passt - sonst beginnt
            # vielleicht nur eine Strophe eines erlaubten Lieds wie ein anderes Lied.
            f = kandidaten[0]
            wert = aehnlichkeit(norm, self.folien_text[f])
            if wert >= self.min:
                e = Entscheidung(False, "nicht auf der Whitelist", stufe, len(woerter),
                                 bester_andere=Treffer(f, self.folie_lied[f], wert))
                e.dauer_ms = (time.perf_counter() - start) * 1000
                return e

        # Stufe 3: Volltext. Vorauswahl mit dem schnellen ratio ueber alle Folien,
        # dann genaue Bewertung der Vorauswahl plus der Kandidaten aus Stufe 1/2.
        vorauswahl = {i for _, _, i in process.extract(norm[:VORAUSWAHL_ZEICHEN], self.folien_kopf,
                                                       scorer=fuzz.ratio, limit=25)}
        vorauswahl.update(kandidaten)
        bester_erl: Treffer | None = None
        andere: list[Treffer] = []
        for f in vorauswahl:
            t = Treffer(f, self.folie_lied[f], aehnlichkeit(norm, self.folien_text[f]))
            if self.erlaubt(t.lied):
                if bester_erl is None or t.wert > bester_erl.wert:
                    bester_erl = t
            else:
                andere.append(t)
        # Konkurrent ist nur ein nicht erlaubtes Lied mit ANDEREM Folientext
        andere.sort(key=lambda t: t.wert, reverse=True)
        bester_and = next((t for t in andere if bester_erl is None
                           or not self.gleicher_text(t.folie, bester_erl.folie)), None)
        if kandidaten:
            stufe += " + 3 Bestaetigung"

        e = Entscheidung(False, "", stufe, len(woerter), bester_erl, bester_and)
        if bester_erl is None or bester_erl.wert < self.min:
            if bester_and is not None and bester_and.wert >= self.min:
                e.grund = "nicht auf der Whitelist"
            else:
                e.grund = "kein bekanntes Lied"
        elif bester_and is not None and bester_erl.wert - bester_and.wert < self.abstand:
            e.grund = (f"nicht eindeutig: passt auch zu nicht erlaubtem Lied "
                       f"'{self.titel(bester_and.lied)}' ({bester_and.wert:.0f})")
        elif len(woerter) < self.min_woerter:
            e.grund = f"zu wenig Text ({len(woerter)} Woerter)"
        else:
            e.erlaubt = True
            e.grund = "erlaubt"
        e.dauer_ms = (time.perf_counter() - start) * 1000
        return e
