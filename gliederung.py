"""Eingerueckte Details in Ablaufplaenen: Einlesen mit Einrueckungsebene und Entscheidung,
was daraus Ablaufpunkte werden.

Wunsch des Nutzers (20.12.2026): "Wenn in Ablaufplaenen eingerueckt Details sind, darf
das LLM entscheiden, ob es einen Punkt oder nur die Unterpunkte macht. Aber bei
Abendmahl immer alle Punkte."

    lese_gliederung(pfad)  -> [{"text", "ebene"}]   wie ablauf.lese_zeilen, mit Ebene
    punkte_bilden(eintraege, modell)                   Hauptpunkt + Unterpunkte -> Punkte
    als_zeilen(punkte)     -> (zeilen, details)        fuer Code, der Zeilen erwartet

Ebene 0 = Einrueckung der Hauptpunkte (die kleinste Einrueckung ausser der Ueberschrift),
1, 2, ... = jeweils tiefer eingerueckt. In Word zaehlt, wo die Zeile tatsaechlich beginnt:
Absatz-Einzug (direkt, ueber die Formatvorlage oder ueber die Nummerierung/Aufzaehlung),
Einzug der ersten Zeile, fuehrende Tabs und Leerzeichen. Werte, die weniger als
TOLERANZ auseinander liegen, gelten als gleiche Ebene.

Je Gruppe (Hauptpunkt mit eingerueckten Zeilen darunter) gibt es drei Moeglichkeiten:
    "ein_punkt"    nur der Hauptpunkt, die Unterzeilen werden Notizen (details)
    "unterpunkte"  der Hauptpunkt entfaellt, jede Unterzeile wird ein Punkt
    "beide"        Hauptpunkt und jede Unterzeile werden Punkte
Abendmahl: immer "beide" (Regel geht vor KI und Heuristik). Sonst entscheidet die
lokale KI (Ollama, eine Anfrage fuer alle Gruppen); ohne KI eine einfache Heuristik.
"""

from __future__ import annotations

import json
import logging
import re
import time
import urllib.error
import zipfile
from pathlib import Path
from xml.etree import ElementTree

import ki
from abgleich import normalisiere

log = logging.getLogger("liedfilter")

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
TAB_RASTER = 720      # Word-Standard: Tabstopp alle 1,25 cm (720 twips)
LEERZEICHEN = 60      # ungefaehre Breite eines Leerzeichens (12 pt) in twips
ZEICHEN = 240         # "leftChars" (Einzug in Zeichen) -> twips, grob
TOLERANZ = 180        # bis 0,32 cm Unterschied = gleiche Ebene
TXT_SPALTE = 180      # .txt: eine Spalte in "twips" (Tab = 4 Spalten, 2 Leerzeichen = Ebene)
AUFZAEHLUNG = 360     # von Hand getippter Spiegelstrich ("- ", "• ") zaehlt wie ein kleiner Einzug
AUFZAEHLUNG_RE = re.compile(r"^[-–—•·*▪◦o](?=\s)")

# Kopfzeile einer Ablauf-Tabelle
TABELLEN_KOPF = {"was", "wer", "wann", "wo", "wie", "zeit", "uhrzeit", "dauer", "nr", "nr.", "punkt", "ablauf", "inhalt",
                 "person", "personen", "verantwortlich", "mitwirkende", "technik", "bemerkung", "bemerkungen", "notiz", "notizen"}

ENTSCHEIDUNGEN = ("ein_punkt", "unterpunkte", "beide")


# ---------------------------------------------------------------- Einlesen

def _twips(wert: str | None) -> int | None:
    if wert is None:
        return None
    try:
        return int(float(wert))
    except ValueError:
        return None


