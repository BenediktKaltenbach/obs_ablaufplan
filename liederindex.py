"""Lied-Statistik aus alten Ablaeufen: welche Lieddatei wurde wie oft benutzt?

Quellen (nur lesend):
- alte SongBeamer-Ablaufplaene (.col): jede Lieddatei darin zaehlt einmal je Plan,
- alte Gottesdienst-Ablaeufe (.docx/.txt) mit demselben Datum wie ein Plan: die Zeile
  "Wochenlied: Großer Gott" wird dem Lied im Plan zugeordnet (sbplan.suche_im_plan).
  So lernt der Index, welche Datei bei mehreren aehnlichen gemeint war.

Ergebnis (``liederindex.json``, im gemeinsamen Ordner, damit auch der Starter des Pfarrers es hat):
    {"version": 1, "erstellt": "...", "plaene": n, "ablaeufe": m,
     "dateien": {"<rel. pfad klein>": {"pfad": "<rel. pfad>", "anzahl": n, "zuletzt": "JJJJ-MM-TT"}},
     "zuordnung": {"<schluessel der Ablaufzeile>": {"<rel. pfad klein>": n}}}
Pfade sind relativ zum Liedordner (Songs), damit sie auf jedem Rechner passen.

Dazu: Kandidaten fuer eine Ablaufzeile ordnen, gleiche Dateien (gleicher Text in mehreren
Ordnern) zusammenfassen, Vorschau der ersten Strophen, Psalmen im Wechsel-Format erkennen.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import logging
import os
import re
from pathlib import Path

import sbplan

log = logging.getLogger("liedfilter")

INDEX_NAME = "liederindex.json"
# Plaene mit mehr Eintraegen sind Liederbuecher (z. B. "Evangelisches Gesangbuch.col"), keine Gottesdienste
MAX_EINTRAEGE = 80
MAX_DATEIEN = 5000

_DATUM_RES = [
    (re.compile(r"(?<!\d)(\d{2})(\d{2})(\d{2})(?!\d)"), "jmt"),               # 261220
    (re.compile(r"(?<!\d)(20\d{2})[-_.](\d{1,2})[-_.](\d{1,2})(?!\d)"), "Jmt"),  # 2026-12-20
    (re.compile(r"(?<!\d)(\d{1,2})\.(\d{1,2})\.(20\d{2}|\d{2})(?!\d)"), "tmJ"),  # 20.12.2026
]


def datum_aus_name(name: str) -> str | None:
    """Datum aus einem Dateinamen ("261220 Gottesdienst.docx", "2026-12-20.col") als JJJJ-MM-TT."""
    for rx, art in _DATUM_RES:
        for m in rx.finditer(name):
            a, b, c = m.groups()
            if art == "jmt":
                j, mo, t = 2000 + int(a), int(b), int(c)
                # "291224" ist meist 29.12.24 (TTMMJJ), nicht 2029: ein Datum weit in der Zukunft
                # als TTMMJJ lesen, wenn das passt
                try:
                    zukunft = datetime.date(j, mo, t) > datetime.date.today() + datetime.timedelta(days=400)
                except ValueError:
                    zukunft = True
                if zukunft:
                    try:
                        return datetime.date(2000 + int(c), int(b), int(a)).isoformat()
                    except ValueError:
                        pass
            elif art == "Jmt":
                j, mo, t = int(a), int(b), int(c)
            else:
                t, mo, j = int(a), int(b), int(c) if len(c) == 4 else 2000 + int(c)
            try:
                return datetime.date(j, mo, t).isoformat()
            except ValueError:
                continue
    return None


def _titel_norm(text: str) -> str:
    return sbplan._titel_norm(text)


def schluessel(text: str) -> str | None:
    """Schluessel einer Ablaufzeile fuer die Zuordnung: "eg 331", "psalm 24" oder der Titel."""
    bn = sbplan.buch_nummer_aus_text(text)
    if bn:
        return f"{bn[0].lower()} {bn[1]}"
    ps = re.search(r"\bps(?:alm)?\.?\s*(\d{1,3})\b", text or "", re.I)
    if ps:
        return f"psalm {int(ps.group(1))}"
    t = _titel_norm(sbplan._titel_aus_zeile(text or ""))
    return t if len(t) >= 4 else None


def relativ(pfad, songs: Path | None) -> str | None:
    """Pfad relativ zum Liedordner (mit /), None ausserhalb."""
    if not pfad or songs is None:
        return None
    try:
        r = os.path.relpath(os.path.normpath(str(pfad)), os.path.normpath(str(songs)))
    except ValueError:  # anderes Laufwerk
        return None
    if r.startswith(".."):
        return None
    return r.replace("\\", "/")


# --- Lieddatei: Text, Wechsel-Format, Vorschau ---------------------------------------
_text_cache: dict[str, tuple[tuple, dict]] = {}


def _lied_text(pfad) -> dict:
    """{"bloecke": [[zeile, ...], ...], "wechsel": bool, "hash": str} - zwischengespeichert."""
    p = Path(pfad)
    st = p.stat()
    k = os.path.normcase(str(p))
    hit = _text_cache.get(k)
    if hit and hit[0] == (st.st_mtime_ns, st.st_size):
        return hit[1]
    text = sbplan._dekodieren(p.read_bytes())
    zeilen = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    # Kopf (#Title=...) bis zum ersten ---
    while zeilen and zeilen[0].startswith("#"):
        zeilen.pop(0)
    bloecke: list[list[str]] = [[]]
    for z in zeilen:
        if z.strip() in ("---", "--"):
            if bloecke[-1]:
                bloecke.append([])
            continue
        bloecke[-1].append(z.rstrip())
    bloecke = [b for b in bloecke if any(x.strip() for x in b)]
    alle = "\n".join("\n".join(b) for b in bloecke)
    info = {"bloecke": bloecke,
            "wechsel": bool(re.search(r"^##2 ", alle, re.M)) and bool(re.search(r"^##1 ", alle, re.M)),
            "hash": hashlib.sha1(re.sub(r"\s+", " ", alle).strip().casefold().encode()).hexdigest()}
    _text_cache[k] = ((st.st_mtime_ns, st.st_size), info)
    return info


_MARKER_RE = re.compile(r"^(vers|verse|strophe|refrain|chorus|bridge|intro|outro|ende|pre-?chorus|zwischenspiel|teil|misc|"
                        r"unbekannt|unbenannt|coda|interlude|pre-?bridge)\b[\s\d.a-z]*$", re.I)


def ist_wechsel(pfad) -> bool:
    """Psalm im Wechsel-Format: Zeilen mit ##2 (Pfarrer) und ##1 (Gemeinde)."""
    try:
        return _lied_text(pfad)["wechsel"]
    except (OSError, ValueError):
        return False


