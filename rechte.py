"""Einschaetzung, ob der Liedtext gemeinfrei ist - als VORSCHLAG fuer die Whitelist.

Fuer die Einblendung zaehlt nur der Text: Textdichter und Uebersetzer. In
Deutschland endet der Schutz 70 Jahre nach dem Ende des Todesjahrs - 2026 sind
also Texte von Personen gemeinfrei, die 1955 oder frueher gestorben sind.
Die Melodie wird nur als Hinweis ausgegeben.

Quellen, in dieser Reihenfolge:
  1. Angaben in der .sng-Datei: Copyright-Jahr, Lebensdaten beim Autor,
     Stichworte (gemeinfrei, trad., Genehmigung ...)
  2. Wikidata, Lied: Suche nach Titel und erster Zeile (Kirchenlieder sind dort
     meist unter ihrer Anfangszeile verzeichnet) -> Textdichter -> Sterbejahr
  3. Wikidata, Person: Sterbejahr der in der Datei genannten Autoren

Ergebnis: "ja" / "nein" / "pruefen" plus Begruendung. Das ist keine
Rechtsberatung - in die Spalte "erlaubt" traegt nur ein Mensch "ja" ein.
"""

from __future__ import annotations

import datetime
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from rapidfuzz import fuzz, process

from abgleich import normalisiere
from sng import Lied

GRENZE = datetime.date.today().year - 71  # spaetestes Todesjahr fuer gemeinfrei

_PD = re.compile(r"public domain|gemeinfrei|\bp\.?\s?d\.?\b|frei von rechten|rechtefrei", re.I)
_TRAD = re.compile(r"\btrad(\.|itional|itionell)?\b|volksgut|volkslied|unbekannt|anonym|überliefert", re.I)
_FREIGABE = re.compile(r"genehmigung des ur?h?hebers|frei (für|fuer|zu) gebrauch", re.I)
_JAHR = re.compile(r"\b(1[5-9]\d\d|20\d\d)\b")
_LEBEN = re.compile(r"\(?\s*\*?\s*(1[0-9]\d\d)\s*[-–—/]\s*†?\s*(1[0-9]\d\d|20\d\d)\s*\)?")
_TOD = re.compile(r"†\s*(1[0-9]\d\d|20\d\d)")
# Rollenangaben vor dem Namen. Abkuerzungen nur mit Punkt/Doppelpunkt, sonst
# wuerde aus "Martin" ein "artin" ("M" = Musik).
_ROLLE = re.compile(r"^(?:(?:text|musik|melodie|worte?|deutsch|übersetzung|übertragung|bearbeitung|satz|"
                    r"strophen?\s*[\d,\-– ]*)\s*:|(?:t|m|dt|deut|übers|bearb)\s*[.:]|(?:frei\s+)?nach\s)\s*", re.I)
_RECHTE_FELDER = ("(c)", "Rights", "NatCopyright")
# Textteil eines gemischten Vermerks, z. B. "Text: Public Domain. Musik: Baerenreiter-Verlag"
_TEXTTEIL = re.compile(r"(?:für\s+)?\btext\s*:\s*(.+?)(?=(?:für\s+)?\b(?:musik|melodie|satz)\s*:|$)", re.I | re.S)
_TEILWEISE = re.compile(r"strophe|geänderter text|bearbeit", re.I)
_EG = re.compile(r"gesangs?buch|\bEG\b", re.I)
_TRENNER = re.compile(r"\s*(?:&|/|;|,|\+|\bund\b|\band\b)\s*")
_KEIN_NAME = re.compile(r"psalm|bibel|jesaja|offenbarung|evangelium|\bcz\b|gemeinde|verlag|music|musik\b|"
                        r"chor|band|team|worship|kirche|zentrum|\d", re.I)
_BERUFE = ("lied", "dichter", "poet", "theolog", "hymn", "pfarrer", "pastor", "priest", "priester",
           "komponist", "composer", "kirchenmusik", "liedermacher", "songwriter", "musiker",
           "musician", "reformator", "reformer", "prediger", "preacher", "kantor", "cantor",
           "organist", "schriftsteller", "writer", "missionar", "missionary", "bischof", "bishop",
           "mystiker", "mystic", "nonne", "nun", "mönch", "monk", "lyriker", "pietist")
_TEXT_EIGENSCHAFTEN = ("P50", "P676", "P655")  # Autor, Liedtexter, Uebersetzer


@dataclass
class Person:
    name: str
    tod: int | None = None
    geburt: int | None = None
    quelle: str = ""

    @property
    def status(self) -> str:
        if self.tod is not None:
            return "frei" if self.tod <= GRENZE else "geschuetzt"
        if self.geburt is not None:
            if self.geburt <= GRENZE - 110:
                return "frei"
            if self.geburt >= 1900:
                return "geschuetzt"
        return "unklar"

    def beschreibung(self) -> str:
        if self.tod is not None:
            return f"{self.name} †{self.tod}"
        if self.geburt is not None:
            return f"{self.name} *{self.geburt}"
        return self.name


@dataclass
class Einschaetzung:
    vorschlag: str  # ja / nein / pruefen
    gruende: list[str] = field(default_factory=list)

    @property
    def begruendung(self) -> str:
        return "; ".join(self.gruende)


KOPF = {"User-Agent": "Liedfilter-Whitelist/0.1 (lokales Werkzeug fuer Gemeinde-Streaming)"}

