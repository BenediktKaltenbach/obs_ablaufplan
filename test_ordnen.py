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
    for kurz in ("Begrüßung, Votum", "Der Herr sei mit Euch", "Lied 37,1+2+9 Ich steh an", "Fürbitten (Ulrich mit Kl 4)",
                 "Abkündigungen(Danke Kigo, Technik, Orgel, BfdW, GD, Friedenslicht)", "Chor: Fröhliche Weihnacht"):
        pruefe(not ordnen.ist_fliesstext(kurz), f"Punkt bleibt Punkt: {kurz}")
    for lied in ("Lied 36,1-3+5 Fröhlich soll mein Herze.", "Lobvers: 37,4 Ich sehe dich mit Freuden an."):
        pruefe(not ordnen.ist_fliesstext(lied), f"Liedzeile mit Punkt am Ende bleibt Punkt: {lied}")

    print("3) Nach dem Nachspiel: Anhang zum gleichnamigen Punkt")
    z, t = ordnen.ordnen(e("GD 24.12. 17 Uhr", "Eingangsgebet (Rudolf)", "Segen", "Orgelnachspiel",
                           "Eingangsgebet", "Gott, immer und überall bist Du da. Du machst dich klein.",
                           "Notiz für die Technik"))
    pruefe(z == ["GD 24.12. 17 Uhr", "Eingangsgebet (Rudolf)", "Segen", "Orgelnachspiel"], f"endet mit dem Nachspiel {z}")
    pruefe(t.get(1) == ["Gott, immer und überall bist Du da. Du machst dich klein.", "Notiz für die Technik"],
           f"Gebetstext beim Eingangsgebet {t}")
    z, t = ordnen.ordnen(e("GD", "Segen", "Nachspiel", "Kollekte heute für Brot für die Welt"))
    pruefe(z == ["GD", "Segen", "Nachspiel"] and t.get(2) == ["Kollekte heute für Brot für die Welt"], "sonst zum Nachspiel")
    z, _ = ordnen.ordnen(e("GD", "Nachspiel", "Lied EG 1"), ende_muster=[])
    pruefe(z == ["GD", "Nachspiel", "Lied EG 1"], "ohne Muster: kein Ende")

    print("4) Eingerückt")
    z, t = ordnen.ordnen(e("GD", "Predigt", "  Pfarrerin Müller", "  Lied EG 324", "Abendmahl", "  Einsetzungsworte", "  Austeilung"))
    pruefe(z == ["GD", "Predigt", "Lied EG 324", "Abendmahl", "Einsetzungsworte", "Austeilung"],
           f"Notiz zum Punkt, eigenes Lied bleibt, Abendmahl: alle {z}")
    pruefe(t.get(1) == ["Pfarrerin Müller"], "Name als Text zur Predigt")

    print("5) Im Ablauf: Datei offen in Word / Text im Dock")
    with tempfile.TemporaryDirectory() as tmp_:
        tmp = Path(tmp_)
        w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        absaetze = "".join(f"<w:p><w:r><w:t>{x}</w:t></w:r></w:p>" for x in
                           ("Gottesdienst 24.12.2026 17 Uhr", "Orgelvorspiel", "Segen",
                            "Der Herr segne dich und behüte dich, er lasse sein Angesicht leuchten.",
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
        pruefe(texte == ["Orgelvorspiel", "Segen", "Orgelnachspiel"], f"geladen, obwohl offen: {texte} {a.meldung}")
        sn = a.schnappschuss()["punkte"]
        segen = next(p for p in sn if p["text"] == "Segen")
        pruefe(len(segen["notiz"]) == 1, "Segenstext im Dock beim Segen")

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
        pruefe(texte == ["Begrüßung", "Sandbildgeschichte", "Segen"], f"Text-Zeile weg: {texte}")
        sand = next(p for p in a.punkte if p["text"] == "Sandbildgeschichte")
        pruefe(sand["kategorie"] == "sonstiges" and sand["notiz"] == ["Danke an alle Helfer im Hintergrund"],
               "Kategorie von der KI, Text zum Punkt davor")
        pruefe(a.schnappschuss()["punkte"][2]["kategorie_ki"], "im Dock als KI markiert")
        gefragt.clear()
        a.laden("b.txt")
        time.sleep(0.5)
        pruefe(gefragt == [] and [p["text"] for p in a.punkte if not p.get("anfang")] == texte,
               "zweites Laden: aus dem Gemerkten, ohne neue Anfrage")
        a.befehl({"aktion": "ablauf_kategorie", "index": 2, "wert": "pult", "nr": a.nr})
        pruefe(not a.schnappschuss()["punkte"][2]["kategorie_ki"], "von Hand geändert: keine KI-Marke mehr")

    print()
    print("Alles in Ordnung" if not fehler else f"{fehler} FEHLER")
    sys.exit(1 if fehler else 0)


if __name__ == "__main__":
    main()
