"""Test: Fehler, die ein Techniker am Sonntag treffen wuerde (gefunden 25.12.2026, alle behoben).

    .venv\\Scripts\\python.exe test_techniker.py

Mit Attrappen (SongBeamer, Pult), nichts wird an echte Geraete gesendet.
"""
import datetime
import json
import sys
import tempfile
from pathlib import Path

import ablauf as ab
import mischpult
import sbplan
import songbeamer as sbm
from mikros import Mikros

sbplan.aktueller_plan = lambda *a, **k: (None, [])
fehler = 0


def pruefe(ok: bool, text: str) -> None:
    global fehler
    print(("  ok    " if ok else "  FEHLER ") + text)
    if not ok:
        fehler += 1


class SB:
    """Wie songbeamer.SongBeamer (aus Sicht des Ablaufs)."""
    def __init__(self):
        self.z = {"verbunden": True, "laeuft": True, "datei": "", "typ": "", "seite": None, "schwarz": False}
        self.gesendet = []

    def zustand(self):
        return dict(self.z)

    def senden(self, aktion, p=""):
        self.gesendet.append((aktion, p))
        if aktion == "LoadItem":
            self.z.update(datei=Path(p).name, typ=sbm.typ_von(p), seite=None, schwarz=False)
        elif aktion == "Presenter_NextPage":
            self.z.update(seite=(self.z["seite"] or 0) + 1, schwarz=False)
        elif aktion in ("Presenter_Black", "Presenter_BGOnly"):
            self.z.update(schwarz=True)
        elif aktion == "Presenter_SetPage":
            self.z.update(seite=int(p), schwarz=False)
        return True


def neu(tmp: Path, zeilen: list[str], name: str = "test.docx") -> ab.Ablauf:
    a = ab.Ablauf(tmp, tmp / (name + "_stand.json"), {"gemeinsamer_ordner": ""})
    a.listen_ordner = tmp / ("listen_" + name)
    a._aus_zeilen(name, zeilen)
    return a


def mit_lied(tmp: Path, a: ab.Ablauf, i: int) -> None:
    lied = tmp / "Test.sng"
    lied.write_text("#Title=Test\n---\nVers 1\nA\n---\nVers 2\nB\n---\nVers 3\nC\n", encoding="utf-8")
    a.punkte[i].update(lied=str(lied), lied_hand=True, kategorie="lied")
    a._datei_folien["test.sng"] = 3


