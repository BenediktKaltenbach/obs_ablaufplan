"""Fehlende Strophen-Überschriften prüfen und übernehmen: kleine Seite im Browser (nur dieser Rechner).

    .venv\\Scripts\\python.exe ueberschriften_pruefen.py       startet http://127.0.0.1:8772 und öffnet den Browser

Gezeigt werden die Lieder aus der Lied-Statistik (liederindex.json), deren erste Folie keine
Überschrift ("Vers 1", "Refrain" ...) hat, die am häufigsten gesungenen zuerst. Je Lied:
  * über jeder Folie steht die vorgeschlagene Überschrift, sie lässt sich dort ändern,
  * "Übernehmen" schreibt die Überschriften in die .sng – vorher kommt das Original nach
    sng_sicherung\\<Datum>_ueberschriften\\ (gleiche Unterordner, dazu protokoll.log),
  * "Lassen" merkt sich das Lied als erledigt, ohne etwas zu ändern,
  * "Rückgängig" holt das Original zurück, solange die Datei seither unverändert ist.
Entscheidungen stehen in ueberschriften_entscheidungen.json. Hat sich eine Datei seit dem
Vorschlag geändert, wird nichts geschrieben. Am Liedtext ändert das Werkzeug nie etwas.
Lieder mit Akkorden (#Chords zählt Zeilen, eine neue Zeile verschiebt sie) und mehrsprachige
werden nur angezeigt. Beenden: Fenster schließen und hier Strg+C.

    --bericht    nur die Vorschläge als Liste ausgeben (kein Server, schreibt nichts)
"""

from __future__ import annotations

import argparse
import datetime
import difflib
import hashlib
import html
import json
import re
import sys
import threading
import webbrowser
from functools import reduce
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from math import gcd
from pathlib import Path
from statistics import median

HIER = Path(__file__).resolve().parent.parent  # Daten (whitelist.csv, sng_sicherung ...) im Plugin-Ordner
sys.path.insert(0, str(HIER))
import sbplan  # noqa: E402
import umbruch as u  # noqa: E402
from marker_setzen import lesen  # noqa: E402
from umbruch_pruefen import SICHERUNG_BASIS, bloecke, kodieren  # noqa: E402

PORT = 8772
ENTSCHEIDUNGEN = HIER / "ueberschriften_entscheidungen.json"
LITURGIE_RE = re.compile(r"(?i)^(\d[\d.]*\s*)?ps(alm)?\.?\s*\d|glaubensbekenntnis|ni[cz][aä]e?num|\bcredo\b|"
                         r"christe,? du lamm|magnificat|vater ?unser")
# Nur Namen, die SongBeamer selbst kennt (Liste in SongBeamer.exe, geprüft am 22.12.2026) – andere
# stünden als Text auf dem Beamer. "Schluss" gehört nicht dazu, deshalb "Ending".
ERLAUBT_RE = re.compile(r"(Vers|Refrain|Pre-Chorus|Bridge|Zwischenspiel|Intro|Ending)( \d{1,2})?")
NUR_HINWEIS_RE = re.compile(r"(?i)^-{4,}$|stimmiger satz|gesungen werden|^(kanon|satz|melodie|text)\b.{0,3}:")
SATZENDE_RE = re.compile(r"[.!?;:|)][\"'»«“”’)\s]*(\(?\d\s*x\)?)?$|\d\s*x\)?$")
DEUTSCH = set("""der die das und ist nicht ich du er wir ihr uns dir mir dich mich sich ein eine einen dein deine mein
sein seine zu zum zur von mit auf für im den dem des es sind bist hat aus auch dass wie was nur so an bei o wird""".split())


# --- Folien lesen -------------------------------------------------------------------
def _norm(text: str) -> list[str]:
    text = re.sub(r"\(?\b\d\s*x\b\)?|\|:|:\|", " ", text.casefold())  # "2x", Wiederholungszeichen
    return re.findall(r"[^\W_]+", text)


def _silben(zeilen: list[str]) -> int:
    return sum(len(re.findall(r"[aeiouyäöüáéíóúőű]+", z.casefold())) for z in zeilen)


def folien(text: str) -> list[dict]:
    """Folien in der Reihenfolge von bloecke(): marker ('' = keine), zeilen (ohne Marker und Leerzeilen)."""
    aus = []
    for f in bloecke(text)[3]:  # "---" und "--" trennen in der Bibliothek gleichwertig
        z = [x.strip() for x in f if x.strip()]
        marker = z.pop(0) if z and sbplan._MARKER_RE.match(z[0]) else ""
        kern = [x for x in z if not NUR_HINWEIS_RE.search(x)]
        aus.append({"marker": marker, "zeilen": z, "worte": _norm(" ".join(kern)), "silben": _silben(kern),
                    "anfang": _norm(kern[0]) if kern else [], "ende": _norm(kern[-1]) if kern else [],
                    "letzte": kern[-1] if kern else ""})
    return aus


def fast_gleich(a: list[str], b: list[str]) -> bool:
    """Gleicher Wortlaut bis auf Tippfehler oder ein paar angehängte Wörter. Ein ausgetauschtes
    Wort ("zu den Alten" / "zu den Kranken") ist dagegen eine andere Strophe."""
    if a == b:
        return bool(a)
    if not a or not b:
        return False
    fehlt = 0
    for art, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if art == "replace":
            if difflib.SequenceMatcher(None, "".join(a[i1:i2]), "".join(b[j1:j2])).ratio() < 0.75:
                return False
        elif art != "equal":
            fehlt += max(i2 - i1, j2 - j1)
    return fehlt <= max(1, 0.12 * max(len(a), len(b)))