def _einzug_lesen(ind: ElementTree.Element | None) -> dict[str, int]:
    """w:ind -> {"left", "first"} (first: + Erstzeileneinzug, - haengend). Nur gesetzte Werte."""
    erg: dict[str, int] = {}
    if ind is None:
        return erg
    links = _twips(ind.get(W + "left")) if ind.get(W + "left") is not None else _twips(ind.get(W + "start"))
    if links is None:
        zeichen = _twips(ind.get(W + "leftChars")) if ind.get(W + "leftChars") is not None \
            else _twips(ind.get(W + "startChars"))
        if zeichen is not None:
            links = zeichen * ZEICHEN // 100
    if links is not None:
        erg["left"] = links
    if ind.get(W + "hanging") is not None:
        erg["first"] = -(_twips(ind.get(W + "hanging")) or 0)
    elif ind.get(W + "firstLine") is not None:
        erg["first"] = _twips(ind.get(W + "firstLine")) or 0
    return erg


def _tabstopps(ppr: ElementTree.Element | None) -> list[int]:
    if ppr is None or ppr.find(W + "tabs") is None:
        return []
    return sorted(p for t in ppr.find(W + "tabs").findall(W + "tab")
                  if t.get(W + "val") != "clear" and (p := _twips(t.get(W + "pos"))) is not None)


def _num_pr(ppr: ElementTree.Element | None) -> tuple[str | None, int | None]:
    if ppr is None or ppr.find(W + "numPr") is None:
        return None, None
    num = ppr.find(W + "numPr")
    ni, il = num.find(W + "numId"), num.find(W + "ilvl")
    return (ni.get(W + "val") if ni is not None else None,
            _twips(il.get(W + "val")) if il is not None else None)


class _Formate:
    """Einzuege aus styles.xml und numbering.xml (Formatvorlagen-Kette, Nummerierungsebenen)."""

    def __init__(self, styles: bytes | None, numbering: bytes | None):
        self.vorlagen: dict[str, ElementTree.Element] = {}
        self.standard: str | None = None
        self.grund_ppr: ElementTree.Element | None = None
        if styles:
            wurzel = ElementTree.fromstring(styles)
            for s in wurzel.findall(W + "style"):
                if s.get(W + "type") == "paragraph" and s.get(W + "styleId"):
                    self.vorlagen[s.get(W + "styleId")] = s
                    if s.get(W + "default") in ("1", "true", "on"):
                        self.standard = s.get(W + "styleId")
            self.grund_ppr = wurzel.find(f"{W}docDefaults/{W}pPrDefault/{W}pPr")
        self.num_abstrakt: dict[str, str] = {}
        self.num_ueberschrieben: dict[tuple[str, int], ElementTree.Element] = {}
        self.abstrakt_ebenen: dict[tuple[str, int], ElementTree.Element] = {}
        if numbering:
            wurzel = ElementTree.fromstring(numbering)
            for a in wurzel.findall(W + "abstractNum"):
                for lvl in a.findall(W + "lvl"):
                    il = _twips(lvl.get(W + "ilvl"))
                    if il is not None:
                        self.abstrakt_ebenen[(a.get(W + "abstractNumId"), il)] = lvl
            for n in wurzel.findall(W + "num"):
                ab = n.find(W + "abstractNumId")
                if ab is not None:
                    self.num_abstrakt[n.get(W + "numId")] = ab.get(W + "val")
                for ov in n.findall(W + "lvlOverride"):
                    lvl = ov.find(W + "lvl")
                    il = _twips(ov.get(W + "ilvl"))
                    if lvl is not None and il is not None:
                        self.num_ueberschrieben[(n.get(W + "numId"), il)] = lvl

    def vorlagen_kette(self, style_id: str | None) -> list[ElementTree.Element]:
        """pPr der Vorlage und ihrer Basis-Vorlagen, von der Basis zur Vorlage."""
        kette, sid, gesehen = [], style_id or self.standard, set()
        while sid and sid in self.vorlagen and sid not in gesehen:
            gesehen.add(sid)
            s = self.vorlagen[sid]
            if s.find(W + "pPr") is not None:
                kette.append(s.find(W + "pPr"))
            basis = s.find(W + "basedOn")
            sid = basis.get(W + "val") if basis is not None else None
        return list(reversed(kette))

    def ebene_ppr(self, num_id: str, ilvl: int) -> ElementTree.Element | None:
        lvl = self.num_ueberschrieben.get((num_id, ilvl))
        if lvl is None and num_id in self.num_abstrakt:
            lvl = self.abstrakt_ebenen.get((self.num_abstrakt[num_id], ilvl))
        return lvl.find(W + "pPr") if lvl is not None else None

    def absatz(self, ppr: ElementTree.Element | None) -> tuple[dict[str, int], list[int], bool]:
        """-> (Einzug {"left","first"}, Tabstopps, ist Liste) fuer einen Absatz.
        Reihenfolge wie in Word: Grundeinstellung < Vorlage < Nummerierung < direkt."""
        style_id = None
        if ppr is not None and ppr.find(W + "pStyle") is not None:
            style_id = ppr.find(W + "pStyle").get(W + "val")
        kette = ([self.grund_ppr] if self.grund_ppr is not None else []) + self.vorlagen_kette(style_id)
        einzug: dict[str, int] = {}
        tabs: list[int] = []
        num_id, ilvl = None, None
        for p in kette:
            einzug.update(_einzug_lesen(p.find(W + "ind")))
            tabs += _tabstopps(p)
            n, i = _num_pr(p)
            num_id = n if n is not None else num_id
            ilvl = i if i is not None else ilvl
        n, i = _num_pr(ppr)
        num_id = n if n is not None else num_id
        ilvl = i if i is not None else ilvl
        liste = bool(num_id) and num_id != "0"
        if liste:
            lvl_ppr = self.ebene_ppr(num_id, ilvl or 0)
            lvl_einzug = _einzug_lesen(lvl_ppr.find(W + "ind")) if lvl_ppr is not None else {}
            if "left" not in lvl_einzug:  # Nummerierung ohne Einzugsangabe: Word-Standard
                lvl_einzug = {"left": 720 + 360 * (ilvl or 0), "first": -360}
            einzug.update(lvl_einzug)
        if ppr is not None:
            einzug.update(_einzug_lesen(ppr.find(W + "ind")))
            tabs += _tabstopps(ppr)
        return einzug, sorted(set(tabs)), liste


