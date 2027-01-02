"""Test: Nahaufnahmen der Kamera nachfuehren (kamerafolge.py). Kuenstliche Szene, daraus Kamerabilder mit Schwenk
und Zoom. Aufruf: .venv\\Scripts\\python.exe test_kamerafolge.py"""

from __future__ import annotations

import sys

import cv2
import numpy as np

import kamerafolge as kf

fehler = 0


def pruefe(ok, text):
    global fehler
    print(("  ok    " if ok else "  FEHLER ") + text)
    if not ok:
        fehler += 1


def szene(w=3000, h=1700, saat=1):
    """Grosses Bild mit Kanten und Flaechen (wie Altar, Fenster, Baenke)."""
    r = np.random.default_rng(saat)
    b = np.full((h, w), 90, np.uint8)
    for _ in range(500):
        x, y = int(r.integers(0, w)), int(r.integers(0, h))
        g = int(r.integers(0, 255))
        if r.random() < 0.5:
            cv2.rectangle(b, (x, y), (x + int(r.integers(10, 160)), y + int(r.integers(10, 160))), g, -1)
        else:
            cv2.circle(b, (x, y), int(r.integers(5, 60)), g, int(r.integers(-1, 6)))
    return cv2.GaussianBlur(b, (3, 3), 0)


