"""Englische Lieder mit hymnary.org abgleichen (Textdichter, Lebensdaten, Copyright).

hymnary.org erlaubt laut robots.txt keine Suche (/search/), aber die einzelnen
Textseiten. Deren Adresse ergibt sich aus der ersten Liedzeile:
"It came upon the midnight clear" -> /text/it_came_upon_the_midnight_clear
(laenger als 40 Zeichen wird am Wortende gekuerzt). Zwischen zwei Abrufen wird
6 s gewartet (robots.txt: Crawl-delay 5). Alles landet in hymnary_cache.json -
ein zweiter Lauf fragt nur noch Neues ab.

Aufruf:  python bibliothek.py --hymnary   (fragt offene englische Lieder ab, dauert ~1 h)
Ohne --hymnary nutzt bibliothek.py nur, was schon im Cache steht.
"""
from __future__ import annotations

import html
import json
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

from rechte import KOPF, Person, normalisiere
from sng import Lied

BASIS = "https://hymnary.org"
PAUSE = 6.0
_EN = set("the and you your lord my is of to we our will me are for all be he his thy thee".split())
_DE = set("und der die das ich du dein mein ist ein wir uns herr gott nicht mit zu sich auf".split())


def ist_englisch(lied: Lied) -> bool:
    woerter = normalisiere(" ".join(lied.folien[:2])).split()
    en = sum(w in _EN for w in woerter)
    return en >= 4 and en > 2 * sum(w in _DE for w in woerter)


def slugs(zeile: str) -> list[str]:
    z = unicodedata.normalize("NFKD", zeile).encode("ascii", "ignore").decode().lower()
    z = re.sub(r"['’`]", "", z)
    z = re.sub(r"[^a-z0-9]+", "_", z).strip("_")
    if not z:
        return []
    kurz = z
    if len(z) > 40:
        kurz = z[:40] if z[40] == "_" else z[:40].rsplit("_", 1)[0]
    return [kurz]  # hymnary kuerzt selbst auf 40 Zeichen


def _zeilen(seite: str) -> dict[str, str]:
    """Die Tabelle 'First Line / Author / Copyright ...' einer Textseite."""
    felder = {}
    for m in re.finditer(r'(?s)<span class="hy_infoLabel">([^<:]+):</span>\s*</td>\s*<td><span class="hy_infoItem">(.*?)</span></td>', seite):
        felder.setdefault(m.group(1).strip(), m.group(2))
    return felder