def _naechster_tab(pos: int, links: int, tabs: list[int]) -> int:
    kandidaten = [t for t in tabs if t > pos]
    if pos < links:                       # haengender Einzug: Tab springt zum linken Einzug
        kandidaten.append(links)
    raster = (pos // TAB_RASTER + 1) * TAB_RASTER
    return min(kandidaten + [raster])


def _fuehrend(text: str) -> tuple[str, str]:
    """"\t  - Text" -> ("\t  ", "- Text")"""
    rest = text.lstrip(" \t\u00a0")
    return text[:len(text) - len(rest)], rest


def _position(start: int, links: int, tabs: list[int], fuehrend: str, rest: str) -> int:
    pos = start
    for z in fuehrend:
        pos = _naechster_tab(pos, links, tabs) if z == "\t" else pos + LEERZEICHEN
    if AUFZAEHLUNG_RE.match(rest):
        pos += AUFZAEHLUNG
    return pos


class _Zeile(tuple):
    """(Text, Position in twips) - dazu .liste: echte Word-Aufzaehlung/Nummerierung."""
    liste = False


def _tabellenzeile(zellen: list[list[tuple[str, int]]]) -> list[tuple[str, int]]:
    """Eine Tabellenzeile ("Gebet" | "N. N.") = ein Punkt: "Gebet (N. N.)". Weitere Absaetze der ersten
    Zelle bleiben eigene Zeilen. Kopfzeile ("Was" | "Wer") faellt weg, Uhrzeit/Nummer vorn auch."""
    voll = [[z for z in zelle if z[0].strip()] for zelle in zellen]
    voll = [z for z in voll if z]
    if len(voll) >= 2 and all(len(z) == 1 and z[0][0].strip(" :").lower() in TABELLEN_KOPF for z in voll):
        return []
    while len(voll) >= 2 and len(voll[0]) == 1 and re.fullmatch(r"[\d\s.:,–-]+(uhr|min\.?)?", voll[0][0][0].strip(), re.I):
        voll.pop(0)
    if not voll:
        return []
    erste, rest = list(voll[0]), [" ".join(t.split()) for zelle in voll[1:] for t, _ in zelle]
    if rest and sum(len(r.split()) for r in rest) <= 12:
        erste[0] = _Zeile((f"{erste[0][0].strip()} ({', '.join(rest)})", erste[0][1]))
        return erste
    return erste + [_Zeile((r, erste[0][1])) for r in rest]  # lange Texte: lieber eigene Zeilen als verlieren


def _docx_roh(pfad: Path) -> list[tuple[str, int]]:
    """-> [(Zeile mit echten Tabs, Position in twips)], auch leere Zeilen."""
    import ordnen
    with zipfile.ZipFile(ordnen.datei_oeffnen(pfad)) as z:
        namen = set(z.namelist())
        dokument = z.read("word/document.xml")
        styles = z.read("word/styles.xml") if "word/styles.xml" in namen else None
        numbering = z.read("word/numbering.xml") if "word/numbering.xml" in namen else None
    formate = _Formate(styles, numbering)
    wurzel = ElementTree.fromstring(dokument)

    def zeilen(absatz: ElementTree.Element) -> list[tuple[str, int]]:
        erg: list[tuple[str, int]] = []
        einzug, tabs, liste = formate.absatz(absatz.find(W + "pPr"))
        links = einzug.get("left", 0)
        # Liste: der Text beginnt am linken Einzug (Nummer/Punkt steht im haengenden Teil).
        erste = links if liste else max(0, links + einzug.get("first", 0))
        teile = [""]
        for el in absatz.iter():
            if el.tag == W + "t":
                teile[-1] += el.text or ""
            elif el.tag == W + "tab":
                teile[-1] += "\t"
            elif el.tag in (W + "br", W + "cr"):
                teile.append("")
        for n, teil in enumerate(teile):
            fuehrend, rest = _fuehrend(teil)
            # Nach einem weichen Umbruch beginnt die Zeile am linken Einzug, nicht beim Erstzeileneinzug
            z = _Zeile((teil, _position(erste if n == 0 else links, links, tabs, fuehrend, rest)))
            z.liste = bool(liste)
            erg.append(z)
        return erg

    def durchgehen(el: ElementTree.Element) -> list[tuple[str, int]]:
        erg: list[tuple[str, int]] = []
        for kind in el:
            if kind.tag == W + "p":
                erg += zeilen(kind)
                for innen in kind.iter(W + "p"):  # Textfelder im Absatz
                    if innen is not kind:
                        erg += zeilen(innen)
            elif kind.tag == W + "tr":
                erg += _tabellenzeile([durchgehen(zelle) for zelle in kind.iter(W + "tc")])
            else:
                erg += durchgehen(kind)
        return erg
    return durchgehen(wurzel)


def _txt_roh(pfad: Path) -> list[tuple[str, int]]:
    import ordnen
    roh = ordnen.datei_bytes(pfad)
    try:
        text = roh.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = roh.decode("cp1252")
    erg = []
    for zeile in text.splitlines():
        fuehrend, rest = _fuehrend(zeile)
        spalte = 0
        for z in fuehrend:
            spalte = (spalte // 4 + 1) * 4 if z == "\t" else spalte + 1
        erg.append((zeile, spalte * TXT_SPALTE + (AUFZAEHLUNG if AUFZAEHLUNG_RE.match(rest) else 0)))
    return erg


def ebenen_bilden(positionen: list[int]) -> dict[int, int]:
    """Einrueckungen (twips) -> Ebene 0, 1, 2 ...: Werte, die hoechstens TOLERANZ ueber dem
    Anfang einer Gruppe liegen, gehoeren zu ihr."""
    ebene: dict[int, int] = {}
    anfang, nr = None, -1
    for p in sorted(set(positionen)):
        if anfang is None or p - anfang > TOLERANZ:
            anfang, nr = p, nr + 1
        ebene[p] = nr
    return ebene


def lese_gliederung(pfad: Path) -> list[dict]:
    """Nicht leere Zeilen wie ablauf.lese_zeilen (gleicher Text), dazu die Einrueckungsebene:
    [{"text": str, "ebene": int, "tiefe": twips ab dem kleinsten Einzug, "liste": Word-Aufzaehlung}]. Ebene 0 = Hauptpunkte (kleinste Einrueckung ohne die
    Ueberschrift = erste Zeile). Die Ueberschrift bekommt die Ebene ihrer Einrueckung,
    mindestens 0."""
    pfad = Path(pfad)
    roh = _docx_roh(pfad) if pfad.suffix.lower() == ".docx" else _txt_roh(pfad)
    listen = [bool(getattr(z, "liste", False)) for z in roh if z[0].strip()]
    zeilen = [(" ".join(t.split()), p) for t, p in roh if t.strip()]
    if not zeilen:
        return []
    ebene = ebenen_bilden([p for _, p in zeilen[1:]] or [zeilen[0][1]])

    def ueberschrift_ebene(p: int) -> int:  # Ueberschrift: naechste Ebene darunter, mindestens 0
        darunter = [w for w in ebene if w <= p]
        return ebene[max(darunter)] if darunter else 0

    links = min(ebene)
    return [{"text": t, "ebene": ebene[p] if n else ueberschrift_ebene(p), "tiefe": max(0, p - links), "liste": listen[n]}
            for n, (t, p) in enumerate(zeilen)]


# ---------------------------------------------------------------- Gruppen und Regeln

# Abendmahl: Teilwort-Treffer im normalisierten Text (ae/oe/ue, ss werden vereinheitlicht)
ABENDMAHL_WOERTER = ["abendmahl", "einsetzung", "austeilung", "agnus dei", "lamm gottes", "praefation",
                     "sanctus", "kommunion", "brotbrechen", "eucharist"]

BUCH_NUMMER_RE = re.compile(r"\b(eg|gl|fl|nl|fj|fuel|wwdl|wl|kaa|hel|ps)\s?\d", re.I)
PROGRAMM_WOERTER = ["lied", "lesung", "psalm", "gebet", "musik", "orgel", "chor", "band", "posaune",
                    "blaeser", "solo", "predigt", "ansprache", "segen", "fuerbitt",
                    "vaterunser", "vater unser", "glaubensbekenntnis", "kyrie", "gloria", "halleluja",
                    "evangelium", "epistel", "anspiel", "theater", "film", "video", "taufe", "kollekte",
                    "abkuendigung", "vorspiel", "nachspiel", "zwischenspiel", "kanon",
                    "choral", "credo", "votum", "begruessung", "instrumental"]


def _norm(text: str) -> str:
    return " " + normalisiere(text) + " "   # klein, ae/oe/ue/ss, nur Buchstaben und Ziffern


def ist_abendmahl(text: str) -> bool:
    n = _norm(text)
    return any(w in n for w in ABENDMAHL_WOERTER)


def sieht_wie_programmpunkt_aus(text: str) -> bool:
    """Heuristik: Liednummer oder Programm-Stichwort, und kein ausformulierter Satz
    (hoechstens 6 Woerter ohne Liednummer bzw. 12 mit, kein Satzzeichen am Ende)."""
    t = text.strip()
    woerter = len(t.split())
    if re.search(r"[.!?;:]$", t) and not re.search(r"\b(str|vers|v|nr)\.$", t, re.I):
        return False
    if BUCH_NUMMER_RE.search(t):
        return woerter <= 12
    n = _norm(t)
    return woerter <= 6 and any(w in n for w in PROGRAMM_WOERTER)


def gruppen_bilden(eintraege: list[dict]) -> tuple[dict | None, list[dict]]:
    """-> (Ueberschrift, [{"text", "kinder": [{"text", "ebene", "nachfahren": [...]}]}]).
    Kinder = Zeilen mit Ebene > 0 nach einem Hauptpunkt; Zeilen mit noch tieferer Ebene
    haengen am Kind davor ("nachfahren"). Eingerueckte Zeilen ohne Hauptpunkt davor
    werden eigene Hauptpunkte."""
    if not eintraege:
        return None, []
    kopf, gruppen = eintraege[0], []
    for e in eintraege[1:]:
        ebene = int(e.get("ebene", 0))
        if ebene <= 0 or not gruppen:
            gruppen.append({"text": e["text"], "kinder": []})
            continue
        kinder = gruppen[-1]["kinder"]
        if kinder and ebene > min(k["ebene"] for k in kinder):
            kinder[-1]["nachfahren"].append({"text": e["text"], "ebene": ebene})
        else:
            kinder.append({"text": e["text"], "ebene": ebene, "nachfahren": []})
    return kopf, gruppen


def _gruppe_abendmahl(g: dict) -> bool:
    return ist_abendmahl(g["text"]) or any(
        ist_abendmahl(k["text"]) or any(ist_abendmahl(n["text"]) for n in k["nachfahren"]) for k in g["kinder"])


def heuristik(g: dict) -> str:
    return "beide" if any(sieht_wie_programmpunkt_aus(k["text"]) for k in g["kinder"]) else "ein_punkt"


# ---------------------------------------------------------------- KI

ANWEISUNG = """Du hilfst bei der Technik eines evangelischen Gottesdienstes (Livestream).
Im Ablaufplan stehen unter manchen Programmpunkten eingerueckte Zeilen. Fuer jede Gruppe
(Hauptpunkt mit seinen eingerueckten Zeilen) entscheidest du, was im Ablauf-Dock daraus wird.
Ein Punkt im Dock ist ein Schritt, bei dem die Technik weiterschaltet (Kamera, Liedtext, Mikrofon).

"ein_punkt" - nur der Hauptpunkt ist ein Schritt, die eingerueckten Zeilen sind Notizen dazu.
  Notizen sind: Namen von Mitwirkenden, Bibelstellen, Strophen- und
  Versangaben, Vorspiel/Intro/Nachspiel zum selben Lied, Kehrvers/Antiphon zum selben Psalm,
  Hinweise fuer Sprecher oder Technik, ausformulierte Gebete und Texte.
"unterpunkte" - der Hauptpunkt ist nur eine Sammelueberschrift wie "Lesungen", "Musik",
  "Eingangsteil", "Liturgie" und die eingerueckten Zeilen sind die eigentlichen, verschiedenen
  Programmstuecke (z. B. eine Lesung, ein Lied, eine zweite Lesung; zwei Musikstuecke von
  verschiedenen Gruppen). Nur die Zeilen werden Schritte.
"beide" - der Hauptpunkt ist selbst ein Programmstueck UND mindestens eine eingerueckte Zeile ist
  ein ANDERES, eigenes Programmstueck mit eigener Kamera, eigenem Lied oder anderer Person
  (z. B. ein eigenes Lied oder ein Antwortgesang mit Liedtext, ein Anspiel, Musik der Band).

Beispiele:
  "Begruessung" / "Pfarrer N. N." -> ein_punkt
  "Lied EG 1" / "Orgelvorspiel" / "Strophen 1-3" -> ein_punkt
  "Psalm 23" / "Kehrvers davor und danach" -> ein_punkt
  "Predigt" / "Text: Mt 5" / "Mikrofon am Pult" -> ein_punkt
  "Lesungen" / "Altes Testament: Jes 9" / "Lied EG 37" / "Evangelium: Lk 2" -> unterpunkte
  "Musikteil" / "Band: Way Maker" / "Solo Klavier" -> unterpunkte (zwei verschiedene Stuecke)
  "Taufe" / "Tauflied EG 200" / "Taufspruch: N. N." -> beide

Pruefe bei jeder Gruppe zuerst jede eingerueckte Zeile: Notiz oder eigenes Programmstueck?
Schreibe das kurz in "begruendung" (ein Satz), dann die Entscheidung.
Antworte nur mit JSON nach dem vorgegebenen Schema, ein Eintrag je Gruppe, gleiche Nummern."""

SCHEMA = {
    "type": "object",
    "properties": {
        "gruppen": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "nr": {"type": "integer"},
                    "begruendung": {"type": "string"},   # vor der Entscheidung: kurz nachdenken lassen
                    "entscheidung": {"type": "string", "enum": list(ENTSCHEIDUNGEN)},
                },
                "required": ["nr", "entscheidung"],
            },
        }
    },
    "required": ["gruppen"],
}


