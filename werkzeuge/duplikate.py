"""Doppelte Lieder (.sng) in SongBeamers Liedordner finden und entscheiden, welches bleibt.

Ein Paar gilt nur als doppelt, wenn BEIDES sehr nah beieinander ist:
  * der Name (Dateiname ohne Nummern-Vorsatz wie "089 - ", ohne "_Tonart", Umlaute repariert)
  * der Liedtext (ohne Ueberschriften, ss/ß gleich behandelt)

Welches bleibt, entscheidet eine Punktzahl (Gruende stehen im Bericht):
  alte Rechtschreibung (daß, läßt ...) und kaputte Umlaute zaehlen stark dagegen;
  Teil-Ueberschriften, Angaben im Kopf (Autor, CCLI ...), Nutzung in Ablaufplaenen (.col),
  eine Freigabe in der Whitelist und ein neueres Aenderungsdatum zaehlen dafuer.

    .venv\\Scripts\\python.exe duplikate.py                 Probe: schreibt nur den Bericht
    .venv\\Scripts\\python.exe duplikate.py --verschieben   verschiebt die schlechteren Kopien

Verschieben heisst: raus aus dem Liedordner nach sng_sicherung\\<Datum>_duplikate\\ (gleiche
Unterordner, dazu protokoll.log). Geloescht wird nichts; zurueck durch Zurueckkopieren.
Das Werkzeug traegt nie selbst "ja" in die Whitelist ein: Hatte eine verschobene Kopie eine
Freigabe und die behaltene nicht, steht das im Bericht.
"""

from __future__ import annotations

import argparse
import csv
import datetime
import difflib
import re
import shutil
import sys
from collections import defaultdict
from pathlib import Path

HIER = Path(__file__).resolve().parent.parent  # Daten (whitelist.csv, sng_sicherung ...) im Plugin-Ordner
sys.path.insert(0, str(HIER))
import sbplan  # noqa: E402
from marker_setzen import AUSLASSEN, lesen  # noqa: E402

NAME_MIN = 0.90      # Aehnlichkeit der Namen
TEXT_MIN = 0.90      # ab hier im Bericht ("bitte selbst ansehen")
TEXT_SICHER = 0.95   # ab hier wird verschoben
SCHUTZ = ("bergschul",)  # Varianten mit diesen Wortteilen im Pfad bleiben immer (Nutzer, 21.12.2026)
FRISCH_TAGE = 60     # Kopien aus Ablaeufen der letzten Tage bleiben (sonst fehlt dort das Lied)
MOJIBAKE_RE = re.compile(r"[³õ÷¯±▒░]|Ã[¤¶¼„–œŸ]")
VORSATZ_RE = re.compile(r"^\s*(?:[a-z]{1,4}[- ]?)?\d{1,4}\s*[-–.]\s+", re.IGNORECASE)
ZUSATZ_RE = re.compile(r"[ _]*(?:-\s*)?(?:tonart|streaming_pc|kopie|copy|neu|alt|\(\d\))\s*$", re.IGNORECASE)


def name_norm(stem: str) -> str:
    t = VORSATZ_RE.sub("", sbplan.anzeige(stem))
    for _ in range(2):
        t = ZUSATZ_RE.sub("", t)
    return sbplan._titel_norm(t)


def zahlen_passen(a: str, b: str) -> bool:
    """Psalm 85.2 / 85.3 sind verschiedene Lieder. Erlaubt ist nur eine angehaengte Kopie-Nummer
    ("König" / "König-2", "Herrn" / "Herrn1")."""
    za, zb = re.findall(r"\d+", a), re.findall(r"\d+", b)
    if za == zb:
        return True
    kurz, lang = sorted((za, zb), key=len)
    return len(lang) == len(kurz) + 1 and lang[:len(kurz)] == kurz and re.search(r"\d+\s*$", a if lang is za else b) is not None


def text_woerter(text: str) -> list[str]:
    zeilen = text.replace("\x0b", "\n").splitlines()
    trenner = next((i for i, z in enumerate(zeilen) if z.rstrip() in ("---", "--")), len(zeilen))
    rumpf = [z for z in zeilen[trenner:] if z.rstrip() not in ("---", "--")
             and not sbplan._MARKER_RE.match(z.strip()) and not z.startswith("#")]
    return sbplan._titel_norm(" ".join(rumpf)).split()


