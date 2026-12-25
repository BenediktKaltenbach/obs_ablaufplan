"""Teil-Ueberschriften in SongBeamer-Liedern (.sng) setzen.

Viele Lieder haben keine Ueberschriften wie "Vers 1" oder "Refrain", sondern die Nummer
bzw. das Wort steht vorn im Text der Folie:

    1. Macht hoch die Tuer, die Tor macht weit      ->   Vers 1
                                                          Macht hoch die Tuer, die Tor macht weit
    Refrain: Gloria in excelsis Deo                 ->   Refrain
                                                          Gloria in excelsis Deo

SongBeamer erkennt einen Teil nur, wenn sein Name allein in der ersten Zeile einer Folie steht.
Das Skript schreibt die Ueberschrift deshalb in eine eigene Zeile (mit Umbruch dahinter) und
nimmt Nummer bzw. Wort aus dem Text. "Refrain:" / "Vers 2:" allein (mit Doppelpunkt) wird zu
"Refrain" / "Vers 2".

Nur die erste Zeile einer Folie wird angefasst. Ein Lied wird uebersprungen, wenn die Nummern
nicht aufsteigen (1, 2, 3 ... ohne Doppel) oder es mehrsprachig ist.

    .venv\\Scripts\\python.exe marker_setzen.py                 Probe: zeigt nur, was sich aendern wuerde
    .venv\\Scripts\\python.exe marker_setzen.py --schreiben     aendert die Dateien (mit Sicherung)
    .venv\\Scripts\\python.exe marker_setzen.py --ordner PFAD   anderer Liedordner

Vor dem Schreiben kommt jede geaenderte Datei unveraendert nach sng_sicherung\\<Datum>\\ (gleiche
Unterordner); zurueck = zurueckkopieren. Protokoll: protokoll.log im selben Ordner.
"""

from __future__ import annotations

import argparse
import datetime
import re
import shutil
import sys
from pathlib import Path

HIER = Path(__file__).resolve().parent.parent  # Daten (whitelist.csv, sng_sicherung ...) im Plugin-Ordner
NUMMER_RE = re.compile(r"^(\d{1,2})\s*\.\s*(.*)$")  # "1. Text" / "1." / "1.Text"
REFRAIN_RE = re.compile(r"^(refrain|ref\.?|refr\.?|kehrvers|kv|chorus)\s*[:.]+\s*(.*)$", re.IGNORECASE)
MARKER_DOPPELPUNKT_RE = re.compile(r"^((?:vers|strophe|refrain|chorus|bridge|br[üu]cke)(?:\s*\d+[a-z]?)?)\s*:\s*$", re.IGNORECASE)
AUSLASSEN = ("sicherung", "backup", "papierkorb", "recycle")


def lesen(daten: bytes) -> tuple[str, str] | None:
    """-> (Text, Kodierung) - None fuer UTF-16 (dort sind auf dem Laptop kaputte Dateien)."""
    if daten.startswith((b"\xff\xfe", b"\xfe\xff")):
        return None
    if daten.startswith(b"\xef\xbb\xbf"):
        return daten[3:].decode("utf-8"), "utf-8-sig"
    try:
        return daten.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return daten.decode("cp1252"), "cp1252"


def _vers_nr(zeile: str) -> int | None:
    m = re.fullmatch(r"(?:vers|verse|strophe)\s*(\d+)[a-z]?\s*:?", zeile.strip(), re.IGNORECASE)
    return int(m.group(1)) if m else None