def _gruppen_text(ueberschrift: str, gruppen: list[dict]) -> str:
    teile = [f"Ueberschrift des Ablaufs: {ueberschrift}", ""]
    for nr, g in enumerate(gruppen, 1):
        teile.append(f"Gruppe {nr}: {g['text']}")
        for k in g["kinder"]:
            teile.append(f"    - {k['text']}")
            teile += [f"    {'    ' * (n['ebene'] - k['ebene'])}- {n['text']}" for n in k["nachfahren"]]
        teile.append("")
    return "\n".join(teile)


def ki_entscheiden(ueberschrift: str, gruppen: list[dict], modell: str, adresse: str = ki.ADRESSE,
                   timeout: float = 120) -> dict[int, str]:
    """Eine Anfrage fuer alle Gruppen -> {Index der Gruppe: Entscheidung}. Fehlende oder
    ungueltige Eintraege fehlen im Ergebnis. Wirft eine Ausnahme, wenn Ollama nicht
    antwortet oder kein JSON liefert."""
    antwort = ki._anfrage("/api/chat", {
        "model": modell,
        "messages": [{"role": "system", "content": ANWEISUNG},
                     {"role": "user", "content": _gruppen_text(ueberschrift, gruppen)}],
        "format": SCHEMA,
        "stream": False,
        "think": False,
        "keep_alive": 0,                      # danach sofort entladen (Speicher fuer OBS)
        "options": {"temperature": 0, "num_ctx": 8192},
    }, timeout, adresse)
    daten = json.loads(antwort["message"]["content"])
    erg: dict[int, str] = {}
    for e in daten.get("gruppen", []) if isinstance(daten, dict) else []:
        if not isinstance(e, dict):
            continue
        try:
            nr = int(e.get("nr"))
        except (TypeError, ValueError):
            continue
        if 1 <= nr <= len(gruppen) and e.get("entscheidung") in ENTSCHEIDUNGEN:
            erg[nr - 1] = e["entscheidung"]
    return erg


