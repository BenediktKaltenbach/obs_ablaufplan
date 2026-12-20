"""Einlesen von SongBeamer-.sng-Dateien.

Aufbau einer .sng-Datei:
  #Schluessel=Wert          Kopfzeilen (Titel, Autor, #(c), ...)
  ---                       neuer Block (Strophe, Refrain, ...)
  --                        neue Folie innerhalb eines Blocks
  Vers 1 / Refrain / ...    Blockbezeichnung in der ersten Zeile, wird nicht projiziert

Die Dateien sind meist Windows-1252-kodiert, neuere auch UTF-8 (mit BOM).
"""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass, field
from pathlib import Path

# Bezeichnungen, die SongBeamer als Blockueberschrift erkennt und nicht anzeigt.
_BEZEICHNUNGEN = (
    "vers", "verse", "strophe", "refrain", "chorus", "pre-chorus", "prechorus",
    "pre-refrain", "bridge", "brücke", "intro", "outro", "ending", "schluss",
    "interlude", "zwischenspiel", "instrumental", "coda", "tag", "teil", "part",
    "misc", "unbekannt", "unknown", "unbenannt",
)
_BEZEICHNUNG_RE = re.compile(
    r"^(" + "|".join(re.escape(b) for b in _BEZEICHNUNGEN) + r")(\s*[0-9a-z]{0,3})?\s*:?\s*$",
    re.IGNORECASE,
)


@dataclass
class Lied:
    datei: Path
    kopf: dict[str, str] = field(default_factory=dict)
    folien: list[str] = field(default_factory=list)  # projizierter Text je Folie

    @property
    def titel(self) -> str:
        return self.kopf.get("Title") or self.datei.stem

    @property
    def autor(self) -> str:
        return self.kopf.get("Author", "")

    @property
    def melodie(self) -> str:
        return self.kopf.get("Melody", "")

    @property
    def copyright(self) -> str:
        return self.kopf.get("(c)", "")

    @property
    def ccli(self) -> str:
        return self.kopf.get("CCLI", "")

    @property
    def kommentar(self) -> str:
        """#Comments ist in SongBeamer Base64-kodiert (Windows-1252 darin)."""
        roh = self.kopf.get("Comments", "")
        if not roh:
            return ""
        try:
            return _dekodieren(base64.b64decode(roh, validate=True))
        except Exception:
            return roh


def _dekodieren(daten: bytes) -> str:
    if daten.startswith((b"\xff\xfe", b"\xfe\xff")):
        return daten.decode("utf-16", errors="replace")
    if daten.startswith(b"\xef\xbb\xbf"):
        text = daten[3:].decode("utf-8", errors="replace")
    else:
        try:
            text = daten.decode("utf-8")
        except UnicodeDecodeError:
            text = daten.decode("cp1252", errors="replace")
    if text.startswith("ÿþ"):
        # Doppelt kodiert: eine UTF-16-Datei wurde als Windows-1252 gelesen und
        # als UTF-8 gespeichert (kommt in der Bibliothek vor). Rueckgaengig machen.
        # Dabei wurden die Bytes 0D und 0A je zu 0D 0A; manchmal wurde 00 zu Leerzeichen.
        rest = text[2:]
        if "\x00" in rest[:400]:
            roh = bytes(ord(z) if ord(z) < 256 else ord(z.encode("cp1252", errors="replace")) for z in rest)
            return roh.replace(b"\r\n\x00\r\n\x00", b"\r\x00\n\x00").decode("utf-16-le", errors="replace")
        return rest.replace("\r\n \r\n ", "\r \n ")[0::2]
    return text


def lese_lied(pfad: Path) -> Lied:
    # \x0b = weicher Zeilenumbruch (aus Word kopiert) - wie ein normaler behandeln
    text = _dekodieren(pfad.read_bytes()).replace("\x0b", "\n")
    lied = Lied(datei=pfad)
    zeilen = text.splitlines()
    erster_trenner = next((n for n, z in enumerate(zeilen) if z.rstrip() in ("---", "--")), len(zeilen))

    i = 0
    letzter = None
    while i < len(zeilen):
        if zeilen[i].startswith("#"):
            schluessel, _, wert = zeilen[i][1:].partition("=")
            letzter = schluessel.strip()
            lied.kopf[letzter] = wert.strip()
        elif letzter is not None and any(re.match(r"#[\w()]+=", z) for z in zeilen[i + 1:erster_trenner]):
            # Kopfangabe ueber mehrere Zeilen ("#(c)=... All rights" / "reserved.")
            lied.kopf[letzter] = (lied.kopf[letzter] + " " + zeilen[i].strip()).strip()
        else:
            break
        i += 1

    blocks: list[list[list[str]]] = []  # Block -> Folien -> Zeilen
    aktueller_block: list[list[str]] | None = None
    for zeile in zeilen[i:]:
        z = zeile.rstrip()
        if z == "---":
            aktueller_block = [[]]
            blocks.append(aktueller_block)
        elif z == "--":
            if aktueller_block is None:
                aktueller_block = [[]]
                blocks.append(aktueller_block)
            aktueller_block.append([])
        else:
            if aktueller_block is None:
                aktueller_block = [[]]
                blocks.append(aktueller_block)
            aktueller_block[-1].append(z)

    for block in blocks:
        for n, folie in enumerate(block):
            zeilen_folie = [z for z in folie if z.strip()]
            # Erste Zeile des Blocks ist ggf. die Bezeichnung (Vers 1, Refrain, ...)
            if n == 0 and zeilen_folie and _BEZEICHNUNG_RE.match(zeilen_folie[0].strip()):
                zeilen_folie = zeilen_folie[1:]
            if zeilen_folie:
                lied.folien.append("\n".join(zeilen_folie))
    return lied


def lese_bibliothek(ordner: Path) -> list[Lied]:
    lieder = []
    for pfad in sorted(ordner.rglob("*.sng")):
        try:
            lied = lese_lied(pfad)
        except OSError as fehler:
            print(f"Warnung: {pfad} nicht lesbar: {fehler}")
            continue
        if lied.folien:
            lieder.append(lied)
    return lieder