def vorschau(pfad, strophen: int = 2, zeilen: int = 6) -> list[str]:
    """Die ersten Strophen (Teile) einer .sng als kurze Texte (ohne Marker, ohne ##-Kennung)."""
    try:
        info = _lied_text(pfad)
    except (OSError, ValueError):
        return []
    aus: list[str] = []
    for b in info["bloecke"]:
        z = [x for x in b if x.strip()]
        if z and _MARKER_RE.match(z[0].strip()):
            z = z[1:]
        z = [re.sub(r"^##\d\s?", "", x).strip() for x in z]
        z = [x for x in z if x]
        if not z:
            continue
        kurz = z[:zeilen]
        aus.append("\n".join(kurz) + (" …" if len(z) > zeilen else ""))
        if len(aus) >= strophen:
            break
    return aus


def gleiche_zusammenfassen(dateien: list[str]) -> list[list[str]]:
    """Dateien mit gleichem Text (Kopien in mehreren Ordnern) zu Gruppen; Reihenfolge bleibt."""
    gruppen: dict[str, list[str]] = {}
    for d in dateien:
        try:
            h = _lied_text(d)["hash"]
        except (OSError, ValueError):
            h = "?" + d
        gruppen.setdefault(h, []).append(d)
    return list(gruppen.values())


# --- Index bauen ------------------------------------------------------------------------
def _dateien(ordner: list[Path], muster: tuple[str, ...], ausser: list[Path] = ()) -> list[Path]:
    aus, gesehen = [], set()
    ausser_k = [os.path.normcase(str(Path(a).resolve())) for a in ausser if a]
    for o in ordner:
        if not o or not Path(o).is_dir():
            continue
        for wurzel, unter, namen in os.walk(o):
            w = os.path.normcase(str(Path(wurzel).resolve()))
            if any(w == a or w.startswith(a + os.sep) for a in ausser_k):
                unter[:] = []
                continue
            unter[:] = [u for u in unter if not u.startswith(".")]
            for n in namen:
                if n.lower().endswith(muster) and not n.startswith("~$"):
                    p = Path(wurzel) / n
                    k = os.path.normcase(str(p))
                    if k not in gesehen:
                        gesehen.add(k)
                        aus.append(p)
                        if len(aus) >= MAX_DATEIEN:
                            return aus
    return aus