# Wikidata-Klassen, unter denen Kirchenlieder verzeichnet sind (ermittelt an den
# EG-Liedern): Geistliches Lied, lutherisches Kirchenlied, Hymne, Christmas hymn,
# Weihnachtslied, Choral, Liedtext, Lied.
LIEDKLASSEN = ("Q856713", "Q42525933", "Q484692", "Q21848887", "Q503354", "Q724473", "Q602446", "Q7366")
# Sehr grosse Klasse (musikalisches Werk): nur Werke mit deutschem
# Wikipedia-Artikel, sonst bricht der Wikidata-Server die Abfrage ab.
GROSSE_KLASSEN = ("Q105543609",)
_SPARQL = """SELECT ?lied ?label ?links ?autor ?autorLabel ?tod ?geb WHERE {
  %s
  ?lied wdt:P676|wdt:P50|wdt:P655 ?autor .
  ?lied wdt:P31 wd:%s ; rdfs:label ?label . FILTER(LANG(?label) = "de")
  ?lied wikibase:sitelinks ?links .
  OPTIONAL { ?autor wdt:P570 ?tod } OPTIONAL { ?autor wdt:P569 ?geb }
  SERVICE wikibase:label { bd:serviceParam wikibase:language "de,en,mul". ?autor rdfs:label ?autorLabel . }
}"""
_NUR_DEWIKI = "?artikel schema:about ?lied ; schema:isPartOf <https://de.wikipedia.org/> ."


