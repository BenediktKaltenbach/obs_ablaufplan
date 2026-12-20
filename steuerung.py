"""Die eigentliche Schaltlogik.

Zustand "aus" (Standard):
    Bei jeder neuen Folie: gestufte Suche in der Bibliothek. Ein einziger
    sicherer Treffer auf ein erlaubtes Lied schaltet ein.

Zustand "an" (ein erlaubtes Lied laeuft):
    Die Quelle bleibt sichtbar. Bei einem Folienwechsel wird im Hintergrund
    geprueft, ob die neue Folie zum laufenden Lied gehoert - zuerst die naechste
    Folie, dann alle anderen des Lieds. Nur wenn nicht: ausblenden und neu suchen.
    Eine Leerfolie blendet aus und beendet das Lied: das naechste Lied startet
    im Zustand "aus" - so ist bei Leerfolie zwischen den Liedern nichts Fremdes zu sehen.

Folienwechsel werden billig erkannt: ein Miniaturbild (160 px) wird mit dem
letzten verglichen. Erst bei einer Aenderung wird das grosse Bild gelesen.
"""

from __future__ import annotations

import logging
import time
from typing import Protocol

import numpy as np
from PIL import Image
from rapidfuzz import fuzz

from abgleich import Abgleich, Entscheidung, normalisiere
from einstellungen import Einstellungen
from ocr import LESARTEN, Texterkennung
from sitzung import Sitzung

log = logging.getLogger("liedfilter")

# Folienwechsel: Anteil der Bildpunkte, die sich stark aendern. Text aendert
# wenige Punkte stark, Rauschen (JPEG, NDI, Video) viele Punkte schwach. Erst ab
# 320 px sind die Buchstaben scharf genug: gleich geformte Strophen auf demselben
# Hintergrund aendern dann >= 5 % der Punkte, Rauschen < 0,3 %.
MINIATUR_BREITE = 320
STARK = 40                  # Grauwertdifferenz, ab der ein Punkt als geaendert gilt
AENDERUNG_SCHWELLE = 1.0    # Prozent geaenderter Punkte
NACHPRUEFEN_S = 2.0         # Sicherheitsnetz: so oft auch ohne erkannte Aenderung lesen


class Bildquelle(Protocol):
    def bild(self, breite: int) -> Image.Image: ...


class Schalter(Protocol):
    def setze_sichtbar(self, an: bool) -> None: ...


