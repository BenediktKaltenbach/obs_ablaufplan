"""Werks-Zuordnung Parameter -> Control Change des Yamaha 01V96 (Version 2 / 01V96i).

Quelle: 01V96i Reference Manual, Anhang "Initial Parameter to Control Change Table"
(S. 157-172). Das 01V96 V2 hat dieselbe Tabelle; in der Kirche bestaetigt (20.12.2026):
Fader Kanal 3 = CC 3/35, ON Kanal 5/6 = CC 68/69 auf MIDI-Kanal 1.

Gilt nur, solange am Pult MIDI -> CTL ASGN die Werkstabelle steht (Modus TABLE, nicht NRPN).
Eingangskanaele 1-32. Jeder Parameter: (MIDI-Kanal 1-16, Controller-Nummer).
Paare *_h/*_l: grober und feiner Teil (14 bit, h = obere 7 bit).
"""

from __future__ import annotations

BAENDER = ("low", "lomid", "himid", "high")

# erster MIDI-Kanal je Gruppe (Eingang 1-24; Eingang 25-32 liegt einen MIDI-Kanal weiter)
_GRUPPEN = {"": 1, "low": 3, "lomid": 5, "himid": 7, "high": 9, "att": 11, "eq": 13}


def _pan_nr(i: int) -> int:
    """Nummern-Folge ab 89 (Pan, Q, EQ ON); CC 96-101 sind fuer NRPN/RPN frei gelassen."""
    return 88 + i if i <= 7 else 94 + i


def adressen(kanal: int) -> dict[str, tuple[int, int]]:
    """Alle Parameter eines Eingangskanals (1-32) -> (MIDI-Kanal, CC). Leer bei anderen Nummern."""
    if not 1 <= kanal <= 32:
        return {}
    weiter, i = (0, kanal) if kanal <= 24 else (1, kanal - 24)
    m = {g: c + weiter for g, c in _GRUPPEN.items()}
    a = {"fader_h": (m[""], i), "fader_l": (m[""], i + 32), "on": (m[""], i + 63), "pan": (m[""], _pan_nr(i)),
         "att_h": (m["att"], i), "att_l": (m["att"], i + 32), "eq_on": (m["eq"], _pan_nr(i))}
    for b in BAENDER:
        a.update({f"{b}_g_h": (m[b], i), f"{b}_g_l": (m[b], i + 32), f"{b}_f": (m[b], i + 63), f"{b}_q": (m[b], _pan_nr(i))})
    return a


def rueckwaerts() -> dict[tuple[int, int], tuple[int, str]]:
    """(MIDI-Kanal, CC) -> (Eingangskanal, Parameter)."""
    r = {}
    for k in range(1, 33):
        for p, adr in adressen(k).items():
            r[adr] = (k, p)
    return r
