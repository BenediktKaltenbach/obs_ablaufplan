"""Ablauf-Datei wurde geaendert: Welche neue Zeile war vorher welche? (Nutzer, 02.01.2027)

Damit behalten Punkte ihre Einstellungen (Kamera, Mikros, Lied, Medien), auch wenn in Word eine Zeile
dazukommt, wegfaellt, verschoben oder umformuliert wird. Reine Textarbeit, schaltet nichts.
"""

from __future__ import annotations

import difflib
import re

from abgleich import normalisiere

AEHNLICH = 0.6  # ab so viel Aehnlichkeit gilt eine Zeile an derselben Stelle als umformuliert


def vergleichen(alt: list[str], neu: list[str]) -> dict[int, int]:
    """-> {Index neu: Index alt}. Fehlt ein neuer Index, ist die Zeile neu; fehlt ein alter, ist sie weg."""
    paare: dict[int, int] = {}
    luecken = []
    for art, a1, a2, n1, n2 in difflib.SequenceMatcher(None, alt, neu, autojunk=False).get_opcodes():
        if art == "equal":
            paare.update(zip(range(n1, n2), range(a1, a2)))
        else:
            luecken.append((range(a1, a2), range(n1, n2)))
    frei = [a for a in range(len(alt)) if a not in paare.values()]
    for n in range(len(neu)):  # woanders hin verschoben: gleicher Text
        if n not in paare:
            a = next((a for a in frei if alt[a] == neu[n]), None)
            if a is not None:
                paare[n] = a
                frei.remove(a)
    for alte, neue in luecken:  # an derselben Stelle umformuliert
        moeglich = sorted(((difflib.SequenceMatcher(None, normalisiere(alt[a]), normalisiere(neu[n])).ratio(), -abs(
            (a - alte.start) - (n - neue.start)), a, n) for a in alte for n in neue if a in frei and n not in paare), reverse=True)
        for wert, _, a, n in moeglich:
            if wert >= AEHNLICH and a in frei and n not in paare:
                paare[n] = a
                frei.remove(a)
    return paare


def _nummern(text: str) -> list[str]:
    return re.findall(r"\d+", re.sub(r"\([^)]*\)?", " ", text))


def gleiches_lied(alt: str, neu: str) -> tuple[bool, bool]:
    """Zeile umformuliert: (ist es noch dasselbe Lied?, sind es noch dieselben Strophen?). Im Zweifel nein,
    dann wird neu zugeordnet. Zusaetze in Klammern (Namen) zaehlen nicht."""
    a, n = _nummern(alt), _nummern(neu)
    def worte(t):
        return [w for w in normalisiere(re.sub(r"\([^)]*\)?", " ", t)).split() if not w.isdigit()]
    lied = worte(alt) == worte(neu) and a[:1] == n[:1]
    return lied, lied and a == n
