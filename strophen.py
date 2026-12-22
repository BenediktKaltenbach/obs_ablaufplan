"""Strophenfolge eines Liedpunkts: welche Teile (Vers 1, Refrain, ...) in welcher Reihenfolge.

Quellen, in dieser Rangfolge:
  1. eigene Folge des Punkts (im Dock eingetippt oder in SongBeamer "aufgenommen")
  2. Strophenangabe im Gottesdienstablauf ("EG 1, 1-3") - mit dem Refrain des Lieds dazwischen
  3. keine: dann gilt einfach, was SongBeamer zeigt

SongBeamer zeigt ein Lied in seiner eigenen Seitenfolge (Strophenfolge aus dem SongBeamer-
Ablaufplan bzw. #VerseOrder der Datei, siehe ``sbplan.folien_folge``). Weicht die Soll-Folge
davon ab, springt der Weiter-Knopf mit ``Presenter_SetPage`` auf die passende Seite.
Alles hier sind reine Funktionen (ohne SongBeamer), damit sie sich testen lassen.
"""

from __future__ import annotations

import re

import sbplan

Folie = tuple[str, int]  # (Teilname, Folie im Teil ab 1)


def _ist_refrain(name: str) -> bool:
    return sbplan.teil_norm(name).startswith("refrain")


def logisch(info: dict | None, name: str) -> str:
    """Name eines Teils fuer die Logik. Folien vor der ersten Ueberschrift (Teilname "") sind
    meist die erste Strophe ohne "Vers 1" davor - dann "Vers 1". Steht danach selbst ein
    "Vers 1" (dann ist es eher ein Titel/Vorspann), bleibt es "" (Anfang)."""
    if name or info is None:
        return name
    benannt = [n for n, z in info["teile"] if n]
    if any(sbplan._vers_nr(n) == 1 for n in benannt):
        return ""
    return "Vers 1"


def anzeige(info: dict | None, name: str) -> str:
    """Name fuer Dock und Weiter-Taste ("" ohne Ueberschrift -> "Vers 1" bzw. "Anfang")."""
    return logisch(info, name) or ("Anfang" if name == "" else name)


def kurz(name: str, info: dict | None = None) -> str:
    """Kurzform fuer Dock und Stream Deck: 'Vers 2' -> '2', 'Refrain' -> 'R', 'Bridge' -> 'B'.
    Teil ohne Ueberschrift: '1' (erste Strophe) bzw. 'A' (Anfang)."""
    if name == "":
        return "1" if logisch(info, name) else "A"
    t = sbplan.teil_norm(name)
    m = re.fullmatch(r"vers (\d+[a-z]?)", t)
    if m:
        return m.group(1)
    for wort, k in (("refrain", "R"), ("bridge", "B"), ("pre-refrain", "P"), ("intro", "I"), ("outro", "O")):
        if t == wort or t.startswith(wort + " "):
            return k + t[len(wort):].strip()
    return name or "?"


def teilnamen(info: dict) -> list[str]:
    """Namen der Teile in Dateireihenfolge, je einmal - auch Folien ohne Ueberschrift ("")."""
    return list(dict.fromkeys(n for n, z in info["teile"] if z))


def vers_nr(info: dict, name: str) -> int | None:
    return sbplan._vers_nr(logisch(info, name))


def _name_zu(info: dict, wunsch: str) -> str | None:
    if wunsch == "":
        return "" if "" in teilnamen(info) else None
    norm = sbplan.teil_norm(wunsch)
    return next((n for n in teilnamen(info) if n and sbplan.teil_norm(n) == norm), None) \
        or next((n for n in teilnamen(info) if not n and sbplan.teil_norm(logisch(info, n) or "anfang") == norm), None)


def mit_refrain(info: dict, namen: list[str]) -> list[str]:
    """Nur EIN Refrain im Lied, mehrere Strophen, der Refrain steht aber hoechstens einmal in
    der Folge: nach jeder Strophe kommt der Refrain (V1 R V2 V3 -> V1 R V2 R V3 R). Steht er
    vor der ersten Strophe, bleibt er dort: das Lied beginnt mit dem Refrain (R V1 R V2 R)."""
    refrains = list(dict.fromkeys(n for n in teilnamen(info) if _ist_refrain(n)))
    verse = [n for n in namen if vers_nr(info, n) is not None]
    if len(refrains) != 1 or len(verse) < 2 or sum(1 for n in namen if _ist_refrain(n)) > 1:
        return namen
    r = refrains[0]
    erg = list(namen)
    aus: list[str] = []
    for i, n in enumerate(erg):
        aus.append(n)
        if vers_nr(info, n) is not None and (i + 1 >= len(erg) or erg[i + 1] != r):
            aus.append(r)
    return aus


