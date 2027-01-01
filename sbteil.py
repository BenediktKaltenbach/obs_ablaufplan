"""SongBeamer-Teil der Handy-App: Folien des laufenden Lieds, Plan, H und B.

Liest SongBeamers lebenden Plan (Autosave.col) und die .sng des geladenen Lieds. Befehle gehen
ueber den Mailslot (songbeamer.py) wie beim Ablauf.
"""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path, PureWindowsPath

import sbplan

BILD_BREITE = 480  # fuer die Folien-Kacheln reicht das; spart WLAN
# Bilder, die Pillow/der Browser als Vorschau zeigen (aus der einen Liste; TIFF/HEIC ohne Vorschau)
BILD_ENDUNGEN = tuple(sorted(sbplan.ENDUNGEN["bild"] - {".tif", ".tiff", ".heic"}))

log = logging.getLogger("liedfilter")


def _hintergrund_ordner() -> Path | None:
    try:
        from einstellungen import songbeamer_ordner
        return songbeamer_ordner("HintergrundBaseDir")
    except Exception:
        return None


def _standard_hintergrund() -> str:
    try:
        from einstellungen import songbeamer_ini_wert
        return songbeamer_ini_wert("BackgroundImages", "DefaultBackground") or ""
    except Exception:
        return ""


def _nur_standard() -> bool:
    """SongBeamer-Einstellung "immer den Standardhintergrund" (der im Lied hinterlegte zaehlt nicht)."""
    try:
        from einstellungen import songbeamer_schalter
        return songbeamer_schalter("Song.ForceDefaultBackground") is True
    except Exception:
        return False