class Liedverzeichnis:
    """Alle Lieder mit deutschem Namen und Textdichter aus Wikidata - mit wenigen
    Sammelabfragen geholt und lokal gespeichert. Dann braucht die Erkennung eines
    Lieds keine Einzelabfrage mehr. Wird nach 30 Tagen erneuert."""

    URL = "https://query.wikidata.org/sparql"
    GUELTIG_TAGE = 30
    FASSUNG = 4  # 2: Liederlisten der Wikipedia (EG, F&L); 3: EG-Lieder mit Rechtestatus

    def __init__(self, datei: Path | None):
        self.lieder: dict[str, list] = {}    # qid -> [Name, Sitelinks, [Autor-qids]]
        self.personen: dict[str, list] = {}  # qid -> [Name, Tod, Geburt]
        daten = None
        if datei and datei.exists():
            daten = json.loads(datei.read_text(encoding="utf-8"))
            alter = datetime.date.today() - datetime.date.fromisoformat(daten["stand"])
            if (alter.days > self.GUELTIG_TAGE or not daten.get("vollstaendig")
                    or daten.get("fassung") != self.FASSUNG):
                daten = None
        if daten is None:
            daten = self._holen()
            if datei:
                datei.write_text(json.dumps(daten, ensure_ascii=False), encoding="utf-8")
        self.lieder, self.personen = daten["lieder"], daten["personen"]
        self.titel: dict[str, list[str]] = {}
        for qid, (name, _, _) in self.lieder.items():
            self.titel.setdefault(normalisiere(name), []).append(qid)
        # Titel aus den Liederlisten (EG, Feiern & Loben) und Nummern fuer die Begruendung
        for norm, qid in daten.get("titel_extra", {}).items():
            if qid in self.lieder and qid not in self.titel.setdefault(norm, []):
                self.titel[norm].append(qid)
        self.nummern: dict[str, list[str]] = daten.get("nummern", {})
        self.status: dict[str, str] = daten.get("status", {})  # qid -> frei | geschuetzt (Wikidata P6216)
        self.zuletzt: str | None = None  # zuletzt gefundenes Lied (fuer den Rechtestatus)
        self._titel_liste = list(self.titel)
        self._nachnamen: dict | None = None
        self.namen: dict[str, list[str]] = {}
        for qid, (name, _, _) in self.personen.items():
            self.namen.setdefault(normalisiere(name), []).append(qid)

    def _holen(self) -> dict:
        print("Lade Liedverzeichnis aus Wikidata (einmalig, ca. 1 Minute) ...", flush=True)
        daten = {"stand": datetime.date.today().isoformat(), "vollstaendig": True,
                 "lieder": {}, "personen": {}}
        abfragen = [("", k) for k in LIEDKLASSEN] + [(_NUR_DEWIKI, k) for k in GROSSE_KLASSEN]
        for vorspann, klasse in abfragen:
            zeilen = self._abfrage(_SPARQL % (vorspann, klasse))
            if zeilen is None:
                if not vorspann:  # grosse Klassen sind Zugabe, ihr Fehlen erzwingt kein Neuladen
                    daten["vollstaendig"] = False
                print(f"  Klasse {klasse}: nicht geladen (Wikidata ueberlastet)", flush=True)
                continue
            for z in zeilen:
                lied = z["lied"]["value"].rsplit("/", 1)[1]
                autor = z["autor"]["value"].rsplit("/", 1)[1]
                eintrag = daten["lieder"].setdefault(lied, [z["label"]["value"], int(z["links"]["value"]), []])
                if autor not in eintrag[2]:
                    eintrag[2].append(autor)
                p = daten["personen"].setdefault(autor, [z.get("autorLabel", {}).get("value", autor), None, None])
                for i, feld in ((1, "tod"), (2, "geb")):
                    if m := re.match(r"-?(\d{1,4})-", z.get(feld, {}).get("value", "")):
                        p[i] = max(p[i] or 0, int(m.group(1)))
            print(f"  Klasse {klasse}: {len({z['lied']['value'] for z in zeilen})} Lieder", flush=True)
            time.sleep(1)
        try:
            self._liederbuecher(daten)
        except (OSError, ValueError, KeyError) as fehler:
            print(f"  Liederlisten nicht geladen ({fehler})", flush=True)
            daten["vollstaendig"] = False
        daten["fassung"] = self.FASSUNG
        print(f"  zusammen {len(daten['lieder'])} Lieder, {len(daten['personen'])} Textdichter", flush=True)
        return daten

    # Wikipedia-Listen: Nummer -> Liedartikel. Ueber den Artikel kommt man zum
    # Wikidata-Eintrag und damit zu den Textdichtern - auch fuer Lieder, die in
    # Wikidata keiner der Liedklassen angehoeren.
    LISTEN = (("Liste der Kirchenlieder im Evangelischen Gesangbuch", "EG"),
              ("Liste der Kirchenlieder im freikirchlichen Gesangbuch Feiern & Loben", "F&L"))
    WIKI = "https://de.wikipedia.org/w/api.php"

    def _wiki(self, parameter: dict) -> dict:
        daten = urllib.parse.urlencode({**parameter, "format": "json", "formatversion": 2,
                                        "maxlag": 5}).encode()
        anfrage = urllib.request.Request(self.WIKI, data=daten, headers=KOPF)
        for versuch in range(6):
            time.sleep(1)  # Wikipedia mag keine schnellen Serien
            try:
                with urllib.request.urlopen(anfrage, timeout=60) as r:
                    return json.load(r)
            except urllib.error.HTTPError as fehler:
                if fehler.code not in (429, 503) or versuch == 5:
                    raise
                warten = int(fehler.headers.get("Retry-After") or 0) or 10 * (versuch + 1)
                print(f"  Wikipedia bremst - warte {warten} s", flush=True)
                time.sleep(min(warten, 120))

    def _liederbuecher(self, daten: dict) -> None:
        eintraege = []  # (Buch-Nummer, Linkziel, angezeigter Titel, qid aus Kommentar)
        for seite, buch in self.LISTEN:
            text = self._wiki({"action": "parse", "page": seite, "prop": "wikitext"})["parse"]["wikitext"]
            for m in re.finditer(r"^(?:::|\*)\s*(\d+(?:\.\d+)?)\s+(.*)$", text, re.M):
                rest = m.group(2)
                link = re.search(r"\[\[([^\]|#]+)(?:\|([^\]]+))?\]\]", rest)
                if not link:
                    continue
                qid = re.search(r"\[\[d:(Q\d+)", rest)
                eintraege.append((f"{buch} {m.group(1)}", link.group(1).strip(),
                                  (link.group(2) or link.group(1)).strip(), qid.group(1) if qid else None))
        # Linkziele -> Wikidata-Eintraege (50 je Anfrage, Weiterleitungen aufloesen)
        ziele = sorted({e[1] for e in eintraege if not e[3]})
        zu_qid: dict[str, str] = {}
        for i in range(0, len(ziele), 50):
            r = self._wiki({"action": "query", "prop": "pageprops", "ppprop": "wikibase_item",
                            "redirects": 1, "titles": "|".join(ziele[i:i + 50])})["query"]
            umleitung = {u["to"]: u["from"] for u in r.get("redirects", [])}
            normal = {n["to"]: n["from"] for n in r.get("normalized", [])}
            for s in r.get("pages", []):
                if q := s.get("pageprops", {}).get("wikibase_item"):
                    t = umleitung.get(s["title"], s["title"])
                    zu_qid[normal.get(t, t)] = q
        verknuepft = [(nr, titel, q or zu_qid.get(ziel)) for nr, ziel, titel, q in eintraege]
        qids = sorted({q for _, _, q in verknuepft if q})
        print(f"  Liederlisten: {len(eintraege)} Eintraege, {len(qids)} mit Wikidata-Eintrag", flush=True)
        for i in range(0, len(qids), 300):
            werte = " ".join(f"wd:{q}" for q in qids[i:i + 300])
            zeilen = self._abfrage(f"""SELECT ?lied ?label ?links ?autor ?autorLabel ?tod ?geb WHERE {{
              VALUES ?lied {{ {werte} }}
              ?lied wdt:P676|wdt:P50|wdt:P655 ?autor ; wikibase:sitelinks ?links .
              OPTIONAL {{ ?lied rdfs:label ?label FILTER(LANG(?label) = "de") }}
              OPTIONAL {{ ?autor wdt:P570 ?tod }} OPTIONAL {{ ?autor wdt:P569 ?geb }}
              SERVICE wikibase:label {{ bd:serviceParam wikibase:language "de,en,mul". ?autor rdfs:label ?autorLabel . }}
            }}""")
            if zeilen is None:
                raise OSError("Wikidata antwortet nicht")
            for z in zeilen:
                lied = z["lied"]["value"].rsplit("/", 1)[1]
                autor = z["autor"]["value"].rsplit("/", 1)[1]
                name = z.get("label", {}).get("value") or lied
                eintrag = daten["lieder"].setdefault(lied, [name, int(z["links"]["value"]), []])
                if autor not in eintrag[2]:
                    eintrag[2].append(autor)
                p = daten["personen"].setdefault(autor, [z.get("autorLabel", {}).get("value", autor), None, None])
                for k, feld in ((1, "tod"), (2, "geb")):
                    if m := re.match(r"-?(\d{1,4})-", z.get(feld, {}).get("value", "")):
                        p[k] = max(p[k] or 0, int(m.group(1)))
            time.sleep(1)
        # Lieder, die in Wikidata als "veroeffentlicht in: Evangelisches Gesangbuch" mit
        # Nummer stehen - oft auch ohne Textdichter, aber mit Rechtestatus (P6216)
        zeilen = self._abfrage("""SELECT ?lied ?nr ?label ?links ?autor ?autorLabel ?tod ?geb ?status WHERE {
          ?lied p:P1433 ?st . ?st ps:P1433 wd:Q1381294 ; pq:P1545 ?nr . ?lied wikibase:sitelinks ?links .
          OPTIONAL { ?lied rdfs:label ?label FILTER(LANG(?label) = "de") }
          OPTIONAL { ?lied wdt:P6216 ?status }
          OPTIONAL { ?lied wdt:P676|wdt:P50|wdt:P655 ?autor .
                     OPTIONAL { ?autor wdt:P570 ?tod } OPTIONAL { ?autor wdt:P569 ?geb } }
          SERVICE wikibase:label { bd:serviceParam wikibase:language "de,en,mul". ?autor rdfs:label ?autorLabel . }
        }""")
        if zeilen is None:
            raise OSError("Wikidata antwortet nicht")
        status = {}
        for z in zeilen:
            lied = z["lied"]["value"].rsplit("/", 1)[1]
            if "label" not in z:
                continue
            eintrag = daten["lieder"].setdefault(lied, [z["label"]["value"], int(z["links"]["value"]), []])
            verknuepft.append((f"EG {z['nr']['value']}", z["label"]["value"], lied))
            s = z.get("status", {}).get("value", "").rsplit("/", 1)[-1]
            if s in ("Q19652", "Q50423863"):  # gemeinfrei / urheberrechtlich geschuetzt
                status[lied] = "frei" if s == "Q19652" else "geschuetzt"
            if "autor" in z:
                autor = z["autor"]["value"].rsplit("/", 1)[1]
                if autor not in eintrag[2]:
                    eintrag[2].append(autor)
                p = daten["personen"].setdefault(autor, [z.get("autorLabel", {}).get("value", autor), None, None])
                for k, feld in ((1, "tod"), (2, "geb")):
                    if m := re.match(r"-?(\d{1,4})-", z.get(feld, {}).get("value", "")):
                        p[k] = max(p[k] or 0, int(m.group(1)))
        daten["status"] = status
        titel_extra, nummern = {}, {}
        for nr, titel, q in verknuepft:
            if q and q in daten["lieder"]:
                # "Ehre sei Gott in der Hoehe (Gebhardi)" -> Klammerzusatz weg
                titel_extra[normalisiere(re.sub(r"\s*\([^)]*\)\s*$", "", titel))] = q
                nummern.setdefault(q, []).append(nr)
        daten["titel_extra"], daten["nummern"] = titel_extra, nummern
        print(f"  Liederlisten: {len(nummern)} Lieder mit Textdichter", flush=True)

    def _abfrage(self, abfrage: str) -> list | None:
        # POST: lange Abfragen (viele Namen) passen nicht in die URL
        daten = urllib.parse.urlencode({"query": abfrage, "format": "json"}).encode()
        kopf = {**KOPF, "Content-Type": "application/x-www-form-urlencoded"}
        for versuch in range(3):
            try:
                with urllib.request.urlopen(urllib.request.Request(self.URL, data=daten, headers=kopf),
                                            timeout=90) as r:
                    return json.load(r)["results"]["bindings"]
            except (OSError, ValueError):  # Zeitueberschreitung, 502, abgeschnittene Antwort
                time.sleep(5 * (versuch + 1))
        return None

    def person(self, qid: str) -> Person:
        name, tod, geb = self.personen[qid]
        return Person(name, tod, geb, f"Wikidata {qid}")

    def personen_suchen(self, namen: list[str]) -> dict[str, list[list]] | None:
        """Menschen mit genau diesem Namen (Name oder Alias, de/en/mul), gebuendelt.
        Ergebnis: normalisierter Name -> [[qid, Name, Tod, Geburt, Beschreibung], ...]
        None, wenn Wikidata nicht antwortet."""
        def literal(s: str) -> str:
            return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'
        werte = " ".join(f"{literal(n)}@{sprache}" for n in namen for sprache in ("de", "en", "mul"))
        abfrage = f"""SELECT ?name ?p ?pLabel ?tod ?geb ?desc WHERE {{
          VALUES ?name {{ {werte} }}
          {{ ?p rdfs:label ?name }} UNION {{ ?p skos:altLabel ?name }}
          ?p wdt:P31 wd:Q5 .
          OPTIONAL {{ ?p wdt:P570 ?tod }} OPTIONAL {{ ?p wdt:P569 ?geb }}
          OPTIONAL {{ ?p schema:description ?desc FILTER(LANG(?desc) IN ("de", "en")) }}
          SERVICE wikibase:label {{ bd:serviceParam wikibase:language "de,en". ?p rdfs:label ?pLabel . }}
        }}"""
        zeilen = self._abfrage(abfrage)
        if zeilen is None:
            return None
        ergebnis: dict[str, dict[str, list]] = {normalisiere(n): {} for n in namen}
        for z in zeilen:
            norm = normalisiere(z["name"]["value"])
            qid = z["p"]["value"].rsplit("/", 1)[1]
            e = ergebnis.setdefault(norm, {}).setdefault(
                qid, [qid, z.get("pLabel", {}).get("value", qid), None, None, ""])
            for i, feld in ((2, "tod"), (3, "geb")):
                if m := re.match(r"-?(\d{1,4})-", z.get(feld, {}).get("value", "")):
                    e[i] = max(e[i] or 0, int(m.group(1)))
            beschreibung = z.get("desc", {}).get("value", "")
            if beschreibung and beschreibung not in e[4]:
                e[4] = (e[4] + " " + beschreibung).strip()
        return {k: list(v.values()) for k, v in ergebnis.items()}

    def lied_suchen(self, anfragen: list[str]) -> tuple[list[Person], str]:
        """Bestes Lied zu Titel/erster Zeile: deutscher Name mit ratio >= 90, bei
        mehreren das bekannteste (meiste Wikipedia-Artikel)."""
        kandidaten: set[str] = set()
        for anfrage in anfragen:
            norm = normalisiere(anfrage)
            if len(norm) < 8:
                continue
            for _, _, i in process.extract(norm, self._titel_liste, scorer=fuzz.ratio,
                                           score_cutoff=90, limit=10):
                kandidaten.update(self.titel[self._titel_liste[i]])
            if not kandidaten:
                # Wikidata-Name ist oft nur der Liedanfang ("Macht hoch die Tuer"),
                # die Datei hat den laengeren Titel - Anfang ab 3 Woertern zaehlt.
                woerter = norm.split()
                for n in range(len(woerter) - 1, 2, -1):
                    anfang = " ".join(woerter[:n])
                    if anfang in self.titel and len(anfang) >= 14:
                        kandidaten.update(self.titel[anfang])
                        break
            if kandidaten:
                break  # Titel hat gereicht - erste Zeile nicht mehr noetig
        if not kandidaten:
            return [], ""
        # Eintraege mit bekanntem Textdichter zuerst, dann der bekannteste (meiste Sitelinks),
        # dann einer mit Liederbuch-Nummer, dann weniger Beteiligte (ohne Uebersetzer einer
        # Fremdfassung), zuletzt die aeltere Q-Nummer - damit jeder Lauf gleich entscheidet
        # (die Reihenfolge einer Menge ist in Python bei jedem Start anders).
        qid = max(kandidaten, key=lambda q: (any(a.startswith("Q") for a in self.lieder[q][2]),
                                             self.lieder[q][1], q in self.nummern,
                                             -len(self.lieder[q][2]), -int(q[1:]) if q[1:].isdigit() else 0))
        self.zuletzt = qid
        name, _, autoren = self.lieder[qid]
        # "unbekannter Wert" in Wikidata (anonym) kommt als genid statt Q-Nummer
        bekannt = [a for a in autoren if a.startswith("Q")]
        nr = ", ".join(self.nummern.get(qid, [])[:3])
        fundort = f"'{name}' ({qid}{', ' + nr if nr else ''})"
        if not bekannt:
            return [], fundort + ("" if qid in self.status else ", Textdichter dort unbekannt/anonym")
        return [self.person(a) for a in bekannt], fundort

    def abgekuerzt(self, name: str) -> list[str]:
        """Liederdichter zu abgekuerzten Vornamen: 'Karl Friedr. Wilh. Herrosee'."""
        teile = normalisiere(name).split()
        if len(teile) < 2 or not re.search(r"\b\w{1,6}\.", name):  # nur wirklich abgekuerzte Namen
            return []
        if self._nachnamen is None:
            self._nachnamen = {}
            for n, qids in self.namen.items():
                self._nachnamen.setdefault(n.split()[-1], []).append((n.split()[:-1], qids))
        vor = teile[:-1]
        treffer = []
        for kvor, qids in self._nachnamen.get(teile[-1], []):
            i = 0  # jedes Vornamen-Stueck muss Anfang eines Vornamens sein, in Reihenfolge
            for v in vor:
                while i < len(kvor) and not kvor[i].startswith(v):
                    i += 1
                if i == len(kvor):
                    break
                i += 1
            else:
                treffer += qids
        return treffer


