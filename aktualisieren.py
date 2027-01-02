"""Selbst aktualisieren beim Start (Nutzer, 02.01.2027): die neuesten Commits holen, damit niemand vor dem
Gottesdienst an "git pull" denken muss.

Sicher statt schnell:
  - nur am Regie-Rechner (Autostart eingerichtet) und nur, wenn [aktualisieren] von_selbst an ist
  - nie kurz vor oder in einem Gottesdienst (30 min vor Beginn bis GOTTESDIENST_DAUER_H danach)
  - nur vorspulen (--ff-only), nie zusammenfuehren; am Rechner geaenderte Dateien bleiben, wie sie sind -
    beruehrt das Update genau so eine Datei, wird es nicht uebernommen
  - geaenderte Python-Pakete werden nachinstalliert
  - danach laufen ein paar schnelle Tests mit dem neuen Stand; scheitert einer, der mit dem alten Stand
    durchlief, geht es auf den alten Stand zurueck (und dieser Commit wird nicht noch einmal versucht)
  - "Zur vorigen Version" (Programmfenster) geht einen Schritt zurueck, bis ein neuerer Commit kommt
Ergebnis steht in aktualisierung.json (Dock: Meldung, Programmfenster: Stand und Zurueck).
"""

from __future__ import annotations

import datetime
import json
import logging
import os
import subprocess
import sys
import time
from pathlib import Path

log = logging.getLogger("liedfilter")

HIER = Path(__file__).resolve().parent
ERGEBNIS = HIER / "aktualisierung.json"
SPERRE = HIER / "aktualisierung.sperre"
PRUEF_TESTS = ["test_heute.py", "test_ordnen.py", "test_dateiaenderung.py", "test_listen.py", "test_sbplan.py", "test_ablauf.py", "test_handy.py",
               "test_mischer.py"]
VOR_BEGINN_MIN = 30
NACH_UPDATE = "--nach-update"  # der Neustart nach einem Update holt nicht gleich noch einmal
KEIN_FENSTER = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _git(*argumente: str, timeout: float = 60) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *argumente], cwd=str(HIER), capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout, creationflags=KEIN_FENSTER)


def _kopf() -> str:
    r = _git("rev-parse", "HEAD", timeout=20)
    return r.stdout.strip() if r.returncode == 0 else ""