def aus_strophen(info: dict, strophen: list[int]) -> tuple[list[str], list[int]]:
    """Strophenauswahl aus dem Ablauf ("1-3, 5") -> (Teilnamen, fehlende Strophen).

    Das Muster des Lieds bleibt: Was in der Standardfolge (#VerseOrder, sonst Datei) nach
    einer Strophe kommt (Refrain, Bridge), kommt mit. Steht der Refrain nur einmal in der
    Folge, folgt er jeder gewaehlten Strophe; steht er vor der ersten Strophe, kommt er auch
    am Anfang (das Lied beginnt mit dem Refrain)."""
    namen = teilnamen(info)
    standard = [n for n in (info.get("vers_order_datei") or []) if _name_zu(info, n)] or namen
    standard = [_name_zu(info, n) or n for n in standard]
    vorn: list[str] = []
    bloecke: dict[int, list[str]] = {}
    block: list[str] | None = vorn  # wohin Nicht-Strophen gerade gehoeren
    for n in standard:
        v = vers_nr(info, n)
        if v is not None:
            block = None if v in bloecke else bloecke.setdefault(v, [n])  # Wiederholung: ignorieren
        elif block is not None:
            block.append(n)
    # Strophen, die in der Datei stehen, aber nicht in der Standardfolge (#VerseOrder=1,R,2,R,5,R,STOP
    # und der Ablauf will 6): bekommen dasselbe Muster wie die erste Strophe (z. B. Refrain danach)
    muster = next((b[1:] for v, b in sorted(bloecke.items())), [])
    for n in namen:
        v = vers_nr(info, n)
        if v is not None and v not in bloecke:
            bloecke[v] = [n] + list(muster)
    refrains = list(dict.fromkeys(n for n in namen if _ist_refrain(n)))
    nur_einmal = len(refrains) == 1 and sum(1 for n in standard if _ist_refrain(n)) <= 1
    if nur_einmal:  # Refrain nur einmal in der Folge: nach jeder gewaehlten Strophe
        # Steht der Refrain vor der ersten Strophe, beginnt das Lied mit ihm (bleibt in "vorn")
        bloecke = {v: [b[0]] + [x for x in b[1:] if not _ist_refrain(x)] + [refrains[0]] for v, b in bloecke.items()}
    erg, fehlt = list(vorn), []
    for s in strophen:
        if s in bloecke:
            erg += bloecke[s]
        else:
            fehlt.append(s)
    return erg, fehlt


def lesen(text: str, info: dict) -> tuple[list[str], list[str]]:
    """Eingetippte Folge ("1 R 2 R 5", "1-3", "Vers 1, Refrain, Bridge") -> (Teilnamen, Unbekanntes)."""
    namen, unbekannt = [], []
    refrains = [n for n in teilnamen(info) if _ist_refrain(n)]
    for tok in re.split(r"[,;·→>\s]+", text.strip()):
        if not tok:
            continue
        m = re.fullmatch(r"(\d+)\s*[-–]\s*(\d+)", tok)
        if m and int(m.group(1)) <= int(m.group(2)) <= 99:
            for v in range(int(m.group(1)), int(m.group(2)) + 1):
                n = _name_zu(info, f"Vers {v}")
                (namen.append(n) if n is not None else unbekannt.append(str(v)))
            continue
        t = tok.casefold()
        if re.fullmatch(r"\d+[a-z]?", t):
            n = _name_zu(info, f"Vers {t}")
        elif t in ("r", "ref", "refrain", "chorus", "kehrvers", "kv"):
            n = refrains[0] if refrains else None
        elif re.fullmatch(r"r\d+", t):
            n = _name_zu(info, f"Refrain {t[1:]}")
        elif t in ("b", "bridge", "brücke"):
            n = _name_zu(info, "Bridge")
        else:
            n = _name_zu(info, tok)
        (namen.append(n) if n is not None else unbekannt.append(tok))
    # "Vers 1" "Refrain" als zwei Woerter: "Vers" allein ist unbekannt, die Zahl danach passt
    if unbekannt and all(u.casefold() in ("vers", "strophe", "v") for u in unbekannt):
        unbekannt = []
    return namen, unbekannt


def folien(info: dict, namen: list[str]) -> list[Folie]:
    """Teilnamen -> Folien in Reihenfolge (Teile ohne Folien fallen weg)."""
    anzahl = {}
    for n, z in info["teile"]:
        anzahl.setdefault(n, z)
    return [(n, k) for n in namen for k in range(1, anzahl.get(n, 0) + 1)]


def seite_fuer(sb_folge: list[Folie], ziel: Folie, ab: int = 0) -> int | None:
    """Seite (ab 1) in SongBeamers Folge, die die Folie ``ziel`` zeigt - bevorzugt die erste
    nach Seite ``ab`` (wiederholter Refrain), sonst die erste ueberhaupt. None: nicht dabei."""
    treffer = [i + 1 for i, f in enumerate(sb_folge) if f == ziel]
    return next((s for s in treffer if s > ab), treffer[0] if treffer else None)


def text(namen: list[str], info: dict | None = None) -> str:
    return " ".join(kurz(n, info) for n in namen)