class Wikidata:
    URL = "https://www.wikidata.org/w/api.php"
    KOPF = KOPF
    ABSTAND = 0.5  # Sekunden zwischen dem Beginn zweier Abfragen

    def __init__(self, cache: Path | None, verzeichnis: Liedverzeichnis | None = None,
                 gruendlich: bool = False):
        self._letzte = 0.0
        self.cache_datei = cache
        self.cache: dict[str, dict] = {}
        if cache and cache.exists():
            self.cache = json.loads(cache.read_text(encoding="utf-8"))
        self._neu = 0
        self.verzeichnis = verzeichnis
        # gruendlich: Lieder, die nicht im Liedverzeichnis stehen, zusaetzlich
        # einzeln suchen (langsam, findet selten mehr)
        self.gruendlich = gruendlich or verzeichnis is None
        self.abfragen = 0

    def personen_vorladen(self, namen: list[str], buendel: int = 100) -> None:
        """Alle Namen auf einmal statt einzeln - die Einzelsuche drosselt Wikidata
        auf etwa 10 Anfragen pro Minute."""
        if not self.verzeichnis:
            return
        offen = sorted({n for n in namen if normalisiere(n) not in self.verzeichnis.namen
                        and "personen:" + normalisiere(n) not in self.cache
                        and len(normalisiere(n).split()) >= 2})
        if not offen:
            return
        print(f"Suche {len(offen)} Autorennamen in Wikidata (gebuendelt) ...", flush=True)
        for i in range(0, len(offen), buendel):
            teil = self.verzeichnis.personen_suchen(offen[i:i + buendel])
            if teil is None:
                print("  Wikidata antwortet nicht - Rest wird einzeln gesucht", flush=True)
                break
            for norm, personen in teil.items():
                self.cache["personen:" + norm] = personen
            self._neu += 1
            time.sleep(1)
        self.speichern()

    def speichern(self) -> None:
        if self.cache_datei and self._neu:
            self.cache_datei.write_text(json.dumps(self.cache, ensure_ascii=False), encoding="utf-8")
            self._neu = 0

    def _api(self, **param) -> dict:
        param["format"] = "json"
        url = self.URL + "?" + urllib.parse.urlencode(sorted(param.items()))
        if url in self.cache:
            return self.cache[url]
        # Wikidata drosselt schnelle Abfragen (HTTP 429). Deshalb gemaechlich
        # abfragen und bei 429 so lange warten, wie der Server verlangt.
        warte = time.monotonic() - self._letzte
        if warte < self.ABSTAND:
            time.sleep(self.ABSTAND - warte)
        self._letzte = time.monotonic()
        self.abfragen += 1
        for versuch in range(7):
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers=self.KOPF), timeout=20) as r:
                    daten = json.load(r)
                break
            except urllib.error.HTTPError as f:
                if f.code in (429, 503) and versuch < 6:
                    nach = f.headers.get("Retry-After", "")
                    time.sleep(int(nach) if nach.isdigit() else min(60, 5 * 2 ** versuch))
                    continue
                raise
        self.cache[url] = daten
        self._neu += 1
        if self._neu >= 50:
            self.speichern()
        return daten

    def suche(self, text: str) -> list[dict]:
        return self._api(action="wbsearchentities", search=text[:250], language="de",
                         uselang="de", type="item", limit=7).get("search", [])

    def entitaeten(self, ids: list[str], sitelinks: bool = False) -> dict[str, dict]:
        ergebnis = {}
        props = "claims|labels|descriptions" + ("|sitelinks" if sitelinks else "")
        for i in range(0, len(ids), 50):
            teil = self._api(action="wbgetentities", ids="|".join(ids[i:i + 50]),
                             props=props, languages="de|en")
            ergebnis.update(teil.get("entities", {}))
        return ergebnis

    # --- Auswertung --------------------------------------------------------
    @staticmethod
    def _werte(ent: dict, eigenschaft: str) -> list:
        aus = []
        for aussage in ent.get("claims", {}).get(eigenschaft, []):
            wert = aussage.get("mainsnak", {}).get("datavalue", {}).get("value")
            if isinstance(wert, dict):
                wert = wert.get("id") or wert.get("time")
            if wert is not None:
                aus.append(wert)
        return aus

    @classmethod
    def _jahr(cls, ent: dict, eigenschaft: str) -> int | None:
        jahre = [int(m.group(1)) for t in cls._werte(ent, eigenschaft)
                 if (m := re.match(r"[+-](\d{1,4})-", t))]
        return max(jahre) if jahre else None

    @staticmethod
    def _text(ent: dict, art: str) -> str:
        werte = ent.get(art, {})
        return (werte.get("de") or werte.get("en") or {}).get("value", "")

    def person(self, ent_id: str, ent: dict | None = None) -> Person:
        ent = ent or self.entitaeten([ent_id]).get(ent_id, {})
        return Person(self._text(ent, "labels") or ent_id, self._jahr(ent, "P570"),
                      self._jahr(ent, "P569"), f"Wikidata {ent_id}")

    def personen_zum_namen(self, name: str) -> list[Person]:
        """Alle Menschen dieses Namens, deren Beschreibung zu Liedern passt."""
        norm = normalisiere(name)
        if self.verzeichnis and norm in self.verzeichnis.namen:  # bekannter Liederdichter
            return [self.verzeichnis.person(q) for q in self.verzeichnis.namen[norm]]
        if self.verzeichnis and (qids := self.verzeichnis.abgekuerzt(name)):
            return [self.verzeichnis.person(q) for q in qids]
        vorab = self.cache.get("personen:" + norm)
        if vorab is not None:  # gebuendelt vorgeladen (personen_vorladen)
            # Namensvettern: wer im Liedverzeichnis als Textdichter steht, gewinnt
            # (Martin Luther der Reformator, nicht der Diplomat gleichen Namens)
            dichter = [e for e in vorab if self.verzeichnis and e[0] in self.verzeichnis.personen]
            # Name aus der Datei, falls Wikidata keinen deutschen/englischen Namen hat
            return [Person(name if n == qid else n, tod, geb, f"Wikidata {qid}")
                    for qid, n, tod, geb, beschr in (dichter or vorab)
                    if dichter or any(b in beschr.lower() for b in _BERUFE)]
        treffer = [t["id"] for t in self.suche(name)
                   if normalisiere(t.get("match", {}).get("text", "")) == norm
                   or normalisiere(t.get("label", "")) == norm]
        if not treffer:
            return []
        ents = self.entitaeten(treffer)
        personen = []
        for i in treffer:
            ent = ents.get(i, {})
            if "Q5" not in self._werte(ent, "P31"):
                continue
            beschreibung = (self._text(ent, "descriptions") + " "
                            + ent.get("descriptions", {}).get("en", {}).get("value", "")).lower()
            if any(b in beschreibung for b in _BERUFE):
                personen.append(self.person(i, ent))
        return personen

    def textdichter_zum_lied(self, anfragen: list[str]) -> tuple[list[Person], str]:
        """Sucht ein Lied/Gedicht mit passendem Titel und liefert dessen Textdichter.

        Nur der DEUTSCHE Name zaehlt (nicht Aliasse) - sonst kommen Uebersetzungen
        mit, z. B. die englische Fassung mit modernem Uebersetzer. Von mehreren
        Treffern gilt der bekannteste (meiste Wikipedia-Artikel): das ist das
        eigentliche Lied, nicht eine Aufnahme oder Kantate gleichen Namens."""
        if self.verzeichnis:
            gefunden = self.verzeichnis.lied_suchen(anfragen)
            if gefunden[0] or not self.gruendlich:
                return gefunden
        kandidaten: list[str] = []
        for anfrage in anfragen:
            norm = normalisiere(anfrage)
            if len(norm) < 8:
                continue
            for t in self.suche(anfrage):
                if fuzz.ratio(norm, normalisiere(t.get("label", ""))) >= 90 and t["id"] not in kandidaten:
                    kandidaten.append(t["id"])
            if kandidaten:
                break  # Titel hat gereicht - erste Zeile nicht mehr noetig
        if not kandidaten:
            return [], ""
        ents = self.entitaeten(kandidaten, sitelinks=True)
        mit_autor = []
        for lied_id in kandidaten:
            ent = ents.get(lied_id, {})
            ids = [w for p in _TEXT_EIGENSCHAFTEN for w in self._werte(ent, p)]
            if ids and normalisiere(ent.get("labels", {}).get("de", {}).get("value", "")):
                mit_autor.append((len(ent.get("sitelinks", {})), lied_id, ids))
        if not mit_autor:
            return [], ""
        _, lied_id, autor_ids = max(mit_autor)
        autor_ids = list(dict.fromkeys(autor_ids))
        aents = self.entitaeten(autor_ids)
        return ([self.person(i, aents.get(i, {})) for i in autor_ids],
                f"'{self._text(ents[lied_id], 'labels')}' ({lied_id})")