def signatur(bild: Image.Image) -> np.ndarray:
    return np.asarray(bild.convert("L").resize((MINIATUR_BREITE, MINIATUR_BREITE * 9 // 16)), dtype=np.int16)


def aenderung(a: np.ndarray, b: np.ndarray) -> float:
    """Prozent der Bildpunkte, die sich stark geaendert haben."""
    return float((np.abs(a - b) > STARK).mean() * 100)


class Steuerung:
    def __init__(self, abgleich: Abgleich, ocr: Texterkennung, quelle: Bildquelle,
                 schalter: Schalter, e: Einstellungen, sitzung: Sitzung | None = None):
        self.abgleich = abgleich
        self.ocr = ocr
        self.quelle = quelle
        self.schalter = schalter
        self.e = e
        self.sitzung = sitzung or Sitzung(abgleich)
        self.sichtbar: bool | None = None    # Entscheidung des Filters ("an" = erlaubtes Lied laeuft)
        self.angezeigt: bool | None = None   # tatsaechlicher Zustand der Quelle (mit Uebersteuerung)
        self.lied: int | None = None
        self.folie: int | None = None
        self.sig: np.ndarray | None = None
        self._gelesen = 0.0     # Zeitpunkt der letzten Texterkennung
        self.letzter_text = ""  # normalisiert, erste Lesart
        # Direkte Verbindung zu SongBeamer (songbeamer.SongBeamer, optional): Bilder und
        # Praesentationen sind keine Lieder und duerfen gezeigt werden - aber nur, solange
        # die Texterkennung darin kein geschuetztes Lied findet
        self.songbeamer = None
        self.frei_typen: set[str] = set()

    # --- Schalten --------------------------------------------------------
    def _setze(self, an: bool, grund: str) -> None:
        if an != self.sichtbar:
            self.sichtbar = an
            log.info("%s  %s%s", "EIN" if an else "AUS", grund,
                     "  (nur protokolliert)" if self.e.nur_protokollieren else "")
        self._anwenden()

    def _anwenden(self) -> None:
        """Filterentscheidung plus Modus/Uebersteuerung aus dem Panel -> Quelle."""
        soll = self.sitzung.soll_sichtbar(bool(self.sichtbar))
        if soll != self.angezeigt:
            self.angezeigt = soll
            if not self.e.nur_protokollieren:
                self.schalter.setze_sichtbar(soll)
            if soll != bool(self.sichtbar):
                log.info("     Quelle %s (manuell)", "AN" if soll else "AUS")
        self.sitzung.setze_zustand(bool(self.sichtbar), bool(self.angezeigt))

    def _melde(self, art: str, lied: int | None = None, folie: int | None = None,
               grund: str = "", text: str = "") -> None:
        if self.sitzung.melde(art, lied, folie, grund, text):  # Uebersteuerung ist beendet
            vorher = self.angezeigt
            self._anwenden()
            if self.angezeigt != vorher:
                log.info("     Quelle %s (Automatik)", "AN" if self.angezeigt else "AUS")

    def start(self) -> None:
        self._setze(False, "Programmstart")

    def stopp(self) -> None:
        self.sitzung.befehl_ausfuehren({"aktion": "automatik"})
        self._setze(False, "Programmende")

    # --- Ein Durchlauf ---------------------------------------------------
    def schritt(self) -> None:
        befehl = False
        while not self.sitzung.befehle.empty():
            self.sitzung.befehl_ausfuehren(self.sitzung.befehle.get_nowait())
            befehl = True
        if befehl:
            self._anwenden()
        sig = signatur(self.quelle.bild(MINIATUR_BREITE))
        if self.sig is not None and aenderung(sig, self.sig) < AENDERUNG_SCHWELLE \
                and time.monotonic() - self._gelesen < NACHPRUEFEN_S:
            return
        self.sig = sig
        self._gelesen = time.monotonic()
        self._neue_folie(self.quelle.bild(self.e.bild_breite))

    def _bewegt_sich(self) -> bool:
        sig = signatur(self.quelle.bild(MINIATUR_BREITE))
        bewegt = aenderung(sig, self.sig) >= AENDERUNG_SCHWELLE
        self.sig = sig
        return bewegt

    def _neue_folie(self, bild: Image.Image, wiederholung: bool = False) -> None:
        t0 = time.perf_counter()
        texte: list[tuple[str, str]] = []
        lesarten = self.ocr.lesarten(bild)

        def naechste() -> tuple[str, str] | None:
            paar = next(lesarten, None)
            if paar is not None:
                texte.append(paar)
            return paar

        # Gleicher Text wie zuvor (z. B. bewegter Hintergrund)? Dann nichts tun.
        erste = naechste()
        norm = normalisiere(erste[1]) if erste else ""
        if norm and self.letzter_text and fuzz.ratio(norm, self.letzter_text) >= 97:
            return
        self.letzter_text = norm

        # Zustand "an": gehoert die Folie noch zum laufenden Lied?
        if self.sichtbar and self.lied is not None:
            paar = erste
            while paar is not None:
                t = self.abgleich.passt_zu_lied(paar[1], self.lied, self.folie)
                if t is not None and t.wert < self.e.mindest_aehnlichkeit:
                    # Nur milde Uebereinstimmung: passt ein nicht erlaubtes Lied besser?
                    andere = self.abgleich.klassifiziere(paar[1]).bester_andere
                    if andere is not None and andere.wert >= t.wert \
                            and not self.abgleich.gleicher_text(andere.folie, t.folie):
                        log.info("     milder Treffer %.0f%%, aber '%s' passt besser (%.0f%%)",
                                 t.wert, self.abgleich.titel(andere.lied), andere.wert)
                        t = None
                if t is not None:
                    self.folie = t.folie
                    self._melde("erlaubt", self.lied, t.folie, "laeuft", paar[1])
                    log.info("     weiter: '%s' Folie %d (%.0f%%, %s, %.0f ms)",
                             self.abgleich.titel(self.lied), self.abgleich.folie_nr[t.folie] + 1,
                             t.wert, paar[0], (time.perf_counter() - t0) * 1000)
                    return
                paar = naechste()
            if max(len(normalisiere(t).split()) for _, t in texte) <= 1:
                # Leerfolie (hoechstens ein Wort Rauschen aus dem Hintergrund):
                # ausblenden und das Lied vergessen. Das naechste Lied beginnt
                # damit im Zustand "aus" und wird erst nach sicherem Treffer gezeigt.
                alt = self.abgleich.titel(self.lied)
                self.lied = self.folie = None
                self._melde("leer", grund=f"Leerfolie nach '{alt}'")
                self._setze(False, f"Leerfolie nach '{alt}'")
                return
            if not wiederholung and self._bewegt_sich():
                # Mitten in einer Ueberblendung gelesen: kurz warten, dann neu lesen
                ende = time.monotonic() + self.e.uebergang_ms / 1000
                while time.monotonic() < ende and self._bewegt_sich():
                    time.sleep(0.05)
                self._neue_folie(self.quelle.bild(self.e.bild_breite), wiederholung=True)
                return
            alt = self.abgleich.titel(self.lied)
            self.lied = self.folie = None
            # Kein Ausblenden vorab: der Text ist schon gelesen, die Suche dauert
            # nur Millisekunden. So flackert ein Wechsel zwischen zwei erlaubten
            # Liedern nicht; bei einem nicht erlaubten wird gleich danach ausgeblendet.
            if self._suche(texte, naechste, t0, wechsel_von=alt):
                return
            self._setze(False, f"Folie gehoert nicht mehr zu '{alt}'")
            return

        if not self._suche(texte, naechste, t0) and self.sichtbar:
            # war fuer ein Bild/eine Praesentation an - jetzt nicht mehr
            self._setze(False, "kein Bild/keine Präsentation aus SongBeamer mehr")

    def _frei_aus_songbeamer(self, beste: Entscheidung | None) -> str:
        """Name des Bildes/der Praesentation, wenn SongBeamer gerade so etwas zeigt und die
        Texterkennung kein geschuetztes Lied darin sieht - sonst ''."""
        if self.songbeamer is None or not self.frei_typen \
                or not self.songbeamer.zeigt_kein_lied(self.frei_typen):
            return ""
        if beste is not None and beste.bester_andere is not None \
                and beste.bester_andere.wert >= self.e.mindest_aehnlichkeit:
            return ""  # darin steht ein nicht freigegebenes Lied: bleibt aus
        z = self.songbeamer.zustand()
        return f"{z['typ']} '{z['datei']}'"

    def _suche(self, texte, naechste, t0, wechsel_von: str | None = None) -> bool:
        """Gestufte Suche ueber alle Lesarten. True = erlaubtes Lied, Quelle ist an."""
        beste: Entscheidung | None = None
        for i in range(len(LESARTEN)):
            paar = texte[i] if i < len(texte) else naechste()
            if paar is None:
                break
            ent = self.abgleich.klassifiziere(paar[1])
            if ent.erlaubt:
                t = ent.bester_erlaubt
                self.lied, self.folie = t.lied, t.folie
                info = (f"'{self.abgleich.titel(t.lied)}' Folie {self.abgleich.folie_nr[t.folie] + 1} "
                        f"({t.wert:.0f}%, Stufe {ent.stufe}, {paar[0]}, "
                        f"{(time.perf_counter() - t0) * 1000:.0f} ms)")
                self._melde("erlaubt", t.lied, t.folie, f"erkannt ({t.wert:.0f} %)", paar[1])
                if self.sichtbar:
                    log.info("     Wechsel von '%s' zu %s", wechsel_von, info)
                else:
                    self._setze(True, info)
                return True
            if beste is None or ent.woerter > beste.woerter:
                beste = ent
            if ent.grund in ("nicht auf der Whitelist",):
                break  # eindeutig erkannt, zweite Lesart unnoetig
        if beste is not None and beste.grund != "kein Text":
            name = ""
            if beste.bester_andere is not None:
                name = f" '{self.abgleich.titel(beste.bester_andere.lied)}'"
            log.info("     aus: %s%s (Stufe %s, %.0f ms)", beste.grund, name, beste.stufe,
                     (time.perf_counter() - t0) * 1000)
        self._melde_suche(beste, texte)
        frei = self._frei_aus_songbeamer(beste)
        if frei:
            self.lied = self.folie = None
            self._setze(True, f"kein Lied: {frei} aus SongBeamer")
            return True
        return False

    def _melde_suche(self, beste: Entscheidung | None, texte) -> None:
        """Ergebnis einer erfolglosen Suche fuer Panel und Verlauf."""
        text = max((t for _, t in texte), key=len, default="")
        if beste is None or beste.woerter <= 1:
            self._melde("leer")
        elif beste.grund == "nicht auf der Whitelist" and beste.bester_andere is not None:
            t = beste.bester_andere
            self._melde("nicht_erlaubt", t.lied, t.folie, "nicht auf der Whitelist", text)
        elif beste.bester_erlaubt is not None and beste.bester_erlaubt.wert >= self.e.mindest_aehnlichkeit:
            # erlaubtes Lied passt, aber nicht sicher genug (Konkurrenz, zu wenig Text)
            t = beste.bester_erlaubt
            self._melde("unklar", t.lied, t.folie, beste.grund, text)
        else:
            self._melde("unbekannt", grund=beste.grund, text=text)