def _text(roh: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", roh))).strip()


class Hymnary:
    def __init__(self, cache: Path, online: bool = False):
        self.datei = cache
        self.online = online
        self.daten = json.loads(cache.read_text(encoding="utf-8")) if cache.exists() else {}
        self.daten.setdefault("texte", {})
        self.daten.setdefault("personen", {})
        self._letzter = 0.0
        self.abrufe = 0

    def speichern(self) -> None:
        tmp = self.datei.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.daten, ensure_ascii=False, indent=0), encoding="utf-8")
        tmp.replace(self.datei)

    def _hole(self, pfad: str) -> str | None:
        warten = PAUSE - (time.monotonic() - self._letzter)
        if warten > 0:
            time.sleep(warten)
        self._letzter = time.monotonic()
        self.abrufe += 1
        anfrage = urllib.request.Request(BASIS + pfad, headers=KOPF)
        for versuch in range(3):
            try:
                with urllib.request.urlopen(anfrage, timeout=40) as r:
                    return r.read().decode("utf-8", "replace")
            except urllib.error.HTTPError as fehler:
                if fehler.code in (403, 404, 410):
                    return None  # hymnary antwortet auf unbekannte Seiten mit 403
                if fehler.code in (429, 503) and versuch < 2:
                    time.sleep(int(fehler.headers.get("Retry-After") or 0) or 60)
                    continue
                raise
        return None

    def text(self, slug: str) -> dict | None:
        if slug in self.daten["texte"]:
            return self.daten["texte"][slug]
        if not self.online:
            return None
        seite = self._hole(f"/text/{slug}")
        eintrag = {}
        if seite:
            felder = _zeilen(seite)
            eintrag = {k: _text(v) for k, v in felder.items()
                       if k in ("First Line", "Title", "Author", "Translator", "Paraphraser",
                                "Adapter", "Copyright", "Language", "Source")}
            namen, jahre = {}, {}
            for k in ("Author", "Translator", "Paraphraser", "Adapter"):
                # <a href='/person/Sears_Edmund'>Edmund H. Sears</a> (1849)
                for m in re.finditer(r"href=['\"]/person/([^'\"#?]+)['\"]>([^<]+)</a>\s*(?:\((?:ca\.\s*)?(\d{4})\))?",
                                     felder.get(k, "")):
                    namen[m.group(1)] = html.unescape(m.group(2)).strip()
                    if m.group(3):
                        jahre[m.group(1)] = int(m.group(3))
            eintrag["personen"] = sorted(namen)
            eintrag["namen"], eintrag["jahre"] = namen, jahre
            # Lebensdaten aus den Personenkaesten der Textseite ("Born: ... 1819 ... Died: ... 1910")
            for m in re.finditer(r'(?s)typeof="Person">\s*<h2[^>]*>[^<]*<span property="name">([^<]+)</span></h2>'
                                 r'(.*?)<a href="/person/([^"]+)" property="url">', seite):
                name, bio, kennung = html.unescape(m.group(1)).strip(), _text(m.group(2)), m.group(3)
                if self.daten["personen"].get(kennung, [0, 0, None])[2]:
                    continue
                geb = re.search(r"Born:[^.]*?(\d{4})", bio) or re.search(r"\bborn\b[^.;]{0,80}?(\d{4})", bio)
                tod = (re.search(r"Died:[^.]*?(\d{4})", bio) or re.search(r"\b\d{4}\s*[-–]\s*(\d{4})\b", bio[:200])
                       or re.search(r"\bdied\b[^.;]{0,80}?(\d{4})", bio))
                if geb or tod:
                    self.daten["personen"][kennung] = [name, int(geb.group(1)) if geb else None,
                                                       int(tod.group(1)) if tod else None]
        self.daten["texte"][slug] = eintrag
        return eintrag

    def person(self, kennung: str) -> list:
        """[Name, Geburt, Tod] - Lebensdaten stehen in den Meta-Schluesselwoertern der Seite.
        Manche Personenseiten sperrt hymnary fuer Programme (403) - dann bleiben sie leer."""
        if kennung in self.daten["personen"]:
            return self.daten["personen"][kennung]
        if not self.online:
            return [kennung, None, None]
        try:
            seite = self._hole(f"/person/{kennung}") or ""
        except OSError:
            seite = ""
        m = re.search(r'name="keywords" content="hymn person, ([^"]*)"', seite)
        inhalt = html.unescape(m.group(1)) if m else ""
        geb = tod = None
        if d := re.search(r"(\d{3,4})?\s*-\s*(\d{3,4})?\s*$", inhalt):
            geb = int(d.group(1)) if d.group(1) else None
            tod = int(d.group(2)) if d.group(2) else None
        elif d := re.search(r"\bd\.\s*(?:ca\.\s*)?(\d{3,4})", inhalt):
            tod = int(d.group(1))
        elif d := re.search(r"\bb\.\s*(?:ca\.\s*)?(\d{3,4})", inhalt):
            geb = int(d.group(1))
        self.daten["personen"][kennung] = [_name(inhalt, kennung), geb, tod]
        return self.daten["personen"][kennung]

    def finde(self, lied: Lied) -> tuple[str, dict] | None:
        for s in kandidaten(lied):
            eintrag = self.text(s)
            if eintrag and eintrag.get("First Line"):
                return s, eintrag
        return None

    def _person(self, kennung: str, e: dict, wd) -> Person:
        name, geb, tod = self.person(kennung)
        name = e.get("namen", {}).get(kennung) or _name(name if name != kennung else "", kennung)
        jahr = e.get("jahre", {}).get(kennung)
        if tod is None and jahr and jahr <= 1840:
            # wer 1840 oder frueher veroeffentlicht hat, ist sicher vor 1956 gestorben
            return Person(name, tod=jahr, geburt=None, quelle=f"Text von {jahr}")
        if tod is None and wd is not None and len(name.split()) >= 2:
            try:
                treffer = wd.personen_zum_namen(name)
            except OSError:
                treffer = []
            stati = {k.status for k in treffer} - {"unklar"}
            if len(stati) == 1:
                k = next(k for k in treffer if k.status in stati)
                return Person(name, k.tod, k.geburt, "Wikidata" if len(treffer) == 1
                              else f"{len(treffer)} gleichnamige in Wikidata, alle {k.status}")
        return Person(name, tod, geb, "hymnary")

    def schaetze_ein(self, lied: Lied, wd=None) -> tuple[str, str] | None:
        """(vorschlag, begruendung) oder None, wenn hymnary nicht weiterhilft."""
        fund = self.finde(lied)
        if not fund:
            return None
        slug, e = fund
        personen = [self._person(k, e, wd) for k in e.get("personen", [])]

        def beschreibung(p: Person) -> str:
            if p.quelle.startswith("Text von"):
                return f"{p.name} (Text von {p.tod})"
            return p.beschreibung() + (f" [{p.quelle}]" if p.quelle != "hymnary" else "")

        cr = e.get("Copyright", "")
        ort = f"hymnary.org/text/{slug}: '{e.get('First Line', '')}'"
        if personen:
            ort += ", Text: " + ", ".join(beschreibung(p) for p in personen)
        if cr:
            ort += f", Copyright: {cr[:80]}"
        # Titelzusatz in der Datei ("Amazing Grace (My Chains Are Gone)") = neuere Bearbeitung
        zusatz = re.search(r"\(([^)]*)\)", lied.titel)
        if zusatz and normalisiere(zusatz.group(1)) not in normalisiere(e.get("Title", "") + " " + e.get("First Line", "")):
            return "pruefen", ort + f" - Titelzusatz '({zusatz.group(1)})' deutet auf eine neuere Fassung"
        stati = [p.status for p in personen]
        if re.search(r"public domain", cr, re.I):
            if stati and all(s == "frei" for s in stati):
                return "ja", ort
            if "geschuetzt" in stati:
                return "nein", ort + " - in den USA gemeinfrei, in Deutschland erst 70 Jahre nach dem Tod"
            return "pruefen", ort + " - dort gemeinfrei (US-Recht), Lebensdaten fehlen"
        if cr:
            return "nein", ort
        if stati and all(s == "frei" for s in stati):
            return "ja", ort
        if "geschuetzt" in stati:
            return "nein", ort
        return "pruefen", ort