class Lied:
    def __init__(self, pfad: Path, rel: Path, text: str, kodierung: str):
        self.pfad, self.rel, self.kodierung = pfad, rel, kodierung
        self.name = name_norm(pfad.stem)
        self.roh_name = sbplan._titel_norm(VORSATZ_RE.sub("", sbplan.anzeige(pfad.stem)))
        self.woerter = text_woerter(text)
        kopf = text.split("\n---", 1)[0]
        felder = {k.casefold(): v.strip() for k, v in re.findall(r"(?m)^#(\w+)=(.+?)\s*$", kopf) if v.strip()}
        self.kopf = set(felder)
        self.buch = sbplan._titel_norm(felder.get("songbook", ""))
        self.alt = len(sbplan.ALT_SS.findall(text.split("\n---", 1)[-1]))
        self.mojibake = len(MOJIBAKE_RE.findall(text)) + 3 * len(MOJIBAKE_RE.findall(pfad.stem))
        self.marker = sum(1 for z in text.splitlines() if sbplan._MARKER_RE.match(z.strip()))
        self.mtime = pfad.stat().st_mtime
        self.plaene: list[str] = []
        self.erlaubt = ""

    def punkte(self) -> tuple[float, list[str]]:
        p, warum = 0.0, []
        if self.alt:
            p -= 10 + self.alt; warum.append(f"alte Rechtschreibung ×{self.alt}")
        if self.mojibake:
            p -= 10 + min(self.mojibake, 20); warum.append("kaputte Umlaute")
        if self.kodierung == "cp1252":
            p -= 1; warum.append("alte Kodierung")
        if self.marker:
            p += 3; warum.append(f"{self.marker} Überschriften")
        meta = self.kopf & {"author", "melody", "(c)", "ccli", "songbook", "translation", "copyright"}
        if meta:
            p += len(meta); warum.append("Angaben: " + ", ".join(sorted(meta)))
        if self.plaene:
            p += 2 + min(len(self.plaene), 5); warum.append(f"in {len(self.plaene)} Abläufen (zuletzt {max(self.plaene)})")
        if self.rel.parts[:2] == ("Songs", "Songs"):
            p -= 2; warum.append("alter Doppelbaum Songs\\Songs")
        if self.erlaubt == "ja":
            p += 5; warum.append("Whitelist: ja")
        return p, warum


def aehnlich(a: list[str], b: list[str]) -> float:
    if not a or not b:
        return 0.0
    m = difflib.SequenceMatcher(None, a, b, autojunk=False)
    if m.real_quick_ratio() < TEXT_MIN or m.quick_ratio() < TEXT_MIN:
        return 0.0
    return m.ratio()


def plaene_einlesen(ordner: Path, lieder: dict[str, Lied]) -> None:
    """In welchen Ablaufplaenen (.col) ist welches Lied? Datum = Dateiname/Aenderung."""
    for col in ordner.rglob("*.col"):
        try:
            eintraege = sbplan.lese_col(col)
        except (OSError, ValueError):
            continue
        datum = datetime.date.fromtimestamp(col.stat().st_mtime).isoformat()
        for e in eintraege:
            if e.get("datei"):
                lied = lieder.get(str(Path(e["datei"])).casefold())
                if lied and datum not in lied.plaene:
                    lied.plaene.append(datum)


def whitelist_einlesen(lieder: dict[str, Lied], ordner: Path) -> None:
    datei = HIER / "whitelist.csv"
    if not datei.exists():
        return
    with datei.open(encoding="utf-8-sig", newline="") as f:
        for z in csv.DictReader(f, delimiter=";"):
            lied = lieder.get(str(ordner / z["datei"]).casefold())
            if lied:
                lied.erlaubt = (z.get("erlaubt") or "").strip().casefold()