def umbauen(text: str) -> tuple[str | None, list[str], str]:
    """-> (neuer Text oder None, Aenderungen, Grund wenn uebersprungen)."""
    nl = "\r\n" if "\r\n" in text else "\n"
    zeilen = text.split(nl)
    trenner = [i for i, z in enumerate(zeilen) if z.rstrip() in ("---", "--")]
    if not trenner:
        return None, [], ""
    kopf = "\n".join(zeilen[:trenner[0]])
    m = re.search(r"^#LangCount=(\d+)", kopf, re.IGNORECASE | re.MULTILINE)
    if m and int(m.group(1)) > 1:
        return None, [], "mehrsprachig"
    neu: list[str] = []
    aenderungen: list[str] = []
    nummern: list[int] = []  # Versnummern in Reihenfolge (vorhandene und neue)
    erste_der_folie = False
    for i, z in enumerate(zeilen):
        if z.rstrip() in ("---", "--"):
            neu.append(z)
            erste_der_folie = i >= trenner[0]
            continue
        if not erste_der_folie or not z.strip():
            neu.append(z)
            continue
        erste_der_folie = False
        s = z.strip()
        if (v := _vers_nr(s)) is not None:  # schon eine Ueberschrift
            nummern.append(v)
            if s.endswith(":"):
                name = s.rstrip(": ").strip()
                neu.append(name[:1].upper() + name[1:].lower())  # "VERSE 1:" -> "Verse 1"
                aenderungen.append(f"„{s}“ → „{neu[-1]}“")
            else:
                neu.append(z)
            continue
        if (m := MARKER_DOPPELPUNKT_RE.match(s)):
            name = m.group(1).strip()
            neu.append(name[:1].upper() + name[1:].lower())  # "REFRAIN:" -> "Refrain"
            aenderungen.append(f"„{s}“ → „{neu[-1]}“")
            continue
        if (m := NUMMER_RE.match(s)) and 1 <= int(m.group(1)) <= 30 and not re.match(r"\d", m.group(2)):
            n = int(m.group(1))
            nummern.append(n)
            neu.append(f"Vers {n}")
            if m.group(2).strip():
                neu.append(m.group(2).strip())
            aenderungen.append(f"„{s[:40]}“ → „Vers {n}“ + Umbruch")
            continue
        if (m := REFRAIN_RE.match(s)):
            neu.append("Chorus" if m.group(1).lower() == "chorus" else "Refrain")
            if m.group(2).strip():
                neu.append(m.group(2).strip())
            aenderungen.append(f"„{s[:40]}“ → „{neu[-2] if m.group(2).strip() else neu[-1]}“ + Umbruch")
            continue
        neu.append(z)
    if not aenderungen:
        return None, [], ""
    if nummern != sorted(set(nummern)):
        return None, [], f"Nummern nicht aufsteigend ({', '.join(map(str, nummern))})"
    return nl.join(neu), aenderungen, ""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--schreiben", action="store_true", help="Dateien wirklich aendern (sonst nur Probe)")
    ap.add_argument("--ordner", help="Liedordner (Standard: SongBeamers Liedordner)")
    ap.add_argument("--beispiele", type=int, default=8, help="so viele Beispiele zeigen")
    ap.add_argument("--sicherung", help="Ordner fuer die Originale (Standard: sng_sicherung\\<Datum>)")
    a = ap.parse_args()
    if a.ordner:
        ordner = Path(a.ordner)
    else:
        sys.path.insert(0, str(HIER))
        import sbplan
        ordner = Path(sbplan.sb_ordner()["songs"])
    if not ordner.is_dir():
        print(f"Liedordner nicht gefunden: {ordner}")
        return 1
    heute = datetime.date.today().isoformat()
    sicherung = Path(a.sicherung) if a.sicherung else HIER / "sng_sicherung" / heute
    protokoll = sicherung / "protokoll.log"
    geaendert, uebersprungen, gezeigt, fehler = [], [], 0, 0
    for pfad in sorted(ordner.rglob("*.sng")):
        rel = pfad.relative_to(ordner)
        if any(t in part.lower() for part in rel.parts[:-1] for t in AUSLASSEN):
            continue
        try:
            roh = pfad.read_bytes()
        except OSError as f:
            print(f"  nicht lesbar: {rel}: {f}")
            fehler += 1
            continue
        gelesen = lesen(roh)
        if gelesen is None:
            uebersprungen.append((rel, "UTF-16"))
            continue
        text, kodierung = gelesen
        neu, aenderungen, grund = umbauen(text)
        if grund:
            uebersprungen.append((rel, grund))
        if neu is None:
            continue
        geaendert.append((rel, aenderungen))
        if gezeigt < a.beispiele:
            gezeigt += 1
            print(f"\n{rel}")
            for x in aenderungen[:6]:
                print("    " + x)
            if len(aenderungen) > 6:
                print(f"    … und {len(aenderungen) - 6} weitere")
        if a.schreiben:
            ziel = sicherung / rel
            ziel.parent.mkdir(parents=True, exist_ok=True)
            if not ziel.exists():
                shutil.copy2(pfad, ziel)
            daten = neu.encode("utf-8") if kodierung == "utf-8" else (
                b"\xef\xbb\xbf" + neu.encode("utf-8") if kodierung == "utf-8-sig" else neu.encode("cp1252", errors="strict"))
            tmp = pfad.with_name(pfad.name + ".neu")
            tmp.write_bytes(daten)
            tmp.replace(pfad)
    print()
    print(f"Liedordner: {ordner}")
    print(f"{'Geändert' if a.schreiben else 'Würde ändern'}: {len(geaendert)} Lieder, "
          f"{sum(len(x) for _, x in geaendert)} Überschriften")
    if uebersprungen:
        gruende: dict[str, int] = {}
        for _, g in uebersprungen:
            gruende[g.split(" (")[0]] = gruende.get(g.split(" (")[0], 0) + 1
        print(f"Übersprungen: {len(uebersprungen)} (" + ", ".join(f"{g}: {n}" for g, n in gruende.items()) + ")")
    if fehler:
        print(f"Nicht lesbar: {fehler}")
    if a.schreiben:
        sicherung.mkdir(parents=True, exist_ok=True)
        with protokoll.open("a", encoding="utf-8") as p:
            p.write(f"=== {datetime.datetime.now():%Y-%m-%d %H:%M} – {ordner}\n")
            for rel, x in geaendert:
                p.write(f"{rel}\n" + "".join(f"    {y}\n" for y in x))
            for rel, g in uebersprungen:
                p.write(f"ÜBERSPRUNGEN {rel}: {g}\n")
        print(f"Sicherung der Originale: {sicherung}")
        print(f"Protokoll: {protokoll}")
    else:
        print("Nur Probe – nichts geändert. Zum Ändern: --schreiben")
    return 0


if __name__ == "__main__":
    sys.exit(main())