def plan_dateien(plan_ordner: list[Path], songs: Path | None) -> list[Path]:
    """Alte Plaene (.col). Der Liedordner selbst wird nicht durchsucht (dort liegen Liederbuch-.col
    in Unterordnern) - ausser seiner obersten Ebene, wenn er zugleich ein Planordner ist: Auf dem
    Kirchenrechner liegen die Plaene ("261220.col") direkt im SongBeamer-Ordner = Liedordner."""
    aus = _dateien(plan_ordner, (".col",), ausser=[songs] if songs else [])
    if songs and Path(songs).is_dir():
        s = os.path.normcase(str(Path(songs).resolve()))
        if any(o and os.path.normcase(str(Path(o).resolve())) == s for o in plan_ordner):
            gesehen = {os.path.normcase(str(x)) for x in aus}
            aus += [x for x in sorted(Path(songs).glob("*.col"))
                    if x.is_file() and os.path.normcase(str(x)) not in gesehen]
    return aus


UMZUG_NAME = "lieder_umzug.json"  # von baeume.py: verschobene Kopie -> behaltene Fassung


def umzug_lesen(pfad: Path) -> dict[str, str]:
    try:
        d = json.loads(Path(pfad).read_text(encoding="utf-8"))
        return {str(k).casefold(): str(v) for k, v in d.items()} if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def bauen(ablauf_ordner: list[Path], plan_ordner: list[Path], songs: Path | None,
          lese_zeilen, ist_lied, datum_aus_text=None, umzug: dict[str, str] | None = None) -> dict:
    """Index aus alten Plaenen (.col) und Ablaeufen (.docx/.txt) bauen.
    lese_zeilen(pfad) -> Zeilen; ist_lied(zeile) -> bool; datum_aus_text(zeilen) -> JJJJ-MM-TT.
    umzug: alter Pfad (klein) -> neuer Pfad; alte Plaene zaehlen dann fuer die behaltene Fassung."""
    umzug = umzug or {}

    def rel(pfad) -> str | None:  # relativ zum Liedordner, mit Umzuegen
        r = relativ(pfad, songs)
        return umzug.get(r.casefold(), r) if r else r

    def mit_umzug(items: list[dict]) -> list[dict]:
        """Eintraege, deren Datei verschoben wurde (datei leer), zeigen auf die behaltene Fassung."""
        for e in items:
            if e.get("typ") == "lied" and not e.get("datei") and e.get("datei_roh") and songs is not None:
                neu = umzug.get(str(e["datei_roh"]).replace("\\", "/").casefold())
                if neu:
                    e["datei"] = str(Path(songs) / neu)
        return items

    dateien: dict[str, dict] = {}
    zuordnung: dict[str, dict[str, int]] = {}
    plaene_am: dict[str, list[list[dict]]] = {}
    n_plaene = n_ablaeufe = 0
    for col in plan_dateien(plan_ordner, songs):
        try:
            items = mit_umzug(sbplan.lese_col(col))
        except Exception as fehler:  # kaputte/fremde .col ueberspringen
            log.debug("Plan %s nicht lesbar: %s", col, fehler)
            continue
        if len(items) > MAX_EINTRAEGE:
            continue
        lieder = [e for e in items if e.get("typ") == "lied" and e.get("datei")]
        if not lieder:
            continue
        n_plaene += 1
        datum = datum_aus_name(col.name) or datetime.date.fromtimestamp(col.stat().st_mtime).isoformat()
        for e in lieder:
            r = rel(e["datei"])
            if not r:
                continue
            d = dateien.setdefault(r.casefold(), {"pfad": r, "anzahl": 0, "zuletzt": ""})
            d["anzahl"] += 1
            d["zuletzt"] = max(d["zuletzt"], datum)
            # auch die Beschriftung im Plan ("EG 331 Großer Gott") ordnet zu
            k = schluessel(e.get("caption_anzeige") or "")
            if k:
                z = zuordnung.setdefault(k, {})
                z[r.casefold()] = z.get(r.casefold(), 0) + 1
        plaene_am.setdefault(datum, []).append(lieder)
    for ab in _dateien(ablauf_ordner, (".docx", ".txt")):
        datum = datum_aus_name(ab.name)
        try:
            zeilen = lese_zeilen(ab)
        except Exception:
            continue
        if not datum and datum_aus_text:
            datum = datum_aus_text(zeilen[:3]) or datum_aus_text(zeilen)
        if not datum or datum not in plaene_am:
            continue
        n_ablaeufe += 1
        for lieder in plaene_am[datum]:
            frei = list(lieder)
            for z in zeilen[1:]:
                if not ist_lied(z):
                    continue
                k = schluessel(z)
                e = sbplan.suche_im_plan(frei, None, z) if k else None
                if e is None:
                    continue
                frei.remove(e)
                r = rel(e["datei"])
                if r:
                    zz = zuordnung.setdefault(k, {})
                    # der Ablauf selbst zaehlt doppelt: er sagt, was mit der Zeile gemeint war
                    zz[r.casefold()] = zz.get(r.casefold(), 0) + 2
    return {"version": 1, "erstellt": datetime.datetime.now().isoformat(timespec="seconds"),
            "plaene": n_plaene, "ablaeufe": n_ablaeufe, "dateien": dateien, "zuordnung": zuordnung}


