"""Programmfenster: Einstellungen schreiben, Fensterlage, Seiten nur am Rechner selbst."""
import json
import sys
import tempfile
import threading
import tomllib
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import einstellungen_schreiben as es
import panel as panel_modul
import programm

fehler = 0


def pruefe(ok, text):
    global fehler
    fehler += not ok
    print("  ok   " if ok else "  FEHLER", text)


tmp = Path(tempfile.mkdtemp())
haupt, lokal = tmp / "einstellungen.toml", tmp / "einstellungen.lokal.toml"
haupt.write_text("[ablauf]\nstream_start_vor_min = 20\n[ablauf.kameras]\nlied = \"\"\n", encoding="utf-8")
alt = "# Kopf äöü\r\n[ablauf]\r\n# Ordner\r\nordner = 'C:\\Abläufe'\r\n\r\n[obs]\r\nquelle = \"x\"  # bleibt\r\n"
lokal.write_bytes(alt.encode("utf-8"))


class A:
    lock = threading.RLock()
    kameras = ["Kamera 1"]
    stream_start_vor_min = 20.0
    neu = 0

    def _geaendert(self, speichern=True):
        self.neu += 1


a, e = A(), SimpleNamespace(nur_protokollieren=False, protokoll=None)
es.setzen("stream_start_vor_min", 15, a, e, haupt)
es.setzen("stream_start_vor_min", 10, a, e, haupt)
es.setzen("schluss_szene", 'Szene "Ende" \\ ä', a, e, haupt)
es.setzen("tagesplan", False, a, e, haupt)
es.setzen("nur_protokollieren", True, a, e, haupt)
neu = lokal.read_bytes().decode("utf-8")
d = tomllib.loads(neu)
pruefe(d["ablauf"]["stream_start_vor_min"] == 10 and neu.count("stream_start_vor_min") == 1, "Zahl gespeichert, nur einmal")
pruefe(d["ablauf"]["schluss_szene"] == 'Szene "Ende" \\ ä' and d["songbeamer"]["tagesplan"] is False, "Text und Schalter")
pruefe(all(z in neu for z in alt.split("\r\n") if z) and "\n" not in neu.replace("\r\n", ""), "alles andere bleibt (Kommentare, Zeilenenden)")
pruefe((tmp / "einstellungen.vor-programm.toml").read_bytes() == alt.encode("utf-8"), "Sicherung der Originaldatei")
pruefe(a.stream_start_vor_min == 10.0 and a.schluss_szene.startswith("Szene") and a.neu == 3 and e.nur_protokollieren, "wirkt sofort")
vorher = lokal.read_bytes()
for name, wert in (("stream_start_vor_min", 999), ("stream_start_vor_min", True), ("stream_start_vor_min", None), ("passwort", "x"),
                   ("tagesplan", "ja"), ("schluss_szene", "a\nb")):
    try:
        es.setzen(name, wert, a, e, haupt)
        pruefe(False, f"abgelehnt: {name}={wert!r}")
    except ValueError:
        pass
pruefe(lokal.read_bytes() == vorher, "Ungültiges ändert nichts")
f = {x["name"]: x for x in es.lesen(["Kamera 1"], haupt)}
pruefe(f["stream_start_vor_min"]["wert"] == 10 and f["schluss_szene"]["wahl"][0] == "Kamera 1" and f["anfang_vorlauf_min"]["wert"] == 5, "lesen mit Standardwerten")
# SongBeamer nicht minimieren lassen (Nutzer, 01.01.2027): Standard an, Ausschalten nur mit Warnung, wirkt sofort
import sbfenster
pruefe(f["minimieren_abfangen"]["wert"] is True and "Beamer" in f["minimieren_abfangen"].get("warnung_aus", ""), "Minimieren abfangen: an, mit Warnung")
sbfenster.waechter = sbfenster.Waechter(True)
es.setzen("minimieren_abfangen", False, a, e, haupt)
pruefe(sbfenster.waechter.an is False and tomllib.loads(lokal.read_text(encoding="utf-8"))["songbeamer"]["minimieren_abfangen"] is False, "aus: gespeichert und sofort aus")
es.setzen("minimieren_abfangen", True, a, e, haupt)
pruefe(sbfenster.waechter.an is True and not sbfenster.Waechter(False).pruefen(), "wieder an; ausgeschaltet prüft er nichts")
sbfenster.waechter = None
import ablauf
quelle = Path(ablauf.__file__).read_text(encoding="utf-8")
pruefe(all(f"self.{n}: " in quelle for n, x in es.FELDER.items() if x[0] == "ablauf"), "alle Ablauf-Einstellungen gibt es dort unter gleichem Namen")

