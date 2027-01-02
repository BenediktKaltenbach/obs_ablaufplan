"""Test: Nahaufnahme je Kategorie (nahaufnahme.py, Ablauf ablauf_nah_setzen) mit nachgebautem OBS.

    .venv\\Scripts\\python.exe test_nahaufnahme.py
"""

from __future__ import annotations

import copy
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import ablauf as ab  # noqa: E402
import nahaufnahme as na  # noqa: E402

FEHLER = 0


def pruefe(ok: bool, text: str) -> None:
    global FEHLER
    print(f"  {'ok    ' if ok else 'FEHLER'} {text}")
    if not ok:
        FEHLER += 1


def nah(a: float, b: float, eps: float = 0.6) -> bool:
    return abs(a - b) <= eps


def tr(**k) -> dict:
    t = {"positionX": 0.0, "positionY": 0.0, "rotation": 0.0, "scaleX": 1.0, "scaleY": 1.0, "alignment": 5,
         "boundsType": "OBS_BOUNDS_NONE", "boundsAlignment": 0, "boundsWidth": 0.0, "boundsHeight": 0.0,
         "cropLeft": 0, "cropRight": 0, "cropTop": 0, "cropBottom": 0, "sourceWidth": 1920.0, "sourceHeight": 1080.0}
    t.update(k)
    t["width"] = (t["sourceWidth"] - t["cropLeft"] - t["cropRight"]) * t["scaleX"]
    t["height"] = (t["sourceHeight"] - t["cropTop"] - t["cropBottom"]) * t["scaleY"]
    return t


class FakeObs:
    """Antwortet auf die Anfragen, die nahaufnahme.szene_bauen stellt."""

    def __init__(self):
        self.szenen = {"Kamera 1": [
            {"sceneItemId": 1, "sceneItemIndex": 0, "sourceName": "Cam A", "inputKind": "dshow_input",
             "sceneItemEnabled": True, "isGroup": False, "sceneItemTransform": tr(scaleX=1.0, scaleY=1.0)},
            {"sceneItemId": 2, "sceneItemIndex": 1, "sourceName": "Szene für NDI-Ausrichtung", "inputKind": None,
             "sceneItemEnabled": True, "isGroup": False, "sceneItemTransform": tr(positionX=100.0, positionY=800.0)},
            {"sceneItemId": 3, "sceneItemIndex": 2, "sourceName": "NDI via Songbeamer", "inputKind": "ndi_source",
             "sceneItemEnabled": True, "isGroup": False, "sceneItemTransform": tr(positionX=-50000.0)},  # Lesekopie
        ]}
        self.naechste = 10
        self.log = []

    def __call__(self, typ, daten):
        self.log.append(typ)
        if typ == "GetVideoSettings":
            return {"baseWidth": 1920, "baseHeight": 1080}
        if typ == "GetSceneList":
            return {"scenes": [{"sceneName": n} for n in self.szenen]}
        if typ == "GetSceneItemList":
            return {"sceneItems": copy.deepcopy(self.szenen[daten["sceneName"]])}
        if typ == "RemoveScene":
            del self.szenen[daten["sceneName"]]
            return {}
        if typ == "CreateScene":
            self.szenen[daten["sceneName"]] = []
            return {}
        if typ == "RemoveSceneItem":
            self.szenen[daten["sceneName"]] = [e for e in self.szenen[daten["sceneName"]] if e["sceneItemId"] != daten["sceneItemId"]]
            return {}
        if typ == "CreateSceneItem":
            self.naechste += 1
            el = {"sceneItemId": self.naechste, "sceneItemIndex": len(self.szenen[daten["sceneName"]]),
                  "sourceName": daten["sourceName"], "sceneItemEnabled": daten["sceneItemEnabled"], "sceneItemTransform": {}}
            self.szenen[daten["sceneName"]].append(el)
            return {"sceneItemId": self.naechste}
        if typ == "SetSceneItemTransform":
            for e in self.szenen[daten["sceneName"]]:
                if e["sceneItemId"] == daten["sceneItemId"]:
                    e["sceneItemTransform"] = daten["sceneItemTransform"]
            return {}
        raise AssertionError(typ)


