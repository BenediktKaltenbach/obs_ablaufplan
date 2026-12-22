"""Test Live-Bild fuers Handy (livebild.py) ohne OBS."""
from __future__ import annotations

import base64
import sys
import time

import livebild

FEHLER = 0


def pruefe(ok: bool, text: str) -> None:
    global FEHLER
    print(("  ok     " if ok else "  FEHLER ") + text)
    FEHLER += 0 if ok else 1


class FakeClient:
    verbunden = 0
    offen = 0

    def __init__(self):
        FakeClient.verbunden += 1
        FakeClient.offen += 1
        self.n = 0

    stream = {"outputActive": False}

    def send(self, typ, daten=None, raw=False):
        if typ == "GetStreamStatus":
            return dict(FakeClient.stream)
        if typ == "GetCurrentProgramScene":
            return {"currentProgramSceneName": "Kamera 1"}
        assert typ == "GetSourceScreenshot" and daten["sourceName"] == "Kamera 1"
        self.n += 1
        return {"imageData": "data:image/jpg;base64," + base64.b64encode(b"JPEG%d" % self.n).decode()}

    def disconnect(self):
        FakeClient.offen -= 1


def main() -> int:
    livebild.LEERLAUF_S = 0.6
    lb = livebild.LiveBild(FakeClient, takt_s=0.05)
    print("1) Bild holen, Faden laeuft nur bei Bedarf")
    b = lb.bild()
    pruefe(b is not None and b.startswith(b"JPEG"), "erstes Bild kommt")
    time.sleep(0.3)
    b2 = lb.bild()
    pruefe(b2 != b, "danach neue Bilder")
    pruefe(FakeClient.verbunden == 1, "eine Verbindung fuer alle Abfragen")
    time.sleep(1.2)
    pruefe(not lb._faden.is_alive() and FakeClient.offen == 0, "ohne Abfrage: Faden endet, Verbindung zu")
    lb.bild()
    pruefe(FakeClient.verbunden == 2, "neue Abfrage: wieder verbunden")
    lb.ende.set()
    time.sleep(0.3)
    pruefe(FakeClient.offen == 0, "beim Beenden: Verbindung zu")

    print("1b) Bildrate: hoechster Wunsch der letzten 2 s, hoechstens 15/s")
    lb = livebild.LiveBild(FakeClient, takt_s=0.2)
    pruefe(abs(lb._takt() - 0.2) < 1e-9, "ohne Wunsch: 5/s")
    lb.bild(fps=2); lb.bild(fps=10)
    pruefe(abs(lb._takt() - 0.1) < 1e-9, "zwei Handys (2/s, 10/s): 10/s")
    lb.bild(fps=60)
    pruefe(abs(lb._takt() - 1 / 15) < 1e-9, "60/s gewuenscht: 15/s")
    lb.ende.set()

    print("1c) Stream kommt nicht nach: Live-Bild gedrosselt")
    lb = livebild.LiveBild(FakeClient, takt_s=0.2)
    lb.bild(fps=10)
    c = FakeClient()
    FakeClient.stream = {"outputActive": True, "outputCongestion": 0.0, "outputSkippedFrames": 3}
    lb._stream_pruefen(c)
    pruefe(not lb.gedrosselt and abs(lb._takt() - 0.1) < 1e-9, "Stream laeuft gut: 10/s")
    FakeClient.stream = {"outputActive": True, "outputCongestion": 0.0, "outputSkippedFrames": 9}
    lb._stream_pruefen(c)
    pruefe(lb.gedrosselt and abs(lb._takt() - 1.0) < 1e-9, "Bilder uebersprungen: 1/s")
    lb._gedrosselt_bis = 0
    FakeClient.stream = {"outputActive": True, "outputCongestion": 0.3, "outputSkippedFrames": 9}
    lb._stream_pruefen(c)
    pruefe(lb.gedrosselt, "Ueberlastung 30 %: gedrosselt")
    lb._gedrosselt_bis = 0
    FakeClient.stream = {"outputActive": False}
    lb._stream_pruefen(c)
    pruefe(not lb.gedrosselt and abs(lb._takt() - 0.1) < 1e-9, "kein Stream: volle Rate")
    lb.ende.set()

    print("1d) Vorschau: Szene des naechsten Punkts, halbe Rate; ohne naechste Szene keine")
    naechste = {"szene": "Kamera 2"}
    class FakeVorschau(FakeClient):
        def send(self, typ, daten=None, raw=False):
            if typ == "GetStudioModeEnabled":
                return {"studioModeEnabled": False}
            if typ == "GetSourceScreenshot":
                return {"imageData": "data:image/jpg;base64," + base64.b64encode(daten["sourceName"].encode()).decode()}
            return super().send(typ, daten, raw)
    FakeClient.stream = {"outputActive": False}
    lb = livebild.LiveBild(FakeVorschau, takt_s=0.05, naechste=lambda: naechste["szene"])
    pruefe(lb.bild(vorschau=True) == b"Kamera 2" and lb.bild() == b"Kamera 1", "Vorschau Kamera 2, Live Kamera 1")
    pruefe(lb.szene_vorschau == "Kamera 2" and lb.szene_live == "Kamera 1", "Szenennamen fuer die Beschriftung")
    naechste["szene"] = ""
    time.sleep(1.3)
    pruefe(lb.bild(vorschau=True, warten_s=0.3) is None, "keine naechste Szene: keine Vorschau")
    pruefe(lb.keine_vorschau, "keine Vorschau wird gemeldet (Handy sagt den Grund)")
    lb.ende.set()

    print("1e) Vorschau erst spaeter eingeschaltet, Live-Bild gedrosselt (1/s): kommt trotzdem schnell")
    naechste["szene"] = "Kamera 3"
    alt_leer, livebild.LEERLAUF_S = livebild.LEERLAUF_S, 5.0
    lb = livebild.LiveBild(FakeVorschau, takt_s=1.0, naechste=lambda: naechste["szene"])
    pruefe(lb.bild() == b"Kamera 1", "erst nur Live")
    time.sleep(0.3)
    t0 = time.monotonic()
    pruefe(lb.bild(vorschau=True, warten_s=1.5) == b"Kamera 3", "Vorschau beim ersten Mal da")
    pruefe(time.monotonic() - t0 < 1.3, f"innerhalb einer Runde ({time.monotonic() - t0:.2f} s)")
    pruefe(not lb.keine_vorschau, "nicht als 'keine' gemeldet")
    lb.ende.set()
    livebild.LEERLAUF_S = alt_leer

    print("2) OBS nicht erreichbar: kein Bild, kein Absturz")
    def kaputt():
        raise ConnectionRefusedError("OBS aus")
    lb = livebild.LiveBild(kaputt, takt_s=0.05)
    pruefe(lb.bild(warten_s=0.3) is None, "liefert None")
    lb.ende.set()
    print("Alles in Ordnung" if FEHLER == 0 else f"{FEHLER} FEHLER")
    return 1 if FEHLER else 0


if __name__ == "__main__":
    sys.exit(main())
