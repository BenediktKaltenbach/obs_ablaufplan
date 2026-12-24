"""Audio-Dateien (mp3, wav ...) selbst abspielen - ueber Windows (MCI, winmm), nichts zu installieren.

SongBeamer hat fuer seinen Audio-Reiter keinen Fernbefehl (gesucht in SongBeamer.exe am 24.12.2026: nur
Presenter_VideoPlay/Video_Play, die bedienen den Video-Reiter). Deshalb spielt das Plugin Ton aus der App
selbst ab, ueber das Standard-Wiedergabegeraet von Windows (dasselbe wie SongBeamer, wenn dort nichts
anderes eingestellt ist). SongBeamer zeigt dabei nicht an, dass Musik laeuft (Nutzer, 24.12.2026: ok,
mit kleinem Hinweis in der App).

Alle MCI-Aufrufe laufen in einem eigenen Faden: MCI-Geraete gehoeren dem Faden, der sie geoeffnet hat.
"""
from __future__ import annotations

import ctypes
import logging
import queue
import threading
from pathlib import Path

log = logging.getLogger("liedfilter")
ALIAS = "regie_ton"


class Tonspieler:
    def __init__(self, mci=None):
        """mci: Ersatz fuer Tests (Funktion befehl -> Antworttext)."""
        self._mci_fn = mci
        self._auftraege: queue.Queue = queue.Queue()
        self._lock = threading.Lock()
        self.datei = ""          # was zuletzt gestartet wurde ("" = nichts offen)
        self.fehler = ""
        self._faden = threading.Thread(target=self._lauf, name="tonspieler", daemon=True)
        self._faden.start()

    # --- MCI ------------------------------------------------------------------------------------
    def _mci(self, befehl: str) -> str:
        if self._mci_fn is not None:
            return self._mci_fn(befehl)
        puffer = ctypes.create_unicode_buffer(256)
        fehler = ctypes.windll.winmm.mciSendStringW(befehl, puffer, 255, None)
        if fehler:
            text = ctypes.create_unicode_buffer(256)
            ctypes.windll.winmm.mciGetErrorStringW(fehler, text, 255)
            raise OSError(f"MCI {fehler}: {text.value}")
        return puffer.value

    def _lauf(self) -> None:
        while True:
            fn, antwort = self._auftraege.get()
            try:
                antwort.put((True, fn()))
            except Exception as fehler:  # an den Aufrufer
                antwort.put((False, fehler))

    def _im_faden(self, fn, warten: float = 5.0):
        antwort: queue.Queue = queue.Queue()
        self._auftraege.put((fn, antwort))
        ok, wert = antwort.get(timeout=warten)
        if not ok:
            raise wert
        return wert

    # --- Bedienung ------------------------------------------------------------------------------
    def abspielen(self, pfad: str) -> bool:
        """Datei von vorne abspielen (ein laufender Ton endet vorher). True = laeuft."""
        if not pfad or not Path(pfad).is_file():
            self.fehler = "Datei nicht gefunden"
            return False

        def los():
            try:
                self._mci(f"close {ALIAS}")
            except OSError:
                pass  # war nichts offen
            self._mci(f'open "{pfad}" type mpegvideo alias {ALIAS}')
            self._mci(f"set {ALIAS} time format milliseconds")
            self._mci(f"play {ALIAS}")
        try:
            self._im_faden(los)
        except Exception as fehler:
            with self._lock:
                self.datei, self.fehler = "", str(fehler)
            log.warning("TON: %s nicht abgespielt: %s", pfad, fehler)
            return False
        with self._lock:
            self.datei, self.fehler = pfad, ""
        log.info("TON: spielt %s", pfad)
        return True

    def laenge_s(self, pfad: str) -> int | None:
        """Laenge einer Video-/Tondatei in Sekunden (fuer die Zeitanzeige beim Video), gemerkt je Datei.
        None = Windows kann die Datei nicht lesen (z. B. MP4 ohne passenden Leser)."""
        cache = self.__dict__.setdefault("_laengen", {})
        if pfad in cache:
            return cache[pfad]

        def lesen():
            try:
                self._mci(f'open "{pfad}" type mpegvideo alias regie_laenge')
                self._mci("set regie_laenge time format milliseconds")
                return self._mci("status regie_laenge length")
            finally:
                try:
                    self._mci("close regie_laenge")
                except OSError:
                    pass
        wert = None
        if pfad and Path(pfad).is_file():
            try:
                wert = round(int(self._im_faden(lesen, 3.0)) / 1000) or None
            except Exception:
                wert = None
        cache[pfad] = wert
        return wert

    def stoppen(self) -> bool:
        with self._lock:
            offen, self.datei = self.datei, ""
        if not offen:
            return True
        try:
            self._im_faden(lambda: self._mci(f"close {ALIAS}"))
        except Exception as fehler:
            log.warning("TON: Stopp: %s", fehler)
            return False
        log.info("TON: gestoppt")
        return True

    def zustand(self, pfad: str = "") -> dict:
        """{"laeuft", "pos_s", "dauer_s", "fehler"}; pfad: nur dafuer (sonst laeuft=False)."""
        with self._lock:
            datei, fehler = self.datei, self.fehler
        aus = {"laeuft": False, "pos_s": 0, "dauer_s": 0, "fehler": fehler}
        if not datei or (pfad and Path(pfad) != Path(datei)):
            return aus

        def lesen():
            return (self._mci(f"status {ALIAS} mode"), self._mci(f"status {ALIAS} position"),
                    self._mci(f"status {ALIAS} length"))
        try:
            modus, pos, dauer = self._im_faden(lesen, 2.0)
        except Exception:
            return aus
        try:
            aus.update(pos_s=round(int(pos) / 1000), dauer_s=round(int(dauer) / 1000))
        except ValueError:
            pass
        aus["laeuft"] = modus == "playing"
        if modus == "stopped" and aus["dauer_s"] and aus["pos_s"] >= aus["dauer_s"] - 1:
            self.stoppen()  # zu Ende gespielt: Geraet freigeben
            aus["laeuft"] = False
        return aus
