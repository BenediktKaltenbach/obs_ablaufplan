"""Lernmodus fuer Kategorien: Was Menschen im Dock mehrmals gleich eingestellt haben, gilt
beim naechsten Ablauf von selbst.

Quelle sind die gespeicherten Listen (``ablauf_listen\\*.json``, eine je Ablauf-Datei):
  - Punkte mit ``kategorie_hand`` (im Dock von Hand gewaehlt) zaehlen.
  - Aeltere Listen ohne diese Markierung: ein Punkt zaehlt, wenn seine Kategorie von der
    Stichwort-Erkennung abweicht (das kann nur ein Mensch gewesen sein).
  - Vom Lernmodus selbst gesetzte Kategorien zaehlen nie (sonst bestaetigt er sich selbst).
Eine Regel gilt, wenn derselbe Punkttext in mindestens ``MINDESTENS`` Ablaeufen von Hand in
dieselbe Kategorie gelegt wurde und diese Kategorie mehr Stimmen hat als alle anderen
zusammen. Im Dock (Reiter Kategorien) laesst sich jede Regel mit x abschalten; das steht in
``gelernt.json``. Rangfolge beim Laden: Mensch im Dock > Gelerntes > Stichworte.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

log = logging.getLogger("liedfilter")

MINDESTENS = 2


def schluessel(text: str) -> str:
    """Punkttext vergleichbar machen: "Lesung: Lukas 1,26-38" -> "lesung",
    "Eingangslied: EG 1 Macht hoch die Tür" -> "eingangslied", "Musik zur Austeilung" bleibt."""
    t = text.split(":", 1)[0] if ":" in text[:40] else text
    t = re.sub(r"\(.*?\)", " ", t.casefold())
    t = re.sub(r"\b(eg|gl|nl|fl|nr|ps)\.?\s*\d+\w*", " ", t)
    t = re.sub(r"[^a-zäöüß ]+", " ", t)
    return " ".join(t.split()[:5])


def regeln(listen_ordner: Path, erkennen, aus: dict[str, str] | None = None) -> dict[str, dict]:
    """-> {schluessel: {"kategorie", "anzahl", "beispiel", "andere"}}. erkennen(text) ist die
    Stichwort-Erkennung (fuer aeltere Listen ohne Markierung)."""
    stimmen: dict[str, dict[str, set[str]]] = {}
    beispiel: dict[str, str] = {}
    for pfad in sorted(Path(listen_ordner).glob("*.json")):
        try:
            d = json.loads(pfad.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        datei = str(d.get("datei") or pfad.stem)
        for p in d.get("punkte", []):
            if not isinstance(p, dict) or p.get("anfang") or not p.get("kategorie") or p.get("kategorie_gelernt"):
                continue
            text = str(p.get("text", ""))
            hand = p.get("kategorie_hand")
            if hand is None:  # alte Liste: nur, was von der Erkennung abweicht
                hand = p["kategorie"] != erkennen(text)
            k = schluessel(text)
            if hand and k:
                stimmen.setdefault(k, {}).setdefault(p["kategorie"], set()).add(datei)
                beispiel.setdefault(k, text)
    erg = {}
    for k, je in stimmen.items():
        kat, dateien = max(je.items(), key=lambda kv: len(kv[1]))
        andere = sum(len(v) for x, v in je.items() if x != kat)
        if len(dateien) >= MINDESTENS and len(dateien) > andere:
            erg[k] = {"kategorie": kat, "anzahl": len(dateien), "beispiel": beispiel[k], "andere": andere,
                      "aus": (aus or {}).get(k) == kat}
    return erg


class Lernen:
    """Gelernte Regeln plus abgeschaltete (gelernt.json)."""

    def __init__(self, datei: Path, listen_ordner: Path, erkennen):
        self.datei, self.listen_ordner, self.erkennen = Path(datei), Path(listen_ordner), erkennen
        self.aus: dict[str, str] = {}
        self.an = True
        try:
            d = json.loads(self.datei.read_text(encoding="utf-8"))
            self.aus = {str(k): str(v) for k, v in d.get("aus", {}).items()}
            self.an = bool(d.get("an", True))
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as fehler:
            log.warning("Gelerntes nicht gelesen: %s", fehler)
        self.liste: dict[str, dict] = {}
        self.neu_lesen()

    def neu_lesen(self) -> None:
        try:
            self.liste = regeln(self.listen_ordner, self.erkennen, self.aus)
        except OSError as fehler:
            log.warning("Lernen: Listen nicht gelesen: %s", fehler)

    def kategorie(self, text: str) -> str | None:
        if not self.an:
            return None
        r = self.liste.get(schluessel(text))
        return r["kategorie"] if r and not r["aus"] else None

    def _speichern(self) -> None:
        try:
            neu = self.datei.with_suffix(".tmp")
            neu.write_text(json.dumps({"an": self.an, "aus": self.aus}, ensure_ascii=False, indent=1), encoding="utf-8")
            neu.replace(self.datei)
        except OSError as fehler:
            log.warning("Gelerntes nicht gespeichert: %s", fehler)

    def abschalten(self, k: str, wieder: bool = False) -> None:
        r = self.liste.get(k)
        if wieder:
            self.aus.pop(k, None)
        elif r:
            self.aus[k] = r["kategorie"]
        self._speichern()
        self.neu_lesen()

    def schalter(self, an: bool) -> None:
        self.an = bool(an)
        self._speichern()

    def schnappschuss(self) -> dict:
        return {"an": self.an, "mindestens": MINDESTENS,
                "regeln": [dict(r, schluessel=k) for k, r in sorted(self.liste.items(), key=lambda kv: kv[1]["beispiel"].casefold())]}