def lesen(pfad: Path) -> dict | None:
    try:
        d = json.loads(Path(pfad).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) and d.get("version") == 1 else None


def schreiben(pfad: Path, index: dict) -> None:
    pfad = Path(pfad)
    pfad.parent.mkdir(parents=True, exist_ok=True)
    neu = pfad.with_suffix(".tmp")
    neu.write_text(json.dumps(index, ensure_ascii=False, indent=0), encoding="utf-8")
    neu.replace(pfad)


# --- Kandidaten fuer eine Ablaufzeile ----------------------------------------------------
def kandidaten(text: str, dateien: list[str], index: dict | None, songs: Path | None) -> list[dict]:
    """Moegliche Lieddateien fuer eine Ablaufzeile, beste zuerst. Gleiche Texte in mehreren Ordnern
    zaehlen als eine Moeglichkeit (die meistbenutzte Kopie vertritt sie).
    Je Eintrag: datei, name, ordner, anzahl (Plaene), passend (so in Ablaeufen gemeint), wechsel, punkte."""
    index = index or {}
    k = schluessel(text)
    zu = (index.get("zuordnung") or {}).get(k, {}) if k else {}
    stat = index.get("dateien") or {}
    psalm = bool(re.search(r"\bps(?:alm)?\.?\s*\d", text or "", re.I))

    def werte(d: str) -> dict:
        r = (relativ(d, songs) or "").casefold()
        anzahl = int(stat.get(r, {}).get("anzahl", 0)) if r else 0
        passend = int(zu.get(r, 0)) if r else 0
        return {"anzahl": anzahl, "passend": passend}

    aus = []
    for gruppe in gleiche_zusammenfassen(list(dict.fromkeys(dateien))):
        w = [(d, werte(d)) for d in gruppe]
        anzahl = sum(x["anzahl"] for _, x in w)
        passend = sum(x["passend"] for _, x in w)
        d = max(w, key=lambda t: (t[1]["passend"], t[1]["anzahl"], -len(t[0])))[0]
        wechsel = ist_wechsel(d)
        punkte = 3 * passend + anzahl + (100 if psalm and wechsel else 0)
        p = Path(d)
        aus.append({"datei": d, "name": sbplan.anzeige(p.stem), "ordner": sbplan.anzeige(p.parent.name),
                    "anzahl": anzahl, "passend": passend, "wechsel": wechsel, "punkte": punkte,
                    "kopien": len(gruppe)})
    aus.sort(key=lambda x: (-x["punkte"], x["name"].casefold()))
    if psalm and any(x["wechsel"] for x in aus):  # Psalm: nur das Wechsel-Format (Pfarrer ##2 / Gemeinde ##1)
        aus = [x for x in aus if x["wechsel"]]
    return aus


def sicher(kand: list[dict]) -> bool:
    """Ist der erste Kandidat klar genug, um ohne Frage genommen zu werden?"""
    if not kand:
        return False
    if len(kand) == 1:
        return True
    a, b = kand[0]["punkte"], kand[1]["punkte"]
    if kand[0]["wechsel"] and not kand[1]["wechsel"] and a >= 100:
        return True  # Psalm: nur eine Datei im Wechsel-Format
    return a >= 3 and a >= 3 * max(b, 1)