def kamera(gross, x, y, breite, rauschen=0, saat=0):
    """Kamerabild: Ausschnitt ab (x, y), breite Pixel breit (16:9), als JPEG in 1280 px."""
    h = round(breite * 9 / 16)
    a = cv2.resize(gross[y:y + h, x:x + breite], (1280, 720), interpolation=cv2.INTER_AREA)
    if rauschen:
        a = np.clip(a + np.random.default_rng(saat).normal(0, rauschen, a.shape), 0, 255).astype(np.uint8)
    return cv2.imencode(".jpg", a, [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tobytes()


T = {"sourceWidth": 1920, "sourceHeight": 1080, "positionX": 0, "positionY": 0, "scaleX": 1, "scaleY": 1,
     "alignment": 5, "boundsType": "OBS_BOUNDS_NONE", "rotation": 0}


def warte(a) -> None:
    import time
    time.sleep(0.3)
    f = getattr(a, "_nah_vorlagen_faden", None)
    if f:
        f.join(10)


def im_plugin(g) -> None:
    """Im Ablauf mit nachgebautem OBS: Vorlage merken, nachfuehren, vorschlagen, Neustart, Sperre vor Beginn."""
    import base64
    import datetime
    import tempfile
    import threading
    import time
    from pathlib import Path

    import ablauf as ab
    import hilfen
    from test_nahaufnahme import FakeObs

    fo = FakeObs()
    kam = {"bild": kamera(g, 600, 300, 1800)}

    def anfrage(typ, daten=None):
        if typ == "GetSourceScreenshot":
            return {"imageData": "data:image/jpeg;base64," + base64.b64encode(kam["bild"]).decode()}
        if typ in ("SetCurrentProgramScene", "GetSourceActive", "GetStudioModeEnabled"):
            return {}
        return fo(typ, daten)
    obs = type("O", (), {"_anfrage": staticmethod(anfrage)})()
    echt = hilfen.anmeldezeit
    with tempfile.TemporaryDirectory() as tmp_:
        tmp = Path(tmp_)
        lauf = {"an": True}

        def start(zeit):
            hilfen.anmeldezeit = lambda: zeit
            x = ab.Ablauf(tmp, tmp / "stand.json", {"anfang_szene": ""})
            x.listen_ordner = tmp / "listen"
            x.kameras, x.verbunden = list(fo.szenen), True
            x.sendung = {"stream": False, "aufnahme": False}
            return x

        a = start(100)

        def hauptfaden():  # wie der Liedfilter: OBS-Auftraege abarbeiten
            while lauf["an"]:
                a._auftraege_abarbeiten(obs)
                time.sleep(0.01)
        threading.Thread(target=hauptfaden, daemon=True).start()
        try:
            print("3) Im Plugin")
            a.befehl({"aktion": "ablauf_nah_setzen", "kategorie": "liturgie", "basis": "Kamera 1", "zoom": 1.5,
                      "mx": 0.5, "my": 0.5})
            warte(a)
            n = a.nah["liturgie"]
            pruefe(len(n["vorlagen"]) == 1 and (tmp / "nah_vorlagen" / n["vorlagen"][0]["datei"]).is_file()
                   and n["vorlagen"][0]["zoom"] == 1.5, "beim Einstellen Kamerabild als Vergleichsbild gemerkt")
            a.kameras = list(fo.szenen)
            a.nah_pruefen()
            pruefe(a._nah_start_geprueft and not a.nah_hinweise and a.nah["liturgie"]["mx"] == 0.5,
                   "Start: Kamera unverändert, nichts zu tun")
            kam["bild"] = kamera(g, 780, 390, 1800)  # geschwenkt
            a.nah_pruefen()
            pruefe(a.nah["liturgie"]["mx"] == 0.5, "erster Blick nach dem Verstellen: erst abwarten, ob die Kamera steht")
            a.nah_pruefen()
            n = a.nah["liturgie"]
            crop = fo.szenen["Nah Liturgie"][0]["sceneItemTransform"]["cropLeft"]
            pruefe(abs(n["mx"] - 0.4) < 0.01 and abs(n["my"] - 0.411) < 0.01 and len(n["vorlagen"]) == 1
                   and n["vorlagen"][0]["mx"] == 0.5, f"steht: nachgeführt ({n['mx']:.3f}/{n['my']:.3f}), "
                   "selbst Nachgeführtes wird kein Vergleichsbild")
            pruefe(abs(crop - (0.4 * 1920 - 640)) < 3, f"Szene in OBS neu zugeschnitten (cropLeft {crop})")
            pruefe(a.nah_hinweise["liturgie"]["art"] == "nachgefuehrt", "Hinweis „nachgeführt“ mit Rückgängig")
            a.befehl({"aktion": "ablauf_nah_hinweis", "kategorie": "liturgie", "wert": "ok"})
            pruefe(not a.nah_hinweise, "OK: Hinweis weg")
            kam["bild"] = kamera(g, 600, 300, 1800)  # zurueck
            a.nah_pruefen()
            a.nah_pruefen()
            pruefe(a.nah["liturgie"]["mx"] == 0.5, "Kamera wieder wie vorher: Ausschnitt wieder wie eingestellt")
            a.nah_hinweise.clear()

            kam["bild"] = kamera(g, 1100, 300, 1800)  # so weit geschwenkt, dass die Stelle fast raus ist
            a.nah_pruefen()
            a.nah_pruefen()
            h = a.nah_hinweise.get("liturgie", {})
            pruefe(h.get("art") == "vorschlag" and a.nah["liturgie"]["mx"] == 0.5, f"nicht sicher: nur Vorschlag ({h.get('text')})")
            a.befehl({"aktion": "ablauf_nah_hinweis", "kategorie": "liturgie", "wert": "passt"})
            warte(a)
            a.nah_pruefen()
            v = a.nah["liturgie"]["vorlagen"]
            pruefe(not a.nah_hinweise and len(v) == 2 and v[0]["mx"] == 0.5 and abs(v[1]["mx"] - (0.5 + 500 / 1800)) < 0.01,
                   f"„Passt so“: zweites Vergleichsbild, das erste auf den Ausschnitt umgerechnet ({v[1]['mx']:.3f})")
            kam["bild"] = kamera(g, 850, 340, 1800)  # irgendwo dazwischen: beide Bilder sagen dasselbe
            a.nah_pruefen()
            a.nah_pruefen()
            pruefe(abs(a.nah["liturgie"]["mx"] - (0.5 + 250 / 1800)) < 0.01 and a.nah_hinweise["liturgie"]["art"] == "nachgefuehrt",
                   f"beide Vergleichsbilder einig: nachgeführt ({a.nah['liturgie']['mx']:.3f})")
            a.nah_hinweise.clear()
            kam["bild"] = kamera(g, 1100, 300, 1800)
            a.befehl({"aktion": "ablauf_nah_setzen", "kategorie": "liturgie", "basis": "Kamera 1", "zoom": 1.5,
                      "mx": 0.5, "my": 0.5})  # gleiche Kamerastellung nochmal bestaetigt: ersetzt, nicht doppelt
            warte(a)
            pruefe(len(a.nah["liturgie"]["vorlagen"]) == 2, "gleiche Kamerastellung: Bild ersetzt statt doppelt")
            a.befehl({"aktion": "ablauf_nah_setzen", "kategorie": "liturgie", "basis": "Kamera 1", "zoom": 1.5,
                      "mx": 0.45, "my": 0.5})  # Ausschnitt selbst verschoben
            warte(a)
            v = a.nah["liturgie"]["vorlagen"]
            pruefe(len(v) == 2 and abs(v[1]["mx"] - (0.45 + 500 / 1800)) < 0.01,
                   f"neuer Ausschnitt in das alte Bild umgerechnet ({v[1]['mx']:.3f})")
            kam["bild"] = kamera(szene(saat=11), 600, 300, 1800)
            a.befehl({"aktion": "ablauf_nah_setzen", "kategorie": "liturgie", "basis": "Kamera 1", "zoom": 1.5,
                      "mx": 0.5, "my": 0.5})  # Kamera zeigt etwas ganz anderes: alte Bilder passen nicht mehr
            warte(a)
            pruefe(len(a.nah["liturgie"]["vorlagen"]) == 1, "ganz andere Stelle bestätigt: alte Vergleichsbilder verworfen")
            kam["bild"] = kamera(g, 1100, 300, 1800)
            a.befehl({"aktion": "ablauf_nah_setzen", "kategorie": "liturgie", "basis": "Kamera 1", "zoom": 1.5,
                      "mx": 0.5, "my": 0.5})
            warte(a)
            a.nah_hinweise.clear()

            print("4) Sperre vor dem Gottesdienst, Neustart")
            kam["bild"] = kamera(g, 1000, 300, 1800)
            jetzt = datetime.datetime.now() + datetime.timedelta(minutes=3)
            a.startzeit, a.datum = jetzt.strftime("%H:%M"), jetzt.date().isoformat()
            a.nah_pruefen()
            a.nah_pruefen()
            pruefe(not a.nah_hinweise and a.nah["liturgie"]["mx"] == 0.5, "ab 5 min vor Beginn: nichts von selbst")
            a._speichern()
            b = start(200)  # Rechner neu gestartet, Kamera leicht anders
            a = b
            kam["bild"] = kamera(g, 1150, 330, 1800)
            a.nah_pruefen()
            a._nah_zuruecksetzen(obs)
            pruefe("Nah Liturgie" in fo.szenen and abs(a.nah["liturgie"]["mx"] - 0.472) < 0.01 and not a._nah_alt,
                   "nach Neustart (auch kurz vor Beginn): sicher erkannt -> nachgeführt statt zurückgesetzt")
            a._speichern()
            b = start(300)
            a = b
            kam["bild"] = kamera(szene(saat=9), 600, 300, 1800)  # ganz anderes Bild
            a.nah_pruefen()
            a._nah_zuruecksetzen(obs)
            pruefe("Nah Liturgie" not in fo.szenen and not a.nah, "nach Neustart nicht erkannt: wie bisher zurückgesetzt")
        finally:
            lauf["an"] = False
            hilfen.anmeldezeit = echt


def main() -> None:
    g = szene()
    vor = kf.bild(kamera(g, 600, 300, 1800))

    print("1) Vergleich")
    v = kf.vergleichen(vor, kf.bild(kamera(g, 600, 300, 1800, rauschen=4, saat=2)))
    pruefe(v["sicher"] and v["gleich"], f"unverändert erkannt ({v['punkte']} Punkte, zoom {v['zoom']:.3f})")
    v = kf.vergleichen(vor, kf.bild(kamera(g, 780, 390, 1800)))  # 180 px nach rechts geschwenkt = Inhalt nach links
    pruefe(v["sicher"] and not v["gleich"] and abs(v["dx"] + 0.1) < 0.01 and abs(v["zoom"] - 1) < 0.01,
           f"Schwenk: dx {v['dx']:.3f} (soll -0.100), zoom {v['zoom']:.3f}")
    v2 = kf.vergleichen(vor, kf.bild(kamera(g, 870, 450, 1500)))  # hineingezoomt 1,2-fach
    pruefe(v2["sicher"] and abs(v2["zoom"] - 1.2) < 0.02, f"Zoom: {v2['zoom']:.3f} (soll 1.200)")
    leute = cv2.imdecode(np.frombuffer(kamera(g, 780, 390, 1800), np.uint8), cv2.IMREAD_GRAYSCALE)
    r = np.random.default_rng(5)
    for _ in range(25):  # Leute laufen durchs Bild: ein Drittel verdeckt
        x, y = int(r.integers(0, 1200)), int(r.integers(200, 700))
        cv2.ellipse(leute, (x, y), (40, 120), 0, 0, 360, int(r.integers(20, 200)), -1)
    vl = kf.vergleichen(vor, kf.bild(cv2.imencode(".jpg", leute)[1].tobytes()))
    pruefe(vl["sicher"] and abs(vl["dx"] + 0.1) < 0.01, f"Leute vor der Kamera: trotzdem sicher ({vl['punkte']} Punkte)")
    v3 = kf.vergleichen(vor, kf.bild(kamera(szene(saat=7), 600, 300, 1800)))
    pruefe(not v3["aussage"], f"ganz anderes Bild: keine Aussage ({v3['punkte']} Punkte)")
    pruefe(kf.bild(cv2.imencode(".png", np.zeros((720, 1280), np.uint8))[1].tobytes()) is None, "schwarzes Bild = kein Bild")

    print("2) Rahmen nachführen")
    ur = {"mx": 0.5, "my": 0.5, "zoom": 1.5}
    # Stelle in der grossen Szene, die der Rahmen zeigt: Mitte des Kamerabilds
    n = kf.nachfuehren(T, 1920, 1080, ur, v, 960, 540)
    pruefe(n["ok"] and abs(n["mx"] - 0.4) < 0.01 and abs(n["my"] - 0.411) < 0.01 and abs(n["zoom"] - 1.5) < 0.02,
           f"Schwenk: Rahmen wandert mit ({n.get('mx', 0):.3f}, {n.get('my', 0):.3f}, {n.get('zoom', 0):.2f})")
    n = kf.nachfuehren(T, 1920, 1080, ur, v2, 960, 540)
    pruefe(n["ok"] and abs(n["zoom"] - 1.25) < 0.03 and abs(n["mx"] - 0.42) < 0.01,
           f"Kamera gezoomt: Rahmen wird größer ({n.get('zoom', 0):.2f}, soll 1.25)")
    weg = kf.vergleichen(vor, kf.bild(kamera(g, 1150, 300, 1800)))
    n = kf.nachfuehren(T, 1920, 1080, {"mx": 0.15, "my": 0.5, "zoom": 1.5}, weg, 960, 540)
    pruefe(weg["aussage"] and not n["ok"] and "Rand" in n["grund"], f"Stelle aus dem Bild geschwenkt: {n.get('grund')}")
    raus = kf.vergleichen(vor, kf.bild(kamera(g, 300, 130, 2400)))  # herausgezoomt
    n = kf.nachfuehren(T, 1920, 1080, {"mx": 0.5, "my": 0.5, "zoom": 1.8}, raus, 960, 540)
    pruefe(not n["ok"] and "unscharf" in n["grund"], f"stark herausgezoomt: {n.get('grund')}")

    im_plugin(g)

    print()
    print("Alles in Ordnung" if not fehler else f"{fehler} FEHLER")
    sys.exit(1 if fehler else 0)


if __name__ == "__main__":
    main()
