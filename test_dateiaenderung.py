"""Test: Ablauf-Datei wird geaendert, waehrend der Ablauf geladen ist (dateivergleich.py, Ablauf.datei_pruefen).

    .venv\\Scripts\\python.exe test_dateiaenderung.py
"""
import datetime
import os
import sys
import tempfile
import time
from pathlib import Path

import ablauf as ab
import dateivergleich as dv

fehler = 0
HEUTE = datetime.date.today().strftime("%d.%m.%Y")
KOPF = f"Gottesdienst {HEUTE} 10:00 Uhr"
BASIS = ["Orgelvorspiel", "Begrüßung (A. B.)", "Lied 36,1-3 Fröhlich soll", "Lesung Lk 2", "Predigt", "Fürbitten", "Segen"]


def pruefe(ok: bool, text: str) -> None:
    global fehler
    print(("  ok    " if ok else "  FEHLER ") + text)
    fehler += 0 if ok else 1


def main() -> None:
    print("1) Zeilen zuordnen")
    n = ["Orgelvorspiel", "Interview", "Begrüßung (C. D.)", "Lied 36,1-4 Fröhlich soll", "Predigt", "Lesung Lk 2", "Segen"]
    p = dv.vergleichen(BASIS, n)
    pruefe(p == {0: 0, 2: 1, 3: 2, 4: 4, 5: 3, 6: 6}, f"neu, umformuliert, verschoben, entfernt {p}")
    pruefe(dv.vergleichen(["Lied", "Lied"], ["Lied", "Lied", "Lied"]).keys() >= {0, 1}, "gleiche Zeilen mehrfach")
    pruefe(dv.gleiches_lied("Lied 36,1-3 Fröhlich", "Lied 36,1-3 Fröhlich (Orgel)") == (True, True), "Zusatz in Klammern: gleich")
    pruefe(dv.gleiches_lied("Lied 36,1-3 Fröhlich", "Lied 36,1-4 Fröhlich") == (True, False), "andere Strophen")
    pruefe(dv.gleiches_lied("Lied 36,1-3 Fröhlich", "Lied 37,1-3 Ich steh") == (False, False), "anderes Lied")

    with tempfile.TemporaryDirectory() as tmp_:
        tmp = Path(tmp_)
        datei, uhr = tmp / "a.txt", [time.time() - 1000]

        def schreiben(zeilen, kopf=KOPF):
            datei.write_text("\n".join([kopf] + zeilen), encoding="utf-8")
            uhr[0] += 10
            os.utime(datei, (uhr[0], uhr[0]))

        def neu():
            x = ab.Ablauf(tmp, tmp / "stand.json", {"kameras_auto": False})
            x.listen_ordner = tmp / "listen"
            return x

        def texte(x):
            return [p["text"] for p in x.punkte if not p.get("anfang")]

        def punkt(x, anfang):
            return next(p for p in x.punkte if p["text"].startswith(anfang))

        def befehl(x, aktion, **k):
            x.befehl({"aktion": aktion, "nr": x.nr, **k})

        print("2) Vor dem Gottesdienst: von selbst")
        schreiben(BASIS)
        a = neu()
        a.laden("a.txt")
        pruefe(a.datei_pruefen() is False, "unverändert: nichts")
        i = a.punkte.index(punkt(a, "Begrüßung"))
        befehl(a, "ablauf_kategorie", index=i, wert="predigt")
        punkt(a, "Begrüßung")["kamera"] = "Kamera 2"
        punkt(a, "Lied 36").update(lied="x.sng", lied_hand=True, folge=["Vers 1"])
        befehl(a, "ablauf_punkt_loeschen", index=a.punkte.index(punkt(a, "Fürbitten")))
        befehl(a, "ablauf_punkt_neu", text="Eigener Punkt")
        schreiben(["Orgelvorspiel", "Interview mit N. N.", "Begrüßung (C. D.)", "Lied 36,1-4 Fröhlich soll", "Predigt",
                   "Lesung Lk 2", "Fürbitten", "Segen"])
        pruefe(a.datei_pruefen() is True, "Änderung bemerkt")
        soll = ["Orgelvorspiel", "Interview mit N. N.", "Begrüßung (C. D.)", "Lied 36,1-4 Fröhlich soll", "Predigt",
                "Lesung Lk 2", "Segen", "Eigener Punkt"]
        pruefe(texte(a) == soll, f"neu, geändert, verschoben; gelöscht bleibt weg, eigener bleibt {texte(a)}")
        b = punkt(a, "Begrüßung")
        pruefe(b["kategorie"] == "predigt" and b["kamera"] == "Kamera 2", "Kategorie und Kamera der geänderten Zeile bleiben")
        lied = punkt(a, "Lied 36")
        pruefe(lied.get("lied") == "x.sng" and not lied.get("folge"), "gleiches Lied bleibt, eigene Strophenfolge nicht")
        pruefe("1 neu" in a.meldung["text"] and "2 geändert" in a.meldung["text"], f"Meldung: {a.meldung['text']}")
        pruefe(a.datei_pruefen() is False, "danach Ruhe")
        schreiben([z.replace("Lied 36,1-4 Fröhlich soll", "Lied 37,1-4 Fröhlich soll") for z in soll[:-1]], KOPF.replace("10:00", "11:30"))
        a.datei_pruefen()
        pruefe(not punkt(a, "Lied 37").get("lied"), "anderes Lied: wird neu zugeordnet")
        pruefe(a.startzeit == "11:30", "neue Uhrzeit übernommen")
        schreiben([z for z in soll[:-1] if z != "Predigt"], KOPF)
        a.datei_pruefen()
        pruefe("Predigt" not in texte(a) and len(texte(a)) == len(soll) - 1, "entfernte Zeile ist weg")

        print("3) Gerade gespeichert / kaputt")
        stand = texte(a)
        datei.write_text(KOPF + "\nNur das", encoding="utf-8")
        pruefe(a.datei_pruefen() is False and texte(a) == stand, "erst kurz warten, ob noch geschrieben wird")
        schreiben([], "")
        pruefe(a.datei_pruefen() is False and texte(a) == stand, "leere Datei: nichts löschen")

        print("4) Im Gottesdienst: nur anzeigen")
        schreiben(BASIS)
        a.datei_pruefen()
        a.aktuell = a.punkte.index(punkt(a, "Lesung"))
        a._begonnen_bei = a.aktuell
        mitte = ["Orgelvorspiel", "Kindersegnung", "Begrüßung (A. B.)", "Lied 36,1-3 Fröhlich soll", "Predigt", "Segen"]
        vorher = texte(a)
        schreiben(mitte)
        a.datei_pruefen()
        d = a.schnappschuss()["datei_neu"]
        pruefe(texte(a) == vorher and d and d["neu"] == ["Kindersegnung"] and "Lesung Lk 2" in d["weg"], f"nur Anzeige {d}")
        befehl(a, "ablauf_datei_neu", wert="lassen")
        pruefe(a.schnappschuss()["datei_neu"] is None and a.datei_pruefen() is False and texte(a) == vorher, "nicht übernehmen")
        schreiben(mitte + ["Nachspiel"])
        a.datei_pruefen()
        befehl(a, "ablauf_datei_neu", wert="nehmen")
        pruefe("Nachspiel" in texte(a), f"übernehmen {texte(a)}")
        pruefe(a.punkte[a.aktuell]["text"] == "Lesung Lk 2" and a._begonnen_bei == a.aktuell,
               "laufender Punkt bleibt, auch wenn er in der Datei fehlt")

        (tmp / "261225Fest.txt").write_text("Gottesdienst am Fest 10 Uhr\nLied EG 1\nSegen", encoding="utf-8")
        f = neu()
        f.laden("261225Fest.txt")
        pruefe(f.datum == "2026-12-25", f"Tag aus dem Dateinamen, wenn er im Text fehlt: {f.datum}")

        print("5) Geändert, während das Plugin aus war")
        schreiben(BASIS)
        a = neu()
        (tmp / "listen" / "a.txt.json").unlink()
        a.laden("a.txt")
        punkt(a, "Begrüßung")["kamera"] = "Kamera 2"
        befehl(a, "ablauf_liste_speichern")
        a._speichern()
        anders = ["Orgelvorspiel", "Begrüßung (E. F.)"] + BASIS[2:] + ["Nachspiel"]
        schreiben(anders)
        b = neu()
        b.datei_pruefen()
        pruefe(texte(b) == anders and punkt(b, "Begrüßung")["kamera"] == "Kamera 2", f"nach dem Start übernommen {texte(b)}")
        schreiben(["Orgelvorspiel", "Begrüßung (G. H.)"] + anders[2:])
        c = neu()
        c.laden("a.txt")
        pruefe(punkt(c, "Begrüßung (G. H.)")["kamera"] == "Kamera 2", "auch beim Laden behält die geänderte Zeile ihre Kamera")
        datei.unlink()
        pruefe(c.datei_pruefen() is False and len(texte(c)) == len(anders), "Datei weg: Liste bleibt")

    print()
    print("Alles in Ordnung" if not fehler else f"{fehler} FEHLER")
    sys.exit(1 if fehler else 0)


if __name__ == "__main__":
    main()
