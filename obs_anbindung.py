"""Anbindung an OBS ueber den eingebauten WebSocket-Server (obs-websocket v5).

In OBS einschalten: Werkzeuge -> WebSocket-Servereinstellungen ->
"WebSocket-Server aktivieren". Port und Passwort liest dieses Programm selbst
aus der OBS-Konfiguration, solange in einstellungen.toml nichts anderes steht.
"""

from __future__ import annotations

import base64
import io
import json
import logging
import os
import time
from pathlib import Path

import obsws_python as obsws
from PIL import Image

from einstellungen import Einstellungen

log = logging.getLogger("liedfilter")

WEIT_WEG = -20000.0  # Position der Lesekopie, weit ausserhalb jeder Leinwand


def _obs_websocket_konfiguration() -> dict:
    """Port/Passwort des WebSocket-Servers. Neuere OBS-Versionen speichern sie in
    plugin_config/obs-websocket/config.json, aeltere (z. B. 30.1) in global.ini [OBSWebSocket]."""
    basis = Path(os.environ.get("APPDATA", "")) / "obs-studio"
    try:
        return json.loads((basis / "plugin_config/obs-websocket/config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    import configparser
    ini = configparser.RawConfigParser(strict=False)
    ini.optionxform = str
    try:
        ini.read_string((basis / "global.ini").read_text(encoding="utf-8-sig", errors="replace"))
        ws = ini["OBSWebSocket"]
    except (OSError, KeyError, configparser.Error):
        return {}
    ja = lambda wert: str(wert).strip().lower() in ("true", "1")
    konf = {}
    if "ServerEnabled" in ws:
        konf["server_enabled"] = ja(ws["ServerEnabled"])
    if "ServerPort" in ws and ws["ServerPort"].strip().isdigit():
        konf["server_port"] = int(ws["ServerPort"])
    if "AuthRequired" in ws:
        konf["auth_required"] = ja(ws["AuthRequired"])
    if "ServerPassword" in ws:
        konf["server_password"] = ws["ServerPassword"]
    return konf


def _szene_duplizieren() -> bool:
    """Studiomodus-Option "Szene duplizieren" (Standard: an). Dann zeigt das Programm eine
    eigene Kopie der Szene - Aenderungen kommen erst mit der naechsten Ueberblendung an."""
    import configparser
    ini = configparser.RawConfigParser(strict=False)
    ini.optionxform = str
    try:
        ini.read_string((Path(os.environ.get("APPDATA", "")) / "obs-studio/global.ini")
                        .read_text(encoding="utf-8-sig", errors="replace"))
        return ini.get("BasicWindow", "SceneDuplicationMode", fallback="true").strip().lower() in ("true", "1")
    except (OSError, configparser.Error):
        return True


def neuer_client(e: Einstellungen):
    """Eigene WebSocket-Verbindung (z. B. fuer das Live-Bild am Handy) mit denselben Zugangsdaten."""
    konf = _obs_websocket_konfiguration()
    port = e.obs_port or int(konf.get("server_port", 4455))
    passwort = e.obs_passwort or (konf.get("server_password", "") if konf.get("auth_required") else "")
    logging.getLogger("obsws_python").setLevel(logging.CRITICAL)
    return obsws.ReqClient(host=e.obs_host, port=port, password=passwort, timeout=3)


def neuer_pegel_client(e: Einstellungen, melden):
    """Eigene Verbindung, die nur die Pegel der Audioquellen empfaengt (InputVolumeMeters, alle 50 ms).
    melden(inputs) kommt aus deren Faden; Schliessen ueber client.base_client.ws.close()."""
    konf = _obs_websocket_konfiguration()
    port = e.obs_port or int(konf.get("server_port", 4455))
    passwort = e.obs_passwort or (konf.get("server_password", "") if konf.get("auth_required") else "")
    logging.getLogger("obsws_python").setLevel(logging.CRITICAL)
    client = obsws.EventClient(host=e.obs_host, port=port, password=passwort, timeout=3,
                               subs=obsws.Subs.INPUTVOLUMEMETERS)

    def on_input_volume_meters(daten):
        melden(getattr(daten, "inputs", None) or [])

    client.callback.register(on_input_volume_meters)
    return client


class Obs:
    def __init__(self, e: Einstellungen):
        self.e = e
        self._ohne_bild_gemeldet = False
        self._duplizieren = _szene_duplizieren()
        self._vorschau_zurueck: tuple[float, str] | None = None
        konf = _obs_websocket_konfiguration()
        if konf and not konf.get("server_enabled", True):
            log.warning("Der WebSocket-Server ist in OBS ausgeschaltet "
                        "(Werkzeuge -> WebSocket-Servereinstellungen).")
        port = e.obs_port or int(konf.get("server_port", 4455))
        passwort = e.obs_passwort or (konf.get("server_password", "") if konf.get("auth_required") else "")
        logging.getLogger("obsws_python").setLevel(logging.CRITICAL)
        self.client = obsws.ReqClient(host=e.obs_host, port=port, password=passwort, timeout=3)
        # Scheitert etwas nach dem Verbinden (z. B. Code 207, weil OBS gerade beendet wird),
        # muss die Verbindung wieder zu: Der Aufrufer bekommt kein Objekt und kann sie nicht
        # schliessen, und OBS wartet beim Beenden, bis jede WebSocket-Verbindung zu ist.
        try:
            self.lesequelle = e.lesequelle or e.quelle
            self.ziele, self._eltern, lesekopien = self._finde_szenenelemente()
            if not self.ziele:
                raise RuntimeError(f"Die Quelle '{e.quelle}' kommt in keiner Szene vor.")
            log.info("Schalte '%s' in: %s", e.quelle, ", ".join(s for s, _ in self.ziele))
            # Auch wenn eine ganze Szene geschaltet wird (quelle = Szene, lesequelle = die
            # NDI-Quelle darin): Die Lesekopie der NDI-Quelle steht neben dem geschalteten
            # Element und bleibt aktiv, wenn es aus ist.
            self._lesekopien_sicherstellen(lesekopien)
        except BaseException:
            self.schliessen()
            raise

    def _anfrage(self, typ: str, daten: dict | None = None) -> dict:
        return self.client.send(typ, daten, raw=True) or {}

    @staticmethod
    def _ist_lesekopie(el: dict) -> bool:
        return el.get("sceneItemTransform", {}).get("positionX", 0) <= WEIT_WEG / 2

    def _finde_szenenelemente(self) -> tuple[list[tuple[str, int]], set[str], set[str]]:
        """Liefert die zu schaltenden Elemente, die Szenen, in denen sie (auch ueber
        Gruppen) vorkommen, und die Szenen, die schon eine Lesekopie haben."""
        ziele, eltern, lesekopien = [], set(), set()
        for szene in self._anfrage("GetSceneList")["scenes"]:
            name = szene["sceneName"]
            if self.e.szenen and name not in self.e.szenen:
                continue
            for el in self._anfrage("GetSceneItemList", {"sceneName": name})["sceneItems"]:
                if el["sourceName"] == self.lesequelle and self._ist_lesekopie(el):
                    lesekopien.add(name)
                elif el["sourceName"] == self.e.quelle:
                    ziele.append((name, el["sceneItemId"]))
                    eltern.add(name)
                elif el.get("isGroup"):
                    gruppe = el["sourceName"]
                    for gel in self._anfrage("GetGroupSceneItemList", {"sceneName": gruppe})["sceneItems"]:
                        if gel["sourceName"] == self.e.quelle and not self._ist_lesekopie(gel):
                            ziele.append((gruppe, gel["sceneItemId"]))
                            eltern.add(name)
        # Gruppen koennen in mehreren Szenen vorkommen -> doppelte Eintraege entfernen
        return list(dict.fromkeys(ziele)), eltern, lesekopien

    def _lesekopien_sicherstellen(self, vorhanden: set[str]) -> None:
        """Eine ausgeblendete Quelle rendert OBS nicht mehr - Screenshots zeigen dann
        nur das letzte Standbild. Deshalb steht in jeder Szene eine zweite Instanz
        derselben Quelle weit ausserhalb des Bildes: immer aktiv, im Stream unsichtbar."""
        for szene in sorted(self._eltern - vorhanden):
            el = self._anfrage("CreateSceneItem", {"sceneName": szene, "sourceName": self.lesequelle,
                                                   "sceneItemEnabled": True})["sceneItemId"]
            self._anfrage("SetSceneItemTransform", {"sceneName": szene, "sceneItemId": el,
                          "sceneItemTransform": {"positionX": WEIT_WEG, "positionY": WEIT_WEG}})
            self._anfrage("SetSceneItemIndex", {"sceneName": szene, "sceneItemId": el, "sceneItemIndex": 0})
            self._anfrage("SetSceneItemLocked", {"sceneName": szene, "sceneItemId": el, "sceneItemLocked": True})
            log.info("Lesekopie von '%s' in Szene '%s' angelegt (ausserhalb des Bildes, gesperrt)",
                     self.lesequelle, szene)

    def setze_sichtbar(self, an: bool) -> None:
        for szene, element in self.ziele:
            self._anfrage("SetSceneItemEnabled",
                          {"sceneName": szene, "sceneItemId": element, "sceneItemEnabled": an})
        try:
            self._programm_auffrischen()
        except Exception as fehler:  # Auffrischen ist Zugabe - das Schalten selbst ist passiert
            log.warning("Programm nicht neu aufgerufen: %s", fehler)

    def _zeigt_ziel(self, szene: str, gesehen: set[str]) -> bool:
        """Steckt eines der geschalteten Elemente (sichtbar eingebunden) in dieser Szene?"""
        if szene in self._eltern:
            return True
        gesehen.add(szene)
        for el in self._anfrage("GetSceneItemList", {"sceneName": szene}).get("sceneItems", []):
            if (el.get("sceneItemEnabled") and el.get("sourceType") == "OBS_SOURCE_TYPE_SCENE"
                    and el["sourceName"] not in gesehen and self._zeigt_ziel(el["sourceName"], gesehen)):
                return True
        return False

    def _programm_auffrischen(self) -> None:
        """Studiomodus mit "Szene duplizieren": Das Programm laeuft auf einer Kopie und sieht die
        Aenderung erst nach einer Ueberblendung. Deshalb die laufende Szene neu aufrufen (mit dem
        eingestellten Uebergang) und danach die Vorschau zuruecksetzen - "Szenen nach dem
        Uebergang tauschen" haette sie sonst auf die Programmszene gesetzt."""
        if not self._duplizieren or not self._anfrage("GetStudioModeEnabled").get("studioModeEnabled"):
            return
        liste = self._anfrage("GetSceneList")
        programm, vorschau = liste.get("currentProgramSceneName"), liste.get("currentPreviewSceneName")
        if not programm or not self._zeigt_ziel(programm, set()):
            return  # die laufende Szene zeigt die Liedtexte gar nicht - naechste Ueberblendung reicht
        try:
            dauer = (self._anfrage("GetCurrentSceneTransition").get("transitionDuration") or 0) / 1000
        except Exception:
            dauer = 1.0
        self._anfrage("SetCurrentProgramScene", {"sceneName": programm})
        log.info("Programm '%s' neu aufgerufen, damit die Liedtexte-Aenderung live ankommt", programm)
        if vorschau and vorschau != programm:
            self._vorschau_zurueck = (time.monotonic() + dauer + 0.3, vorschau)

    def nachlauf(self) -> None:
        """Regelmaessig aus dem Hauptfaden: die Vorschau nach dem Neu-Aufrufen zuruecksetzen."""
        if self._vorschau_zurueck and time.monotonic() >= self._vorschau_zurueck[0]:
            vorschau, self._vorschau_zurueck = self._vorschau_zurueck[1], None
            try:
                self._anfrage("SetCurrentPreviewScene", {"sceneName": vorschau})
            except Exception as fehler:
                log.warning("Vorschau nicht zurueckgesetzt: %s", fehler)

    def bild(self, breite: int) -> Image.Image:
        try:
            antwort = self._anfrage("GetSourceScreenshot", {
                "sourceName": self.lesequelle, "imageFormat": "jpg",
                "imageWidth": breite, "imageCompressionQuality": 85,
            })
        except Exception as fehler:
            # 702 = Quelle liefert kein Bild (SongBeamer noch nicht offen, NDI sendet nicht).
            # Das ist kein Verbindungsfehler, sondern "nichts zu sehen" = schwarz.
            if getattr(fehler, "code", None) == 702 or "code 702" in str(fehler):
                if not self._ohne_bild_gemeldet:
                    log.info("Quelle %r liefert kein Bild - behandle als schwarz", self.lesequelle)
                    self._ohne_bild_gemeldet = True
                return Image.new("RGB", (breite, breite * 9 // 16))
            raise
        self._ohne_bild_gemeldet = False
        daten = antwort["imageData"].split(",", 1)[1]
        return Image.open(io.BytesIO(base64.b64decode(daten))).convert("RGB")

    # --- fuer das Ablauf-Dock ---------------------------------------------------
    def szenen(self) -> tuple[list[str], str]:
        """Szenennamen in der Reihenfolge der OBS-Liste und die Szene, die gerade live ist."""
        antwort = self._anfrage("GetSceneList")
        namen = [s["sceneName"] for s in reversed(antwort["scenes"])]  # OBS liefert von unten nach oben
        return namen, antwort.get("currentProgramSceneName", "")

    def schalte_szene(self, name: str) -> None:
        """Szene live schalten (im Studiomodus: ins Programm)."""
        self._anfrage("SetCurrentProgramScene", {"sceneName": name})
        log.info("Szene '%s' live geschaltet", name)

    def setze_vorschau(self, name: str) -> bool:
        """Szene in die Vorschau legen - nur im Studiomodus (False: Studiomodus ist aus)."""
        if not self._anfrage("GetStudioModeEnabled").get("studioModeEnabled"):
            return False
        self._anfrage("SetCurrentPreviewScene", {"sceneName": name})
        return True

    def setze_startzeit(self, szene: str, zeit: str) -> list[str]:
        """Die erste Uhrzeit in den Textquellen der Szene durch zeit ersetzen
        ("Um 10:00 geht es los"). Rueckgabe: geaenderte Quellen."""
        from ablauf import ZEIT_RE
        geaendert = []
        for el in self._anfrage("GetSceneItemList", {"sceneName": szene})["sceneItems"]:
            if not str(el.get("inputKind") or "").startswith(("text_gdiplus", "text_ft2")):
                continue
            name = el["sourceName"]
            alt = self._anfrage("GetInputSettings", {"inputName": name})["inputSettings"].get("text", "")
            neu = ZEIT_RE.sub(zeit, alt, count=1)
            if neu != alt:
                self._anfrage("SetInputSettings", {"inputName": name, "inputSettings": {"text": neu},
                                                   "overlay": True})
                geaendert.append(name)
        return geaendert

    def sendung_status(self) -> dict:
        """Laufen Stream und Aufnahme gerade?"""
        return {"stream": bool(self._anfrage("GetStreamStatus").get("outputActive")),
                "aufnahme": bool(self._anfrage("GetRecordStatus").get("outputActive"))}

    def stream_starten(self) -> bool:
        """Stream starten (wie der Knopf in OBS). Mit YouTube-Konto muss in "Uebertragung
        verwalten" eine Uebertragung vorbereitet sein, sonst startet OBS nicht. True = Befehl ging raus."""
        if self._anfrage("GetStreamStatus").get("outputActive"):
            return False
        self._anfrage("StartStream")
        log.info("OBS: Stream gestartet")
        return True

    def aufnahme_schalten(self, an: bool) -> bool:
        """Aufnahme starten/beenden, falls sie nicht schon so steht. True = geschaltet."""
        if bool(self._anfrage("GetRecordStatus").get("outputActive")) == an:
            return False
        self._anfrage("StartRecord" if an else "StopRecord")
        log.info("OBS: Aufnahme %s", "gestartet" if an else "beendet")
        return True

    def sendung_beenden(self, aufnahme: bool = True) -> list[str]:
        """Stream (und auf Wunsch die Aufnahme) beenden, soweit sie laufen. Mit Stream-Verzoegerung
        sendet OBS den Rest noch aus. Die YouTube-Uebertragung beendet YouTube selbst etwa 1 min
        spaeter, wenn bei "Uebertragung verwalten" "Automatisches Beenden" angehakt war - dafuer
        gibt es in obs-websocket keinen eigenen Befehl. Rueckgabe: was beendet wurde."""
        beendet = []
        if self._anfrage("GetStreamStatus").get("outputActive"):
            self._anfrage("StopStream")
            beendet.append("Stream")
        if aufnahme and self._anfrage("GetRecordStatus").get("outputActive"):
            self._anfrage("StopRecord")
            beendet.append("Aufnahme")
        log.info("OBS: beendet: %s", ", ".join(beendet) or "nichts")
        return beendet

    def schliessen(self) -> None:
        try:
            self.client.disconnect()
        except Exception:
            pass
