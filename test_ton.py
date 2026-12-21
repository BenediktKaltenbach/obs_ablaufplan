"""Test des Ton-Waechters (ton.py): Erkennung abgeschnittener Spitzen und Rauschunterdrueckung
in OBS - mit erzeugten Signalen und einem nachgebauten OBS, ohne echtes Geraet.
Aufruf: .venv\\Scripts\\python.exe test_ton.py"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import numpy as np

import ton

fehler = 0


def pruefe(ok, text):
    global fehler
    print(("  ok    " if ok else "  FEHLER ") + text)
    if not ok:
        fehler += 1


rng = np.random.default_rng(7)
T = np.arange(4800) / 48000


def musik(amp, f0=196.0):
    s = sum(np.sin(2 * np.pi * f0 * k * T + k) / k for k in range(1, 7)) * amp / 1.6
    return s + rng.normal(0, 40, len(T))


class FalschesObs:
    def __init__(self):
        self.eingaenge = {"Mikrofon/AUX": ("wasapi_input_capture", False), "Desktop-Audio": ("wasapi_output_capture", True),
                          "NDI via Songbeamer": ("ndi_source", False), "Kamera 1": ("dshow_input", False)}
        self.filter = {"Mikrofon/AUX": [{"filterName": "Rauschunterdrückung", "filterKind": "noise_suppress_filter_v2",
                                         "filterEnabled": True},
                                        {"filterName": "Limiter", "filterKind": "limiter_filter", "filterEnabled": True}],
                       "Desktop-Audio": [{"filterName": "RNNoise", "filterKind": "noise_suppress_filter_v2",
                                          "filterEnabled": True}]}
        self.gesendet = []

    def _anfrage(self, typ, daten=None):
        daten = daten or {}
        if typ == "GetInputList":
            return {"inputs": [{"inputName": n, "unversionedInputKind": k} for n, (k, _) in self.eingaenge.items()]}
        if typ == "GetInputMute":
            if daten["inputName"] == "Kamera 1":
                raise RuntimeError("keine Audioquelle")
            return {"inputMuted": self.eingaenge[daten["inputName"]][1]}
        if typ == "GetSourceFilterList":
            return {"filters": self.filter.get(daten["sourceName"], [])}
        if typ == "GetInputSettings":
            return {"inputSettings": {"device_id": "{0.0.1.00000000}.{abc}"}}
        if typ == "GetInputPropertiesListPropertyItems":
            return {"propertyItems": [{"itemName": "Standard", "itemValue": "default"},
                                      {"itemName": "Line (USB Audio CODEC )", "itemValue": "{0.0.1.00000000}.{abc}"}]}
        if typ == "SetSourceFilterEnabled":
            self.gesendet.append(daten)
            for f in self.filter.get(daten["sourceName"], []):
                if f["filterName"] == daten["filterName"]:
                    f["filterEnabled"] = daten["filterEnabled"]
            return {}
        raise RuntimeError(typ)


def main() -> None:
    print("1) Abgeschnittene Spitzen erkennen – unabhängig vom Pegel")
    sauber = np.clip(musik(14000), -32768, 32767).astype(np.int16)
    pruefe(ton.block_pruefen(sauber)["flach"] == 0, "saubere Musik: nichts")
    for nachher in (1.0, 0.4, 0.15):
        gekappt = (np.clip(np.round(musik(32000)), -21000, 21000) * nachher).astype(np.int16)
        e = ton.block_pruefen(gekappt)
        pruefe(e["flach"] >= 5, f"am Wandler abgeschnitten, danach Pegel {round(nachher * 100)} %: "
                                f"{e['flach']} flache Spitzen bei {round(20 * np.log10(e['spitze']))} dBFS")
    for f in (16, 20, 40, 80):
        s = (np.sin(2 * np.pi * f * np.arange(48000) / 48000) * 32000).astype(np.int16)
        pruefe(max(ton.block_pruefen(s[i:i + 4800])["flach"] for i in range(0, 48000, 4800)) == 0,
               f"tiefer Sinus {f} Hz, fast Vollausschlag: keine Warnung")
    pruefe(ton.block_pruefen(np.zeros((4800, 2), np.int16)) == {"spitze": 0.0, "flach": 0, "anschlag": 0}, "Stille")
    leise = (np.clip(np.round(musik(1600)), -800, 800)).astype(np.int16)
    pruefe(ton.block_pruefen(leise)["flach"] == 0, "sehr leise (unter -30 dBFS) zählt nicht")
    stereo = np.stack([sauber, (np.clip(np.round(musik(30000)), -20000, 20000)).astype(np.int16)], axis=1)
    pruefe(ton.block_pruefen(stereo)["flach"] > 0, "nur ein Kanal abgeschnitten: erkannt")
    e = ton.block_pruefen(np.clip(musik(60000), -32768, 32767).astype(np.int16))
    pruefe(e["anschlag"] > 100, "Vollausschlag am PC wird gezählt")

    print("2) Zeitlich glätten: erst bei mehreren Stellen, hält 20 s")
    b = ton.Bewertung()
    schlecht = {"spitze": 0.5, "flach": 4, "anschlag": 0}
    gut = {"spitze": 0.3, "flach": 0, "anschlag": 0}
    b.block(schlecht, 1000.0)
    b.block(gut, 1001.0)
    b.block(schlecht, 1030.0)
    pruefe(b.zustand() is None, "einzelne Stellen weit auseinander: keine Warnung")
    for i in range(3):
        b.block(schlecht, 1040.0 + i)
    pruefe(b.seit == 1040.0 and b.anzahl == 3, "3 Stellen in 10 s: Übersteuerung")
    b.block(gut, 1055.0)
    pruefe(b.seit is not None, "kurz danach: Warnung bleibt stehen")
    b.block(gut, 1063.0)
    pruefe(b.seit is None, "20 s ohne Stelle: Warnung weg")

    print("3) OBS: Rauschunterdrückung und Gerät der Audioquelle")
    with tempfile.TemporaryDirectory() as tmp:
        quitt = Path(tmp) / "ton_quittiert.json"
        w = ton.TonWaechter({}, quitt)
        obs = FalschesObs()
        w.obs_pruefen(obs)
        pruefe(w.rauschen == [{"quelle": "Mikrofon/AUX", "filter": "Rauschunterdrückung"}],
               f"aktive Rauschunterdrückung gefunden, stumme Quelle übergangen ({w.rauschen})")
        pruefe(w.quelle == "Mikrofon/AUX" and w.geraet_name == "Line (USB Audio CODEC )",
               f"Gerät der OBS-Quelle: {w.geraet_name}")
        h = w.hinweise()
        pruefe(len(h) == 1 and not h[0]["rot"] and "blechern" in h[0]["text"], "gelber Hinweis im Dock")
        w.befehl({"aktion": "ton_rauschen_aus", "quelle": "Mikrofon/AUX", "filter": "Rauschunterdrückung"})
        w.obs_pruefen(obs)
        pruefe(obs.gesendet == [{"sourceName": "Mikrofon/AUX", "filterName": "Rauschunterdrückung", "filterEnabled": False}]
               and w.rauschen == [], "„In OBS ausschalten“ schaltet den Filter aus und prüft neu")
        w.befehl({"aktion": "ton_rauschen_aus", "quelle": "Erfunden", "filter": "x"})
        w.obs_pruefen(obs)
        pruefe(len(obs.gesendet) == 1, "nur Filter, die gemeldet wurden, werden geschaltet")
        obs.filter["Mikrofon/AUX"][0]["filterEnabled"] = True
        w._obs_um = 0
        w.obs_pruefen(obs)
        w.befehl({"aktion": "ton_rauschen_ok", "quelle": "Mikrofon/AUX", "filter": "Rauschunterdrückung"})
        pruefe(w.hinweise() == [] and json.loads(quitt.read_text(encoding="utf-8")) == ["Mikrofon/AUX|Rauschunterdrückung"],
               "„So lassen“: Hinweis weg und gemerkt")
        pruefe(ton.TonWaechter({}, quitt).quittiert == {"Mikrofon/AUX|Rauschunterdrückung"}, "nach Neustart noch gemerkt")
        w2 = ton.TonWaechter({"quelle": "Kamera 1"}, Path(tmp) / "x.json")
        w2.obs_pruefen(obs)
        pruefe(w2.quelle == "Kamera 1", "feste Quelle aus [ton] quelle")
        for i in range(4):
            w.bewertung.block(schlecht, __import__("time").time())
        h = w.hinweise()
        pruefe(h and h[0]["rot"] and "übersteuert" in h[0]["text"], f"roter Hinweis bei Übersteuerung: {h[0]['text'][:60]} …")

    print("4) Geräte (dieser Rechner)")
    namen = ton.geraete()
    print(f"        {len(namen)} Aufnahmegeräte: {', '.join(namen[:3])}{' …' if len(namen) > 3 else ''}")
    pruefe(ton.geraet_finden("") == ton.WAVE_MAPPER and ton.geraet_finden("gibt es sicher nicht 4711") is None,
           "Standardgerät / unbekannter Name")
    if namen and namen[0]:
        lang = namen[0] + " und noch mehr Text, den Windows hier abschneidet"
        pruefe(ton.geraet_finden(lang) == 0, "langer Name aus OBS findet das gekürzte Windows-Gerät")

    print()
    print("Alles in Ordnung" if not fehler else f"{fehler} FEHLER")
    sys.exit(1 if fehler else 0)


if __name__ == "__main__":
    main()