def namen_aus_autorfeld(feld: str) -> list[Person]:
    """Zerlegt z. B. 'Text: Paul Gerhardt (1607-1676) / dt. Jochen Klepper' in Personen."""
    personen = []
    feld = re.sub("[\u2010-\u2015\u2212]", "-", feld)  # Sonderbindestriche: "1798‑1864"
    for teil in _TRENNER.split(feld):
        teil = teil.strip(" .:()[]")
        while (neu := _ROLLE.sub("", teil)) != teil:
            teil = neu.strip(" .:()[]")
        leben = _LEBEN.search(teil)
        tod = _TOD.search(teil)
        name = _LEBEN.sub("", _TOD.sub("", teil)).strip(" .:()[]*")
        name = re.sub(r"\s*\b\d{4}\b\s*", " ", name).strip()
        if not name or len(name) < 4 or _KEIN_NAME.search(name) or _TRAD.search(name) or _PD.search(name):
            continue
        p = Person(name, quelle="Datei")
        if leben:
            p.geburt, p.tod = int(leben.group(1)), int(leben.group(2))
        elif tod:
            p.tod = int(tod.group(1))
        personen.append(p)
    return personen


# nur Vornamen, die im Deutschen kaum vorkommen (nicht Joseph, Robert, Daniel ...)
_EN_VORNAMEN = set("""mrs miss rev fanny charles isaac george elizabeth frances william john james
henry mary philip ira horatio edward lelia eliza francis annie lucy emily harriet catherine
ralph""".split())
_DE_WOERTER = set("und der die das ich du dein mein ist ein wir uns herr gott nicht mit zu sich auf".split())
_EN_WOERTER = set("the and you your lord my is of to we our will me are for all be he his thy thee".split())


