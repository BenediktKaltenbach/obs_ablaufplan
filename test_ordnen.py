"""Test: Ablauf-Zeilen ordnen (ordnen.py) - Fliesstext, Eingeruecktes, Ende nach dem Nachspiel.

    .venv\\Scripts\\python.exe test_ordnen.py
"""
import sys
import tempfile
import zipfile
from pathlib import Path

import ablauf as ab
import ordnen

fehler = 0


def pruefe(ok: bool, text: str) -> None:
    global fehler
    print(("  ok    " if ok else "  FEHLER ") + text)
    fehler += 0 if ok else 1


def e(*zeilen):
    return [{"text": z, "ebene": 1 if z.startswith("  ") else 0} for z in zeilen]


def main() -> None:
    print("1) Stopper-Muster")
    pruefe(ordnen.passt("Orgelnachspiel", "%nachspiel%") and ordnen.passt("Nachspiel", "%nachspiel%"), "%nachspiel%")
    pruefe(ordnen.passt("Ausgang: Band", "ausgang%") and not ordnen.passt("Musik zum Ausgang", "ausgang%"), "ausgang%")

    print("2) Fliesstext zum Punkt davor (Segen)")
    z, t = ordnen.ordnen(e("Gottesdienst 22.12. 9:30", "Vaterunser", "Segen",
                           "Der Herr sei vor dir, um dir den rechten Weg zu zeigen.",
                           "So segne dich der gütige Gott,", "der Vater, der Sohn und der Heilige Geist. Amen"))
    pruefe(z == ["Gottesdienst 22.12. 9:30", "Vaterunser", "Segen"], f"nur die Punkte {z}")
    pruefe(len(t.get(2, [])) == 3, "Segensworte als Text unter Segen")
    einzeln = ["Begrüßung, Votum", "Der Herr sei mit Euch..", "Lied 36,1-3+5 Fröhlich soll mein Herze.",
               "Segen (alle stehend, eine Hand geöffnet, die andere segnend auf der Schulter des Nachbarn)",
               "Interview mit N. N. (Pfarrer)", "kurze Stille, dann klingt das Lied: Tochter Zion an",
               "Abkündigungen(Danke Kigo, Technik, Orgel, BfdW, GD, Friedenslicht)", "Höret den Trost I",
               "Wir ziehen gemeinsam nach draußen und singen dort weiter.", "Lobvers: 37,4 Ich sehe dich mit Freuden an.",
               "Lied 45,1-4 Herbei o ihr.(während des Liedes wird das Opfer eingesammelt)"]
    z, t = ordnen.ordnen(e("GD", *einzeln))
    pruefe(z[1:] == einzeln and not t, f"eine Zeile = ein Punkt, auch lange und ganze Sätze {t}")
    z, t = ordnen.ordnen(e("GD", "Gebet", " ".join(["Wort"] * 40), "Predigt"))
    pruefe(z == ["GD", "Gebet", "Predigt"] and len(t[1]) == 1, "sehr lange Zeile: Text")

    print("3) Nach dem Nachspiel: Anhang zum gleichnamigen Punkt")
    z, t = ordnen.ordnen(e("GD 24.12. 17 Uhr", "Eingangsgebet (Rudolf)", "Segen", "Orgelnachspiel",
                           "Eingangsgebet", "Gott, immer und überall bist Du da. Du machst dich klein.",
                           "Notiz für die Technik"))
    pruefe(z == ["GD 24.12. 17 Uhr", "Eingangsgebet (Rudolf)", "Segen", "Orgelnachspiel"], f"endet mit dem Nachspiel {z}")
    pruefe(t.get(1) == ["Gott, immer und überall bist Du da. Du machst dich klein.", "Notiz für die Technik"],
           f"Gebetstext beim Eingangsgebet {t}")
    z, t = ordnen.ordnen(e("GD", "Segen", "Nachspiel", "Kirchenkaffee im Foyer"))
    pruefe(z[-1] == "Nachspiel" and t == {2: ["Kirchenkaffee im Foyer"]}, "nach dem Nachspiel ist Schluss: Notiz am Nachspiel")
    z, t = ordnen.ordnen(e("GD", "Predigt", "Segen", "Nachspiel", "Technik: Beamer aus", "Gebet vorbereiten", "Predigt", "Text dazu"))
    pruefe(z == ["GD", "Predigt", "Segen", "Nachspiel"] and t == {3: ["Technik: Beamer aus", "Gebet vorbereiten"], 1: ["Text dazu"]},
           f"Notizen ans Nachspiel, danach der Anhang zum gleichnamigen Punkt {t}")
    z, t = ordnen.ordnen(e("GD", "Segen", "Orgelnachspiel", "Posaunennachspiel", "Notiz", "Lied 44,1-3"))
    pruefe(z[1:] == ["Segen", "Orgelnachspiel", "Posaunennachspiel", "Lied 44,1-3"] and t == {3: ["Notiz"]},
           f"zweites Nachspiel und Liedzeile bleiben Punkte {z}")
    taufe = ["Taufe", "Segen für das Kind", "Bläsernachspiel", "Predigt", "Gebet", "Segen", "Orgelnachspiel"]
    z, t = ordnen.ordnen(e("GD", *taufe, "Stühle stellen"))
    pruefe(z[1:] == taufe and t == {7: ["Stühle stellen"]}, "Taufsegen mit Nachspiel mittendrin beendet nichts")
    z, t = ordnen.ordnen(e("GD", "Segen", "Ausgangslied", "Kirchenkaffee"))
    pruefe(z[1:] == ["Segen", "Ausgangslied", "Kirchenkaffee"], "ohne Nachspiel bleibt alles ein Punkt")
    mitten = ["Lied 11,1-5", "Bläsernachspiel", "Gedanken", "Lied 11,6", "Vaterunser", "Segen", "Nachspiel"]
    z, t = ordnen.ordnen(e("GD", *mitten))
    pruefe(z[1:] == mitten and not t, "Bläsernachspiel mitten im Gottesdienst: danach geht nichts verloren")

    print("4) Eingerückt")
    z, t = ordnen.ordnen(e("GD", "Lesung", "  Lob, Anbetung, Ruhm und Ehre", "  Lied EG 324", "Predigt"))
    pruefe(z == ["GD", "Lesung", "Lob, Anbetung, Ruhm und Ehre", "Lied EG 324", "Predigt"] and not t,
           f"mit Tab eingerückt: eigene Punkte {z}")
    def l(text, liste=True, tiefe=720, ebene=1):
        return {"text": text, "ebene": ebene, "tiefe": tiefe, "liste": liste}
    z, t = ordnen.ordnen(e("GD", "Ansagen:") + [l("Alle sind eingeladen"), l("Danke an das Team"), l("Lied EG 1")] + e("Segen"))
    pruefe(z == ["GD", "Ansagen:", "Lied EG 1", "Segen"] and len(t[1]) == 2, f"Aufzählung = Notizen, Lied darin bleibt {z}")
    z, t = ordnen.ordnen(e("GD", "Predigt") + [l("am Pult", liste=False, tiefe=2160)] + e("Abendmahl") + [l("Präfation"), l("Dank")])
    pruefe(z == ["GD", "Predigt", "Abendmahl", "Präfation", "Dank"] and t == {1: ["am Pult"]},
           f"extrem eingerückt = Notiz, unter Abendmahl alles Punkte {z}")
    z, t = ordnen.ordnen(e("GD") + [l("Begrüßung", ebene=0, tiefe=0), l("Interview mit N. N.", ebene=0, tiefe=0)])
    pruefe(len(z) == 3 and not t, "ganzer Ablauf als Aufzählung: alles Punkte")

    print("4b) Tabelle: eine Tabellenzeile = ein Punkt")
    with tempfile.TemporaryDirectory() as tmp_:
        import gliederung
        w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        def zelle(*ab_): return "<w:tc>" + "".join(f"<w:p><w:r><w:t>{x}</w:t></w:r></w:p>" for x in ab_) + "</w:tc>"
        zeilen = [("Was", "Wer"), ("Gebet", "N. N."), ("Lied: Stille Nacht", ""), ("Impuls", "Pfarrer"), ("Nur links",)]
        xml = "<w:p><w:r><w:t>GD 24.12.</w:t></w:r></w:p><w:tbl>" + "".join(
            "<w:tr>" + "".join(zelle(c) for c in r) + "</w:tr>" for r in zeilen) \
            + "<w:tr>" + zelle("Infos", "Einladung") + zelle("N. N.") + "</w:tr><w:tr>" + zelle("10:05") + zelle("Segen") + zelle("alle") + "</w:tr></w:tbl>"
        with zipfile.ZipFile(Path(tmp_) / "t.docx", "w") as d:
            d.writestr("word/document.xml", f"<w:document {w}><w:body>{xml}</w:body></w:document>")
        z = [x["text"] for x in gliederung.lese_gliederung(Path(tmp_) / "t.docx")]
        pruefe(z == ["GD 24.12.", "Gebet (N. N.)", "Lied: Stille Nacht", "Impuls (Pfarrer)", "Nur links", "Infos (N. N.)",
                     "Einladung", "Segen (alle)"], f"Name in Klammern, Kopfzeile und Uhrzeit weg {z}")

    print("5) Im Ablauf: Datei offen in Word / Text im Dock")
    with tempfile.TemporaryDirectory() as tmp_:
        tmp = Path(tmp_)
        w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        absaetze = "".join(f"<w:p><w:r><w:t>{x}</w:t></w:r></w:p>" for x in
                           ("Gottesdienst 24.12.2026 17 Uhr", "Orgelvorspiel", "Eingangsgebet", "Segen",
                            "Der Herr segne dich und behüte dich,", "er lasse sein Angesicht leuchten über dir", "und gebe dir seinen Frieden. Amen",
                            "Orgelnachspiel", "Eingangsgebet", "Gott, du bist da."))
        with zipfile.ZipFile(tmp / "a.docx", "w") as z:
            z.writestr("word/document.xml", f"<w:document {w}><w:body>{absaetze}</w:body></w:document>")
        a = ab.Ablauf(tmp, tmp / "stand.json", {"kameras_auto": False})
        a.listen_ordner = tmp / "listen"
        sperre = None
        if sys.platform == "win32":  # wie Word: ohne Freigabe zum Loeschen geoeffnet
            import ctypes
            from ctypes import wintypes
            k32 = ctypes.WinDLL("kernel32")
            k32.CreateFileW.restype = wintypes.HANDLE
            sperre = k32.CreateFileW(str(tmp / "a.docx"), 0xC0010000, 0x3, None, 3, 0x80, None)  # mit DELETE-Zugriff
        try:
            a.laden("a.docx")
        finally:
            if sperre:
                k32.CloseHandle(wintypes.HANDLE(sperre))
        texte = [p["text"] for p in a.punkte if not p.get("anfang")]
        pruefe(texte == ["Orgelvorspiel", "Eingangsgebet", "Segen", "Orgelnachspiel"], f"geladen, obwohl offen: {texte} {a.meldung}")
        sn = a.schnappschuss()["punkte"]
        segen = next(p for p in sn if p["text"] == "Segen")
        pruefe(len(segen["notiz"]) == 3, "Segenstext im Dock beim Segen")

    print("6) KI prüft offene Punkte nach (gespielte KI)")
    import ki
    import time
    gefragt = []
    ki.modelle = lambda *a, **k: ["qwen3:8b"]

    def einordnen(ueberschrift, zeilen, modell, **k):
        gefragt.append(list(zeilen))
        return [{"ablaufpunkt": z != "Danke an alle Helfer im Hintergrund", "kategorie": "sonstiges" if "Sandbild" in z else ""}
                for z in zeilen]
    ki.ablauf_einordnen = einordnen
    with tempfile.TemporaryDirectory() as tmp_:
        tmp = Path(tmp_)
        (tmp / "b.txt").write_text("GD 22.12.2026 9:30 Uhr\nBegrüßung\nSandbildgeschichte\n"
                                    "Danke an alle Helfer im Hintergrund\nSegen\n", encoding="utf-8")
        a = ab.Ablauf(tmp, tmp / "stand.json", {"kameras_auto": False, "ki_modell": "qwen3:8b"})
        a.listen_ordner = tmp / "listen"
        a.laden("b.txt")
        sofort = [p["text"] for p in a.punkte if not p.get("anfang")]
        pruefe(len(sofort) == 4, f"sofort alles da: {sofort}")
        for _ in range(50):
            if a.meldung and a.meldung["text"].startswith("KI:"):
                break
            time.sleep(0.1)
        texte = [p["text"] for p in a.punkte if not p.get("anfang")]
        pruefe(gefragt == [["Sandbildgeschichte", "Danke an alle Helfer im Hintergrund"]], f"nur offene Punkte gefragt {gefragt}")
        pruefe(texte == sofort, f"KI versteckt nichts: {texte}")
        sn = a.schnappschuss()["punkte"]
        pruefe([p["text"] for p in sn if p["kein_schritt"]] == ["Danke an alle Helfer im Hintergrund"], "nur als fraglich markiert")
        sand = next(p for p in sn if p["text"] == "Sandbildgeschichte")
        pruefe(sand["kategorie"] == "sonstiges" and sand["kategorie_ki"], "Kategorie von der KI, im Dock markiert")
        gefragt.clear()
        a.laden("b.txt")
        time.sleep(0.5)
        pruefe(gefragt == [] and [p["text"] for p in a.punkte if not p.get("anfang")] == texte,
               "zweites Laden: aus dem Gemerkten, ohne neue Anfrage")
        a.befehl({"aktion": "ablauf_kategorie", "index": 2, "wert": "pult", "nr": a.nr})
        pruefe(not a.schnappschuss()["punkte"][2]["kategorie_ki"], "von Hand geändert: keine KI-Marke mehr")
        a.befehl({"aktion": "ablauf_kein_schritt", "nr": a.nr, "wert": "behalten"})
        a.laden("b.txt")
        time.sleep(0.5)
        pruefe(not any(p["kein_schritt"] for p in a.schnappschuss()["punkte"]), "„Behalten“ gilt auch beim nächsten Laden")
        cache = a._ki_cache(); cache[ab._ki_schluessel("Danke an alle Helfer im Hintergrund")]["ablaufpunkt"] = False
        a._ki_cache_schreiben(cache)
        a.laden("b.txt")
        time.sleep(0.5)
        a.befehl({"aktion": "ablauf_kein_schritt", "nr": a.nr, "wert": "weg"})
        weg = [p["text"] for p in a.punkte if not p.get("anfang")]
        a.laden("b.txt")
        time.sleep(0.5)
        pruefe(len(weg) == 3 and [p["text"] for p in a.punkte if not p.get("anfang")] == weg, f"„Entfernen“ bleibt entfernt {weg}")

    print("7) KI macht Text wieder zum Punkt (gespielte KI)")
    ki.text_pruefen = lambda paare, modell, **k: [z.startswith("Interview") for _, z in paare]
    import gliederung
    gliederung.lese_gliederung = lambda pfad: e("GD 22.12.2026 9:30 Uhr", "Begrüßung", "Ansagen:") + [
        l("Danke an das Team"), l("Interview mit N. N."), l("Termine im Januar")] + e("Segen")
    with tempfile.TemporaryDirectory() as tmp_:
        tmp = Path(tmp_)
        (tmp / "c.txt").write_text("x", encoding="utf-8")
        a = ab.Ablauf(tmp, tmp / "stand.json", {"kameras_auto": False, "ki_modell": "qwen3:8b"})
        a.listen_ordner = tmp / "listen"

        def laden():
            a.laden("c.txt")
            time.sleep(0.6)
            return [p["text"] for p in a.punkte if not p.get("anfang")]
        soll = ["Begrüßung", "Ansagen:", "Interview mit N. N.", "Segen"]
        pruefe(laden() == soll, f"Interview ist ein Punkt {[p['text'] for p in a.punkte]}")
        i = next(k for k, p in enumerate(a.punkte) if p["text"] == "Ansagen:")
        pruefe(a.punkte[i]["notiz"] == ["Danke an das Team", "Termine im Januar"], "der Rest bleibt Text")
        a.befehl({"aktion": "ablauf_text_zu_punkt", "nr": a.nr, "index": i, "text": "Termine im Januar"})
        mit = [p["text"] for p in a.punkte if not p.get("anfang")]
        pruefe(mit == soll[:2] + ["Termine im Januar"] + soll[2:], f"von Hand: → Punkt {mit}")
        pruefe(laden() == mit, "nach dem Neuladen genauso, nichts doppelt")
        a.befehl({"aktion": "ablauf_punkt_loeschen", "nr": a.nr, "index": i + 2})
        pruefe(laden() == [x for x in mit if not x.startswith("Interview")], "gelöscht bleibt gelöscht")

    print("Stichworte mit Vorrang (!)")
    w = {"lied": ["lied", "chor", "posaune"], "liturgie": ["segen"], "musik": ["!vorspiel", "nachspiel"]}
    for text, soll in (("Orgelvorspiel/Posaunenvorspiel", "musik"), ("Kurzes Choralvorspiel, wenn möglich zu: Ich steh", "musik"),
                       ("Vorspiel zum Lied 36", "musik"), ("Lied 36,1-3 mit Orgelvorspiel", "lied"),
                       ("Lied 36 (mit Vorspiel)", "lied"), ("Chor: Freue dich", "lied"), ("Segen", "liturgie")):
        pruefe(ab.kategorie_erkennen(text, w) == soll, f"{text} -> {soll}")

    print()
    print("Alles in Ordnung" if not fehler else f"{fehler} FEHLER")
    sys.exit(1 if fehler else 0)


if __name__ == "__main__":
    main()