s = [(0, 0, 1920, 1080), (1920, 0, 1280, 720)]
pruefe(programm.sichtbare_lage({"x": 2000, "y": 50, "width": 1000, "height": 700}, s).get("x") == 2000, "Lage auf dem zweiten Bildschirm bleibt")
pruefe("x" not in programm.sichtbare_lage({"x": 2000, "y": 50}, s[:1]) and "x" not in programm.sichtbare_lage({}, s), "Bildschirm weg: normale Lage")

# Zweiter Rechner: nie von selbst ein eigenes Plugin, wenn es im Netz eins gibt (Nutzer, 23.12.2026)
programm.DATEN, programm.FENSTER = tmp / "pd", tmp / "pd" / "fenster.json"
gef = programm.suchen(["10.9.8."], pruefen=lambda z, t: "KIRCHE" if z == "http://10.9.8.7:8766" else None)
pruefe(gef == [("http://10.9.8.7:8766", "KIRCHE")], "Suche geht alle Adressen des Netzes durch")
pruefe(all(n.count(".") == 3 and not n.startswith("127.") for n in programm.eigene_netze()), "eigene Netze ohne Loopback")


class Fenster:
    def __init__(self):
        self.url, self.texte = None, []

    def load_url(self, u):
        self.url = u

    def evaluate_js(self, js):
        self.texte.append(js)


def lauf(haupt=False, netz=(), erreichbar_ab=None, klick=None, gemerkt_ok=False):
    gestartet = []
    zeit = {"n": 0}

    def erreichbar(basis, pfad="/programm"):
        zeit["n"] += 1
        return 200 if gestartet or (erreichbar_ab and zeit["n"] >= erreichbar_ab) else 0
    programm.erreichbar, programm.hauptrechner = erreichbar, lambda: haupt
    programm.plugin_starten = lambda: gestartet.append(1)
    programm.suchen = lambda netze=None, pruefen=None: list(netz)
    programm.fern_name = lambda a, zeit=2.0: "KIRCHE" if gemerkt_ok else None
    programm.time.sleep = lambda s: None
    f, b = Fenster(), programm.Bruecke("http://127.0.0.1:1")
    if klick:
        b.waehlen(klick)
        b.antwort.wait = lambda t: True
    programm._verbinden(f, "http://127.0.0.1:1", b)
    return f, gestartet


f, g = lauf(haupt=True)
pruefe(g and f.url.endswith("/programm"), "Regie-Rechner startet sein Plugin wie bisher")
f, g = lauf(netz=[("http://10.9.8.7:8766", "KIRCHE")])
pruefe(not g and f.url == "http://10.9.8.7:8766/app" and programm.gemerkt() == "http://10.9.8.7:8766",
       "zweiter Rechner verbindet sich mit dem Plugin im Netz und merkt es")
f, g = lauf(gemerkt_ok=True)
pruefe(not g and f.url == "http://10.9.8.7:8766/app", "gemerktes Plugin wird direkt geöffnet")
f, g = lauf(klick="hier")
pruefe(g and f.url.endswith("/programm") and any("antwortet nicht" in t for t in f.texte),
       "gemerktes Plugin weg: kein eigenes Plugin ohne Klick, erst „hier starten“")
f, g = lauf(netz=[("http://a:8766", "A"), ("http://b:8766", "B")], klick="http://b:8766")
pruefe(not g and f.url == "http://b:8766/app" and any("Mehrere" in t for t in f.texte), "mehrere gefunden: Auswahl")
programm.FENSTER.unlink()
f, g = lauf()
pruefe(g and f.url.endswith("/programm"), "erster Start, nirgends ein Plugin: dieser Rechner startet eins")

p = panel_modul.starte_panel(18765, warten_s=0)
p.ablauf, p.einst = a, e


def hole(pfad, daten=None):
    try:
        with urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:18765" + pfad, data=daten, headers={"X-Liedfilter": "1"}), timeout=5) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as x:
        return x.code, x.read()


pruefe(hole("/programm")[0] == 200 and "felder" in json.loads(hole("/programm/einstellungen")[1]), "Seite und Einstellungen")
z = hole("/befehl", json.dumps({"aktion": "prog_setzen", "name": "stream_start_vor_min", "wert": 999}).encode())
pruefe(z[0] == 400 and "0 bis 120" in json.loads(z[1])["fehler"], "Fehler kommt als Klartext zurück")
p.server.fern = SimpleNamespace(angemeldet=lambda t: True)
pruefe(hole("/programm")[0] == 403 and hole("/programm/einstellungen")[0] == 403
       and hole("/befehl", b'{"aktion":"prog_setzen"}')[0] == 403, "vom Handy aus gesperrt")
p.server.shutdown()
if p.server6:
    p.server6.shutdown()
print("Alles in Ordnung" if not fehler else f"{fehler} FEHLER")
sys.exit(bool(fehler))
