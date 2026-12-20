"""Liedbibliothek und Whitelist.

Die Whitelist ist eine CSV-Datei (Semikolon, UTF-8 mit BOM, oeffnet sauber in
Excel). Eine Zeile pro Lied, Schluessel ist der Dateipfad relativ zum
Bibliotheksordner. Erlaubt ist ein Lied nur, wenn in der Spalte "erlaubt"
genau "ja" steht - alles andere (leer, "nein", "?") gilt als nicht erlaubt.

Aufruf zum Anlegen/Aktualisieren der Whitelist:
    python bibliothek.py
Bestehende Entscheidungen (erlaubt, notiz) bleiben dabei erhalten.
"""

from __future__ import annotations

import csv
import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from einstellungen import lade_einstellungen
from sng import Lied, lese_bibliothek

SPALTEN = ["datei", "titel", "autor", "melodie", "copyright", "ccli", "kommentar",
           "vorschlag", "begruendung", "erlaubt", "notiz"]


@dataclass
class Bibliothek:
    ordner: Path
    lieder: list[Lied]
    erlaubt: list[bool]  # parallel zu lieder
    whitelist: Path | None = None
    # aus der Whitelist, nur zur Anzeige im Panel (parallel zu lieder, kann leer sein)
    vorschlag: list[str] = field(default_factory=list)
    begruendung: list[str] = field(default_factory=list)

    def schluessel(self, lied: Lied) -> str:
        return lied.datei.relative_to(self.ordner).as_posix()


def lese_whitelist(pfad: Path) -> dict[str, dict[str, str]]:
    if not pfad.exists():
        return {}
    with pfad.open(encoding="utf-8-sig", newline="") as f:
        return {zeile["datei"]: zeile for zeile in csv.DictReader(f, delimiter=";")}


def lade_bibliothek(ordner: Path, whitelist: Path) -> Bibliothek:
    lieder = lese_bibliothek(ordner)
    eintraege = lese_whitelist(whitelist)
    bib = Bibliothek(ordner=ordner, lieder=lieder, erlaubt=[], whitelist=whitelist)
    for lied in lieder:
        eintrag = eintraege.get(bib.schluessel(lied), {})
        bib.erlaubt.append(eintrag.get("erlaubt", "").strip().lower() == "ja")
        bib.vorschlag.append(eintrag.get("vorschlag", ""))
        bib.begruendung.append(eintrag.get("begruendung", ""))
    return bib


def setze_erlaubt(bib: Bibliothek, lieder: list[int], erlaubt: bool, notiz: str) -> None:
    """Entscheidung aus dem Bedienfeld in die Whitelist schreiben (Spalte erlaubt =
    "ja" oder "nein"). Wirft OSError, wenn die Datei z. B. in Excel offen ist."""
    if bib.whitelist is None:
        raise OSError("keine Whitelist-Datei")
    eintraege = lese_whitelist(bib.whitelist)
    for i in lieder:
        lied = bib.lieder[i]
        z = eintraege.setdefault(bib.schluessel(lied), {s: "" for s in SPALTEN} | {
            "datei": bib.schluessel(lied), "titel": lied.titel})
        z["erlaubt"] = "ja" if erlaubt else "nein"
        z["notiz"] = (notiz + " | " + z.get("notiz", "")).strip(" |") if notiz not in z.get("notiz", "") else z["notiz"]
    neu = bib.whitelist.with_suffix(".tmp")
    with neu.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, SPALTEN, delimiter=";", extrasaction="ignore")
        w.writeheader()
        w.writerows(eintraege.values())
    neu.replace(bib.whitelist)  # erst nach vollstaendigem Schreiben ersetzen
    for i in lieder:
        bib.erlaubt[i] = erlaubt


def _von_gleichem_text_uebernehmen(lieder: list[Lied], zeilen: list[dict]) -> int:
    """Dasselbe Lied liegt oft in mehreren Liederbuechern, nur eine Datei hat Angaben
    zum Textdichter. Offene Dateien ("pruefen") uebernehmen dann deren Einschaetzung -
    aber nur, wenn alle Dateien mit diesem Text einig sind (nur ja oder nur nein)."""
    from abgleich import normalisiere
    gruppen: dict[str, list[int]] = {}
    for i, lied in enumerate(lieder):
        kopf = " ".join(normalisiere(" ".join(lied.folien[:2])).split()[:25])
        if len(kopf.split()) >= 12:  # sehr kurze Texte (Kanons, Rufe) nicht gleichsetzen
            gruppen.setdefault(kopf, []).append(i)
    n = 0
    for mitglieder in gruppen.values():
        entschieden = {zeilen[i]["vorschlag"] for i in mitglieder} - {"pruefen"}
        if len(entschieden) != 1:
            continue
        vorbild = next(i for i in mitglieder if zeilen[i]["vorschlag"] in entschieden)
        for i in mitglieder:
            if zeilen[i]["vorschlag"] == "pruefen":
                zeilen[i]["vorschlag"] = zeilen[vorbild]["vorschlag"]
                zeilen[i]["begruendung"] = (f"wie {zeilen[vorbild]['datei']} (gleicher Text): "
                                            + zeilen[vorbild]["begruendung"])
                n += 1
    return n