def zurueck(a, obs) -> None:
    """Wie nach dem Start: erst der Abgleich mit der Kamera (ohne Vorlagen nichts), dann die Neustart-Regel."""
    a.nah_pruefen()
    a._nah_zuruecksetzen(obs)


def main() -> int:
    print("1) Wo ist das Element auf der Leinwand?")
    pruefe(na.anzeige(tr()) == (0, 0, 1920, 1080), "füllt die Leinwand")
    pruefe(na.anzeige(tr(sourceWidth=1280.0, sourceHeight=720.0, scaleX=1.5, scaleY=1.5)) == (0, 0, 1920, 1080), "720p, 1,5-fach")
    x, y, w, h = na.anzeige(tr(alignment=0, positionX=960.0, positionY=540.0, scaleX=0.5, scaleY=0.5))
    pruefe((x, y, w, h) == (480, 270, 960, 540), "mittig verankert, halb so groß")
    x, y, w, h = na.anzeige(tr(boundsType="OBS_BOUNDS_SCALE_INNER", boundsWidth=1920.0, boundsHeight=1080.0,
                               sourceWidth=1440.0, sourceHeight=1080.0))
    pruefe((x, y, w, h) == (240, 0, 1440, 1080), "4:3 in 16:9-Box (innen, mittig)")
    try:
        na.anzeige(tr(rotation=90.0))
        pruefe(False, "Drehung abgelehnt")
    except ValueError:
        pruefe(True, "Drehung abgelehnt")

    print("2) Ausschnitt und Crop")
    sel = na.ausschnitt(2.0, 0.5, 0.5, 1920, 1080)
    pruefe(sel == (480, 270, 960, 540), "2-fach, Mitte")
    pruefe(na.ausschnitt(2.0, 0.0, 1.0, 1920, 1080) == (0, 540, 960, 540), "am Rand festgehalten")
    pruefe(na.ausschnitt(2.0, 0.0, 0.5, 1920, 1080, (240, 0, 1440, 1080))[0] == 240, "bleibt im Kamerabild (4:3)")
    crop, je = na.crop_fuer(tr(), (480, 270, 960, 540))
    pruefe(crop == {"cropLeft": 480, "cropTop": 270, "cropRight": 480, "cropBottom": 270} and je == 1.0, "Crop 1080p, 2-fach")
    crop, je = na.crop_fuer(tr(sourceWidth=1280.0, sourceHeight=720.0, scaleX=1.5, scaleY=1.5, cropLeft=10),
                            (480, 270, 960, 540))
    pruefe(crop["cropLeft"] == 10 + 320 and crop["cropTop"] == 180, "720p mit Vor-Crop: Crop in Quell-Pixeln (10 + 480/1,5)")
    pruefe(nah(je, 1.5, 0.01), "720p auf 1080p: schon 1,5-fach hochgerechnet")

    print("3) Szene bauen (nachgebautes OBS)")
    o = FakeObs()
    erg = na.szene_bauen(o, "Kamera 1", "Nah Liturgie", 1.5, 0.5, 0.4)
    neu = o.szenen["Nah Liturgie"]
    pruefe(erg["kamera"] == "Cam A" and [e["sourceName"] for e in neu] == ["Cam A", "Szene für NDI-Ausrichtung", "NDI via Songbeamer"],
           "Kamera unten, Liedtexte und Lesekopie darüber (gleiche Reihenfolge)")
    t0 = neu[0]["sceneItemTransform"]
    pruefe(t0["boundsType"] == "OBS_BOUNDS_STRETCH" and t0["boundsWidth"] == 1920 and t0["cropLeft"] == 320
           and t0["cropRight"] == 320 and t0["cropTop"] == 72 and t0["cropBottom"] == 288, "Kamera zugeschnitten und gestreckt")
    pruefe(neu[1]["sceneItemTransform"]["positionY"] == 800.0 and "width" not in neu[1]["sceneItemTransform"],
           "Liedtexte unverändert (nicht gezoomt)")
    pruefe(nah(erg["hochskalierung"], 1.5, 0.01), "1080p bei 1,5-fach: 1,5-fach hochgerechnet")
    na.szene_bauen(o, "Kamera 1", "Nah Liturgie", 2.0, 0.5, 0.5)
    pruefe(len(o.szenen["Nah Liturgie"]) == 3 and o.log.count("CreateScene") == 1, "nochmal: Szene neu gefüllt, nicht doppelt")
    try:
        na.szene_bauen(o, "Kamera 1", "Kamera 1", 2.0, 0.5, 0.5)
        pruefe(False, "Ausgangs-Szene nie überschreiben")
    except ValueError:
        pruefe(True, "Ausgangs-Szene nie überschreiben")

    print("4) Im Ablauf: Befehl, Auftrag im Hauptfaden, Kategorie zeigt auf die neue Szene")
    with tempfile.TemporaryDirectory() as tmp_:
        tmp = Path(tmp_)
        a = ab.Ablauf(tmp, tmp / "stand.json", {"anfang_szene": ""})
        a.kameras = ["Kamera 1", "Kamera 2"]
        a.verbunden = True
        a.befehl({"aktion": "ablauf_nah_setzen", "kategorie": "liturgie", "basis": "Kamera 1", "zoom": 1.8, "mx": 0.3, "my": 0.4})
        pruefe(len(a._obs_auftraege) == 1 and a.standard_kameras.get("liturgie") != "Nah Liturgie", "erst ein Auftrag, noch nichts geändert")
        fo = FakeObs()
        a._auftraege_abarbeiten(type("O", (), {"_anfrage": staticmethod(fo)})())
        pruefe("Nah Liturgie" in fo.szenen and a.standard_kameras["liturgie"] == "Nah Liturgie"
               and a.nah["liturgie"]["basis"] == "Kamera 1", "Szene angelegt, Kategorie zeigt darauf")
        a.befehl({"aktion": "ablauf_nah_aus", "kategorie": "liturgie"})
        pruefe(a.standard_kameras["liturgie"] == "Kamera 1" and "liturgie" in a.nah, "„Nah aus“: wieder Kamera 1, Einstellung bleibt")
        a.befehl({"aktion": "ablauf_nah_setzen", "kategorie": "liturgie", "basis": "Nah Liturgie", "zoom": 2})
        pruefe(len(a._obs_auftraege) == 0, "Nah-Szene ist keine Ausgangs-Kamera")
        b = ab.Ablauf(tmp, tmp / "stand.json", {"anfang_szene": ""})
        pruefe(b.nah.get("liturgie", {}).get("zoom") == 1.8, "Einstellung bleibt nach Neustart")

    print("5) Aufräumen: nur unbenutzte, vom Plugin angelegte Nah-Szenen")
    with tempfile.TemporaryDirectory() as tmp_:
        tmp = Path(tmp_)
        a = ab.Ablauf(tmp, tmp / "stand.json", {"anfang_szene": ""})
        a.listen_ordner = tmp / "listen"; a.listen_ordner.mkdir()
        a.kameras = ["Kamera 1", "Kamera 2"]
        a.verbunden = True
        fo = FakeObs()
        obs = type("O", (), {"_anfrage": staticmethod(fo)})()
        for kat in ("liturgie", "pult", "predigt"):
            a.befehl({"aktion": "ablauf_nah_setzen", "kategorie": kat, "basis": "Kamera 1", "zoom": 1.4})
            a._auftraege_abarbeiten(obs)
        a.kameras += ["Nah Liturgie", "Nah Pult", "Nah Predigt", "Nah Fremd"]  # „Nah Fremd“ von Hand angelegt
        fo.szenen["Nah Fremd"] = []
        pruefe(a.nah_unbenutzt() == [], "alle drei in Benutzung")
        a.befehl({"aktion": "ablauf_nah_aus", "kategorie": "liturgie"})
        a.befehl({"aktion": "ablauf_nah_aus", "kategorie": "pult"})
        (a.listen_ordner / "anderer.json").write_text('{"punkte": [{"kamera": "Nah Pult"}]}', encoding="utf-8")
        pruefe(sorted(a.nah_unbenutzt()) == ["Nah Liturgie", "Nah Pult"], "zwei frei, „Nah Fremd“ nie")
        a.befehl({"aktion": "ablauf_nah_aufraeumen"})
        a._auftraege_abarbeiten(obs)
        pruefe("Nah Liturgie" not in fo.szenen and "Nah Pult" in fo.szenen and "Nah Predigt" in fo.szenen
               and "Nah Fremd" in fo.szenen, "nur „Nah Liturgie“ gelöscht (Pult steht noch in einer Liste)")
        pruefe(a.nah_szenen == ["Nah Pult", "Nah Predigt"] and "Nah Liturgie" not in a.kameras, "Listen nachgeführt")
        b = ab.Ablauf(tmp, tmp / "stand.json", {"anfang_szene": ""})
        pruefe(b.nah_szenen == ["Nah Pult", "Nah Predigt"], "angelegte Szenen bleiben gemerkt")

    print("6) Nach einem Neustart des Rechners: alles zurück, Szenen gelöscht")
    import hilfen
    echt = hilfen.anmeldezeit
    pruefe(echt() > 0 and echt() == echt(), "Anmeldezeit lesbar und gleichbleibend")
    try:
        with tempfile.TemporaryDirectory() as tmp_:
            tmp = Path(tmp_)
            fo = FakeObs()
            rufe = []

            def anfrage(typ, daten=None):
                rufe.append((typ, daten))
                return {} if typ == "SetCurrentProgramScene" else fo(typ, daten)
            obs = type("O", (), {"_anfrage": staticmethod(anfrage)})()

            def start(zeit):
                hilfen.anmeldezeit = lambda: zeit
                x = ab.Ablauf(tmp, tmp / "stand.json", {"anfang_szene": ""})
                x.listen_ordner = tmp / "listen"
                x.kameras, x.verbunden = list(fo.szenen), True
                x.sendung = {"stream": False, "aufnahme": False}
                return x
            (tmp / "a.txt").write_text("Gottesdienst 10 Uhr\nVotum\nPredigt\nSegen", encoding="utf-8")
            a = start(100)
            a.laden("a.txt")
            a.befehl({"aktion": "ablauf_nah_setzen", "kategorie": "liturgie", "basis": "Kamera 1", "zoom": 1.4})
            a._auftraege_abarbeiten(obs)
            fo.szenen["Nah Fremd"] = []
            a.punkte[1]["kamera"] = "Nah Liturgie"
            a._liste_speichern()
            a._geaendert()
            a = start(100)
            zurueck(a, obs)
            pruefe("Nah Liturgie" in fo.szenen and "liturgie" in a.nah, "nur das Plugin neu gestartet: bleibt")
            a = start(200)
            a.sendung = {"stream": True, "aufnahme": False}
            zurueck(a, obs)
            a.sendung = {"stream": None, "aufnahme": None}
            zurueck(a, obs)
            pruefe("Nah Liturgie" in fo.szenen, "nicht beim Stream und nicht, solange OBS unbekannt ist")
            a._speichern()
            a = start(200)
            a.live = "Nah Liturgie"
            zurueck(a, obs)
            pruefe("Nah Liturgie" not in fo.szenen and "Nah Fremd" in fo.szenen and not a.nah and not a.nah_szenen,
                   "später nachgeholt: gelöscht, fremde Szene bleibt")
            pruefe(a.standard_kameras["liturgie"] == "Kamera 1" and a.punkte[1]["kamera"] == "Kamera 1",
                   "Kategorie und Punkt wieder auf Kamera 1")
            pruefe(("SetCurrentProgramScene", {"sceneName": "Kamera 1"}) in rufe, "war sie live: erst auf die Kamera dahinter")
            liste = next((tmp / "listen").glob("*.json"))
            liste.write_text(liste.read_text(encoding="utf-8").replace('"kamera": "Kamera 1"', '"kamera": "Nah Liturgie"'), encoding="utf-8")
            a.laden("a.txt")
            pruefe(a.punkte[1]["kamera"] == "Kamera 1", "gespeicherte Liste mit alter Nahaufnahme: Kamera dahinter")
            a = start(300)
            a.befehl({"aktion": "ablauf_nah_setzen", "kategorie": "pult", "basis": "Kamera 1", "zoom": 1.4})
            a._auftraege_abarbeiten(obs)
            a.kameras = list(fo.szenen)
            zurueck(a, obs)
            pruefe("Nah Pult" in fo.szenen and a.standard_kameras["pult"] == "Nah Pult", "nach dem Neustart neu eingestellt: bleibt")
    finally:
        hilfen.anmeldezeit = echt

    print("Alles in Ordnung" if FEHLER == 0 else f"{FEHLER} FEHLER")
    return 1 if FEHLER else 0


if __name__ == "__main__":
    sys.exit(main())