def main() -> None:
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        jetzt = datetime.datetime.now()
        start = (jetzt - datetime.timedelta(minutes=10)).strftime("%H:%M")
        heute = jetzt.strftime("%d.%m.%Y")

        print("1) Ablauf mitten im Gottesdienst neu laden: keine Anfangsszene")
        zeilen = [f"Gottesdienst {heute}, {start} Uhr", "Orgelvorspiel", "Begrüßung", "Predigt", "Segen"]
        a = neu(tmp, zeilen)
        with a.lock:
            for _ in range(4):
                a.weiter()  # von Hand gestartet, bis zur Predigt
            a._kamera_offen = None
            a._video_laeuft, a._medium = True, 0
            a._aus_zeilen("test.docx", zeilen)  # dieselbe Datei neu laden
            a._kamera_offen = None
            a._anfang_pruefen()
            pruefe(a.aktuell is None and a._kamera_offen is None, "Anfangsszene kommt nach dem Neuladen nicht von selbst")
            pruefe(not a._video_laeuft and a._medium is None, "Video-/Medienzustand des alten Ablaufs vergessen")
        a2 = ab.Ablauf(tmp, tmp / "test.docx_stand.json", {"gemeinsamer_ordner": ""})
        pruefe(a2._anfang_fuer == a._anfang_fuer != "", "auch nach einem Neustart gemerkt (Stand)")

        print("2) Pult-USB gezogen: alter Mikro-Stand gilt nicht mehr")
        p = mischpult.Mischpult("gibt-es-nicht-xyz")
        p.merken("cc:1:70", 127)
        p.getrennt()
        pruefe(p.ist_an("cc:1:70") is None, "nach dem Trennen ist der Stand unbekannt")
        d = tmp / "m.json"
        d.write_text(json.dumps({"automatisch": True, "kanaele": [{"name": "Kanzel", "midi": "cc:1:70", "kanal": "17"}],
                                 "kategorien": {"predigt": {"an": ["Kanzel"], "aus": []}}}), encoding="utf-8")
        m = Mikros(d, p, [("predigt", "Predigt"), ("lied", "Lied")])
        m.verbunden = True
        m.punkt("predigt", "Predigt")
        pruefe("Kanzel" in m._an_offen, "Predigt: Kanzel wird sicher eingeschaltet")

        print("3) Bild an den laufenden Liedpunkt haengen")
        b = neu(tmp, [f"GD {heute}, {start} Uhr", "Lied: Test", "Predigt"], "b.docx")
        mit_lied(tmp, b, 1)
        bild = tmp / "Krippe.jpg"
        bild.write_bytes(b"\xff\xd8\xff\xd9")
        b.songbeamer = sb = SB()
        with b.lock:
            b._setze_aktuell(1, "test")
            b.cue()
            b.cue()
        n = len(sb.gesendet)
        b.befehl({"aktion": "ablauf_medium_setzen", "index": 1, "pfad": str(bild), "nr": b.nr})
        pruefe(sb.gesendet[n:] == [] and sb.z["datei"] == "Test.sng", f"mitten im Lied nichts geladen ({sb.gesendet[n:]})")

        print("4) Frueheren Punkt loeschen, waehrend die letzte Strophe steht")
        c = neu(tmp, [f"GD {heute}, {start} Uhr", "Begrüßung", "Lesung", "Lied: Test"], "c.docx")
        mit_lied(tmp, c, 3)
        c.songbeamer = sb = SB()
        with c.lock:
            c._setze_aktuell(3, "test")
            for _ in range(3):
                c.cue()
            vorher = c.cue_plan()
        c.befehl({"aktion": "ablauf_punkt_loeschen", "index": 1, "nr": c.nr})
        with c.lock:
            pruefe(c.cue_plan() == vorher and c.punkte[c.aktuell]["text"] == "Lied: Test",
                   f"Weiter bleibt beim Liedende ({vorher} -> {c.cue_plan()})")

        print("5) Handy mit veralteter Liste tippt einen Punkt an")
        e = neu(tmp, [f"GD {heute}, {start} Uhr", "Begrüßung", "Lesung", "Predigt", "Segen"], "e.docx")
        with e.lock:
            e._setze_aktuell(next(k for k, q in enumerate(e.punkte) if q["text"] == "Lesung"), "test")
        i_alt = next(k for k, q in enumerate(e.punkte) if q["text"] == "Predigt")
        e.befehl({"aktion": "ablauf_punkt_loeschen", "index": 1, "nr": e.nr, "punkt_text": e.punkte[1]["text"]})
        e.befehl({"aktion": "ablauf_jetzt", "index": i_alt, "nr": e.nr, "punkt_text": "Predigt"})
        pruefe(e.punkte[e.aktuell]["text"] == "Lesung", "veralteter Tipp wird abgelehnt, statt den Nachbarpunkt zu treffen")
        i_neu = next(k for k, q in enumerate(e.punkte) if q["text"] == "Predigt")
        e.befehl({"aktion": "ablauf_jetzt", "index": i_neu, "nr": e.nr, "punkt_text": "Predigt"})
        pruefe(e.punkte[e.aktuell]["text"] == "Predigt", "mit passender Liste wirkt der Tipp")

        print("6) Strophenfolge-Aufnahme nach Einfuegen davor")
        f = neu(tmp, [f"GD {heute}, {start} Uhr", "Begrüßung", "Lied: Test", "Lied: Zwei"], "f.docx")
        k_zwei = next(k for k, q in enumerate(f.punkte) if q["text"] == "Lied: Zwei")
        with f.lock:
            f._aufnahme = {"i": k_zwei, "namen": ["Vers 1", "Vers 2"]}
        neu_lied = tmp / "Neu.sng"
        neu_lied.write_text("#Title=Neu\n---\nX\n", encoding="utf-8")
        f._lokal = lambda pfad: pfad
        f.befehl({"aktion": "ablauf_einfuegen", "index": 1, "pfad": str(neu_lied), "nr": f.nr})
        f.befehl({"aktion": "ablauf_folge_fertig", "nr": f.nr})
        bei = [q["text"] for q in f.punkte if q.get("folge")]
        pruefe(bei == ["Lied: Zwei"], f"Folge landet beim richtigen Lied ({bei})")

        print("7) Nach Mitternacht (Christmette 23:00)")
        g = neu(tmp, ["Christmette 24.12.2026, 23:00 Uhr", "Lied: O du fröhliche", "Segen"], "g.docx")

        class DT(datetime.datetime):
            pass

        class D(datetime.date):
            pass
        alt_dt, alt_d = ab.datetime.datetime, ab.datetime.date
        ab.datetime.datetime, ab.datetime.date = DT, D
        try:
            DT.now = classmethod(lambda c, tz=None: datetime.datetime(2026, 12, 25, 0, 10))
            D.today = classmethod(lambda c: datetime.date(2026, 12, 25))
            pruefe(g.begonnen() and g._heute() == "2026-12-24", "00:10: gilt noch als begonnen, Tag des Ablaufs")
            DT.now = classmethod(lambda c, tz=None: datetime.datetime(2026, 12, 25, 10, 0))
            pruefe(not g.begonnen(), "am naechsten Vormittag: vorbei")
        finally:
            ab.datetime.datetime, ab.datetime.date = alt_dt, alt_d

        print("8) mischer.json wird sicher geschrieben")
        import mischer
        mj = tmp / "mischer.json"
        mx = mischer.Mischer(None, mj) if "datei" in mischer.Mischer.__init__.__code__.co_varnames else None
        if mx is not None:
            mx._speichern()
            pruefe(mj.is_file() and not mj.with_suffix(".tmp").exists(), "geschrieben ueber .tmp")
            mj.write_text("{kaputt", encoding="utf-8")
            mischer.Mischer(None, mj)
            pruefe(not mj.exists() and any(tmp.glob("mischer.json.kaputt-*")), "kaputte Datei wird beiseitegelegt")

        print("9) Schluss-Szene auch mit Kameramann, Headset geht am Ende aus")
        h = neu(tmp, [f"GD {heute}, {start} Uhr", "Predigt", "Segen"], "h.docx")
        h.schluss_szene, h.kameras_auto, h.stream_beenden_nach_s = "Schluss", False, 20
        with h.lock:
            h._setze_aktuell(len(h.punkte) - 1, "test")
            h.weiter()
            pruefe(h._kamera_offen and h._kamera_offen[0] == "Schluss" and h._stream_ende_um is not None,
                   "Schluss-Szene und Stream-Ende kommen auch bei Kameras von Hand")
        d2 = tmp / "m2.json"
        d2.write_text(json.dumps({"automatisch": True, "kanaele": [{"name": "Headset", "midi": "cc:1:71", "kanal": "1",
                                                                     "bleibt": True}],
                                  "kategorien": {"predigt": {"an": ["Headset"], "aus": []}}}), encoding="utf-8")
        p2 = mischpult.Mischpult("gibt-es-nicht-xyz")
        m2 = Mikros(d2, p2, [("predigt", "Predigt")])
        m2.verbunden = True
        m2.punkt("predigt", "Predigt")
        p2.merken("cc:1:71", 127)
        m2.punkt(None, "")
        pruefe("Headset" not in m2._aus_um, "nach einem Punkt bleibt das Headset an")
        m2.punkt(None, "", ende=True)
        pruefe("Headset" in m2._aus_um, "nach dem Gottesdienst geht es aus")

        print("10) SongBeamer neu gestartet: alter Stand wird vergessen")
        s = sbm.SongBeamer({"mitlesen": False})
        s.datei, s.seite, s.typ = r"C:\x\Lied.sng", 2, "lied"
        alt_laeuft = sbm.SongBeamer.laeuft
        sbm.SongBeamer.laeuft = staticmethod(lambda: False)
        try:
            z = s.zustand()
        finally:
            sbm.SongBeamer.laeuft = alt_laeuft
        pruefe(z["datei"] == "" and z["seite"] is None, "nach dem Ende von SongBeamer: nichts mehr geladen")

    print("Alles in Ordnung" if fehler == 0 else f"{fehler} FEHLER")
    sys.exit(1 if fehler else 0)


if __name__ == "__main__":
    main()
