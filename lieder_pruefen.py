"""Lieder und Strophen in den alten Ablaeufen pruefen (Wunsch des Nutzers, 25.12.2026).

Geht alle Ablauf-Dateien durch, zu denen es einen SongBeamer-Plan (.col) vom gleichen Tag gibt, und fragt fuer jede
Liedzeile: Findet das Regie-Plugin das Lied im Plan? Ueber den Titel, ueber einen Strophenanfang (Vorschlag) oder gar
nicht? Gibt es die genannten Strophen? So fallen Luecken im Vergleich vor dem Gottesdienst auf.

Laeuft von selbst mit der Lied-Statistik (hoechstens einmal am Tag, beim Start) und schreibt ``lieder_pruefung.txt``.
Von Hand:  .venv\\Scripts\\python.exe lieder_pruefen.py      Liest nur, aendert nichts.
"""

from __future__ import annotations

import datetime
import re
from pathlib import Path

import liederindex
import ordnen
import sbplan

BERICHT = "lieder_pruefung.txt"
_KEIN_LIED_RE = re.compile(r"vorspiel|nachspiel|zwischenspiel|instrumental|\borgel|\bchor\b|\bband\b|posaune|musik", re.I)


def ist_liedzeile(text: str, kategorie: str = "") -> bool:
    """Soll hier ein Gemeindelied im SongBeamer-Plan stehen?"""
    return bool(ordnen.LIEDZEILE_RE.search(text)) or (kategorie == "lied" and not _KEIN_LIED_RE.search(text))


def punkte_lesen(pfad: Path) -> list[str]:
    import gliederung
    e = [{"text": " ".join(str(x["text"]).split()), "ebene": x.get("ebene", 0)} for x in gliederung.lese_gliederung(pfad)]
    return ordnen.ordnen([x for x in e if x["text"]])[0][1:]  # ohne Ueberschrift


def eine_pruefen(zeilen: list[str], plan: list[dict], kategorie=lambda z: "") -> list[dict]:
    """Je Liedzeile: {"text", "stand": gefunden|vorschlag|fehlt, "lied", "hinweis"}."""
    frei = [e for e in plan if e.get("typ") == "lied"]
    aus = []
    for z in zeilen:
        if not ist_liedzeile(z, kategorie(z)):
            continue
        e, stand, hinweis = sbplan.suche_im_plan(frei, None, z), "gefunden", ""
        soll = sbplan.strophen_aus_text(z)
        if e is None:
            v = sbplan.suche_strophenanfang(frei, z)
            if v:
                e, stand, soll = v["eintrag"], "vorschlag", v["strophen"]
                hinweis = f"beginnt wie Strophe {v['strophe']}" if v["strophe"] else "Textanfang"
        if e is None:
            aus.append({"text": z, "stand": "fehlt", "lied": "", "hinweis": ""})
            continue
        frei = [x for x in frei if x is not e] or frei
        w = [x for x in sbplan.pruefe_lied(e.get("datei"), None, None, soll) if "hat aber nur" in x or x == "Datei fehlt"]
        aus.append({"text": z, "stand": stand, "lied": e.get("caption_anzeige") or "",
                    "hinweis": "; ".join(([hinweis] if hinweis else []) + w)})
    return aus


def pruefen(ablaeufe: list[Path], plaene: list[Path], kategorie=lambda z: "", col_dir=None) -> list[tuple[str, list[dict]]]:
    nach_tag: dict[str, list[Path]] = {}
    for p in plaene:
        tag = liederindex.datum_aus_name(p.name)
        if tag:
            nach_tag.setdefault(tag, []).append(p)
    aus = []
    for a in sorted(set(ablaeufe)):
        kand = nach_tag.get(liederindex.datum_aus_name(a.name) or "", [])
        if not kand or a.name.startswith("~$"):
            continue
        gleich = [p for p in kand if p.stem.casefold() == a.stem.casefold()]
        try:
            zeilen = punkte_lesen(a)
            # mehrere Gottesdienste am selben Tag: gleicher Name, sonst der Plan, der am besten passt
            alle = [eine_pruefen(zeilen, sbplan.lese_col(p, col_dir=col_dir), kategorie) for p in (gleich[:1] or kand)]
        except Exception as fehler:  # eine kaputte Datei haelt die Pruefung nicht auf
            aus.append((a.name, [{"text": f"nicht lesbar: {fehler}", "stand": "fehlt", "lied": "", "hinweis": ""}]))
            continue
        beste = max(alle, key=lambda r: sum(x["stand"] != "fehlt" for x in r))
        if beste and any(x["stand"] != "fehlt" for x in beste):  # kein einziges Lied: Plan gehoert nicht dazu
            aus.append((a.name, beste))
    return aus


def zusammenfassung(erg: list[tuple[str, list[dict]]]) -> str:
    n = {s: sum(x["stand"] == s for _, r in erg for x in r) for s in ("gefunden", "vorschlag", "fehlt")}
    strophen = sum("hat aber nur" in x["hinweis"] for _, r in erg for x in r)
    return (f"{len(erg)} Abläufe, {sum(n.values())} Liedzeilen: {n['gefunden']} gefunden, {n['vorschlag']} über den "
            f"Strophenanfang, {n['fehlt']} nicht gefunden, {strophen} mit falschen Strophen")


def bericht(erg: list[tuple[str, list[dict]]]) -> str:
    z = [f"Lieder und Strophen geprüft am {datetime.datetime.now():%d.%m.%Y %H:%M}", zusammenfassung(erg), ""]
    for name, r in erg:
        auffaellig = [x for x in r if x["stand"] != "gefunden" or x["hinweis"]]
        if auffaellig:
            z.append(name)
            z += [f"  {x['stand']:9}  {x['text'][:80]}" + (f"  ->  {x['lied']}" if x["lied"] else "")
                  + (f"  ({x['hinweis']})" if x["hinweis"] else "") for x in auffaellig]
    return "\n".join(z) + "\n"


def main() -> int:
    import sys
    from ablauf import kategorie_erkennen
    from einstellungen import lade_einstellungen
    e = lade_einstellungen(None)
    o = sbplan.sb_ordner()
    ordner = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(e.ablauf_ordner or ".")
    ablaeufe = [p for p in ordner.rglob("*.docx") if "Regie-Plugin" not in p.parts]
    plaene = liederindex.plan_dateien([ordner, Path(o["daten"]), Path(o["songs"])], Path(o["songs"]))
    text = bericht(pruefen(ablaeufe, plaene, lambda z: kategorie_erkennen(z), o["recent_dir"]))
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
