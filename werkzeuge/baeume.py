"""Doppelte Ordnerbaeume im Liedordner zusammenfuehren (Nutzer, 22.12.2026).

Im Liedordner stecken alte Kopien ganzer Baeume: ``Songs\\Songs\\...``, ``Songs\\Songs\\Songs\\...``,
``Songs\\Users\\<name>\\OneDrive\\Dokumente\\SongBeamer\\Songs\\...``. Dieselbe Datei an derselben
Stelle im Baum (Kern-Pfad gleich) und fast gleicher Text (>= 95 %) gilt als sicher doppelt.

Behalten wird die formal bessere und haeufiger gesungene Fassung (Punkte wie duplikate.py plus
die Zahl aus der Lied-Statistik). Die anderen kommen nach sng_sicherung\\<Datum>_baeume\\ (mit
protokoll.log). Damit die Lied-Statistik die alten Plaene weiter richtig zaehlt, stehen die
Umzuege in ``<gemeinsamer Ordner>\\lieder_umzug.json`` (alter Pfad -> behaltener Pfad).

Bleibt (nur im Bericht): Kopie mit Whitelist "ja", die behaltene nicht (das Werkzeug traegt nie
selbst "ja" ein); Kopie in einem Ablaufplan der letzten 60 Tage oder im offenen Plan.

    .venv\\Scripts\\python.exe baeume.py                Probe (Bericht baeume_bericht.txt)
    .venv\\Scripts\\python.exe baeume.py --verschieben
"""
from __future__ import annotations

import argparse
import datetime
import json
import re
import shutil
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # Plugin-Module (sbplan ...) liegen eine Ebene hoeher

import duplikate as dup
import sbplan
from marker_setzen import AUSLASSEN, lesen

HIER = Path(__file__).resolve().parent.parent  # Daten (whitelist.csv, sng_sicherung ...) im Plugin-Ordner
UMZUG_NAME = "lieder_umzug.json"


def kern(rel: Path) -> str:
    """Pfad ohne die Kopie-Vorsaetze: alles bis ...\\SongBeamer\\ weg, dann fuehrende Songs\\."""
    teile = list(rel.parts)
    low = [t.casefold() for t in teile]
    if "songbeamer" in low[:-1]:
        teile = teile[len(low) - 1 - low[::-1].index("songbeamer") + 1:]
    while len(teile) > 1 and teile[0].casefold() == "songs":
        teile = teile[1:]
    return "/".join(teile).casefold()


