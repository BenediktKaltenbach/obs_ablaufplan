"""OBS-Audioquellen als Kanaele im Ton-Teil der Handy-App (Lautstaerke, stumm).

Eigene WebSocket-Verbindung in eigenem Faden wie beim Live-Bild (livebild.py): nur offen,
solange jemand den Ton-Teil ansieht, 5 s Leerlauf -> zu (OBS wartet beim Beenden auf offene
Verbindungen). Befehle aus dem Webserver gehen ueber eine Warteschlange an diesen Faden.
"""

from __future__ import annotations

import logging
import queue
import threading
import time

log = logging.getLogger("liedfilter")

LEERLAUF_S = 5
TAKT_S = 0.5
LISTE_S = 30          # Liste der Audioquellen so lange merken
MIN_DB = -60.0        # darunter: -inf (OBS: -100 dB)


class ObsTon:
    def __init__(self, verbinden):
        self.verbinden = verbinden          # () -> obsws.ReqClient
        self.lock = threading.Lock()
        self.ende = threading.Event()
        self._gefragt = 0.0
        self._faden: threading.Thread | None = None
        self._auftraege: queue.Queue = queue.Queue()
        self.gewuenscht: list[str] = []     # Quellen, deren Stand gebraucht wird
        self.stand: dict[str, dict] = {}    # Name -> {"db": float, "stumm": bool}
        self.alle: list[str] = []           # alle Audioquellen in OBS
        self._alle_um = 0.0
        self.verbunden = False

    # --- von aussen --------------------------------------------------------------
    def anfragen(self, namen: list[str]) -> None:
        """Stand dieser Quellen wird gebraucht (startet den Faden bei Bedarf)."""
        with self.lock:
            self.gewuenscht = list(namen)
            self._gefragt = time.monotonic()
            if self._faden is None or not self._faden.is_alive():
                self._faden = threading.Thread(target=self._lauf, name="obs-ton", daemon=True)
                self._faden.start()

    def setzen(self, name: str, db: float | None = None, stumm: bool | None = None) -> None:
        if db is not None:
            db = -100.0 if db <= MIN_DB else min(0.0, float(db))
            with self.lock:
                self.stand.setdefault(name, {})["db"] = db
        if stumm is not None:
            with self.lock:
                self.stand.setdefault(name, {})["stumm"] = bool(stumm)
        self._auftraege.put((name, db, stumm))
        self.anfragen(self.gewuenscht or [name])

    # --- Faden -------------------------------------------------------------------
    def _lauf(self) -> None:
        client = None
        try:
            while not self.ende.is_set():
                with self.lock:
                    if time.monotonic() - self._gefragt > LEERLAUF_S and self._auftraege.empty():
                        return
                    namen = list(self.gewuenscht)
                try:
                    if client is None:
                        client = self.verbinden()
                        self.verbunden = True
                    while not self._auftraege.empty():
                        name, db, stumm = self._auftraege.get_nowait()
                        if db is not None:
                            client.send("SetInputVolume", {"inputName": name, "inputVolumeDb": db}, raw=True)
                        if stumm is not None:
                            client.send("SetInputMute", {"inputName": name, "inputMuted": stumm}, raw=True)
                    if time.monotonic() - self._alle_um > LISTE_S:
                        self._liste(client)
                    for n in namen:
                        if n not in self.alle:
                            continue
                        v = client.send("GetInputVolume", {"inputName": n}, raw=True) or {}
                        m = client.send("GetInputMute", {"inputName": n}, raw=True) or {}
                        with self.lock:
                            self.stand[n] = {"db": float(v.get("inputVolumeDb", -100.0)), "stumm": bool(m.get("inputMuted"))}
                except Exception as fehler:
                    log.debug("OBS-Ton: %s", fehler)
                    self._schliessen(client)
                    client, self.verbunden = None, False
                    self.ende.wait(2.0)
                    continue
                self.ende.wait(TAKT_S)
        finally:
            self._schliessen(client)
            self.verbunden = False

    def _liste(self, client) -> None:
        """Alle Quellen mit Ton: die, bei denen OBS eine Lautstaerke kennt."""
        eingaben = (client.send("GetInputList", raw=True) or {}).get("inputs", [])
        namen = []
        for e in eingaben:
            n = e.get("inputName")
            try:
                client.send("GetInputVolume", {"inputName": n}, raw=True)
                namen.append(n)
            except Exception:
                continue  # kein Ton (Bild, Text ...)
        with self.lock:
            self.alle, self._alle_um = namen, time.monotonic()

    @staticmethod
    def _schliessen(client) -> None:
        if client is not None:
            try:
                client.disconnect()
            except Exception:
                pass
