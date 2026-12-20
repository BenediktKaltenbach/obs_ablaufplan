"""Gemeinsamer Zustand zwischen Steuerung und Bedienfeld (Panel).

Die Steuerung laeuft im Hauptfaden und ist die einzige, die OBS schaltet. Das
Panel laeuft in einem eigenen Faden: es liest nur Schnappschuesse und legt
Befehle in eine Warteschlange, die die Steuerung bei jedem Durchlauf abarbeitet.

Modi:
    auto       der Filter entscheidet (Standard)
    immer_aus  Quelle bleibt aus (z. B. bei Problemen)
    immer_an   Quelle bleibt an - kein Filter, Verantwortung beim Bedienenden
Uebersteuerung "bis zum naechsten Lied" (nur im Modus auto):
    zeigen / ausblenden gilt fuer das gerade erkannte Lied und endet bei der
    naechsten Leerfolie oder sobald ein anderes Lied erkannt wird.

Verlauf: jedes erkannte Lied (und unbekannter Text) einmal, mit Einstufung -
beim Durchklicken vor dem Gottesdienst entsteht so eine Uebersicht.
Er wird pro Tag in verlauf/JJJJ-MM-TT.json gespeichert.
"""

from __future__ import annotations

import datetime
import json
import logging
import queue
import threading
import time
from pathlib import Path

from abgleich import Abgleich, normalisiere

log = logging.getLogger("liedfilter")

MODI = ("auto", "immer_aus", "immer_an")
OFFEN = "offen"  # Uebersteuerung waehrend Leerfolie: gilt fuer das naechste Lied
VERLAUF_MAX = 150