def umzug_lesen(datei: Path) -> dict[str, str]:
    try:
        d = json.loads(datei.read_text(encoding="utf-8"))
        return {str(k): str(v) for k, v in d.items()} if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--verschieben", action="store_true")
    ap.add_argument("--ordner")
    ap.add_argument("--statistik", help="liederindex.json (Standard: gemeinsamer Ordner)")
    ap.add_argument("--umzug", help="lieder_umzug.json (Standard: neben der Statistik)")
    ap.add_argument("--bericht", default=str(HIER / "baeume_bericht.txt"))
    a = ap.parse_args()
    ordner = Path(a.ordner) if a.ordner else Path(sbplan.sb_ordner()["songs"])
    if a.statistik:
        stat_pfad = Path(a.statistik)
    else:
        from einstellungen import lade_einstellungen
        e = lade_einstellungen()
        stat_pfad = Path(e.ablauf_ordner) / "Regie-Plugin" / "liederindex.json"
    umzug_pfad = Path(a.umzug) if a.umzug else stat_pfad.with_name(UMZUG_NAME)
    try:
        stat = {k.casefold(): v.get("anzahl", 0) for k, v in
                ((d["pfad"], d) for d in json.loads(stat_pfad.read_text(encoding="utf-8"))["dateien"].values())}
    except (OSError, ValueError, KeyError):
        stat = {}

    alle: list[dup.Lied] = []
    for pfad in sorted(ordner.rglob("*.sng")):
        rel = pfad.relative_to(ordner)
        if any(t in part.lower() for part in rel.parts[:-1] for t in AUSLASSEN):
            continue
        try:
            g = lesen(pfad.read_bytes())
        except OSError:
            continue
        if g:
            alle.append(dup.Lied(pfad, rel, *g))
    nach_pfad = {str(l.pfad).casefold(): l for l in alle}
    dup.plaene_einlesen(ordner, nach_pfad)
    try:
        for e in sbplan.aktueller_plan()[1]:
            l = nach_pfad.get(str(Path(e.get("datei") or "")).casefold())
            if l:
                l.plaene.append(datetime.date.today().isoformat())
    except Exception:  # noqa: BLE001
        pass
    dup.whitelist_einlesen(nach_pfad, ordner)

    gruppen: dict[str, list[dup.Lied]] = defaultdict(list)
    for l in alle:
        gruppen[kern(l.rel)].append(l)
    frisch = (datetime.date.today() - datetime.timedelta(days=dup.FRISCH_TAGE)).isoformat()
    sang = lambda l: int(stat.get(str(l.rel).replace("\\", "/").casefold(), 0))
    weg, zeilen, bleiben = [], [], 0
    for k, g in sorted(gruppen.items()):
        if len(g) < 2 or any(w in k for w in dup.SCHUTZ):
            continue
        bew = sorted(g, key=lambda l: (l.punkte()[0] + 2 * sang(l), sang(l), l.mtime), reverse=True)
        b = bew[0]
        zeilen.append(f"BEHALTEN  {b.rel}   [{sang(b)}× gesungen; {', '.join(b.punkte()[1]) or '–'}]")
        for l in bew[1:]:
            t = 1.0 if l.woerter == b.woerter else dup.aehnlich(l.woerter, b.woerter)
            grund = None
            if t < dup.TEXT_SICHER:
                grund = f"Text nur {t:.0%} gleich"
            elif l.erlaubt == "ja" and b.erlaubt != "ja":
                grund = "Whitelist „ja“ nur bei dieser Kopie – bitte selbst freigeben"
            elif l.plaene and max(l.plaene) >= frisch:
                grund = f"steht im Ablauf vom {max(l.plaene)}"
            if grund:
                zeilen.append(f"  bleibt  {l.rel}   [{grund}]")
                bleiben += 1
            else:
                zeilen.append(f"  weg     {l.rel}   [{sang(l)}× gesungen; {', '.join(l.punkte()[1]) or '–'}; Text {t:.0%}]")
                weg.append((l, b))
        zeilen.append("")
    kopf = [f"Doppelte Ordnerbäume – {datetime.datetime.now():%d.%m.%Y %H:%M}", f"Liedordner: {ordner}",
            f"{len(weg)} Kopien {'verschoben' if a.verschieben else 'würden verschoben'}, {bleiben} bleiben (siehe Grund)", ""]
    Path(a.bericht).write_text("\n".join(kopf + zeilen), encoding="utf-8-sig")
    print("\n".join(kopf[:3])); print("Bericht:", a.bericht)
    if a.verschieben and weg:
        ziel_basis = HIER / "sng_sicherung" / f"{datetime.date.today().isoformat()}_baeume"
        ziel_basis.mkdir(parents=True, exist_ok=True)
        umzug = umzug_lesen(umzug_pfad)
        with (ziel_basis / "protokoll.log").open("a", encoding="utf-8") as p:
            p.write(f"=== {datetime.datetime.now():%Y-%m-%d %H:%M} – aus {ordner}\n")
            for l, b in weg:
                ziel = ziel_basis / l.rel
                ziel.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(l.pfad), str(ziel))
                alt, neu = str(l.rel).replace("\\", "/"), str(b.rel).replace("\\", "/")
                umzug[alt] = neu
                p.write(f"{alt}\t-> {neu}\n")
        for k2, v in list(umzug.items()):  # Ketten aufloesen (a -> b -> c)
            seen = {k2}
            while v in umzug and v not in seen:
                seen.add(v); v = umzug[v]
            umzug[k2] = v
        umzug_pfad.parent.mkdir(parents=True, exist_ok=True)
        umzug_pfad.write_text(json.dumps(umzug, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
        shutil.copy2(a.bericht, ziel_basis / "bericht.txt")
        print("Verschoben nach:", ziel_basis, "| Umzüge:", umzug_pfad)
    elif not a.verschieben:
        print("Nur Probe – nichts verschoben.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