def gruppen(alle: list[Lied]) -> list[list[tuple[Lied, Lied, float, float]]]:
    """Paare mit aehnlichem Namen UND Text, zu Gruppen zusammengefasst."""
    bloecke: dict[str, list[Lied]] = defaultdict(list)
    for l in alle:
        if l.name and len(l.woerter) >= 8:
            bloecke[l.name[:4]].append(l)
    eltern = {id(l): l for l in alle}
    vater: dict[int, int] = {}

    def wurzel(x: int) -> int:
        while vater.get(x, x) != x:
            x = vater[x]
        return x

    paare = []
    for block in bloecke.values():
        for i, a in enumerate(block):
            for b in block[i + 1:]:
                n = difflib.SequenceMatcher(None, a.name, b.name).ratio()
                if n < NAME_MIN or not zahlen_passen(a.roh_name, b.roh_name):
                    continue
                if any(w in str(x.rel).casefold() for x in (a, b) for w in SCHUTZ):
                    continue
                if a.buch and b.buch and a.buch != b.buch:
                    continue  # dasselbe Lied in zwei Liederbuechern: Nummernsuche braucht beide
                t = aehnlich(a.woerter, b.woerter)
                if t < TEXT_MIN:
                    continue
                paare.append((a, b, n, t))
                vater[wurzel(id(a))] = wurzel(id(b))
    nach: dict[int, list] = defaultdict(list)
    for p in paare:
        nach[wurzel(id(p[0]))].append(p)
    del eltern
    return list(nach.values())


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--verschieben", action="store_true", help="schlechtere Kopien aus dem Liedordner verschieben")
    ap.add_argument("--ordner", help="Liedordner (Standard: SongBeamers Liedordner)")
    ap.add_argument("--bericht", default=str(HIER / "duplikate_bericht.txt"))
    ap.add_argument("--sicherung", help="Ziel fuer verschobene Kopien")
    a = ap.parse_args()
    ordner = Path(a.ordner) if a.ordner else Path(sbplan.sb_ordner()["songs"])
    alle: list[Lied] = []
    for pfad in sorted(ordner.rglob("*.sng")):
        rel = pfad.relative_to(ordner)
        if any(t in part.lower() for part in rel.parts[:-1] for t in AUSLASSEN):
            continue
        try:
            g = lesen(pfad.read_bytes())
        except OSError:
            continue
        if g:
            alle.append(Lied(pfad, rel, *g))
    nach_pfad = {str(l.pfad).casefold(): l for l in alle}
    plaene_einlesen(ordner, nach_pfad)
    try:  # aktueller Plan (Autosave.col) zaehlt als heute
        for e in sbplan.aktueller_plan()[1]:
            lied = nach_pfad.get(str(Path(e.get("datei") or "")).casefold())
            if lied:
                lied.plaene.append(datetime.date.today().isoformat())
    except Exception:  # noqa: BLE001
        pass
    whitelist_einlesen(nach_pfad, ordner)

    zeilen, weg, warnungen, ansehen = [], [], [], []
    frisch = (datetime.date.today() - datetime.timedelta(days=FRISCH_TAGE)).isoformat()
    for gruppe in sorted(gruppen(alle), key=lambda g: str(g[0][0].rel).casefold()):
        mitglieder = {id(x): x for p in gruppe for x in p[:2]}.values()
        bewertet = sorted(((l, *l.punkte()) for l in mitglieder),
                          key=lambda x: (x[1], x[0].mtime), reverse=True)
        bleibt = bewertet[0][0]
        zeilen.append(f"BEHALTEN  {bleibt.rel}   [{', '.join(bewertet[0][2]) or '–'}]")
        for l, p, warum in bewertet[1:]:
            t = max((p_[3] for p_ in gruppe if l in p_[:2] and bleibt in p_[:2]),
                    default=min(p_[3] for p_ in gruppe if l in p_[:2]))
            if t < TEXT_SICHER:
                zeilen.append(f"  ansehen {l.rel}   [{', '.join(warum) or '–'}; Text nur {t:.0%} gleich – bleibt]")
                ansehen.append(l)
                continue
            if l.plaene and max(l.plaene) >= frisch:
                zeilen.append(f"  bleibt  {l.rel}   [steht im Ablauf vom {max(l.plaene)} – später verschieben]")
                ansehen.append(l)
                continue
            zeilen.append(f"  weg     {l.rel}   [{', '.join(warum) or '–'}; Text {t:.0%} gleich]")
            weg.append(l)
            if l.erlaubt == "ja" and bleibt.erlaubt != "ja":
                warnungen.append(f"{l.rel}: Whitelist „ja“, die behaltene Kopie {bleibt.rel} nicht – bitte im Bedienfeld/Excel freigeben")
        zeilen.append("")

    kopf = [f"Doppelte Lieder – {datetime.datetime.now():%d.%m.%Y %H:%M}", f"Liedordner: {ordner}",
            f"{len(alle)} Lieder geprüft, {zeilen.count('')} Gruppen, {len(weg)} Kopien {'verschoben' if a.verschieben else 'würden verschoben'}, {len(ansehen)} bleiben (ansehen/aktueller Ablauf)",
            ""]
    if warnungen:
        kopf += ["ACHTUNG:"] + [f"  {w}" for w in warnungen] + [""]
    Path(a.bericht).write_text("\n".join(kopf + zeilen), encoding="utf-8-sig")
    print("\n".join(kopf[:3]))
    print(f"Bericht: {a.bericht}")

    if a.verschieben and weg:
        ziel_basis = Path(a.sicherung) if a.sicherung else HIER / "sng_sicherung" / f"{datetime.date.today().isoformat()}_duplikate"
        ziel_basis.mkdir(parents=True, exist_ok=True)
        with (ziel_basis / "protokoll.log").open("a", encoding="utf-8") as p:
            p.write(f"=== {datetime.datetime.now():%Y-%m-%d %H:%M} – aus {ordner}\n")
            for l in weg:
                ziel = ziel_basis / l.rel
                ziel.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(l.pfad), str(ziel))
                p.write(f"{l.rel}\n")
        shutil.copy2(a.bericht, ziel_basis / "bericht.txt")
        print(f"Verschoben nach: {ziel_basis}")
    elif not a.verschieben:
        print("Nur Probe – nichts verschoben. Zum Verschieben: --verschieben")
    return 0


if __name__ == "__main__":
    sys.exit(main())