def _uebersetzung_vermutet(lied: Lied, personen: list[Person]) -> bool:
    """Deutscher Liedtext, aber ein Textdichter mit englischem Vornamen/Anrede
    (Fanny Crosby, Charles Wesley, Mrs. C. H. Morris): dann ist der deutsche Text
    eine Uebersetzung, und deren Uebersetzer entscheidet. Nur Faustregel -
    Namen aus Initialen (E. E. Hewitt) erkennt sie nicht."""
    woerter = normalisiere(" ".join(lied.folien[:2])).split()
    de = sum(w in _DE_WOERTER for w in woerter)
    en = sum(w in _EN_WOERTER for w in woerter)
    if de <= 2 * en:
        return False
    return any((teile := normalisiere(p.name).split()) and teile[0] in _EN_VORNAMEN for p in personen)


def _namen_passen(a: str, b: str) -> bool:
    a, b = normalisiere(a), normalisiere(b)
    return fuzz.token_set_ratio(a, b) >= 85 or a.split()[-1:] == b.split()[-1:]


def rechtevermerk(lied: Lied) -> tuple[str, str]:
    """(ganzer Vermerk, Teil fuer den Text). Steht im Vermerk 'Text: ...', zaehlt nur dieser Teil."""
    vermerk = " ".join(v for f in _RECHTE_FELDER if (v := lied.kopf.get(f, "").strip()))
    m = _TEXTTEIL.search(vermerk)
    return vermerk, (m.group(1).strip(" .,;") if m else vermerk)