# ---------------------------------------------------------------- Punkte bilden

def _punkt(text: str, quelle: str, grund: str, ebene: int = 0, details: list[str] | None = None,
           unterpunkte: list[str] | None = None, gruppe: str = "", entscheidung: str = "") -> dict:
    return {"text": text, "unterpunkte": list(unterpunkte or []), "details": list(details or []),
            "quelle": quelle, "grund": grund, "ebene": ebene, "gruppe": gruppe, "entscheidung": entscheidung}


def punkte_bilden(eintraege: list[dict], modell: str | None = None, adresse: str = ki.ADRESSE,
                  timeout: float = 120, info: dict | None = None) -> list[dict]:
    """Aus lese_gliederung() die Ablaufpunkte machen. Erster Eintrag = Ueberschrift, bleibt
    unveraendert vorn. Je Punkt:
        text         Text des Punkts
        unterpunkte  Hauptpunkt, dessen eingerueckte Zeilen als eigene Punkte folgen: deren Texte
        details      Notizen (eingerueckte Zeilen, die keine eigenen Punkte sind)
        quelle       "regel" (keine Unterzeilen, Abendmahl, Heuristik) oder "ki"
        grund        "ueberschrift" | "ohne_unterzeilen" | "abendmahl" | "heuristik" | "ki"
        ebene        0 = Hauptpunkt, 1 = aus einer eingerueckten Zeile
        gruppe       bei Punkten aus eingerueckten Zeilen: Text des Hauptpunkts
        entscheidung "ein_punkt" | "unterpunkte" | "beide" ("" ohne Unterzeilen)
    info (optional) wird gefuellt: {"ki": bool, "fehler": str|None, "dauer_s": float,
    "gruppen": [(Hauptpunkt, Entscheidung, Grund)]}."""
    info = info if info is not None else {}
    info.update({"ki": False, "fehler": None, "dauer_s": 0.0, "gruppen": []})
    kopf, gruppen = gruppen_bilden(eintraege)
    if kopf is None:
        return []

    entscheidung: dict[int, tuple[str, str]] = {}
    offen = []
    for i, g in enumerate(gruppen):
        if not g["kinder"]:
            continue
        if _gruppe_abendmahl(g):
            entscheidung[i] = ("beide", "abendmahl")
        else:
            offen.append(i)

    ki_antwort: dict[int, str] = {}
    if offen and modell:
        start = time.monotonic()
        try:
            antwort = ki_entscheiden(kopf["text"], [gruppen[i] for i in offen], modell, adresse, timeout)
            ki_antwort = {offen[j]: e for j, e in antwort.items()}
            info["ki"] = bool(ki_antwort)
            if len(ki_antwort) < len(offen):
                info["fehler"] = f"KI-Antwort unvollstaendig ({len(ki_antwort)} von {len(offen)})"
        except (OSError, ValueError, KeyError, TypeError, urllib.error.URLError) as fehler:
            info["fehler"] = f"{type(fehler).__name__}: {fehler}"
        info["dauer_s"] = round(time.monotonic() - start, 1)
        if info["fehler"]:
            log.warning("Gliederung: KI %s - Heuristik fuer den Rest", info["fehler"])
    for i in offen:
        entscheidung[i] = (ki_antwort[i], "ki") if i in ki_antwort else (heuristik(gruppen[i]), "heuristik")

    punkte = [_punkt(kopf["text"], "regel", "ueberschrift")]
    for i, g in enumerate(gruppen):
        if not g["kinder"]:
            punkte.append(_punkt(g["text"], "regel", "ohne_unterzeilen"))
            continue
        art, grund = entscheidung[i]
        quelle = "ki" if grund == "ki" else "regel"
        info["gruppen"].append((g["text"], art, grund))
        if art == "ein_punkt":
            details = []
            for k in g["kinder"]:
                details.append(k["text"])
                details += [n["text"] for n in k["nachfahren"]]
            punkte.append(_punkt(g["text"], quelle, grund, details=details, entscheidung=art))
            continue
        if grund == "abendmahl":
            # "bei Abendmahl immer alle Punkte": auch tiefer eingerueckte Zeilen werden Punkte
            kinder = []
            for k in g["kinder"]:
                kinder.append((k["text"], []))
                kinder += [(n["text"], []) for n in k["nachfahren"]]
        else:
            kinder = [(k["text"], [n["text"] for n in k["nachfahren"]]) for k in g["kinder"]]
        if art == "beide":
            punkte.append(_punkt(g["text"], quelle, grund, unterpunkte=[t for t, _ in kinder], entscheidung=art))
        for text, details in kinder:
            punkte.append(_punkt(text, quelle, grund, ebene=1, details=details, gruppe=g["text"],
                                 entscheidung=art))
    return punkte


def als_zeilen(punkte: list[dict]) -> tuple[list[str], dict[int, list[str]]]:
    """-> (Texte der Punkte in Reihenfolge, {Index: Notizen}) - fuer Code, der wie
    ablauf.lese_zeilen eine Zeilenliste erwartet. Nur Punkte mit Notizen stehen in der Map."""
    return [p["text"] for p in punkte], {i: list(p["details"]) for i, p in enumerate(punkte) if p["details"]}