class SbTeil:
    def __init__(self, songbeamer=None, hintergrund_ordner: Path | None = None, standard: str | None = None,
                 nur_standard: bool | None = None):
        """standard/nur_standard: fuer Tests; sonst aus SongBeamers Einstellungen, bei jedem Liedwechsel neu."""
        self._fest = (standard, nur_standard)
        self.nur_standard = False
        self._fuer: str | None = None
        self.songbeamer = songbeamer  # songbeamer.SongBeamer oder Ersatz fuer Tests
        self.hintergrund_ordner = hintergrund_ordner if hintergrund_ordner is not None else _hintergrund_ordner()
        self.standard = ""
        self._einstellungen_lesen()
        self._bild: Path | None = None  # Hintergrund des laufenden Lieds
        self._ton = None                 # tonspieler.Tonspieler, erst beim ersten Abspielen
        self._medium_jetzt: tuple[str, str] = ("", "")  # (typ, pfad) des laufenden Mediums
        self._cache: dict[tuple, bytes] = {}
        self._lock = threading.Lock()
        # Aus der App hinzugefuegte Lieder (Datei, Zeit): SongBeamer schreibt Autosave.col erst spaeter, bis dahin
        # haengen wir sie selbst hinten an die Liste (sonst fehlen sie in der App und haben keine Folien)
        self._dazu: list[tuple[str, float]] = []

    def _einstellungen_lesen(self) -> None:
        standard, nur = self._fest
        self.standard = standard if standard is not None else _standard_hintergrund()
        self.nur_standard = nur if nur is not None else (standard is None and _nur_standard())

    def _finden(self, name: str, lied: str) -> Path | None:
        """Hintergrund wie SongBeamer: absolut, relativ zum Hintergrund-Ordner, zum Lied; sonst Standard.
        Ist in SongBeamer der Standard erzwungen, zaehlt der im Lied hinterlegte nicht."""
        if lied != self._fuer:  # neues Lied: Einstellungen koennen sich geaendert haben
            self._fuer = lied
            self._einstellungen_lesen()
        for n in ((self.standard,) if self.nur_standard else (name, self.standard)):
            if not n or n.lower().startswith(("color:", "colour:")) or not n.lower().endswith(BILD_ENDUNGEN):
                continue
            p = Path(n)
            for kandidat in ([p] if p.is_absolute() else
                             [x / p for x in (self.hintergrund_ordner, Path(lied).parent) if x is not None]):
                try:
                    if kandidat.is_file():
                        return kandidat
                except OSError:
                    pass
        return None

    def hintergrund_jpeg(self) -> bytes | None:
        """Hintergrund des laufenden Lieds, verkleinert (JPEG), oder None."""
        return self._jpeg(self._bild, getattr(self, "_breite", BILD_BREITE))

    def folie_jpeg(self, n: int) -> bytes | None:
        """Folie n (ab 1) der laufenden Praesentation aus SongBeamers eigenen Vorschaubildern."""
        folien = getattr(self, "_medienfolien", [])
        return self._jpeg(folien[n - 1], BILD_BREITE) if 1 <= n <= len(folien) else None

    def _jpeg(self, p: Path | None, breite: int) -> bytes | None:
        if p is None:
            return None
        try:
            st = p.stat()
        except OSError:
            return None
        schluessel = (str(p), st.st_mtime_ns, st.st_size, breite)
        with self._lock:
            if schluessel in self._cache:
                return self._cache[schluessel]
        try:
            from hilfen import jpeg_verkleinert
            bild = jpeg_verkleinert(p, breite, qualitaet=70)
        except Exception as fehler:
            log.warning("SongBeamer-Teil: Hintergrund %s nicht lesbar: %s", p.name, fehler)
            return None
        with self._lock:
            if len(self._cache) > 20:
                self._cache.clear()
            self._cache[schluessel] = bild
        return bild

    def plan(self) -> list[dict]:
        """SongBeamers Plan wie in der App: Autosave.col plus eben Hinzugefuegtes (auch fuer die Auswahl im Ablauf)."""
        return self._plan()

    def _plan(self) -> list[dict]:
        try:
            plan = list(sbplan.aktueller_plan()[1])
        except Exception as fehler:  # nie die Seite blockieren
            log.warning("SongBeamer-Teil: Plan nicht gelesen: %s", fehler)
            plan = []
        drin = {str(e["datei"]).casefold() for e in plan if e.get("datei")}
        jetzt = time.time()
        with self._lock:  # steht es in der Plan-Datei (oder ist es alt), brauchen wir es nicht mehr
            self._dazu = [(d, z) for d, z in self._dazu if d.casefold() not in drin and jetzt - z < 6 * 3600]
            dazu = list(self._dazu)
        for d, _ in dazu:
            plan.append({"nr": len(plan), "caption": Path(d).stem, "caption_anzeige": Path(d).stem, "datei": d,
                         "datei_roh": d, "existiert": Path(d).is_file(), "typ": sbplan.typ_von(d), "vers_order": None,
                         "vers_stop": None, "farbe": None, "diashow_dateien": [], "neu": True})
        return plan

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
        bild = None
        medium = None
        medienfolien: list[Path] = []
        titel = z.get("datei", "")
        e = next((x for x in plan if x["nr"] == aktuell), None)
        pfad = z.get("pfad") or ""
        if e is None and pfad and z.get("typ") not in ("", "lied"):
            # Bild/PowerPoint/Video, das (noch) nicht in Autosave.col steht – SongBeamer schreibt sie erst spaeter
            e = {"typ": z.get("typ"), "datei": pfad, "datei_roh": pfad, "existiert": Path(pfad).exists(),
                 "caption_anzeige": PureWindowsPath(pfad).stem}
        if e is not None:
            titel = e["caption_anzeige"]
            if e["typ"] == "lied" and e["existiert"]:
                try:
                    folien = sbplan.folien_mit_text(e["datei"], e["vers_order"], e["vers_stop"])
                    bild = self._finden(sbplan.sng_info(e["datei"]).get("hintergrund", ""), e["datei"])
                except (OSError, ValueError) as fehler:
                    log.warning("SongBeamer-Teil: %s nicht gelesen: %s", e["datei"], fehler)
            elif e["typ"] != "lied":  # Bild/PowerPoint/Video: in der App zeigen bzw. bedienen (Nutzer, 23.12.2026)
                medium = {"typ": e["typ"], "datei": PureWindowsPath(e["datei"] or e["datei_roh"]).name}
                if e["typ"] == "bild" and e["existiert"] and Path(e["datei"]).suffix.lower() in BILD_ENDUNGEN:
                    bild = Path(e["datei"])
                elif e["typ"] == "praesentation" and e["existiert"]:
                    # Folien als Kacheln wie bei Liedern (Nutzer, 23.12.2026): SongBeamers eigene Vorschaubilder
                    try:
                        medienfolien = sbplan.folien_vorschau(e["datei"])
                    except OSError:
                        medienfolien = []
                    if medienfolien:
                        try:
                            medium["k"] = f"{abs(hash(tuple((str(p), p.stat().st_mtime_ns) for p in medienfolien))) % 10**9}"
                        except OSError:
                            medium["k"] = "0"
                    medium["folien"] = len(medienfolien)
        self._medienfolien = medienfolien
        self._medium_jetzt = (e["typ"], e["datei"] or "") if medium and e is not None else ("", "")
        self._bild = bild
        self._breite = 1280 if medium else BILD_BREITE  # laufendes Bild gross, Lied-Hintergrund klein
        kennung = ""
        if bild is not None:
            try:
                kennung = f"{abs(hash((str(bild), bild.stat().st_mtime_ns))) % 10**9}"
            except OSError:
                pass
        return {
            "verbunden": bool(z.get("verbunden")), "meldet": bool(z.get("meldet", True)), "laeuft": z.get("laeuft", True),
            "bild": kennung,  # leer = kein Hintergrund; sonst /sb/hintergrund?k=<kennung>
            "seite": z.get("seite"), "schwarz": bool(z.get("schwarz")), "hintergrund": bool(z.get("hintergrund")),
            "titel": titel, "aktuell": aktuell, "folien": folien, "medium": medium, "ton": self.ton_stand(),
            "video": self.video_stand(z),
            "plan": [{"nr": x["nr"], "titel": x["caption_anzeige"], "typ": x["typ"], "ok": x["existiert"],
                      "neu": bool(x.get("neu"))} for x in plan],
        }

    # --- Ton: Audio spielt das Plugin selbst (SongBeamer hat dafuer keinen Fernbefehl, 24.12.2026) ------
    def tonspieler(self):
        if self._ton is None:
            from tonspieler import Tonspieler
            self._ton = Tonspieler()
        return self._ton

    def ton_stand(self) -> dict | None:
        """Was das Plugin gerade abspielt (None = nichts): Name, Position, Dauer - auch wenn SongBeamer
        inzwischen etwas anderes zeigt, damit man es in der App stoppen kann."""
        if self._ton is None or not self._ton.datei:
            return None
        datei = self._ton.datei
        z = self._ton.zustand()
        if not self._ton.datei:  # gerade zu Ende gespielt
            return None
        return {"datei": PureWindowsPath(datei).name, "pfad_gleich": bool(self._medium_jetzt[1])
                and PureWindowsPath(self._medium_jetzt[1]) == PureWindowsPath(datei), **z}

    def video_stand(self, z: dict) -> dict | None:
        """Laufendes Video: Zeit seit unserem Start (SongBeamer meldet keine Position) und Laenge der Datei."""
        typ, pfad = self._medium_jetzt
        if typ != "video" or z.get("video_s") is None:
            return None
        try:
            dauer = self.tonspieler().laenge_s(pfad) or 0
        except Exception:
            dauer = 0
        pos = z["video_s"]
        return {"pos_s": min(pos, dauer) if dauer else pos, "dauer_s": dauer, "fertig": bool(dauer) and pos >= dauer}

    def befehl(self, b: dict) -> bool:
        a0 = str(b.get("aktion", ""))
        typ, pfad = self._medium_jetzt
        if a0 == "sb_video_start" and typ == "audio":
            return self.tonspieler().abspielen(pfad)
        if a0 == "sb_ton_stop" or (a0 == "sb_video_stop" and typ == "audio"):
            return self._ton is None or self._ton.stoppen()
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
        if a == "sb_medium" and b.get("zeigen"):  # Bild/PowerPoint sofort zeigen (wie Antippen im Plan)
            datei = str(b.get("datei") or "")
            return bool(datei) and sb.senden("LoadItem", datei)
        if a in ("sb_hinzufuegen", "sb_medium"):  # hinten an den SongBeamer-Plan (Befehl, Plan-Datei bleibt unberuehrt)
            datei = str(b.get("datei") or "")
            if not datei:
                return False
            if any(x["datei"] and PureWindowsPath(x["datei"]) == PureWindowsPath(datei) for x in self._plan()):
                return True  # steht schon drin
            ok = sb.senden("AddItemIfNotExists", datei)
            if ok:
                with self._lock:
                    self._dazu.append((datei, time.time()))
            return ok
        einfach = {"sb_h": "Presenter_BGOnly", "sb_b": "Presenter_Black",
                   "sb_weiter": "Presenter_NextPage", "sb_zurueck": "Presenter_PrevPage",
                   "sb_naechstes_lied": "Presenter_NextSong",  # Stream Deck (Nutzer, 24.12.2026)
                   # Video ([songbeamer] video_start/video_stop wie im Ablauf)
                   "sb_video_start": getattr(sb, "video_start", "Presenter_VideoPlay"),
                   "sb_video_stop": getattr(sb, "video_stop", "Presenter_VideoStop")}
        if a in einfach:
            return sb.senden(einfach[a])
        return False
