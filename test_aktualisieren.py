"""Test: Selbst aktualisieren beim Start (aktualisieren.py) und der Umzug von mischpult.json (hilfen.py).
Mit echten Git-Repos in einem Temp-Ordner: "github" (bare), "laptop" und "kirche".
Aufruf: .venv\\Scripts\\python.exe test_aktualisieren.py"""

from __future__ import annotations

import datetime
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import aktualisieren as ak
import hilfen

fehler = 0


def pruefe(ok, text):
    global fehler
    print(("  ok    " if ok else "  FEHLER ") + text)
    if not ok:
        fehler += 1


def git(ordner: Path, *a: str) -> str:
    r = subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", *a], cwd=str(ordner),
                       capture_output=True, text=True)
    if r.returncode != 0 and a[0] not in ("merge",):
        raise RuntimeError(r.stderr)
    return r.stdout.strip()


def commit(ordner: Path, datei: str, inhalt: str, titel: str) -> None:
    (ordner / datei).write_text(inhalt, encoding="utf-8")
    git(ordner, "add", datei)
    git(ordner, "commit", "-q", "-m", titel)
    git(ordner, "push", "-q")


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        git(tmp, "init", "-q", "--bare", "-b", "main", "github.git")
        git(tmp, "clone", "-q", "github.git", "laptop")
        laptop, kirche = tmp / "laptop", tmp / "kirche"
        (laptop / "pruef.py").write_text("import sys\nsys.exit(0)\n", encoding="utf-8")
        (laptop / "mischpult.json").write_text('{"kanaele": []}\n', encoding="utf-8")
        git(laptop, "add", ".")
        git(laptop, "commit", "-q", "-m", "Anfang")
        git(laptop, "push", "-q", "-u", "origin", "main")
        git(tmp, "clone", "-q", "github.git", "kirche")
        ak.HIER, ak.ERGEBNIS, ak.SPERRE = kirche, kirche / "aktualisierung.json", kirche / "aktualisierung.sperre"
        ak.PRUEF_TESTS = ["pruef.py"]
        kopf = lambda o: git(o, "rev-parse", "HEAD")

        print("1) Umzug von mischpult.json")
        (kirche / "mischpult.json").write_text('{"kanaele": ["am Pult gelernt"]}\n', encoding="utf-8")
        d = hilfen.mischpult_datei(kirche)
        pruefe(d.name == "mischpult.lokal.json" and "gelernt" in d.read_text(encoding="utf-8"), "lokaler Stand zieht um")
        pruefe(git(kirche, "status", "--porcelain", "mischpult.json") == "", "Vorlage wieder unverändert (kein Hindernis fürs Update)")
        pruefe(hilfen.mischpult_datei(kirche) == d and "gelernt" in d.read_text(encoding="utf-8"), "zweiter Aufruf: nichts mehr")

        print("2) Nichts Neues, dann ein neuer Commit")
        e = ak.holen()
        pruefe(e["grund"] == "schon aktuell" and not e["fehler"], f"schon aktuell ({e})")
        commit(laptop, "a.txt", "1", "Neue Funktion")
        e = ak.holen()
        pruefe(e["neu"] == ["Neue Funktion"] and kopf(kirche) == kopf(laptop), f"geholt ({e['neu']})")
        m = ak.meldung()
        pruefe(m and "Neue Funktion" in m["text"] and not m["fehler"] and ak.meldung() is None, "Meldung im Dock, einmal")

        print("3) Am Rechner geänderte Datei, die das Update auch ändert")
        (kirche / "a.txt").write_text("am Rechner", encoding="utf-8")
        alt = kopf(kirche)
        commit(laptop, "a.txt", "2", "Ändert a.txt")
        e = ak.holen()
        pruefe(e["fehler"].startswith("Update nicht übernommen") and kopf(kirche) == alt
               and (kirche / "a.txt").read_text(encoding="utf-8") == "am Rechner", f"nichts überschrieben ({e['fehler']})")
        git(kirche, "checkout", "--", "a.txt")
        pruefe(ak.holen()["neu"] == ["Ändert a.txt"], "ohne die lokale Änderung geht es")

        print("4) Update, mit dem ein Test scheitert: zurück, nicht noch einmal")
        alt = kopf(kirche)
        commit(laptop, "pruef.py", "import sys\nsys.exit(1)\n", "Kaputt")
        e = ak.holen()
        pruefe(kopf(kirche) == alt and "pruef.py" in e["fehler"] and e.get("gesperrt"), f"alter Stand bleibt ({e['fehler']})")
        pruefe(ak.holen()["grund"] == "dieser Stand wurde zurückgenommen" and kopf(kirche) == alt, "nicht noch einmal versucht")
        commit(laptop, "pruef.py", "import sys\nsys.exit(0)\n", "Repariert")
        e = ak.holen()
        pruefe(kopf(kirche) == kopf(laptop) and e["neu"] == ["Repariert", "Kaputt"], "der nächste Commit kommt an")

        print("5) Test scheitert auch mit dem alten Stand: liegt am Rechner, Update trotzdem")
        ak.PRUEF_TESTS = ["pruef.py", "gibt_es_nur_hier.py"]
        (kirche / "gibt_es_nur_hier.py").write_text("import sys\nsys.exit(1)\n", encoding="utf-8")
        commit(laptop, "b.txt", "1", "Kleinigkeit")
        e = ak.holen()
        pruefe(kopf(kirche) == kopf(laptop) and not e["fehler"], f"übernommen ({e})")
        ak.PRUEF_TESTS = ["pruef.py"]

        print("6) Zur vorigen Version")
        vorher = git(kirche, "rev-parse", "HEAD~1")
        pruefe(ak.zurueck() == "" and kopf(kirche) == vorher, "einen Schritt zurück")
        pruefe(ak.holen()["grund"] == "dieser Stand wurde zurückgenommen", "bleibt zurück bis zur nächsten Änderung")
        pruefe(ak.zurueck() != "", "zweimal zurück geht nicht")

        print("7) Zwei Starts gleichzeitig: nur einer holt")
        ak.SPERRE.write_text("", encoding="utf-8")
        import threading
        import time
        threading.Timer(1.5, ak.SPERRE.unlink).start()
        t = time.monotonic()
        neu = ak.beim_start(None, True)
        pruefe(1.0 < time.monotonic() - t < 10 and neu is False, "wartet auf den anderen, holt selbst nicht")

        print("8) Nie kurz vor oder in einem Gottesdienst")
        ordner = tmp / "ablaeufe"
        ordner.mkdir()
        jetzt = datetime.datetime.now()
        stand = tmp / "stand.json"
        e = SimpleNamespace(ablauf_ordner=ordner, ablauf_stand=stand, ablauf={"anfang_szene": ""})
        pruefe(ak.gottesdienst_nah(e) == "", "ohne Ablauf: frei")
        bald = (jetzt + datetime.timedelta(minutes=20)).strftime("%H:%M")
        stand.write_text(json.dumps({"datei": "x.txt", "datum": jetzt.date().isoformat(), "startzeit": bald,
                                     "punkte": [{"text": "Segen", "erledigt": False}]}), encoding="utf-8")
        pruefe(ak.gottesdienst_nah(e).startswith("Gottesdienst um"), "geladener Ablauf beginnt in 20 min")
        stand.write_text(json.dumps({"datei": "x.txt", "datum": jetzt.date().isoformat(), "startzeit": bald,
                                     "punkte": [{"text": "Segen", "erledigt": True}]}), encoding="utf-8")
        pruefe(ak.gottesdienst_nah(e) == "", "alle Punkte erledigt: frei")
        stand.unlink()
        (ordner / "heute.txt").write_text(f"Gottesdienst am {jetzt:%d.%m.%Y}, {bald} Uhr\nSegen\n", encoding="utf-8")
        pruefe(ak.gottesdienst_nah(e).startswith("Gottesdienst um"), "auch ein heutiger Ablauf, der nicht geladen ist")
        spaeter = (jetzt + datetime.timedelta(hours=3)).strftime("%H:%M") if jetzt.hour < 20 else None
        if spaeter:
            (ordner / "heute.txt").write_text(f"Gottesdienst am {jetzt:%d.%m.%Y}, {spaeter} Uhr\nSegen\n", encoding="utf-8")
            pruefe(ak.gottesdienst_nah(e) == "", "in 3 Stunden: frei")

    print()
    print("Alles in Ordnung" if not fehler else f"{fehler} FEHLER")
    sys.exit(1 if fehler else 0)


if __name__ == "__main__":
    main()