def _art(marker: str) -> str:
    n = sbplan.teil_norm(marker)
    return next((a for w, a in (("vers", "vers"), ("refrain", "refrain"), ("pre-refrain", "pre")) if n.startswith(w)), "fest")


# --- Vorschlag ----------------------------------------------------------------------
class _Namen:
    """Vergibt eindeutige Teilnamen.

    Steht der Refrain mehrmals ausgeschrieben im Lied, heißen die Kopien "Refrain", "Refrain 2",
    "Refrain 3". Begründung: Zwei Teile mit demselben Namen kann weder SongBeamers Strophenfolge
    noch sbplan/strophen auseinanderhalten (gefunden wird immer der erste). Die Kopien zu löschen
    und durch #VerseOrder zu ersetzen, würde Liedtext entfernen und alte Ablaufpläne ändern. Ohne
    Überschrift würde die Kopie an der Strophe davor hängen. Mit Nummern bleibt die Folge der
    Datei, wie sie ist, und strophen.aus_strophen nimmt zu jeder Strophe genau ihren Refrain mit.
    Folgt dieselbe Folie direkt noch einmal, ist sie Fortsetzung desselben Teils (zweimal gesungen).
    """

    def __init__(self, vorhanden: list[str]):
        self.benutzt = {sbplan.teil_norm(n) for n in vorhanden if n}

    def neu(self, basis: str) -> str:
        name, n = basis, 1
        while sbplan.teil_norm(name) in self.benutzt:
            n += 1
            name = f"{basis} {n}"
        self.benutzt.add(sbplan.teil_norm(name))
        return name

    def vers(self, ab: int) -> tuple[str, int]:
        while f"vers {ab}" in self.benutzt:
            ab += 1
        self.benutzt.add(f"vers {ab}")
        return f"Vers {ab}", ab


def _vorn_im_text(fs: list[dict], frei: list[int]) -> dict[int, str]:
    """Nummern oder "R:" vorn im Text ("2. Wunderbar ...") – sie bleiben im Text stehen."""
    aus, nummern = {}, []
    for i in frei:
        erste = fs[i]["zeilen"][0]
        if m := re.match(r"\(?(\d{1,2})[.)]\s*\D", erste):
            aus[i] = f"Vers {int(m.group(1))}"
            nummern.append(int(m.group(1)))
        elif re.match(r"(?i)(r|ref|refrain|kehrvers|kv|chorus)\s*[.:]+\s*\S", erste):
            aus[i] = "Refrain"
    if len(nummern) != len(set(nummern)):  # "(1)" auf jeder Folie: sagt nichts
        aus = {i: n for i, n in aus.items() if n == "Refrain"}
    return aus if list(aus.values()).count("Refrain") <= 1 else {i: n for i, n in aus.items() if n != "Refrain"}


