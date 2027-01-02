"""Test: SongBeamer-Ablaufplan (.col) aus dem Plan, Lieder/Medien einfuegen, Liedsuche, Starter.

    .venv\\Scripts\\python.exe test_starter.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from types import SimpleNamespace

HIER = Path(__file__).resolve().parent
sys.path.insert(0, str(HIER))

import ablauf as ab  # noqa: E402
import sbplan  # noqa: E402
import starter  # noqa: E402
from abgleich import normalisiere  # noqa: E402

FEHLER = 0


def pruefe(ok: bool, text: str) -> None:
    global FEHLER
    print(f"  {'ok    ' if ok else 'FEHLER'} {text}")
    if not ok:
        FEHLER += 1


def lied(titel: str, strophen: list[str]) -> str:
    return f"#Title={titel}\n" + "".join(f"---\nVers {i}\n{s}\n" for i, s in enumerate(strophen, 1))


def aufbauen(tmp: Path) -> tuple[ab.Ablauf, Path]:
    songs = tmp / "SongBeamer" / "Songs"
    for o in ("EG", "Lobpreis"):
        (songs / o).mkdir(parents=True)
    (tmp / "SongBeamer" / "Hintergrund").mkdir()
    (tmp / "SongBeamer" / "Hintergrund" / "Taufe Kerze.jpg").write_bytes(b"\xff\xd8\xff")
    (songs / "EG" / "EG 331 Großer Gott.sng").write_text(lied("Großer Gott, wir loben dich", ["a", "b", "c", "d"]), encoding="utf-8")
    (songs / "Lobpreis" / "Herr, wir bitten - Komm und segne uns.sng").write_text(
        lied("Herr, wir bitten: Komm und segne uns", ["Herr, wir bitten, komm und segne uns", "zwei"]), encoding="utf-8")
    ordner = tmp / "Abläufe"
    ordner.mkdir()
    (ordner / "Gottesdienst 2026-12-28.txt").write_text(
        "Gottesdienst am 28.12.2026, 10:00 Uhr\nEingangslied: EG 331\nPredigt\nLied\nSegen\n", encoding="utf-8")
    lieder, titel = [], []
    for d in sorted(songs.rglob("*.sng")):
        t = next(z[7:] for z in d.read_text(encoding="utf-8").splitlines() if z.startswith("#Title="))
        lieder.append(SimpleNamespace(kopf={"Songbook": "EG 331"} if "EG 331" in d.name else {}, datei=d, folien=[1]))
        titel.append(normalisiere(t))
    a = ab.Ablauf(ordner, tmp / "stand.json", {"anfang_szene": ""})
    a.lied_ordner, a.medien_ordner = songs, songs.parent
    a.pruefung_anstossen = lambda *x, **y: None
    a.bereit(SimpleNamespace(bib=SimpleNamespace(lieder=lieder), titel_norm=titel))
    a.laden("Gottesdienst 2026-12-28.txt")
    return a, ordner


def main() -> int:
    print("1) DFM-Text")
    pruefe(ab._dfm_wert("Stärke 'x'") == ["'St'#228'rke ''x'''"], "Umlaut als #228, Hochkomma verdoppelt")
    lang = ab._dfm_eigenschaft("FileName", "a" * 150)
    pruefe(len(lang) > 2 and lang[1].endswith(" +"), "lange Werte in Zeilen mit +")

    with tempfile.TemporaryDirectory() as tmp_:
        tmp = Path(tmp_)
        a, ordner = aufbauen(tmp)
        texte = [p["text"] for p in a.punkte]
        i_lied = next(i for i, p in enumerate(a.punkte) if p["text"].startswith("Eingangslied"))
        i_frei = texte.index("Lied")
        i_pred = texte.index("Predigt")

        print("2) Lieder und Bilder einfuegen, Liedsuche")
        s = a.lieder_suche("segne")
        pruefe(s["gesamt"] == 1 and s["eintraege"][0]["pfad"].startswith("{songs}/"), "Suche findet das Lied (Pfad portabel)")
        pruefe(a.lieder_suche("eg 331")["gesamt"] == 1 and a.lieder_suche("")["gesamt"] == 0, "Suche nach Nummer; leer = nichts")
        a.befehl({"aktion": "ablauf_einfuegen", "index": i_frei, "pfad": s["eintraege"][0]["pfad"], "nr": a.nr})
        pruefe(len(a.punkte) == len(texte) and a.punkte[i_frei].get("lied", "").endswith("segne uns.sng"),
               "Liedpunkt ohne Datei bekommt das Lied (kein neuer Punkt)")
        a.befehl({"aktion": "ablauf_einfuegen", "index": i_pred, "pfad": s["eintraege"][0]["pfad"], "nr": a.nr})
        pruefe(len(a.punkte) == len(texte) + 1 and a.punkte[i_pred + 1]["kategorie"] == "lied"
               and a.punkte[i_pred + 1]["text"].startswith("Herr, wir bitten"), "nach der Predigt: neuer Liedpunkt")
        bild = tmp / "SongBeamer" / "Hintergrund" / "Taufe Kerze.jpg"
        vorher = len(a.punkte)
        a.befehl({"aktion": "ablauf_lied_setzen", "index": i_pred, "pfad": s["eintraege"][0]["pfad"], "nr": a.nr})
        p = a.punkte[i_pred]
        pruefe(len(a.punkte) == vorher and p["kategorie"] == "predigt" and a._lied_datei(p) is not None
               and a.schnappschuss()["punkte"][i_pred]["lied_datei"], "„Gehört dazu“: Lied am Punkt, Kategorie bleibt, kein neuer Punkt")
        p.pop("lied"), p.pop("lied_hand")
        a.befehl({"aktion": "ablauf_einfuegen", "index": i_pred, "pfad": str(bild), "nr": a.nr})
        pruefe([m["datei"] for m in a.punkte[i_pred]["medien"]] == [str(bild)], "Bild an der Predigt")
        a.punkte[i_lied]["folge"] = ["Vers 1", "Vers 3"]

        print("3) SongBeamer-Ablaufplan (.col)")
        a.befehl({"aktion": "ablauf_col_schreiben", "nr": a.nr})
        col = a.lied_ordner / "Gottesdienst 2026-12-28.col"
        pruefe(col.is_file() and a.schnappschuss()["col"]["name"] == col.name, "im SongBeamer-Ordner, im Status")
        a.befehl({"aktion": "ablauf_col_schreiben", "nr": a.nr})
        pruefe(not (a.lied_ordner / "Gottesdienst 2026-12-28 (Regie-Plugin).col").exists(), "eigene .col wird erneuert")
        fremd = a.lied_ordner / "Fremd.col"
        fremd.write_text("von Hand", encoding="utf-8")
        alt_datei = a.datei
        a.datei = str(ordner / "Fremd.docx")
        pruefe(a.col_pfad().name == "Fremd (Regie-Plugin).col", "fremde .col gleichen Namens bleibt")
        a.datei = alt_datei
        roh = col.read_bytes()
        pruefe(roh.isascii() and b"\r\n" in roh, "reines ASCII, Windows-Zeilenenden")
        obj = sbplan.parse_dfm(roh.decode("cp1252"))
        items = obj["items"]
        caps = [sbplan.anzeige(it["Caption"]) for it in items]
        namen = [it.get("FileName", "") for it in items]
        pruefe(namen[0].startswith("EG") and "Eingangslied: EG 331" not in caps,
               "Lied steht nur einmal im Plan (keine Überschrift-Zeile davor)")
        pruefe("Predigt" in caps and namen[caps.index("Predigt")] == "", "Punkt ohne Lied als Zeile ohne Datei")
        eg = next(it for it in items if it.get("FileName", "").startswith("EG"))
        pruefe(eg["FileName"] == os.path.join("EG", "EG 331 Großer Gott.sng") and eg["VerseOrder"] == "Vers 1,Vers 3,STOP",
               "Lied relativ zum Liedordner, Strophenfolge mit STOP")
        pruefe(os.path.join("..", "Hintergrund", "Taufe Kerze.jpg") in namen, "Bild als ..\\Hintergrund\\...")
        pruefe(sum(n.endswith("segne uns.sng") for n in namen) == 2, "eingefügte Lieder stehen drin")
        pruefe(caps.index("Predigt") < namen.index(os.path.join("..", "Hintergrund", "Taufe Kerze.jpg")),
               "Bild nach seinem Punkt")

        print("3b) Kamera-Fragen (für die Kirche, nicht im Assistenten des Pfarrers)")
        kf = lambda: [f for f in a.schnappschuss()["fragen"] if f.get("ort") == "kirche"]
        pruefe(kf() == [], "ohne OBS-Szenen keine Kamera-Fragen (Starter)")
        a.kameras = ["Anfang", "Kamera 1", "Kamera 2", "Schluss"]
        f = kf()
        pruefe([x["id"] for x in f] == ["kameramann"], "zuerst: steht jemand an der Kamera?")
        a.befehl({"aktion": "ablauf_frage", "id": "kameramann", "wert": True, "nr": a.nr})
        pruefe(a.kameras_auto is False and kf() == [], "ja: Automatik aus, keine weiteren Fragen")
        a.befehl({"aktion": "ablauf_frage", "id": "kameramann", "zurueck": True, "nr": a.nr})
        a.befehl({"aktion": "ablauf_frage", "id": "kameramann", "wert": False, "nr": a.nr})
        f = kf()
        pruefe(a.kameras_auto is True and f[0]["id"] == "totale"
               and [o["wert"] for o in f[0]["optionen"]] == ["Kamera 1", "Kamera 2"], "nein: Automatik an, welche ist die Totale (ohne Anfang/Schluss)")
        a.befehl({"aktion": "ablauf_frage", "id": "totale", "wert": "Kamera 1", "nr": a.nr})
        f = kf()
        pruefe(f[0]["id"] == "nah_kategorien" and f[0]["art"] == "mehrfach" and "Kamera 2" in f[0]["frage"],
               "zwei Kameras: die andere ist die Nah-Kamera, Frage nach ihren Kategorien")
        a.befehl({"aktion": "ablauf_frage", "id": "nah_kategorien", "wert": ["liturgie", "pult"], "nr": a.nr})
        sk = a.standard_kameras
        pruefe(sk["liturgie"] == sk["pult"] == "Kamera 2" and sk["predigt"] == sk["lied"] == "Kamera 1" and kf() == [],
               "Liturgie/Pult auf die Nah-Kamera, der Rest auf die Totale")
        a.befehl({"aktion": "ablauf_kameras_aufteilen", "nr": a.nr})
        f = kf()
        pruefe(f[0]["id"] == "totale", "„neu aufteilen“ fragt wieder")
        a.befehl({"aktion": "ablauf_frage", "id": "totale", "wert": "Kamera 1", "nr": a.nr})
        pruefe(sorted(kf()[0]["vorauswahl"]) == ["liturgie", "pult"], "Vorauswahl = bisherige Nah-Kategorien")
        b = ab.Ablauf(ordner, tmp / "stand.json", {"anfang_szene": ""})
        pruefe(b.kamera_aufteilung.get("totale") == "Kamera 1", "Aufteilung bleibt nach Neustart")

        print("3c) Pop-up nur beim ersten Laden eines Ablaufs auf diesem Rechner")
        pruefe(a.schnappschuss()["fragen_popup"], "erstes Laden: Pop-up")
        a.befehl({"aktion": "ablauf_fragen_offen", "wert": False, "nr": a.nr})
        a.befehl({"aktion": "ablauf_fragen_offen", "wert": True, "nr": a.nr})
        pruefe(not a.schnappschuss()["fragen_popup"], "weggeklickt und über ❓ geöffnet: Kasten, kein Pop-up")
        a.laden("Gottesdienst 2026-12-28.txt")
        pruefe(not a.schnappschuss()["fragen_popup"], "nochmal geladen: kein Pop-up")
        b.laden("Gottesdienst 2026-12-28.txt")
        pruefe(not b.schnappschuss()["fragen_popup"], "auch nicht nach Neustart (gemerkt)")
        (ordner / "Gottesdienst 2027-01-03.txt").write_text("Gottesdienst am 3.1.2027\nPredigt\nSegen\n", encoding="utf-8")
        a.laden("Gottesdienst 2027-01-03.txt")
        pruefe(a.schnappschuss()["fragen_popup"], "neuer Ablauf: wieder Pop-up")

        print("4) Starter: Ablauf-Ordner finden")
        g = ordner / "Regie-Plugin" / "Starter"
        g.mkdir(parents=True)
        pruefe(starter.ablauf_ordner_finden(g, "Regie-Plugin") == ordner, "Ordner über Regie-Plugin")
        pruefe(starter.ablauf_ordner_finden(tmp, "Regie-Plugin") is None, "sonst None")
        pruefe(starter.ablauf_ordner_finden(ordner, "Regie-Plugin") == ordner, "exe direkt im Ablauf-Ordner")

        print("5) Starter als Programm")
        env = dict(os.environ, LOCALAPPDATA=str(tmp / "lokal"), PYTHONIOENCODING="utf-8")
        pr = subprocess.Popen([sys.executable, str(HIER / "starter.py"), "--ordner", str(ordner), "--kein-browser"],
                              stdout=subprocess.PIPE, text=True, env=env, encoding="utf-8",
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            zeile = pr.stdout.readline()
            url = zeile.split()[1] if zeile.startswith("Assistent:") else ""
            pruefe("/assistent?starter=1" in url, "meldet die Adresse des Assistenten")
            basis = url.split("/assistent")[0]
            seite = urllib.request.urlopen(basis + "/assistent", timeout=5).read().decode("utf-8")
            pruefe("Gottesdienst einrichten" in seite, "liefert den Assistenten")
            st = json.loads(urllib.request.urlopen(basis + "/ablauf/status", timeout=5).read())
            pruefe(any(d.endswith("2026-12-28.txt") for d in st.get("dateien", [])), "sieht die Abläufe im Ordner")
            req = urllib.request.Request(basis + "/befehl", data=json.dumps({"aktion": "beenden"}).encode(),
                                         headers={"X-Liedfilter": "1", "Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=5)
            pr.wait(timeout=15)
            pruefe(pr.returncode == 0, "„Beenden“ auf der Seite beendet den Starter")
        finally:
            if pr.poll() is None:  # nur den selbst gestarteten Prozess
                pr.kill()
            pr.stdout.close()

    print("Alles in Ordnung" if FEHLER == 0 else f"{FEHLER} FEHLER")
    return 1 if FEHLER else 0


if __name__ == "__main__":
    sys.exit(main())