def lesen() -> dict:
    try:
        d = json.loads(ERGEBNIS.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _schreiben(d: dict) -> None:
    try:
        neu = ERGEBNIS.with_suffix(".tmp")
        neu.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(neu, ERGEBNIS)
    except OSError as fehler:
        log.warning("UPDATE: Ergebnis nicht gespeichert: %s", fehler)


# --- Gottesdienst in der Naehe? -------------------------------------------------------------------------
def gottesdienst_nah(e, jetzt: datetime.datetime | None = None) -> str:
    """Grund, warum jetzt nicht aktualisiert wird, sonst "". Sieht in den geladenen Ablauf und in alle Ablaeufe
    mit heutigem Datum."""
    import ablauf as ab
    jetzt = jetzt or datetime.datetime.now()
    beginne: list[datetime.datetime] = []

    def dazu(datum: str | None, zeit: str | None) -> None:
        if not datum or not zeit:
            return
        try:
            h, m = map(int, zeit.split(":"))
            beginne.append(datetime.datetime.combine(datetime.date.fromisoformat(datum), datetime.time(h, m)))
        except ValueError:
            pass

    try:
        a = ab.Ablauf(e.ablauf_ordner, e.ablauf_stand, e.ablauf)  # liest nur den Stand, startet nichts
    except Exception as fehler:
        log.info("UPDATE: Ablauf nicht gelesen: %s", fehler)
        return ""
    if a.punkte and not all(p["erledigt"] for p in a.punkte):
        dazu(a.datum, a.startzeit)
    try:
        for name in a.heute_ablaeufe():
            pfad = Path(name) if Path(name).is_absolute() else a.ordner / name
            zeilen = ab.lese_zeilen(pfad)
            dazu(jetzt.date().isoformat(), ab.startzeit_finden(zeilen[:1]) or ab.startzeit_finden(zeilen))
    except Exception as fehler:  # nie am Start scheitern
        log.info("UPDATE: heutige Ablaeufe nicht gelesen: %s", fehler)
    for b in beginne:
        if b - datetime.timedelta(minutes=VOR_BEGINN_MIN) <= jetzt < b + datetime.timedelta(hours=ab.GOTTESDIENST_DAUER_H):
            return f"Gottesdienst um {b:%H:%M}"
    return ""


# --- Pruefen ---------------------------------------------------------------------------------------------
def _python() -> str:
    """Der Python der .venv mit Konsole (pythonw/Regie-Plugin.exe geben keine Ausgabe)."""
    p = HIER / ".venv" / "Scripts" / "python.exe"
    return str(p) if p.is_file() else sys.executable


def tests_laufen(tests: list[str] | None = None) -> list[str]:
    """Die Tests, die scheitern."""
    kaputt = []
    umgebung = dict(os.environ, PYTHONIOENCODING="utf-8")
    for t in tests if tests is not None else PRUEF_TESTS:
        if not (HIER / t).is_file():
            continue
        try:
            r = subprocess.run([_python(), t], cwd=str(HIER), capture_output=True, timeout=180, env=umgebung,
                               stdin=subprocess.DEVNULL, creationflags=KEIN_FENSTER)
            if r.returncode != 0:
                kaputt.append(t)
        except (OSError, subprocess.SubprocessError):
            kaputt.append(t)
    return kaputt


def _pakete(von: str, nach: str) -> str:
    """Python-Pakete nachinstallieren, wenn sich die Liste geaendert hat. Fehlertext oder ""."""
    r = _git("diff", "--name-only", von, nach, "--", "requirements-fest.txt", "requirements.txt", timeout=20)
    if not r.stdout.strip():
        return ""
    log.info("UPDATE: Python-Pakete haben sich geaendert - installiere nach")
    for liste in ("requirements-fest.txt", "requirements.txt"):
        try:
            p = subprocess.run([_python(), "-m", "pip", "install", "-q", "-r", liste], cwd=str(HIER),
                               capture_output=True, text=True, timeout=600, creationflags=KEIN_FENSTER)
            if p.returncode == 0:
                return ""
        except (OSError, subprocess.SubprocessError):
            pass
    return "Python-Pakete ließen sich nicht installieren"


def _titel(von: str, nach: str) -> list[str]:
    r = _git("log", "--format=%s", f"{von}..{nach}", timeout=20)
    return [z for z in r.stdout.splitlines() if z.strip()][:30]


# --- Holen -----------------------------------------------------------------------------------------------
def holen(e=None, pruefen: bool = True) -> dict:
    """Neue Commits holen. Ergebnis (auch in aktualisierung.json): neu (Titel), von, nach, fehler, grund."""
    alt_stand = lesen()
    erg = {"zeit": time.strftime("%Y-%m-%d %H:%M"), "neu": [], "von": "", "nach": "", "fehler": "", "grund": ""}

    def fertig(**k) -> dict:
        erg.update(k)
        for behalten in ("gesperrt", "letztes_update"):  # was fruehere Laeufe wissen muessen
            if behalten in alt_stand and behalten not in erg:
                erg[behalten] = alt_stand[behalten]
        _schreiben(erg)
        if erg["fehler"]:
            log.warning("UPDATE: %s", erg["fehler"])
        elif erg["grund"]:
            log.info("UPDATE: nichts geholt (%s)", erg["grund"])
        return erg

    try:
        from hilfen import mischpult_datei
        mischpult_datei(HIER)  # alte, am Rechner geaenderte mischpult.json vorher umziehen
    except Exception:
        pass
    if e is not None:
        grund = gottesdienst_nah(e)
        if grund:
            return fertig(grund=grund)
    von = _kopf()
    if not von:
        return fertig(grund="kein Git")
    try:
        r = _git("fetch", "-q", timeout=60)
    except subprocess.TimeoutExpired:
        return fertig(grund="GitHub antwortet nicht")
    if r.returncode != 0:
        return fertig(grund="GitHub nicht erreichbar")
    ziel = _git("rev-parse", "@{u}", timeout=20).stdout.strip()
    if not ziel or ziel == von:
        return fertig(grund="schon aktuell", von=von, nach=von)
    if alt_stand.get("gesperrt") == ziel:
        return fertig(grund="dieser Stand wurde zurückgenommen", von=von, nach=von)
    if _git("merge-base", "--is-ancestor", von, ziel, timeout=20).returncode != 0:
        return fertig(fehler="Am Rechner gibt es eigene Commits – Update nicht übernommen", von=von, nach=von)
    r = _git("merge", "--ff-only", "-q", ziel, timeout=120)
    if r.returncode != 0:
        dateien = [z.strip() for z in (r.stdout + r.stderr).splitlines() if z.startswith(("\t", "    "))]
        return fertig(fehler="Update nicht übernommen: am Rechner geändert" + (f" ({', '.join(dateien[:4])})"
                                                                              if dateien else ""), von=von, nach=von)
    titel = _titel(von, ziel)
    log.info("UPDATE: %d neue Commits geholt (%s -> %s)", len(titel), von[:7], ziel[:7])
    f = _pakete(von, ziel)
    if not f and pruefen:
        kaputt = tests_laufen()
        if kaputt:  # scheitern sie auch mit dem alten Stand, liegt es am Rechner, nicht am Update
            _git("reset", "--keep", von, timeout=60)
            vorher = tests_laufen(kaputt)
            neu_kaputt = [t for t in kaputt if t not in vorher]
            if neu_kaputt:
                f = "Tests scheitern mit dem neuen Stand: " + ", ".join(neu_kaputt)
            else:
                log.info("UPDATE: %s scheitern auch mit dem alten Stand - Update trotzdem", ", ".join(kaputt))
                _git("merge", "--ff-only", "-q", ziel, timeout=120)
    if f:
        if _kopf() != von:
            _git("reset", "--keep", von, timeout=60)
        return fertig(fehler=f + " – alter Stand bleibt", von=von, nach=von, gesperrt=ziel)
    return fertig(neu=titel, von=von, nach=ziel, letztes_update={"von": von, "nach": ziel, "neu": titel,
                                                                  "zeit": erg["zeit"]})


def zurueck() -> str:
    """Das letzte Update zuruecknehmen (Programmfenster). Fehlertext oder ""; danach Plugin neu starten."""
    d = lesen()
    u = d.get("letztes_update") or {}
    if not u.get("von") or _kopf() != u.get("nach"):
        return "Kein Update zum Zurücknehmen"
    r = _git("reset", "--keep", u["von"], timeout=60)
    if r.returncode != 0:
        return "Zurück ging nicht: " + (r.stderr.strip().splitlines() or ["?"])[-1]
    d.update(gesperrt=u["nach"], letztes_update=None, neu=[], fehler="",
             grund="auf die vorige Version zurückgesetzt", von=u["von"], nach=u["von"],
             zeit=time.strftime("%Y-%m-%d %H:%M"))
    _schreiben(d)
    log.info("UPDATE: zurueck auf %s (gesperrt bis zum naechsten Commit: %s)", u["von"][:7], u["nach"][:7])
    return ""


# --- Beim Start ------------------------------------------------------------------------------------------
def beim_start(e, darf: bool) -> bool:
    """Vor dem eigentlichen Start. True = es gibt einen neuen Stand, das Plugin muss sich neu starten.
    Laufen zwei Starts gleichzeitig (Autostart und OBS-Skript), aktualisiert nur einer; der andere wartet."""
    geladen = _kopf()
    try:
        fd = os.open(str(SPERRE), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        try:
            if time.time() - SPERRE.stat().st_mtime > 900:  # liegengeblieben
                SPERRE.unlink()
                return beim_start(e, darf)
        except OSError:
            pass
        for _ in range(300):  # bis 5 min warten, dann mit dem weitermachen, was da ist
            time.sleep(1)
            if not SPERRE.exists():
                break
        return bool(geladen) and _kopf() != geladen
    try:
        os.close(fd)
        if darf:
            try:
                holen(e)
            except Exception as fehler:  # nie am Start scheitern
                log.warning("UPDATE: abgebrochen: %s", fehler)
    finally:
        try:
            SPERRE.unlink()
        except OSError:
            pass
    return bool(geladen) and _kopf() != geladen


def neu_starten() -> None:
    """Dieses Plugin mit denselben Argumenten noch einmal starten (der neue Stand ist erst dann geladen)."""
    from hilfen import losgeloest_starten
    losgeloest_starten([sys.executable, *[a for a in sys.argv if a != NACH_UPDATE], NACH_UPDATE], HIER)


def meldung() -> dict | None:
    """Was das Dock nach dem Start zeigt (einmal je Update)."""
    d = lesen()
    if d.get("gemeldet") or not (d.get("fehler") or d.get("neu")):
        return None
    d["gemeldet"] = True
    _schreiben(d)
    if d.get("fehler"):
        return {"text": "Update: " + d["fehler"], "fehler": True}
    if d.get("neu"):
        n = len(d["neu"])
        return {"text": f"Aktualisiert ({n} Änderung{'en' if n != 1 else ''}): " + " · ".join(d["neu"][:3])
                        + (" …" if n > 3 else ""), "fehler": False}
    return None


if __name__ == "__main__":  # von Hand: .venv\Scripts\python.exe aktualisieren.py
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    print(json.dumps(holen(), ensure_ascii=False, indent=1))
