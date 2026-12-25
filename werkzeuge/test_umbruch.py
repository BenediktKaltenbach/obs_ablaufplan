"""Test: umbruch.py / umbruch_pruefen.py (Zeilenumbrueche, Uebernehmen mit Sicherung).

    .venv\\Scripts\\python.exe test_umbruch.py
"""
import json
import sys
import tempfile
from pathlib import Path

from pathlib import Path as _Pfad

sys.path.insert(0, str(_Pfad(__file__).resolve().parent.parent))  # Plugin-Module

import umbruch as u
import umbruch_pruefen as up

fehler = 0


def pruefe(ok: bool, text: str) -> None:
    global fehler
    print(("  ok    " if ok else "  FEHLER ") + text)
    fehler += 0 if ok else 1


LANG = ("Bei Dir gilt nichts denn Gnad und Gunst, die Sünde zu vergeben; es ist doch unser Tun umsonst auch "
        "in dem besten Leben. Vor Dir niemand sich rühmen kann, es muss Dich fürchten jedermann und Deiner Gnade leben.")


def main() -> None:
    print("1) Umbrüche")
    r = u.folie_mit_teilen([LANG])
    zeilen = [z for t, _ in r for z in t]
    pruefe(" ".join(zeilen) == LANG, "kein Wort verloren, Reihenfolge gleich")
    pruefe(not any(z.startswith("Leben.") for z in zeilen), f"keine Zeile beginnt mit „Leben.“ {zeilen}")
    pruefe(min(px for _, px in r) >= u.MIN_SCHRIFT, "Schrift groß genug")
    kurz = ["Großer Gott, wir loben dich,", "Herr, wir preisen deine Stärke."]
    pruefe(u.folie_mit_teilen(kurz) == [(kurz, u.schriftgroesse(kurz))], "große Folie bleibt unverändert")
    cr = ["Musik & Text: Max Mustermann, © 2001 Beispielverlag GmbH, alle Rechte vorbehalten, Nachdruck verboten"]
    pruefe(u.folie_mit_teilen(cr)[0][0] == cr, "Copyright-Folie bleibt")
    pruefe(u.lied_pruefen("#Title=x\r\n#Chords=AAA\r\n---\r\nText") == "Akkorde", "Lieder mit Akkorden übersprungen")

    print("2) Übernehmen mit Sicherung")
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        up.ENTSCHEIDUNGEN = tmp / "entscheidungen.json"
        up.SICHERUNG_BASIS = tmp / "sicherung"
        lieder = tmp / "lieder"
        (lieder / "EG").mkdir(parents=True)
        text = "#Title=Test\r\n#Editor=x\r\n---\r\nVers 1\r\n" + LANG + "\r\n---\r\nVers 2\r\nKurz und gut,\r\nso bleibt es.\r\nNoch eine Zeile,\r\nund noch eine.\r\n---\r\n" + LANG + "\r\n"
        datei = lieder / "EG" / "Test.sng"
        datei.write_bytes(text.encode("cp1252"))
        s = up.Sammlung(lieder)
        s.sammeln()
        pruefe(len(s.lieder) == 1 and s.lieder[0]["rel"] == str(Path("EG/Test.sng")), "Lied gefunden")
        x = s.lieder[0]
        geaenderte = [i for i, v in enumerate(x["vorschlag"]) if v["geaendert"]]
        pruefe(geaenderte == [0, 2], f"Folien 1 und 3 geändert ({geaenderte})")
        pruefe(s.entscheiden(x["rel"], "uebernehmen", [2], "falsch") != "ok", "falscher Stand: nichts geschrieben")
        pruefe(datei.read_bytes() == text.encode("cp1252"), "Datei unverändert")
        pruefe(s.entscheiden(x["rel"], "uebernehmen", [2], x["hash"]) == "ok", "übernommen (Folie 3 gelassen)")
        neu = datei.read_bytes().decode("cp1252")
        pruefe(neu.startswith("#Title=Test\r\n#Editor=x\r\n---\r\nVers 1\r\n"), "Kopf und Überschrift bleiben")
        pruefe("\r\n---\r\nVers 2\r\nKurz und gut,\r\nso bleibt es.\r\nNoch eine Zeile,\r\nund noch eine.\r\n---\r\n" + LANG + "\r\n" in neu, "Folie 2 und 3 unverändert")
        pruefe("\n" not in neu.replace("\r\n", ""), "nur CRLF")
        teil1 = neu.split("\r\n---\r\nVers 2")[0]
        pruefe(" ".join(teil1.split("\r\n")[4:]).replace(" --- ", " ").replace("--- ", "") .count("Gnade leben.") == 1,
               "Text von Folie 1 vollständig")
        pruefe((up.SICHERUNG_BASIS).is_dir() and any(up.SICHERUNG_BASIS.rglob("Test.sng")), "Original gesichert")
        gesichert = next(up.SICHERUNG_BASIS.rglob("Test.sng")).read_bytes()
        pruefe(gesichert == text.encode("cp1252"), "Sicherung = Original")
        e = json.loads(up.ENTSCHEIDUNGEN.read_text(encoding="utf-8"))
        pruefe(e[x["rel"]]["aktion"] == "uebernommen", "Entscheidung gemerkt")
        s2 = up.Sammlung(lieder)
        s2.sammeln()
        pruefe(s2.lieder == [], "erledigtes Lied kommt nicht wieder")
    print()
    print("Alles in Ordnung" if not fehler else f"{fehler} FEHLER")
    sys.exit(1 if fehler else 0)


if __name__ == "__main__":
    main()