def schaetze_ein(lied: Lied, wd: Wikidata | None) -> Einschaetzung:
    vermerk, text_vermerk = rechtevermerk(lied)
    uebersetzung = lied.kopf.get("Translation", "")
    angaben = " ".join([lied.autor, uebersetzung, vermerk, lied.kommentar])
    gruende: list[str] = []
    hinweise: list[str] = []
    pd_vermerk = bool(_PD.search(text_vermerk))
    teilweise = pd_vermerk and bool(_TEILWEISE.search(vermerk))
    # Ein Rechteinhaber (Verlag, "beim Urheber" ...) im Vermerk spricht fuer Schutz -
    # ausser der Vermerk nennt nur alte Jahreszahlen.
    inhaber = "" if pd_vermerk or not re.sub(r"[\d\s.,;:©()-]|\(c\)", "", text_vermerk) else text_vermerk[:70]
    if re.search(r"nicht feststellbar|unbekannt|unknown", text_vermerk, re.I):
        inhaber = ""  # "Rechteinhaber nicht feststellbar" nennt keinen Inhaber

    if _FREIGABE.search(lied.kommentar):
        hinweise.append("Freigabe des Urhebers fuer Gottesdienst vorhanden - Streaming beim Urheber erfragen")
    if lied.ccli:
        hinweise.append(f"CCLI {lied.ccli} (im CCLI-Katalog, meist geschuetzt)")
    if lied.melodie:
        hinweise.append(f"Melodie: {lied.melodie} (fuer die Einblendung nicht entscheidend)")

    def ergebnis(vorschlag: str) -> Einschaetzung:
        return Einschaetzung(vorschlag, gruende + hinweise)

    # 1. Copyright-Jahr nach der Grenze -> geschuetzt
    jahre = [int(j) for j in _JAHR.findall(text_vermerk)]
    pd_angabe = pd_vermerk or bool(_PD.search(" ".join([lied.autor, uebersetzung, lied.kommentar])))
    if jahre and max(jahre) > GRENZE and not pd_vermerk:
        gruende.append(f"Copyright {max(jahre)}")
        return ergebnis("nein")
    if teilweise:
        gruende.append(f"nur teilweise gemeinfrei: '{vermerk[:90]}'")
        return ergebnis("nein")

    # 2. Personen aus der Datei (Autor und Uebersetzer), fehlende Lebensdaten ueber Wikidata
    personen = namen_aus_autorfeld(lied.autor)
    bekannt = {normalisiere(p.name) for p in personen}
    personen += [p for p in namen_aus_autorfeld(uebersetzung) if normalisiere(p.name) not in bekannt]
    unbekannt_in_wd: list[str] = []
    wd_geschuetzt = False
    if wd is not None:
        if personen and any(p.status == "unklar" for p in personen) or not personen:
            anfragen = [lied.titel] + ([lied.folien[0].splitlines()[0]] if lied.folien else [])
            if wd.verzeichnis:
                wd.verzeichnis.zuletzt = None
            dichter, fundort = wd.textdichter_zum_lied(anfragen)
            wd_status = wd.verzeichnis.status.get(wd.verzeichnis.zuletzt) if wd.verzeichnis and fundort else None
            if wd_status == "geschuetzt":
                # gilt fuers ganze Werk - oft nur wegen der Melodie (Klepper-Text, Petzold-Melodie)
                gruende.append(f"Lied in Wikidata: {fundort} - dort als geschuetzt eingetragen "
                               f"(kann auch nur die Melodie betreffen)")
                wd_geschuetzt = True
            if wd_status == "frei" and not personen and not dichter:
                gruende.append(f"Lied in Wikidata: {fundort} - dort als gemeinfrei eingetragen")
                if inhaber:
                    gruende.append(f"aber Rechtevermerk in der Datei: '{inhaber}'")
                    return ergebnis("pruefen")
                return ergebnis("ja")
            if fundort and not dichter and not personen:
                gruende.append(f"Lied in Wikidata: {fundort} - Uebersetzung/Bearbeitung pruefen")
            if dichter and (not personen or any(_namen_passen(p.name, d.name)
                                                for p in personen for d in dichter)):
                gruende.append(f"Lied in Wikidata: {fundort}")
                bekannt = {normalisiere(d.name) for d in dichter}
                personen = dichter + [p for p in personen if p.status != "unklar"
                                      and normalisiere(p.name) not in bekannt]
        aufgeloest = []
        for p in personen:
            if p.status != "unklar" or len(normalisiere(p.name).split()) < 2:
                aufgeloest.append(p)  # Lebensdaten bekannt - oder nur ein Wort, nicht eindeutig suchbar
                continue
            kandidaten = wd.personen_zum_namen(p.name)
            stati = {k.status for k in kandidaten} - {"unklar"}
            if not kandidaten:
                unbekannt_in_wd.append(p.name)
                aufgeloest.append(p)
            elif len(stati) == 1:
                k = kandidaten[0] if len(kandidaten) == 1 else \
                    next(k for k in kandidaten if k.status in stati)
                aufgeloest.append(Person(p.name, k.tod, k.geburt,
                                         k.quelle if len(kandidaten) == 1
                                         else f"{len(kandidaten)} gleichnamige, alle {stati.pop()}"))
            else:
                gruende.append(f"{p.name}: mehrere gleichnamige Personen in Wikidata "
                               f"({', '.join(k.beschreibung() for k in kandidaten)})")
                aufgeloest.append(p)
        personen = aufgeloest

    if personen:
        gruende.append("Text: " + ", ".join(
            p.beschreibung() + (f" [{p.quelle}]" if p.quelle and p.quelle != "Datei" else "")
            for p in personen))
    stati = [p.status for p in personen]

    if "geschuetzt" in stati:
        return ergebnis("nein")
    if stati and all(s == "frei" for s in stati):
        if wd_geschuetzt:
            return ergebnis("pruefen")
        if not uebersetzung and _uebersetzung_vermutet(lied, personen):
            gruende.append("deutscher Text, Textdichter schrieb vermutlich englisch - "
                           "die Uebersetzung kann geschuetzt sein, Uebersetzer fehlt")
            return ergebnis("pruefen")
        if inhaber:
            gruende.append(f"Rechtevermerk '{inhaber}' - betrifft vielleicht nur Melodie/Satz")
            return ergebnis("pruefen")
        if pd_angabe:
            gruende.append("laut Angabe gemeinfrei")
        return ergebnis("ja")
    if pd_vermerk and "unklar" not in stati and text_vermerk != vermerk:
        # ausdruecklich fuer den Text ("Text: Public Domain. Musik: Verlag") - gezielt gesetzt
        gruende.append(f"laut Rechtevermerk Text gemeinfrei: '{vermerk[:70]}'")
        return ergebnis("ja")
    if pd_vermerk and "unklar" not in stati:
        # Nur der Vermerk, kein Textdichter mit Lebensdaten: in Stichproben waren solche
        # Vermerke oft falsch (ganze Ordner pauschal "Public Domain" markiert, auch Lieder von 1986).
        gruende.append(f"nur Rechtevermerk '{vermerk[:50]}', kein Textdichter bekannt - "
                       f"solche Vermerke sind oft pauschal gesetzt, bitte pruefen")
        return ergebnis("pruefen")
    if pd_angabe:
        gruende.append("laut Angabe gemeinfrei, Textdichter nicht bestaetigt")
        return ergebnis("pruefen")
    if inhaber:
        gruende.append(f"Rechteinhaber genannt: '{inhaber}' (kann auch nur die Melodie betreffen)")
        return ergebnis("nein")
    if _TRAD.search(angaben):
        gruende.append("traditionell/anonym - Uebersetzung oder Bearbeitung pruefen")
        return ergebnis("pruefen")
    if unbekannt_in_wd and len(unbekannt_in_wd) == len(personen):
        gruende.append(f"nicht in Wikidata: {', '.join(unbekannt_in_wd)} - historische Liederdichter "
                       f"sind dort fast immer verzeichnet, daher vermutlich zeitgenoessisch")
        return ergebnis("nein")
    if wd_geschuetzt and not personen:
        return ergebnis("pruefen")
    if not personen and not any(g.startswith("Lied in Wikidata") for g in gruende):
        gruende.append("keine Angaben zum Textdichter gefunden"
                       + ("" if wd is not None else " (ohne Internet-Abfrage)"))
    return ergebnis("pruefen")