def vorschlag(text: str) -> dict:
    """-> {"namen": je Folie die Überschrift ('' = keine/Fortsetzung), "sicher": bool, "grund": str}"""
    fs = folien(text)
    namen = [f["marker"] for f in fs]
    zweifel: list[str] = []

    def unklar(grund: str) -> None:
        if grund not in zweifel:
            zweifel.append(grund)

    inhalt = [i for i, f in enumerate(fs) if f["zeilen"] and not any(u.CREDITS_RE.search(z) for z in f["zeilen"])]
    if len(inhalt) > 1 and len(fs[inhalt[0]]["zeilen"]) == 1 and not fs[inhalt[0]]["marker"] and fs[inhalt[1]]["marker"]:
        inhalt = inhalt[1:]  # Titelfolie, danach geht es mit Überschriften los
    frei = [i for i in inhalt if not namen[i]]
    if re.search(r"(?im)^#VerseOrder=\s*\S", text.split("\n---", 1)[0]):
        unklar("das Lied hat eine Strophenfolge (#VerseOrder), neue Teile fehlen darin")
    fest_vers = any(_art(fs[i]["marker"]) == "vers" for i in inhalt if fs[i]["marker"])

    # Nur der Nachspann nach lauter beschrifteten Folien ist frei: nichts vorzuschlagen
    if not frei or (frei[0] != inhalt[0] and frei == inhalt[-len(frei):] and fs[frei[0]]["silben"] < 12):
        return {"namen": namen, "sicher": False, "grund": "nur Titel- oder Quellenfolie ohne Überschrift"}
    reg = _Namen(namen)
    for i, n in _vorn_im_text(fs, frei).items():
        if sbplan.teil_norm(n) not in reg.benutzt:
            namen[i] = reg.neu(n)
    if any(namen[i] and not fs[i]["marker"] for i in frei):
        fest_vers = fest_vers or any(_art(namen[i]) == "vers" for i in frei if namen[i])

    # Läufe: dieselbe Folie direkt hintereinander zählt als ein Teil
    laeufe: list[dict] = []
    gruppen: list[list[str]] = []
    for i in inhalt:
        g = next((k for k, w in enumerate(gruppen) if fast_gleich(w, fs[i]["worte"])), None)
        if g is None:
            g = len(gruppen)
            gruppen.append(fs[i]["worte"])
        if laeufe and not namen[i] and laeufe[-1]["g"] == g:
            laeufe[-1]["f"].append(i)
        else:
            laeufe.append({"g": g, "f": [i], "art": _art(namen[i]) if namen[i] else "", "name": namen[i]})
    offen = [x for x in laeufe if not x["name"]]

    # Folie mit demselben Text wie ein schon benannter Teil
    for x in offen:
        vorbild = next((y for y in laeufe if y["name"] and y["g"] == x["g"]), None)
        if vorbild:
            x["art"] = vorbild["art"]
    orte = {}
    for k, x in enumerate(laeufe):
        if not x["name"] and not x["art"]:
            orte.setdefault(x["g"], []).append(k)
    wieder = {g: o for g, o in orte.items() if len(o) > 1}
    einmal = [x for x in laeufe if x["g"] not in wieder and x["art"] in ("", "vers")]
    fest_ref = any(x["art"] == "refrain" for x in laeufe)

    def setze(g: int, art: str) -> None:
        for k in wieder.pop(g):
            laeufe[k]["art"] = art

    for g, o in list(wieder.items()):  # hängt immer am selben vorhandenen Teil: Fortsetzung
        davor = {sbplan.teil_norm(laeufe[k - 1]["name"]) if k and laeufe[k - 1]["name"] else "" for k in o}
        if len(davor) == 1 and "" not in davor and not davor.pop().startswith("vers"):
            setze(g, "fort")
    if wieder and (min(min(o) for o in wieder.values()) == 0) and (fest_ref or (not einmal and len(wieder) > 1)):
        setze(next(g for g, o in wieder.items() if o[0] == 0), "vers")
        unklar("eine Strophe kommt wörtlich noch einmal")
    if fest_ref:
        for g, o in list(wieder.items()):
            vor_ref = all(k + 1 < len(laeufe) and laeufe[k + 1]["art"] == "refrain" for k in o)
            setze(g, "pre" if vor_ref else "bridge")
            unklar("wiederholte Folie neben dem Refrain: Teil geraten")
    if len(wieder) > 1:
        # A immer direkt vor B: kommt B auch allein vor, ist A der Pre-Chorus, sonst sind A+B ein Refrain
        for g in list(wieder):
            if g not in wieder:
                continue
            nach = {laeufe[k + 1]["g"] if k + 1 < len(laeufe) else None for k in wieder[g]}
            h = nach.pop() if len(nach) == 1 else None
            if h in wieder and h != g:
                if len(wieder[h]) > len(wieder[g]):
                    setze(g, "pre")
                else:
                    setze(h, "fort")
                    unklar("Refrain über mehrere Folien (oder Pre-Chorus und Refrain)")
    if wieder:
        haupt = max(wieder, key=lambda g: (len(wieder[g]), -wieder[g][0]))
        for g in list(wieder):
            if g != haupt:
                unklar("mehrere wiederholte Folien: Refrain und Bridge geraten")
            setze(g, "refrain" if g == haupt else "bridge")

    # Erste Folie steckt auch am Ende der anderen: Kehrvers zum Anfang. Bewusst "Intro", nicht
    # "Refrain": er steht schon auf jeder Strophenfolie, ein Teil "Refrain" käme danach doppelt.
    erster = laeufe[0]
    if not erster["name"] and not erster["art"] and len(laeufe) > 2:
        w = fs[erster["f"][0]]["worte"]
        rest = [fs[x["f"][0]]["worte"] for x in laeufe[1:]]
        if sum(len(r) > len(w) * 1.3 and fast_gleich(w, r[-len(w):]) for r in rest) >= max(2, len(rest) - 1):
            erster["art"] = "intro"
            unklar("erste Folie ist der Kehrvers, der auf jeder Strophenfolie noch einmal steht")
        elif fest_vers and any(namen[i] == "Vers 1" for i in inhalt):
            erster["art"] = "refrain" if not fest_ref else "intro"
            unklar("Text vor Vers 1: Refrain oder Anfang?")

    # Strophen
    verse = [x for x in laeufe if not x["name"] and not x["art"]]
    alle = [fs[i] for x in verse for i in x["f"][:1]]
    muster = [fs[x["f"][0]]["silben"] for x in laeufe if x["art"] == "vers"] + [f["silben"] for f in alle]
    mitte = median(muster) if muster else 0
    hat_ref = any(x["art"] == "refrain" for x in laeufe)
    zahl_ref = 0
    for k, x in enumerate(laeufe):
        zahl_ref += x["art"] == "refrain"
        if x["name"] or x["art"]:
            continue
        s, davor = fs[x["f"][0]]["silben"], laeufe[k - 1] if k else None
        if len(x["f"]) > 1 and hat_ref and zahl_ref:
            x["art"] = "bridge"
            unklar("Bridge geraten")
        elif davor and davor["name"] and (davor["art"] == "vers" or s < 0.6 * mitte):
            x["art"] = "fort"
            unklar("Folie ohne Überschrift nach einem beschrifteten Teil: als Fortsetzung gelassen")
        elif davor and davor["name"] and davor["art"] != "vers" and fs[x["f"][0]]["worte"][:3] == fs[davor["f"][-1]]["worte"][:3]:
            x["art"] = "fort"
            unklar("Folie beginnt wie der Teil davor: als Fortsetzung gelassen")
        elif zahl_ref >= 2 and k + 1 < len(laeufe) and laeufe[k + 1]["art"] == "refrain" and davor["art"] == "refrain" \
                and abs(s - mitte) > 0.25 * mitte:
            x["art"] = "bridge"
            unklar("Bridge geraten")
    abschnitte: list[list[dict]] = []
    vorher_vers = False
    for x in laeufe:
        ist = not x["name"] and not x["art"]
        if ist:
            if not vorher_vers:
                abschnitte.append([])
            abschnitte[-1].append(x)
        vorher_vers = ist
    alle = [fs[x["f"][0]] for a in abschnitte for x in a]
    p = 1
    if alle:
        n, silben = len(alle), [f["silben"] for f in alle]
        mitte = median(silben)

        def passt(werte: list[int]) -> bool:
            m = median(werte)
            return all(abs(w - m) <= max(3, 0.15 * m) for w in werte)

        gleicher_rahmen = n > 1 and (all(fast_gleich(f["anfang"], alle[0]["anfang"]) for f in alle)
                                     or all(fast_gleich(f["ende"], alle[0]["ende"]) for f in alle))
        laengen = [len(a) for a in abschnitte]
        teiler = reduce(gcd, laengen)
        offene = [i for a in abschnitte for i, (x, y) in enumerate(zip(a, a[1:]))
                  if not SATZENDE_RE.search(fs[x["f"][-1]]["letzte"]) or fs[y["f"][0]]["zeilen"][0].lstrip("\"'„“(")[:1].islower()]
        if gleicher_rahmen and not (len(laengen) > 1 and teiler > 1):
            pass
        elif len(laengen) > 1 and teiler > 1:
            p = teiler
            unklar(f"zwischen den Refrains stehen je {teiler} Folien: als eine Strophe gewertet")
        elif not passt(silben):
            for q in (2, 3):
                if teiler % q or n // q < 2:
                    continue
                summen = [sum(silben[i:i + q]) for i in range(0, n, q)]
                if passt(summen):
                    p = q
                    unklar(f"Strophe über {q} Folien geraten")
                    break
            else:
                unklar("Folien sind verschieden lang: Strophengrenzen geraten")
        elif len(offene) * 3 > n and teiler % 2 == 0 and all(i % 2 == 0 for i in offene):
            p = 2
            unklar("Strophe über 2 Folien geraten (Satz läuft weiter)")
        if p == 1 and offene:
            unklar("eine Folie beginnt mitten im Satz")
        einige = any(fast_gleich(f["anfang"], g["anfang"]) for j, f in enumerate(alle) for g in alle[:j])
        if einige and not gleicher_rahmen and not all(abs(w - mitte) <= 0.05 * mitte for w in silben):
            unklar("nur einige Folien beginnen gleich: vielleicht ein abgewandelter Refrain")
        if any(f["worte"] and sum(w.startswith(("hallelu", "allelu")) for w in f["worte"]) >= 0.6 * len(f["worte"]) for f in alle):
            unklar("Folie fast nur aus „Halleluja“: Strophe, Refrain oder Kanon?")
        benannte = any(x["name"] for x in laeufe)
        if n == 2 and not hat_ref and not benannte:
            unklar("nur zwei Folien: zwei Strophen oder eine geteilte?")
        if n == 1 and not hat_ref and not benannte:
            unklar("keine eindeutige Strophe erkannt")
        if mitte < 26 and not gleicher_rahmen and not benannte:
            unklar("sehr kurze Folien: Strophen geraten")

    # Namen vergeben
    nummer, k = 0, 0
    basis = {"refrain": "Refrain", "pre": "Pre-Chorus", "bridge": "Bridge", "intro": "Intro", "fest": "Zwischenspiel"}
    while k < len(laeufe):
        x = laeufe[k]
        if x["name"]:
            if (v := sbplan._vers_nr(x["name"])) is not None:
                nummer = v
        elif x["art"] == "vers":
            namen[x["f"][0]], nummer = reg.vers(nummer + 1)
        elif x["art"] in basis:
            namen[x["f"][0]] = reg.neu(basis[x["art"]])
        elif not x["art"]:
            a = next(a for a in abschnitte if a[0] is x)
            je = p
            danach = next((v for y in laeufe[k + len(a):] if y["name"] and (v := sbplan._vers_nr(y["name"]))), None)
            if danach and danach > nummer:  # vor "Vers 2" passt nur noch eine Strophe
                platz = danach - nummer - 1
                if platz < -(-len(a) // je):
                    je = -(-len(a) // platz) if platz else 0
                    unklar("mehr Folien als freie Strophennummern")
            for j, y in enumerate(a):
                if je and j % je == 0:
                    namen[y["f"][0]], nummer = reg.vers(nummer + 1)
            k += len(a)
            continue
        k += 1

    # Fremdsprachige Folien in einem deutschen Lied
    anteile = [sum(w in DEUTSCH for w in fs[i]["worte"]) / max(1, len(fs[i]["worte"])) for i in inhalt]
    if max(anteile) > 0.12 and any(a < 0.05 and len(fs[i]["worte"]) > 8 for a, i in zip(anteile, inhalt)):
        unklar("vermutlich fremdsprachige Folie dabei")
    if namen == [f["marker"] for f in fs]:
        return {"namen": namen, "sicher": False, "grund": "; ".join(zweifel) or "nichts vorzuschlagen"}
    gut = "gleichmäßige Strophen" + (" mit wiederholtem Refrain" if hat_ref else "")
    return {"namen": namen, "sicher": not zweifel, "grund": "; ".join(zweifel) or gut}


# --- Datei umbauen ------------------------------------------------------------------
def _ohne_ueberschriften(text: str) -> tuple:
    nl, kopf, trenner, roh = bloecke(text)
    aus = []
    for f in roh:
        k = next((i for i, z in enumerate(f) if z.strip()), None)
        aus.append(f[:k] + f[k + 1:] if k is not None and sbplan._MARKER_RE.match(f[k].strip()) else f)
    return nl, kopf, trenner, aus


def neuer_text(text: str, namen: list[str]) -> str:
    """Überschriften einsetzen ('' = keine). Wirft ValueError, wenn etwas nicht passt."""
    nl, kopf, trenner, roh = bloecke(text)
    alt = [f["marker"] for f in folien(text)]
    if len(namen) != len(roh):
        raise ValueError("Folien passen nicht zum Vorschlag")
    namen = [" ".join(n.split()) for n in namen]
    zaehler: dict[str, list[int]] = {}
    for i, n in enumerate(namen):
        if n and n != alt[i] and not ERLAUBT_RE.fullmatch(n):
            raise ValueError(f"„{n}“ kennt SongBeamer nicht als Überschrift")
        if n:
            zaehler.setdefault(sbplan.teil_norm(n), []).append(i)
    for orte in zaehler.values():  # schon vorhandene Doppelte bleiben, neue nicht
        if len(orte) > 1 and any(namen[i] != alt[i] for i in orte):
            raise ValueError(f"„{namen[orte[-1]]}“ kommt doppelt vor – nimm eine andere Nummer")
    teile = [nl.join(kopf)]
    for t, f, a, n in zip(trenner, roh, alt, namen):
        f = list(f)
        if n != a:
            if n and not any(z.strip() for z in f):
                raise ValueError("Eine leere Folie bekommt keine Überschrift")
            if a:
                k = next(i for i, z in enumerate(f) if z.strip())
                f[k:k + 1] = [n] if n else []
            else:
                f.insert(0, n)
        teile.append(nl.join([t] + f))
    neu = nl.join(teile)
    if _ohne_ueberschriften(neu) != _ohne_ueberschriften(text):
        raise ValueError("Sicherheitsprüfung: Der Liedtext wäre nicht gleich geblieben")
    return neu


def sperre(text: str) -> str:
    """Grund, warum das Lied nur angezeigt wird, sonst ''."""
    grund = u.lied_pruefen(text)
    if grund:
        return grund
    if len(u.folien(text)[1]) != len(bloecke(text)[3]):
        return "gemischte Zeilenenden"
    return ""


# --- Lieder und Entscheidungen ------------------------------------------------------
def _pruefsumme(roh: bytes) -> str:
    return hashlib.sha1(roh).hexdigest()[:16]


def index_pfad() -> Path:
    import einstellungen
    return Path(einstellungen.lade_einstellungen().ablauf_ordner) / "Regie-Plugin" / "liederindex.json"


class Sammlung:
    def __init__(self, ordner: Path, index: Path):
        self.ordner, self.index = ordner, index
        self.lock = threading.RLock()
        self.entscheidungen = self._lesen()
        self.lieder: list[dict] = []

    @staticmethod
    def _lesen() -> dict:
        if not ENTSCHEIDUNGEN.exists():
            return {}
        try:
            return json.loads(ENTSCHEIDUNGEN.read_text(encoding="utf-8"))
        except ValueError:  # nicht still überschreiben: darin steht, was rückgängig gemacht werden kann
            ENTSCHEIDUNGEN.replace(ENTSCHEIDUNGEN.with_name(ENTSCHEIDUNGEN.stem + ".vor-defekt.json"))
            return {}

    def _speichern(self) -> None:
        tmp = ENTSCHEIDUNGEN.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.entscheidungen, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(ENTSCHEIDUNGEN)

    def _merken(self, rel: str, eintrag: dict) -> None:
        self.entscheidungen[rel] = {"zeit": datetime.datetime.now().isoformat(timespec="seconds"), **eintrag}
        self._speichern()

    def _eintrag(self, rel: str, anzahl: int) -> dict | None:
        try:
            roh = (self.ordner / rel).read_bytes()
        except OSError:
            return None
        g = lesen(roh)
        if not g:
            return None
        text, name = g[0], sbplan.anzeige(Path(rel).stem)
        fs = folien(text)
        mit_inhalt = [f for f in fs if f["zeilen"]]
        if len(mit_inhalt) < 2 or mit_inhalt[0]["marker"]:
            return None
        x = {"rel": rel, "name": name, "anzahl": anzahl, "hash": _pruefsumme(roh), "folien": fs,
             "alt": [f["marker"] for f in fs], "sperre": sperre(text), **vorschlag(text)}
        if LITURGIE_RE.search(name):
            x["gruppe"] = "liturgie"
        elif x["sperre"]:
            x["gruppe"] = "gesperrt"
        elif x["namen"] == x["alt"]:
            x["gruppe"] = "nichts"
        else:
            x["gruppe"] = "sicher" if x["sicher"] else "unsicher"
        return x

    def sammeln(self) -> None:
        dateien = json.loads(self.index.read_text(encoding="utf-8")).get("dateien", {})
        aus = []
        for d in dateien.values():
            rel = str(Path(d.get("pfad", "")))
            if not rel.casefold().endswith(".sng") or Path(rel).is_absolute() or ".." in Path(rel).parts \
                    or rel in self.entscheidungen:
                continue
            if x := self._eintrag(rel, int(d.get("anzahl", 0))):
                aus.append(x)
        aus.sort(key=lambda x: (-x["anzahl"], x["name"].casefold()))
        with self.lock:
            self.lieder = aus

    def _sichern(self, rel: str, roh: bytes) -> Path:
        """Original sichern. Liegt dort schon ein anderer Stand, kommt eine Nummer dazu."""
        basis = SICHERUNG_BASIS / f"{datetime.date.today().isoformat()}_ueberschriften" / rel
        ziel, n = basis, 1
        while ziel.exists() and ziel.read_bytes() != roh:
            n += 1
            ziel = basis.with_name(f"{basis.stem} ({n}){basis.suffix}")
        if not ziel.exists():
            ziel.parent.mkdir(parents=True, exist_ok=True)
            ziel.write_bytes(roh)
            if ziel.read_bytes() != roh:
                raise OSError("Sicherung ist nicht lesbar – nichts geändert")
        return ziel

    @staticmethod
    def _protokoll(zeile: str) -> None:
        ordner = SICHERUNG_BASIS / f"{datetime.date.today().isoformat()}_ueberschriften"
        ordner.mkdir(parents=True, exist_ok=True)
        with (ordner / "protokoll.log").open("a", encoding="utf-8") as p:
            p.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M}  {zeile}\n")

    @staticmethod
    def _schreiben(pfad: Path, daten: bytes) -> None:
        tmp = pfad.with_name(pfad.name + ".neu")
        tmp.write_bytes(daten)
        tmp.replace(pfad)

    def entscheiden(self, rel: str, aktion: str, namen: list[str], hash_: str) -> str:
        with self.lock:
            if aktion == "zurueck":
                return self._zurueck(rel)
            x = next((x for x in self.lieder if x["rel"] == rel), None)
            if x is None:
                return "Lied nicht (mehr) in der Liste"
            if aktion == "lassen":
                self._merken(rel, {"aktion": "gelassen", "anzahl": x["anzahl"]})
                self.lieder.remove(x)
                return "ok"
            if aktion != "uebernehmen":
                return "unbekannte Aktion"
            if x["sperre"] or x["gruppe"] == "liturgie":
                return "Dieses Lied wird nicht automatisch geändert"
            pfad = self.ordner / rel
            roh = pfad.read_bytes()
            if not hash_ or _pruefsumme(roh) != hash_:
                return "Datei wurde inzwischen geändert – bitte Seite neu laden"
            text, kodierung = lesen(roh)
            if kodieren(text, kodierung) != roh:
                return "Kodierung nicht eindeutig – nichts geändert"
            try:
                neu = neuer_text(text, namen)
            except ValueError as f:
                return str(f)
            if neu == text:
                return "Keine Überschrift gewählt – nimm „Lassen“, wenn das Lied so bleiben soll"
            daten = kodieren(neu, kodierung)
            ziel = self._sichern(rel, roh)
            self._schreiben(pfad, daten)
            self._merken(rel, {"aktion": "uebernommen", "anzahl": x["anzahl"], "hash_neu": _pruefsumme(daten),
                               "hash_alt": _pruefsumme(roh), "sicherung": str(ziel.relative_to(SICHERUNG_BASIS))})
            self._protokoll(f"{rel}  ({' | '.join(n or '–' for n in namen)})")
            self.lieder.remove(x)
            return "ok"

    def _zurueck(self, rel: str) -> str:
        e = self.entscheidungen.get(rel)
        if not e:
            return "Keine Entscheidung zu diesem Lied"
        if e["aktion"] == "uebernommen":
            pfad = self.ordner / rel
            if _pruefsumme(pfad.read_bytes()) != e["hash_neu"]:
                return "Datei wurde seither geändert – nicht zurückgesetzt. Das Original liegt in der Sicherung."
            original = (SICHERUNG_BASIS / e["sicherung"]).read_bytes()
            if _pruefsumme(original) != e["hash_alt"]:
                return "Die Sicherung passt nicht mehr – nicht zurückgesetzt"
            self._schreiben(pfad, original)
            self._protokoll(f"{rel}  zurückgesetzt")
        del self.entscheidungen[rel]
        self._speichern()
        if x := self._eintrag(rel, e.get("anzahl", 0)):
            self.lieder.append(x)
            self.lieder.sort(key=lambda x: (-x["anzahl"], x["name"].casefold()))
        return "ok"


# --- Seite --------------------------------------------------------------------------
def _auswahl(x: dict, i: int) -> str:
    wert = x["namen"][i]
    n = max(4, sum(1 for f in x["folien"] if f["zeilen"]))
    refs = max(3, sum(sbplan.teil_norm(a).startswith("refrain") for a in x["namen"]) + 1)
    moeglich = ["", *(f"Vers {k}" for k in range(1, n + 1)), "Refrain", *(f"Refrain {k}" for k in range(2, refs + 1)),
                "Pre-Chorus", "Pre-Chorus 2", "Pre-Chorus 3", "Bridge", "Bridge 2", "Zwischenspiel", "Intro", "Ending"]
    for w in (wert, x["alt"][i]):
        if w not in moeglich:
            moeglich.insert(1, w)
    text = {"": "– keine –" if i == 0 else "– Fortsetzung –", "Ending": "Schluss (Ending)", "Intro": "Anfang (Intro)"}
    opt = "".join(f'<option value="{html.escape(m, quote=True)}"{" selected" if m == wert else ""}>'
                  f'{html.escape(text.get(m, m))}</option>' for m in moeglich)
    return f'<select data-i="{i}" data-alt="{html.escape(x["alt"][i], quote=True)}">{opt}</select>'


def lied_html(x: dict) -> str:
    fest = bool(x["sperre"]) or x["gruppe"] == "liturgie"
    karten = []
    for i, f in enumerate(x["folien"]):
        if not f["zeilen"]:
            kopf = f'<span class="fest">{html.escape(f["marker"]) or "leere Folie"}</span>'
        elif fest:
            kopf = f'<span class="fest">{html.escape(x["namen"][i]) or "– Fortsetzung –"}</span>'
        else:
            kopf = _auswahl(x, i)
        karten.append(f'<div class="f">{kopf}<div class="t">{"<br>".join(html.escape(z) for z in f["zeilen"])}</div></div>')
    marke = {"sicher": "sicher", "unsicher": "unsicher", "gesperrt": "nicht automatisch", "nichts": "kein Vorschlag"}[x["gruppe"]]
    grund = x["sperre"] or x["grund"]
    if x["sperre"] == "Akkorde":
        grund = "Akkorde hängen an den Zeilennummern, eine neue Zeile würde sie verschieben. Bitte in SongBeamer setzen."
    knopf = "" if fest else '<button class="ja" data-a="uebernehmen">Übernehmen</button> '
    return (f'<section class="{x["gruppe"]}" data-rel="{html.escape(x["rel"], quote=True)}" data-hash="{x["hash"]}">'
            f'<h2>{html.escape(x["name"])} <small>{x["anzahl"]}× gesungen</small></h2>'
            f'<p class="pfad">{html.escape(x["rel"])}</p>'
            f'<p><b class="marke">{marke}</b> {html.escape(grund)}</p><div class="folien">{"".join(karten)}</div>'
            f'<div class="knoepfe">{knopf}<button data-a="lassen">Lassen</button> <span class="meldung"></span></div></section>')


def liste_html(s: Sammlung) -> dict:
    with s.lock:
        g = {k: [x for x in s.lieder if x["gruppe"] == k] for k in ("sicher", "unsicher", "gesperrt", "nichts", "liturgie")}
        offen = [x for x in s.lieder if x["gruppe"] in ("sicher", "unsicher")]
        fertig = sorted(s.entscheidungen.items(), key=lambda e: e[1]["zeit"], reverse=True)
    teile = ["".join(lied_html(x) for x in offen) or "<p>Alles entschieden.</p>"]
    for k, titel in (("gesperrt", "Nicht automatisch (Akkorde, mehrsprachig)"),
                     ("nichts", "Kein Vorschlag (nur Titel- oder Quellenfolie ohne Überschrift)")):
        if g[k]:
            teile.append(f'<details><summary>{titel}: {len(g[k])}</summary>{"".join(lied_html(x) for x in g[k])}</details>')
    if g["liturgie"]:
        teile.append(f'<details><summary>Psalmen/Liturgie (bleiben, wie sie sind): {len(g["liturgie"])}</summary><ul>'
                     + "".join(f'<li>{html.escape(x["name"])} ({x["anzahl"]}×)</li>' for x in g["liturgie"]) + "</ul></details>")
    zeilen = "".join(
        f'<li data-rel="{html.escape(rel, quote=True)}">{html.escape(sbplan.anzeige(Path(rel).stem))} – '
        f'{"übernommen" if e["aktion"] == "uebernommen" else "gelassen"} '
        f'<button data-a="zurueck">{"Rückgängig" if e["aktion"] == "uebernommen" else "Wieder vorlegen"}</button> '
        f'<span class="meldung"></span></li>' for rel, e in fertig)
    return {"html": "".join(teile), "fertig": zeilen, "offen": len(offen), "sicher": len(g["sicher"]), "erledigt": len(fertig)}


SEITE = """<!DOCTYPE html><html lang="de"><meta charset="utf-8"><title>Überschriften prüfen</title>
<style>
body{font-family:system-ui,sans-serif;background:#222;color:#eee;margin:0 16px 40px}
header{position:sticky;top:0;background:#222;padding:10px 0;border-bottom:1px solid #555;z-index:2}
h1{font-size:20px;margin:0 0 6px} h2{margin:4px 0 0;font-size:18px} small{color:#aaa;font-weight:normal}
.pfad{color:#888;font-size:12px;margin:2px 0} section{border-top:1px solid #444;padding:14px 0} p{margin:6px 0}
.marke{padding:1px 8px;border-radius:4px;background:#555} .sicher .marke{background:#276} .unsicher .marke{background:#a60}
.folien{display:flex;flex-wrap:wrap;gap:10px;margin:8px 0;align-items:flex-start}
.f{width:270px;background:#000;border:1px solid #444;border-radius:4px;overflow:hidden}
.t{padding:8px;font-size:13px;line-height:1.35;white-space:normal}
select,.fest{display:block;width:100%;box-sizing:border-box;font-size:14px;padding:5px;background:#333;color:#eee;border:0}
select.neu{background:#164;font-weight:bold} .fest{color:#aaa}
button{font-size:15px;padding:6px 14px;border-radius:6px;border:0;cursor:pointer;background:#555;color:#eee}
button.ja{background:#2a7;color:#fff} button:disabled{opacity:.4} .meldung{color:#f88;margin-left:8px}
progress{width:260px;vertical-align:middle} summary{cursor:pointer;font-size:17px;padding:12px 0}
li{margin:6px 0} li button{font-size:13px;padding:3px 10px}
</style>
<header><h1>Überschriften prüfen</h1><progress id="balken" value="0" max="1"></progress> <span id="stand">Lade …</span>
<button id="alle" disabled>Alle sicheren übernehmen</button> <span class="meldung" id="sammel"></span></header>
<p>Über jeder Folie steht die Überschrift, die sie bekommen soll (grün = neu). Du kannst sie ändern. „Fortsetzung“ heißt: Die Folie
gehört zum Teil davor. „Übernehmen“ schreibt das Lied (das Original kommt vorher in die Sicherung), „Lassen“ ändert nichts.</p>
<div id="liste"></div><details id="fertigbox"><summary>Schon entschieden</summary><ul id="fertig"></ul></details>
<script>
const $ = id => document.getElementById(id);
let sperre = false;
function faerben(wurzel) { for (const s of wurzel.querySelectorAll('select')) s.classList.toggle('neu', s.value !== s.dataset.alt); }
function stand(d) {
  $('stand').textContent = d.erledigt + ' entschieden, ' + d.offen + ' offen (' + d.sicher + ' sicher)';
  $('balken').max = Math.max(1, d.erledigt + d.offen); $('balken').value = d.erledigt;
  $('fertig').innerHTML = d.fertig; $('alle').disabled = !d.sicher;
}
async function laden(liste) {
  const d = await (await fetch('/lieder')).json();
  if (liste) { $('liste').innerHTML = d.html; faerben($('liste')); }
  stand(d);
}
async function senden(el, aktion) {
  const namen = [];
  for (const f of el.querySelectorAll('.f')) { const s = f.querySelector('select'); namen.push(s ? s.value : null); }
  try {
    const r = await fetch('/entscheiden', {method: 'POST', headers: {'X-Ueberschriften': '1', 'Content-Type': 'application/json'},
      body: JSON.stringify({rel: el.dataset.rel, hash: el.dataset.hash || '', aktion, namen})});
    return (await r.json()).ergebnis;
  } catch (e) { return 'Keine Verbindung – läuft das Programm noch?'; }
}
document.body.addEventListener('change', e => { if (e.target.matches('select')) faerben(e.target.parentElement); });
document.body.addEventListener('click', async e => {
  const b = e.target.closest('button[data-a]'); if (!b || sperre) return;
  const el = b.closest('[data-rel]'); sperre = true;
  const erg = await senden(el, b.dataset.a); sperre = false;
  if (erg !== 'ok') { el.querySelector('.meldung').textContent = erg; return; }
  // nach Rückgängig muss das Lied wieder in die Liste; sonst bleibt sie stehen (eigene Auswahl geht nicht verloren)
  if (b.dataset.a === 'zurueck') {
    const eigene = new Map([...document.querySelectorAll('section')].map(s => [s.dataset.rel, [...s.querySelectorAll('select')].map(x => x.value)]));
    await laden(true);
    for (const s of document.querySelectorAll('section')) { const w = eigene.get(s.dataset.rel); if (w) s.querySelectorAll('select').forEach((x, i) => x.value = w[i]); }
    faerben($('liste'));
  } else { el.remove(); laden(false); }
});
$('alle').onclick = async () => {
  const s = [...document.querySelectorAll('section.sicher')];
  if (sperre || !s.length || !confirm(s.length + ' als sicher eingestufte Lieder jetzt ändern?\\n\\nDie Originale kommen in die Sicherung. Was du in den Auswahlfeldern geändert hast, gilt.')) return;
  sperre = true; $('alle').disabled = true; let gut = 0, schlecht = 0;
  for (const el of s) {
    const erg = await senden(el, 'uebernehmen');
    if (erg === 'ok') { gut++; el.remove(); } else { schlecht++; el.querySelector('.meldung').textContent = erg; }
    $('sammel').textContent = gut + ' übernommen' + (schlecht ? ', ' + schlecht + ' nicht (Grund steht beim Lied)' : '');
  }
  sperre = false; laden(false);
};
laden(true);
</script></html>"""


def server(s: Sammlung, port: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def _senden(self, daten: bytes, typ: str) -> None:
            self.send_response(200)
            self.send_header("Content-Type", f"{typ}; charset=utf-8")
            self.send_header("Content-Length", str(len(daten)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(daten)

        def _json(self, d: dict) -> None:
            self._senden(json.dumps(d, ensure_ascii=False).encode(), "application/json")

        def _hier(self) -> bool:
            """Nur Aufrufe an diese Adresse (kein fremder Name, der auf 127.0.0.1 zeigt)."""
            p = self.server.server_address[1]
            return self.headers.get("Host") in (f"127.0.0.1:{p}", f"localhost:{p}")

        def do_GET(self):
            if not self._hier():
                self.send_error(403)
            elif self.path == "/":
                self._senden(SEITE.encode(), "text/html")
            elif self.path == "/lieder":
                self._json(liste_html(s))
            else:
                self.send_error(404)

        def do_POST(self):
            if not self._hier() or self.path != "/entscheiden" or self.headers.get("X-Ueberschriften") != "1":
                self.send_error(403)
                return
            rel = aktion = "?"
            try:
                d = json.loads(self.rfile.read(max(0, min(int(self.headers.get("Content-Length", 0)), 100_000))))
                rel, aktion = str(d["rel"]), str(d["aktion"])
                namen = list(d.get("namen") or [])
                with s.lock:
                    x = next((x for x in s.lieder if x["rel"] == rel), None)
                    if x and len(namen) == len(x["alt"]):  # Folien ohne Auswahl (leer) behalten ihren Stand
                        namen = [a if n is None else str(n) for n, a in zip(namen, x["alt"])]
                    erg = s.entscheiden(rel, aktion, [str(n) for n in namen], str(d.get("hash", "")))
            except Exception as fehler:  # noqa: BLE001
                erg = f"Fehler: {fehler}"
            print(f"{aktion}: {rel} -> {erg}")
            self._json({"ergebnis": erg})

        def log_message(self, *args):
            pass

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def bericht(s: Sammlung) -> None:
    zahl: dict[str, int] = {}
    for x in s.lieder:
        zahl[x["gruppe"]] = zahl.get(x["gruppe"], 0) + 1
        if x["gruppe"] != "liturgie":
            print(f"{x['gruppe']:9} {x['anzahl']:2}x {x['name']}: {' | '.join(n or '–' for n in x['namen'])}\n"
                  f"               {x['sperre'] or x['grund']}")
    print(f"\n{len(s.lieder)} Lieder: " + ", ".join(f"{k} {n}" for k, n in sorted(zahl.items())))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--ordner", help="Liedordner (Standard: SongBeamers Liedordner)")
    ap.add_argument("--index", help="liederindex.json (Standard: Ablauf-Ordner\\Regie-Plugin)")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--kein-browser", action="store_true")
    ap.add_argument("--bericht", action="store_true")
    a = ap.parse_args()
    ordner = Path(a.ordner) if a.ordner else Path(sbplan.sb_ordner()["songs"])
    index = Path(a.index) if a.index else index_pfad()
    if not index.is_file():
        print(f"Lied-Statistik nicht gefunden: {index}")
        return 1
    s = Sammlung(ordner, index)
    s.sammeln()
    if a.bericht:
        bericht(s)
        return 0
    srv = server(s, a.port)
    url = f"http://127.0.0.1:{a.port}/"
    print(f"Prüfseite: {url}  (Liedordner {ordner}) – beenden mit Strg+C")
    if not a.kein_browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
