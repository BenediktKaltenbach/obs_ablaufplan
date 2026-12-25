"""Test: ueberschriften_pruefen.py (Überschriften vorschlagen, übernehmen, rückgängig).

    .venv\\Scripts\\python.exe test_ueberschriften.py

Alle Texte hier sind erfunden. Geschrieben wird nur in einen Temp-Ordner. Teil 5 liest die echten
Lieder (nur lesen) und prüft die Vorschläge an Kopien; ohne Lied-Statistik entfällt er.
"""
import hashlib
import json
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path

from pathlib import Path as _Pfad

sys.path.insert(0, str(_Pfad(__file__).resolve().parent.parent))  # Plugin-Module

import sbplan
import strophen
import ueberschriften_pruefen as up
from marker_setzen import lesen

fehler = 0


def pruefe(ok: bool, text: str) -> None:
    global fehler
    print(("  ok    " if ok else "  FEHLER ") + text)
    fehler += 0 if ok else 1


def lied(*folien: str, kopf: str = "#Title=Test", nl: str = "\r\n") -> str:
    return (kopf + "\n" + "".join(f"---\n{f}\n" for f in folien)).replace("\n", nl)


V1 = "Blaue Boote ziehen leise\nüber einen stillen See.\nJeder geht auf seine Weise,\nmancher barfuß durch den Schnee."
V2 = "Graue Wolken wandern weiter\nüber jedes kleine Haus.\nEine Katze auf der Leiter\nschaut gemütlich zu uns raus."
V3 = "Rote Äpfel fallen nieder\nin das hohe grüne Gras.\nMorgen kommen alle wieder,\nund wir haben großen Spaß."
R = "Singt mit uns, singt mit uns,\nheute ist ein guter Tag!\nSingt mit uns, singt mit uns,\nweil ich diese Lieder mag!"
GLEICH = ["Kleiner Garten, bunter Garten,\n" + x for x in (
    "wo die Bienen fröhlich summen\nund die Hummeln leise brummen,\nblüht der Mohn!",
    "wo im Teich die Frösche springen,\nabends alle Grillen singen:\nHörst du's schon?",
    "wo wir\nunter Bäumen sitzen,\nwenn die Sterne\noben blitzen,\nruht die Welt!")]


def folge(text: str) -> list[str]:
    return up.vorschlag(text)["namen"]


def ohne_neue(neu: str, namen: list[str], alt: str) -> bool:
    """Streicht man die neuen Überschriften, steht wieder genau das Original da."""
    nl = "\r\n" if "\r\n" in alt else "\n"
    zeilen, namen, k, i = neu.split(nl), list(namen), -1, 0
    alte = [f["marker"] for f in up.folien(alt)]
    while i < len(zeilen):
        if zeilen[i].rstrip() in ("---", "--"):
            k += 1
            if namen[k] and not alte[k]:
                if zeilen[i + 1] != namen[k]:
                    return False
                del zeilen[i + 1]
        i += 1
    return nl.join(zeilen) == alt