class Sitzung:
    def __init__(self, abgleich: Abgleich, verlauf_ordner: Path | None = None):
        self.abgleich = abgleich
        self.lock = threading.Lock()
        self.befehle: queue.Queue[dict] = queue.Queue()
        self.modus = "auto"
        self.uebersteuerung: bool | None = None   # True = zeigen, False = ausblenden
        self.ueb_lied: int | str | None = None      # Lied, fuer das sie gilt
        self.verbunden = False
        self.filter_an = False    # Entscheidung des Filters
        self.angezeigt = False    # tatsaechlicher Zustand der Quelle
        self.aktuell: dict = {"art": "start", "zeit": time.time()}
        self.meldung: dict | None = None  # kurze Rueckmeldung fuers Panel
        self.verlauf: dict[str, dict] = {}  # Schluessel -> Eintrag, in Reihenfolge des ersten Auftretens
        self.ordner = verlauf_ordner
        self._gespeichert = 0.0
        # Wird bei jeder Folie eines sicher erkannten Lieds mit dessen normalisiertem
        # Titel aufgerufen (Ablauf-Dock: automatisch weiterschalten)
        self.bei_lied = None   # bei_lied(titel_norm, folie_nr, folien_anzahl)
        self.bei_leer = None   # Leerfolie/Schwarz
        self._datei_schluessel = {bib_key: i for i, bib_key in enumerate(
            abgleich.bib.schluessel(l) for l in abgleich.bib.lieder)}
        # Ablaufplan (ablauf.Ablauf, optional): seine Lieder zeigt das Bedienfeld statt des Verlaufs
        self.ablauf = None
        self._pfad_index = {str(l.datei): i for i, l in enumerate(abgleich.bib.lieder)}
        self._titel_index: dict[str, int] = {}  # normalisierter Titel -> erste Datei (wie im Ablauf)
        for i, t in enumerate(abgleich.titel_norm):
            self._titel_index.setdefault(t, i)
        self._laden()

    # --- Was soll die Quelle tun? ------------------------------------------
    def soll_sichtbar(self, filter_an: bool) -> bool:
        with self.lock:
            if self.modus == "immer_aus":
                return False
            if self.modus == "immer_an":
                return True
            if self.uebersteuerung is not None:
                return self.uebersteuerung
            return filter_an

    # --- Befehle aus dem Panel (laufen im Faden der Steuerung) ----------------
    def befehl_ausfuehren(self, b: dict) -> None:
        aktion = b.get("aktion")
        with self.lock:
            if aktion in ("zeigen", "ausblenden"):
                self.modus = "auto"
                self.uebersteuerung = aktion == "zeigen"
                art = self.aktuell.get("art")
                self.ueb_lied = OFFEN if art in ("leer", "start") else self.aktuell.get("lied")
                log.info("MANUELL: %s bis zum naechsten Lied (%s)", aktion,
                         self.aktuell.get("titel") or "naechstes Lied")
                self._verlauf_markieren("gezeigt" if self.uebersteuerung else "ausgeblendet")
            elif aktion == "automatik":
                self.uebersteuerung, self.ueb_lied, self.modus = None, None, "auto"
                log.info("MANUELL: zurueck zur Automatik")
            elif aktion == "modus" and b.get("wert") in MODI:
                self.modus = b["wert"]
                self.uebersteuerung = self.ueb_lied = None
                log.info("MANUELL: Modus %s", self.modus)
            elif aktion == "verlauf_leeren":
                self.verlauf.clear()
                self._gespeichert = 0
            elif aktion == "whitelist":
                # ohne "datei": das laufende Lied (2. Klick auf Zeigen/Ausblenden),
                # mit "datei" (relativer Pfad wie in whitelist.csv): ein Lied aus dem Ablaufplan
                self._whitelist(bool(b.get("wert")), b.get("datei"))
        if aktion in ("verlauf_leeren", "whitelist"):
            self.speichern(sofort=True)

    def _whitelist(self, erlaubt: bool, datei: str | None = None) -> None:
        """Zweiter Klick auf Zeigen/Ausblenden (oder Knopf im Ablaufplan): Lied auf die
        Whitelist setzen bzw. herunternehmen - mit allen Dateien gleichen Titels und
        Textes (Liederbuecher)."""
        if datei:
            lied = self._datei_schluessel.get(str(datei))
            if lied is None:
                self._melden("Lied nicht in der Bibliothek - nichts an der Whitelist geaendert", fehler=True)
                return
        else:
            lied = self.ueb_lied if isinstance(self.ueb_lied, int) else self.aktuell.get("lied")
        if lied is None:
            self._melden("Kein Lied erkannt - nichts an der Whitelist geaendert")
            return
        from bibliothek import setze_erlaubt
        ab = self.abgleich
        kopf = lambda i: " ".join(normalisiere(" ".join(ab.bib.lieder[i].folien[:2])).split()[:25])
        gleich = [i for i in range(len(ab.bib.lieder))
                  if ab.titel_norm[i] == ab.titel_norm[lied] and kopf(i) == kopf(lied)]
        datum = datetime.date.today().isoformat()
        try:
            setze_erlaubt(ab.bib, gleich, erlaubt,
                          f"{datum} im Bedienfeld {'freigegeben' if erlaubt else 'gesperrt'}")
        except OSError as fehler:
            log.warning("Whitelist nicht geschrieben: %s", fehler)
            self._melden("Whitelist nicht gespeichert - ist sie in Excel geoeffnet?", fehler=True)
            return
        titel = ab.titel(lied)
        log.info("MANUELL: '%s' %s (%d Datei(en))", titel,
                 "auf die Whitelist gesetzt" if erlaubt else "von der Whitelist genommen", len(gleich))
        self._melden(f"„{titel}“ " + ("steht jetzt auf der Whitelist" if erlaubt
                                      else "ist nicht mehr auf der Whitelist"))
        e = self.verlauf.get(self._schluessel(lied))
        if e:
            e["erlaubt"] = erlaubt
            e["manuell"] = "auf Whitelist gesetzt" if erlaubt else "von Whitelist genommen"

    def _melden(self, text: str, fehler: bool = False) -> None:
        self.meldung = {"text": text, "fehler": fehler, "zeit": time.time()}

    # --- Meldungen der Steuerung -------------------------------------------
    def melde(self, art: str, lied: int | None = None, folie: int | None = None,
              grund: str = "", text: str = "") -> bool:
        """art: erlaubt | nicht_erlaubt | unklar | unbekannt | leer.
        Rueckgabe True, wenn dadurch eine Uebersteuerung endete."""
        ab = self.abgleich
        jetzt = time.time()
        geendet = False
        with self.lock:
            # Uebersteuerung "bis zum naechsten Lied" beenden?
            if self.uebersteuerung is not None:
                if self.ueb_lied == OFFEN:
                    if art != "leer":
                        self.ueb_lied = lied  # gilt ab jetzt fuer dieses Lied (oder unbekannten Text)
                elif art == "leer" or (lied is not None and (
                        self.ueb_lied is None or ab.titel_norm[lied] != ab.titel_norm[self.ueb_lied])):
                    log.info("MANUELL beendet: %s", "Leerfolie" if art == "leer" else
                             f"neues Lied '{ab.titel(lied)}'")
                    self.uebersteuerung = self.ueb_lied = None
                    geendet = True

            self.aktuell = {"art": art, "lied": lied, "zeit": jetzt, "grund": grund,
                            "titel": ab.titel(lied) if lied is not None else "",
                            "folie": ab.folie_nr[folie] + 1 if folie is not None else None,
                            "folien": len(ab.lied_folien[lied]) if lied is not None else None,
                            "text": text[:120]}
            if art != "leer":
                self._verlauf_eintragen(art, lied, folie, grund, text, jetzt)
        self.speichern()
        # "unklar" zaehlt nicht: dort ist das Lied nicht sicher erkannt
        try:
            if self.bei_lied is not None and lied is not None and art in ("erlaubt", "nicht_erlaubt"):
                self.bei_lied(ab.titel_norm[lied], self.aktuell["folie"], self.aktuell["folien"])
            elif self.bei_leer is not None and art == "leer":
                self.bei_leer()
        except Exception:
            log.exception("Ablauf: Fehler beim Weiterschalten")
        return geendet

    def _schluessel(self, lied: int) -> str:
        # nach Titel: dasselbe Lied liegt oft in mehreren Liederbuch-Ordnern
        return "lied:" + self.abgleich.titel_norm[lied]

    def _verlauf_eintragen(self, art, lied, folie, grund, text, jetzt) -> None:
        ab = self.abgleich
        if lied is not None:
            schluessel = self._schluessel(lied)
        else:
            schluessel = "text:" + " ".join(normalisiere(text).split()[:6])
        e = self.verlauf.get(schluessel)
        if e is None:
            bib = ab.bib
            e = self.verlauf[schluessel] = {
                "schluessel": schluessel, "erstmals": jetzt, "folien_gesehen": [], "manuell": "",
                "datei": bib.schluessel(bib.lieder[lied]) if lied is not None else "",
                "titel": ab.titel(lied) if lied is not None else "",
                "folien": len(ab.lied_folien[lied]) if lied is not None else None,
                "erlaubt": bib.erlaubt[lied] if lied is not None else False,
                "vorschlag": bib.vorschlag[lied] if lied is not None and bib.vorschlag else "",
                "begruendung": bib.begruendung[lied] if lied is not None and bib.begruendung else "",
            }
            while len(self.verlauf) > VERLAUF_MAX:
                self.verlauf.pop(next(iter(self.verlauf)))
        e.update(art=art, grund=grund, zuletzt=jetzt, text=text[:120])
        if lied is not None:  # zuletzt erkannte Datei zaehlt fuer Whitelist-Angaben
            bib = ab.bib
            e.update(datei=bib.schluessel(bib.lieder[lied]), erlaubt=bib.erlaubt[lied],
                     folien=len(ab.lied_folien[lied]),
                     vorschlag=bib.vorschlag[lied] if bib.vorschlag else "",
                     begruendung=bib.begruendung[lied] if bib.begruendung else "")
        if folie is not None and ab.folie_nr[folie] + 1 not in e["folien_gesehen"]:
            e["folien_gesehen"].append(ab.folie_nr[folie] + 1)

    def _verlauf_markieren(self, wie: str) -> None:
        a = self.aktuell
        if a.get("lied") is not None:
            e = self.verlauf.get(self._schluessel(a["lied"]))
            if e:
                e["manuell"] = wie

    def setze_zustand(self, filter_an: bool, angezeigt: bool) -> None:
        with self.lock:
            self.filter_an, self.angezeigt = filter_an, angezeigt

    # --- Fuer das Panel -----------------------------------------------------
    def _plan_holen(self) -> list[dict] | None:
        """Lieder des Ablaufplans (ohne eigenes Lock holen - der Ablauf hat sein eigenes).
        None = kein Ablauf geladen."""
        a = self.ablauf
        if a is None or not getattr(a, "punkte", None):
            return None
        try:
            return a.plan_lieder()
        except Exception:
            log.exception("Ablaufplan fuer das Bedienfeld nicht gelesen")
            return None

    def _plan_eintraege(self, lieder: list[dict]) -> list[dict]:
        """Je Liedpunkt des Ablaufs: welches Lied der Bibliothek, steht es auf der Whitelist?
        Massgeblich ist die Datei, die SongBeamer oeffnen wuerde. Laeuft unter self.lock."""
        ab, bib = self.abgleich, self.abgleich.bib
        akt = self.aktuell.get("lied")
        akt_titel = ab.titel_norm[akt] if akt is not None and self.aktuell.get("art") != "leer" else None
        eintraege = []
        for p in lieder:
            titel = [t for t in p.get("titel", []) if t in self._titel_index]
            i = self._pfad_index.get(p.get("datei") or "")
            if i is None and titel:
                # wie Ablauf._lied_datei: bevorzugt ein Titel, der ganz im Text steht, der laengste
                norm = normalisiere(p.get("text", ""))
                im_text = [t for t in titel if f" {t} " in f" {norm} "]
                i = self._titel_index[max(im_text or titel, key=len)]
            if i is None:
                continue
            haupt = ab.titel_norm[i]
            e = self.verlauf.get(self._schluessel(i))
            eintraege.append({
                "index": p.get("index"), "text": p.get("text", ""),
                "titel": ab.titel(i), "datei": bib.schluessel(bib.lieder[i]),
                # ohne Datei oeffnet der Ablauf nichts (z. B. Glaubensbekenntnis als Liturgie)
                "wird_geoeffnet": bool(p.get("datei")),
                "erlaubt": bib.erlaubt[i],
                "vorschlag": bib.vorschlag[i] if bib.vorschlag else "",
                "begruendung": bib.begruendung[i] if bib.begruendung else "",
                "auch": [ab.titel(self._titel_index[t]) for t in titel if t != haupt],
                # Verlauf-Eintraege, die zu diesem Punkt gehoeren (stehen dann nicht unter "Sonst heute")
                "schluessel": sorted({"lied:" + t for t in titel} | {"lied:" + haupt}),
                "erledigt": bool(p.get("erledigt")), "aktuell": bool(p.get("aktuell")),
                "warnungen": list(p.get("warnungen") or []),
                "jetzt": akt_titel is not None and (akt_titel == haupt or akt_titel in titel),
                "gesehen": ({"art": e.get("art"), "folien_gesehen": len(e.get("folien_gesehen", [])),
                             "folien": e.get("folien"), "manuell": e.get("manuell", "")} if e else None),
            })
        return eintraege

    def schnappschuss(self) -> dict:
        plan_lieder = self._plan_holen()
        with self.lock:
            plan = None
            if plan_lieder is not None:
                eintraege = self._plan_eintraege(plan_lieder)
                plan = {"ueberschrift": getattr(self.ablauf, "ueberschrift", "") or "",
                        "datum": getattr(self.ablauf, "datum", None),
                        "lieder": eintraege,
                        "ausgeblendet": sum(1 for e in eintraege if not e["erlaubt"] and e["wird_geoeffnet"])}
            ueb_titel = ""
            if isinstance(self.ueb_lied, int):
                ueb_titel = self.abgleich.titel(self.ueb_lied)
            akt = dict(self.aktuell)
            if akt.get("lied") is not None:
                i = akt["lied"]
                bib = self.abgleich.bib
                akt.update(erlaubt=bib.erlaubt[i],
                           vorschlag=bib.vorschlag[i] if bib.vorschlag else "",
                           begruendung=bib.begruendung[i] if bib.begruendung else "")
            akt.pop("lied", None)
            return {
                "verbunden": self.verbunden, "modus": self.modus,
                "uebersteuerung": self.uebersteuerung, "ueb_titel": ueb_titel,
                "ueb_offen": self.ueb_lied == OFFEN,
                "meldung": self.meldung if self.meldung and time.time() - self.meldung["zeit"] < 8 else None,
                "filter_an": self.filter_an, "angezeigt": self.angezeigt,
                "aktuell": akt,
                "verlauf": list(reversed(list(self.verlauf.values()))),
                "plan": plan,
                "bibliothek": {"lieder": len(self.abgleich.bib.lieder),
                               "erlaubt": sum(self.abgleich.bib.erlaubt)},
            }

    # --- Verlauf speichern / laden -----------------------------------------
    def _datei(self) -> Path | None:
        return self.ordner / f"{datetime.date.today().isoformat()}.json" if self.ordner else None

    def speichern(self, sofort: bool = False) -> None:
        datei = self._datei()
        if datei is None or (not sofort and time.time() - self._gespeichert < 2):
            return
        with self.lock:
            daten = json.dumps(list(self.verlauf.values()), ensure_ascii=False, indent=1)
        try:
            datei.parent.mkdir(parents=True, exist_ok=True)
            datei.write_text(daten, encoding="utf-8")
            self._gespeichert = time.time()
        except OSError as fehler:
            log.warning("Verlauf nicht gespeichert: %s", fehler)

    def _laden(self) -> None:
        datei = self._datei()
        if datei is None or not datei.exists():
            return
        try:
            for e in json.loads(datei.read_text(encoding="utf-8")):
                i = self._datei_schluessel.get(e.get("datei"))
                if i is not None:  # Whitelist kann sich seit dem Speichern geaendert haben
                    e["erlaubt"] = self.abgleich.bib.erlaubt[i]
                self.verlauf[e["schluessel"]] = e
        except (OSError, ValueError, KeyError) as fehler:
            log.warning("Verlauf nicht gelesen: %s", fehler)