def schreibe_whitelist(ordner: Path, whitelist: Path, internet: bool = True,
                       gruendlich: bool = False, hymnary_holen: bool = False) -> None:
    # hier importiert, weil rechte -> abgleich -> bibliothek
    from hymnary import Hymnary, ist_englisch
    from rechte import Einschaetzung, Liedverzeichnis, Wikidata, namen_aus_autorfeld, schaetze_ein

    lieder = lese_bibliothek(ordner)
    alt = lese_whitelist(whitelist)
    bib = Bibliothek(ordner=ordner, lieder=lieder, erlaubt=[])
    wd = None
    if internet:
        try:
            verzeichnis = Liedverzeichnis(whitelist.with_name("wikidata_lieder.json"))
        except OSError as fehler:
            print(f"Liedverzeichnis nicht geladen ({fehler}) - suche Lieder einzeln")
            verzeichnis = None
        wd = Wikidata(whitelist.with_name("wikidata_cache.json"), verzeichnis, gruendlich)
        try:
            wd.personen_vorladen([p.name for l in lieder
                                  for p in namen_aus_autorfeld(l.autor)
                                  + namen_aus_autorfeld(l.kopf.get("Translation", ""))
                                  if p.status == "unklar"])
        except OSError as fehler:
            print(f"Autorennamen nicht vorgeladen ({fehler}) - werden einzeln gesucht")
    hy = Hymnary(whitelist.with_name("hymnary_cache.json"), online=internet and hymnary_holen)
    hy_treffer = Counter()
    neu = 0
    zeilen = []
    zaehler = Counter()
    for n, lied in enumerate(lieder, 1):
        key = bib.schluessel(lied)
        vorher = alt.pop(key, None)
        if vorher is None:
            neu += 1
        try:
            einsch = schaetze_ein(lied, wd)
        except OSError as fehler:  # Netzwerkfehler: Lied ohne Internet einschaetzen
            einsch = schaetze_ein(lied, None)
            einsch.gruende.append(f"Wikidata nicht erreichbar ({fehler})")
        if einsch.vorschlag == "pruefen" and ist_englisch(lied):
            try:
                hy_ergebnis = hy.schaetze_ein(lied, wd)
            except OSError as fehler:
                hy_ergebnis = None
                print(f"  hymnary.org nicht erreichbar ({fehler})")
            if hy_ergebnis:
                hy_treffer[hy_ergebnis[0]] += 1
                alt_gruende = einsch.gruende
                if hy_ergebnis[0] != "pruefen":  # ueberholte "bitte pruefen"-Gruende weglassen
                    alt_gruende = [g for g in alt_gruende if not g.startswith(("nur Rechtevermerk", "keine Angaben"))]
                einsch = Einschaetzung(hy_ergebnis[0], [hy_ergebnis[1]] + alt_gruende)
            if hy.online and hy.abrufe and hy.abrufe % 20 == 0:
                hy.speichern()
        zaehler[einsch.vorschlag] += 1
        if n % 100 == 0 or n == len(lieder):
            print(f"  {time.strftime('%H:%M:%S')}  {n}/{len(lieder)} Lieder eingeschaetzt"
                  + (f", {wd.abfragen} Einzelabfragen" if wd else "") + " ...", flush=True)
            if wd:
                wd.speichern()
        zeilen.append({
            "datei": key,
            "titel": lied.titel,
            "autor": lied.autor,
            "melodie": lied.melodie,
            "copyright": lied.copyright,
            "ccli": lied.ccli,
            "kommentar": lied.kommentar.replace("\r", " ").replace("\n", " "),
            "vorschlag": einsch.vorschlag,
            "begruendung": einsch.begruendung,
            "erlaubt": (vorher or {}).get("erlaubt", ""),
            "notiz": (vorher or {}).get("notiz", ""),
        })
    if hy.online:
        hy.speichern()
    if hy_treffer:
        print(f"hymnary.org: {sum(hy_treffer.values())} offene englische Lieder gefunden "
              f"({hy_treffer['ja']} ja, {hy_treffer['nein']} nein, {hy_treffer['pruefen']} weiter pruefen)"
              + (f", {hy.abrufe} Seiten abgerufen" if hy.online else ""))
    uebernommen = _von_gleichem_text_uebernehmen(lieder, zeilen)
    if uebernommen:
        zaehler = Counter(z["vorschlag"] for z in zeilen)
        print(f"{uebernommen} offene Lieder von Dateien mit gleichem Text uebernommen")
    with whitelist.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=SPALTEN, delimiter=";")
        w.writeheader()
        w.writerows(zeilen)
    erlaubt = sum(1 for z in zeilen if z["erlaubt"].strip().lower() == "ja")
    print(f"{whitelist}: {len(zeilen)} Lieder, davon {neu} neu, {erlaubt} erlaubt.")
    print(f"Vorschlaege: {zaehler['ja']} ja, {zaehler['nein']} nein, {zaehler['pruefen']} pruefen "
          f"(Spalte 'erlaubt' bleibt deine Entscheidung).")
    widerspruch = [z["titel"] for z in zeilen
                   if z["erlaubt"].strip().lower() == "ja" and z["vorschlag"] == "nein"]
    if widerspruch:
        print("Achtung - als erlaubt markiert, Vorschlag ist aber 'nein':")
        for t in widerspruch:
            print(f"  - {t}")
    if alt:
        print(f"{len(alt)} Eintraege gehoeren zu Dateien, die es nicht mehr gibt (entfernt):")
        for key in alt:
            print(f"  - {key}")


if __name__ == "__main__":
    argumente = [a for a in sys.argv[1:] if not a.startswith("--")]
    e = lade_einstellungen(argumente[0] if argumente else None)
    schreibe_whitelist(e.bibliothek_ordner, e.whitelist, internet="--ohne-internet" not in sys.argv,
                       gruendlich="--gruendlich" in sys.argv, hymnary_holen="--hymnary" in sys.argv)