def _name(inhalt: str, kennung: str) -> str:
    """'Sears  Edmund H. (Edmund Hamilton)  1810-1876' -> 'Edmund H. Sears'."""
    s = re.sub(r"\([^)]*\)", " ", inhalt)
    s = re.sub(r"\b[bd]\.\s*(?:ca\.\s*)?\d{3,4}|\d{3,4}\s*-\s*\d{0,4}|-\s*\d{3,4}", " ", s)
    teile = [t.strip(" ,") for t in re.split(r"\s{2,}|,", s) if t.strip(" ,")]
    if len(teile) >= 2:
        return f"{teile[1]} {teile[0]}"
    if teile:
        return teile[0]
    k = kennung.split("_")
    return f"{k[1]} {k[0]}" if len(k) == 2 else kennung.replace("_", " ")


_ABSCHNITT = re.compile(r"(?i)((pre-?)?chorus|refrain|ref|verse|vers|bridge|tag|strophe|chor|[ivx]{1,4}|\d{1,2})"
                        r"(\s*\d{0,2}[a-z]?)?\s*[:.)]?")


def kandidaten(lied: Lied, hoechstens: int = 5) -> list[str]:
    """Moegliche hymnary-Adressen. hymnary nimmt die ganze erste Zeile und kuerzt sie auf
    40 Zeichen - ist die erste Zeile lang genug, ist die Adresse also einfach der Liedanfang.
    Kuerzere erste Zeilen enden an einem Zeilenumbruch oder Satzzeichen."""
    ergebnis: list[str] = []

    def dazu(text: str) -> None:
        for s in slugs(text):
            if s not in ergebnis and len(s.split("_")) >= 3:
                ergebnis.append(s)

    for folie in lied.folien[:2]:
        zeilen = [z.strip() for z in folie.splitlines() if z.strip()]
        while zeilen and len(zeilen[0].split()) <= 3 and _ABSCHNITT.fullmatch(zeilen[0]):
            zeilen.pop(0)  # "Chorus", "II", "1." ueber dem Text
        if not zeilen:
            continue
        zeilen[0] = re.sub(r"(?i)^(\d{1,2}\.|[ivx]{1,4}\.|(pre-?)?chorus:|refrain:|ref\.?:)\s*", "", zeilen[0])
        dazu(" ".join(zeilen))
        woerter, grenzen = [], []
        for z in zeilen:
            for w in z.split():
                woerter.append(w)
                if re.search(r"[,;:.!?]$", w):
                    grenzen.append(len(woerter))
            grenzen.append(len(woerter))
        for n in sorted(set(grenzen), reverse=True):
            vorne = " ".join(woerter[:n])
            if n >= 3 and len(slugs(vorne)[0] if slugs(vorne) else "") < 40:
                dazu(vorne)
    dazu(re.sub(r"\s*\(.*?\)\s*", " ", lied.titel))
    return ergebnis[:hoechstens]