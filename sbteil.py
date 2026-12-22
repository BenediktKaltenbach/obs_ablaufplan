"""SongBeamer-Teil der Handy-App: Folien des laufenden Lieds, Plan, H und B.

Liest SongBeamers lebenden Plan (Autosave.col) und die .sng des geladenen Lieds. Befehle gehen
ueber den Mailslot (songbeamer.py) wie beim Ablauf.
"""

from __future__ import annotations

import logging
from pathlib import PureWindowsPath

import sbplan

log = logging.getLogger("liedfilter")


class SbTeil:
    def __init__(self, songbeamer=None):
        self.songbeamer = songbeamer  # songbeamer.SongBeamer oder Ersatz fuer Tests

    def _plan(self) -> list[dict]:
        try:
            return sbplan.aktueller_plan()[1]
        except Exception as fehler:  # nie die Seite blockieren
            log.warning("SongBeamer-Teil: Plan nicht gelesen: %s", fehler)
            return []

    def schnappschuss(self) -> dict:
        sb = self.songbeamer
        z = sb.zustand() if sb is not None else {"verbunden": False, "datei": "", "seite": None,
                                                    "schwarz": False, "hintergrund": False, "typ": ""}
        plan = self._plan()
        aktuell = None
        datei = (z.get("datei") or "").lower()
        if datei:
            aktuell = next((e["nr"] for e in plan if PureWindowsPath(e["datei"] or e["datei_roh"]).name.lower() == datei), None)
        folien: list[dict] = []
        titel = z.get("datei", "")
        e = next((x for x in plan if x["nr"] == aktuell), None)
        if e is not None:
            titel = e["caption_anzeige"]
            if e["typ"] == "lied" and e["existiert"]:
                try:
                    folien = sbplan.folien_mit_text(e["datei"], e["vers_order"], e["vers_stop"])
                except (OSError, ValueError) as fehler:
                    log.warning("SongBeamer-Teil: %s nicht gelesen: %s", e["datei"], fehler)
        return {
            "verbunden": bool(z.get("verbunden")), "meldet": bool(z.get("meldet", True)),
            "seite": z.get("seite"), "schwarz": bool(z.get("schwarz")), "hintergrund": bool(z.get("hintergrund")),
            "titel": titel, "aktuell": aktuell, "folien": folien,
            "plan": [{"nr": x["nr"], "titel": x["caption_anzeige"], "typ": x["typ"], "ok": x["existiert"]} for x in plan],
        }

    def befehl(self, b: dict) -> bool:
        sb = self.songbeamer
        if sb is None:
            return False
        a = str(b.get("aktion", ""))
        if a == "sb_seite":
            try:
                seite = int(b.get("seite"))
            except (TypeError, ValueError):
                return False
            return seite >= 1 and sb.senden("Presenter_SetPage", str(seite))
        if a == "sb_laden":
            e = next((x for x in self._plan() if x["nr"] == b.get("nr")), None)
            if e is None or not e["existiert"] or not e["datei"]:
                return False
            return sb.senden("LoadItem", e["datei"])
        einfach = {"sb_h": "Presenter_BGOnly", "sb_b": "Presenter_Black",
                   "sb_weiter": "Presenter_NextPage", "sb_zurueck": "Presenter_PrevPage"}
        if a in einfach:
            return sb.senden(einfach[a])
        return False