def vorschlaege() -> None:
    print("1) Vorschläge")
    v = up.vorschlag(lied(*GLEICH))
    pruefe(v["namen"] == ["Vers 1", "Vers 2", "Vers 3"] and v["sicher"], "Strophen mit gleichem Anfang: Vers 1–3, sicher")
    v = up.vorschlag(lied(V1, R, V2, R, V3, R + "\n(2x)"))
    pruefe(v["namen"] == ["Vers 1", "Refrain", "Vers 2", "Refrain 2", "Vers 3", "Refrain 3"] and v["sicher"],
           "wiederholter Refrain: eindeutige Namen")
    pruefe(folge(lied(V1, R, R, V2, R)) == ["Vers 1", "Refrain", "", "Vers 2", "Refrain 2"], "Refrain direkt doppelt: Fortsetzung")
    pruefe(folge(lied(R, V1, R, V2, R)) == ["Refrain", "Vers 1", "Refrain 2", "Vers 2", "Refrain 3"], "Lied beginnt mit dem Refrain")
    h = [x for s in (V1, V2, V3) for x in (s, "Und am Abend wird es still,\nweil der Mond jetzt schlafen will,")]
    h = [x if i % 2 == 0 else x.replace("Mond", ("Mond", "Hund", "Wind")[i // 2]).replace("still", ("still", "kühl", "warm")[i // 2]) for i, x in enumerate(h)]
    v = up.vorschlag(lied(*h))
    pruefe(v["namen"] == ["Vers 1", "", "Vers 2", "", "Vers 3", ""] and not v["sicher"], f"Strophe über 2 Folien, unsicher {v['namen']}")
    v = up.vorschlag(lied(V1, V2, "Refrain\n" + R, V3, V2.replace("Graue", "Weiße").replace("Katze", "Dohle"), "Refrain\n" + R))
    pruefe(v["namen"] == ["Vers 1", "", "Refrain", "Vers 2", "", "Refrain"] and not v["sicher"], "vorhandener Refrain, je 2 Folien davor")
    t = ["Tragt den Korb zu den Alten,\nwo die Lampen heute brennen,\ntragt den Korb zu den Alten." .replace("Alten", w) for w in ("Alten", "Kranken", "Kindern")]
    pruefe(folge(lied(*t)) == ["Vers 1", "Vers 2", "Vers 3"], "nur ein Wort verschieden: trotzdem eigene Strophen")
    v = up.vorschlag(lied(V1, V2))
    pruefe(not v["sicher"], "nur zwei Folien: unsicher")
    pruefe(folge(lied("Mein Titel", "Vers 1\n" + V1, "Refrain\n" + R)) == ["", "Vers 1", "Refrain"], "Titelfolie bleibt ohne Überschrift")
    pruefe(folge(lied(V1, "", V2, V3)) == ["Vers 1", "", "Vers 2", "Vers 3"], "leere Folie bekommt nichts")


def umbau() -> None:
    print("2) Datei umbauen")
    for nl in ("\r\n", "\n"):
        t = lied(V1, R, V2, R, nl=nl)
        n = folge(t)
        neu = up.neuer_text(t, n)
        pruefe(ohne_neue(neu, n, t), f"kein Wort verloren ({'CRLF' if nl != chr(10) else 'LF'})")
        pruefe(nl == "\n" or "\n" not in neu.replace("\r\n", ""), "Zeilenenden erhalten")
    t = lied(V1, V2)
    for namen, grund in ((["Refrain", "Refrain"], "doppelter Name"), (["Quatsch", ""], "unbekannter Name"), (["Schluss", ""], "„Schluss“ (kennt SongBeamer nicht)"),
                         (["Vers 1"], "falsche Anzahl"), (["Vers 1\n---", ""], "Zeilenumbruch im Namen")):
        try:
            up.neuer_text(t, namen)
            pruefe(False, grund + " abgelehnt")
        except ValueError:
            pruefe(True, grund + " abgelehnt")
    t = lied(V1, "Refrain\n" + R, V2, "Refrain\n" + R)
    pruefe(ohne_neue(up.neuer_text(t, folge(t)), folge(t), t), "vorhandene doppelte Überschriften bleiben")


def ablauf(tmp: Path) -> None:
    print("3) Übernehmen, Sicherung, Rückgängig")
    up.ENTSCHEIDUNGEN, up.SICHERUNG_BASIS = tmp / "entscheidungen.json", tmp / "sicherung"
    ordner = tmp / "lieder"
    (ordner / "EG").mkdir(parents=True)
    dateien = {"EG/Garten.sng": (lied(*GLEICH), "cp1252", 9), "Boote.sng": (lied(V1, R, V2, R), "utf-8-sig", 5),
               "Klein.sng": (lied(V1, V2, V3, nl="\n"), "utf-8", 4),
               "Akkord.sng": (lied(V1, V2, V3, kopf="#Title=A\n#Chords=QUJD"), "utf-8", 3),
               "Zwei.sng": (lied("##1 eins\n##2 one", "##1 zwei\n##2 two", kopf="#LangCount=2"), "utf-8", 3),
               "Psalm 200.sng": (lied(V1, V2, V3), "utf-8", 8), "Fertig.sng": (lied("Vers 1\n" + V1, V2), "utf-8", 7)}
    for name, (t, kod, _) in dateien.items():
        (ordner / name).write_bytes(t.encode(kod))
    index = tmp / "liederindex.json"
    index.write_text(json.dumps({"dateien": {n.casefold(): {"pfad": n, "anzahl": a} for n, (_, _, a) in dateien.items()}
                                 | {"x": {"pfad": "Fehlt.sng", "anzahl": 1}, "y": {"pfad": "../Boese.sng", "anzahl": 1}}}), encoding="utf-8")
    s = up.Sammlung(ordner, index)
    s.sammeln()
    g = {x["name"]: x["gruppe"] for x in s.lieder}
    pruefe(g == {"Garten": "sicher", "Psalm 200": "liturgie", "Boote": "sicher", "Klein": "sicher", "Akkord": "gesperrt",
                 "Zwei": "gesperrt"}, f"Gruppen stimmen {g}")
    pruefe([x["anzahl"] for x in s.lieder] == [9, 8, 5, 4, 3, 3], "nach Häufigkeit sortiert")

    def nimm(name: str) -> dict:
        return next(x for x in s.lieder if x["name"] == name)

    for name in ("Akkord", "Zwei", "Psalm 200"):
        x = nimm(name)
        vorher = (ordner / x["rel"]).read_bytes()
        erg = s.entscheiden(x["rel"], "uebernehmen", ["Vers 1"] + [""] * (len(x["alt"]) - 1), x["hash"])
        pruefe(erg != "ok" and (ordner / x["rel"]).read_bytes() == vorher, f"{name}: wird nicht geschrieben")

    x = nimm("Garten")
    datei = ordner / x["rel"]
    original = datei.read_bytes()
    pruefe(s.entscheiden(x["rel"], "uebernehmen", x["namen"], "falsch") != "ok" and datei.read_bytes() == original, "falsche Prüfsumme: nichts geschrieben")
    datei.write_bytes(original + b"Neu\r\n")
    pruefe(s.entscheiden(x["rel"], "uebernehmen", x["namen"], x["hash"]) != "ok" and datei.read_bytes() == original + b"Neu\r\n",
           "Datei zwischendurch geändert: nichts geschrieben")
    datei.write_bytes(original)
    pruefe(not up.SICHERUNG_BASIS.exists(), "bis hier keine Sicherung nötig")
    pruefe(s.entscheiden(x["rel"], "uebernehmen", x["namen"], x["hash"]) == "ok", "übernommen")
    soll = up.neuer_text(original.decode("cp1252"), ["Vers 1", "Vers 2", "Vers 3"]).encode("cp1252")
    pruefe(datei.read_bytes() == soll, "cp1252 und CRLF erhalten, Überschriften gesetzt")
    sicherung = [p for p in up.SICHERUNG_BASIS.rglob("Garten.sng")]
    pruefe(len(sicherung) == 1 and sicherung[0].read_bytes() == original and sicherung[0].parent.name == "EG", "Sicherung = Original, gleicher Unterordner")
    pruefe(any(up.SICHERUNG_BASIS.rglob("protokoll.log")), "Protokoll geschrieben")
    s2 = up.Sammlung(ordner, index)
    s2.sammeln()
    pruefe("Garten" not in [y["name"] for y in s2.lieder], "erledigtes Lied kommt nicht wieder")

    datei.write_bytes(soll + b"Nachtrag\r\n")
    pruefe(s.entscheiden(x["rel"], "zurueck", [], "") != "ok" and datei.read_bytes() == soll + b"Nachtrag\r\n", "seither geändert: kein Rückgängig")
    datei.write_bytes(soll)
    pruefe(s.entscheiden(x["rel"], "zurueck", [], "") == "ok" and datei.read_bytes() == original, "rückgängig: Original byte-gleich")
    pruefe(nimm("Garten")["namen"] == ["Vers 1", "Vers 2", "Vers 3"] and x["rel"] not in s.entscheidungen, "Lied steht wieder in der Liste")
    # neuer Stand am selben Tag: die erste Sicherung darf nicht als Original gelten
    stand2 = original.replace(b"Kleiner", b"Grosser")
    datei.write_bytes(stand2)
    s.sammeln()
    y = nimm("Garten")
    pruefe(s.entscheiden(y["rel"], "uebernehmen", y["namen"], y["hash"]) == "ok" and sicherung[0].read_bytes() == original
           and s.entscheiden(y["rel"], "zurueck", [], "") == "ok" and datei.read_bytes() == stand2, "zweite Sicherung am selben Tag überschreibt die erste nicht")

    x = nimm("Boote")
    pruefe(s.entscheiden(x["rel"], "uebernehmen", ["Vers 1", "Refrain", "Bridge", "Refrain 2"], x["hash"]) == "ok", "eigene Auswahl übernommen")
    roh = (ordner / x["rel"]).read_bytes()
    pruefe(roh.startswith(b"\xef\xbb\xbf#Title") and roh.count(b"\xef\xbb\xbf") == 1 and b"---\r\nBridge\r\nGraue" in roh, "UTF-8 mit BOM erhalten, Bridge gesetzt")
    x = nimm("Klein")
    vorher = (ordner / x["rel"]).read_bytes()
    pruefe(s.entscheiden(x["rel"], "lassen", [], "") == "ok" and (ordner / x["rel"]).read_bytes() == vorher, "Lassen ändert nichts")
    pruefe(not list(ordner.rglob("*.neu")), "keine Zwischendateien übrig")
    server(s, nimm("Garten"), datei)


def server(s: "up.Sammlung", x: dict, datei: Path) -> None:
    print("4) Seite")
    srv = up.server(s, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"

    def post(kopf: dict) -> tuple[int, str]:
        daten = json.dumps({"rel": x["rel"], "aktion": "uebernehmen", "hash": x["hash"], "namen": x["namen"]}).encode()
        try:
            with urllib.request.urlopen(urllib.request.Request(url + "/entscheiden", daten, kopf)) as r:
                return r.status, json.loads(r.read())["ergebnis"]
        except urllib.error.HTTPError as f:
            return f.code, ""
    try:
        vorher = datei.read_bytes()
        pruefe(post({})[0] == 403 and datei.read_bytes() == vorher, "ohne eigenen Header: abgelehnt")
        pruefe(post({"X-Ueberschriften": "1", "Host": "boese.example"})[0] == 403 and datei.read_bytes() == vorher, "fremder Host: abgelehnt")
        d = json.loads(urllib.request.urlopen(url + "/lieder").read())
        pruefe(d["offen"] == 1 and "Garten" in d["html"] and "Psalm 200" in d["html"] and "Rückgängig" in d["fertig"], "Liste, Psalmen-Gruppe und Rückgängig da")
        pruefe(post({"X-Ueberschriften": "1"}) == (200, "ok") and datei.read_bytes() != vorher, "Übernehmen über die Seite")
    finally:
        srv.shutdown()
        srv.server_close()


def trockenlauf(tmp: Path) -> None:
    print("5) Trockenlauf mit den echten Liedern (nur lesen)")
    index, ordner = up.index_pfad(), Path(sbplan.sb_ordner()["songs"])
    if not index.is_file():
        print("  --    keine Lied-Statistik auf diesem Rechner, übersprungen")
        return
    up.ENTSCHEIDUNGEN = tmp / "leer.json"
    s = up.Sammlung(ordner, index)
    s.sammeln()
    summen = {x["rel"]: hashlib.sha1((ordner / x["rel"]).read_bytes()).hexdigest() for x in s.lieder}
    kandidaten = [x for x in s.lieder if x["gruppe"] in ("sicher", "unsicher")]
    probleme: list[str] = []
    for nr, x in enumerate(kandidaten):
        roh = (ordner / x["rel"]).read_bytes()
        text, kod = lesen(roh)
        neu = up.neuer_text(text, x["namen"])
        if not ohne_neue(neu, x["namen"], text) or up.kodieren(text, kod) != roh:
            probleme.append(f"{x['name']}: Text oder Kodierung verändert")
        kopie = tmp / f"{nr}.sng"
        kopie.write_bytes(up.kodieren(neu, kod))
        info = sbplan.sng_info(kopie)
        soll: list[list] = []
        for n, f in zip(x["namen"], x["folien"]):
            if n or not soll:
                if n or f["zeilen"]:
                    soll.append([n, 0])
            if f["zeilen"]:
                soll[-1][1] += 1
        if [tuple(t) for t in soll] != info["teile"]:
            probleme.append(f"{x['name']}: Teile {info['teile']} statt {soll}")
        verse = [v for n in x["namen"] if (v := sbplan._vers_nr(n)) is not None]
        namen, fehlt = strophen.aus_strophen(info, verse)
        if not verse or fehlt or [v for n in namen if (v := strophen.vers_nr(info, n)) is not None] != verse:
            probleme.append(f"{x['name']}: Strophen {verse} -> {namen}, fehlt {fehlt}")
        if len(sbplan.folien_folge(kopie)) != sum(1 for f in x["folien"] if f["zeilen"]):
            probleme.append(f"{x['name']}: Folienzahl")
    for p in probleme:
        print("        " + p)
    pruefe(bool(kandidaten) and not probleme, f"{len(kandidaten)} Lieder: kein Wort verloren, sbplan/strophen lesen die Teile richtig")
    pruefe(all(hashlib.sha1((ordner / r).read_bytes()).hexdigest() == h for r, h in summen.items()), f"alle {len(summen)} echten Dateien unverändert")


def main() -> None:
    vorschlaege()
    umbau()
    with tempfile.TemporaryDirectory() as tmp:
        ablauf(Path(tmp))
    with tempfile.TemporaryDirectory() as tmp:
        trockenlauf(Path(tmp))
    print()
    print("Alles in Ordnung" if not fehler else f"{fehler} FEHLER")
    sys.exit(1 if fehler else 0)


if __name__ == "__main__":
    main()
