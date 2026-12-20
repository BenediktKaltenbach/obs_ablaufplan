"""Offline-Test ohne OBS und ohne SongBeamer.

Rendert Folien aus der Bibliothek auf die Hintergruende, schickt sie durch die
echte Steuerung (mit echter Windows-OCR) und prueft:
  1. Einzelfolien aus dem Zustand "aus": wird richtig ein-/ausgeschaltet?
  2. Ablaeufe wie im Gottesdienst: erlaubtes Lied, Leerfolie, nicht erlaubtes,
     direkter Wechsel erlaubt -> nicht erlaubt ohne Leerfolie.
  3. Geschwindigkeit des Abgleichs mit einer kuenstlich vergroesserten Bibliothek.

Testweise ist jedes zweite Lied "erlaubt" (die echte whitelist.csv bleibt unberuehrt).
"""

from __future__ import annotations

import logging
import random
import statistics
import sys
import time
from pathlib import Path

from PIL import Image

import zlib

from abgleich import Abgleich, normalisiere
from bibliothek import Bibliothek
from einstellungen import lade_einstellungen
from ocr import Texterkennung
from sng import Lied, lese_bibliothek
from steuerung import Steuerung
from testfolien import helligkeit, hintergruende, rendere_folie

log = logging.getLogger("liedfilter")


class FakeQuelle:
    def __init__(self):
        self.aktuell = Image.new("RGB", (1920, 1080))

    def zeige(self, bild: Image.Image):
        self.aktuell = bild

    def bild(self, breite: int) -> Image.Image:
        return self.aktuell.resize((breite, breite * 9 // 16))


class FakeSchalter:
    def __init__(self):
        self.schaltungen = 0

    def setze_sichtbar(self, an: bool):
        self.schaltungen += 1


def main():
    e = lade_einstellungen()
    e.nur_protokollieren = False
    ausfuehrlich = "-v" in sys.argv
    logging.basicConfig(level=logging.INFO if ausfuehrlich else logging.WARNING,
                        format="    %(message)s")

    t = time.perf_counter()
    lieder = lese_bibliothek(e.bibliothek_ordner)
    # Testweise ist jedes zweite Lied erlaubt - gleiche Titel (dasselbe Lied in
    # mehreren Liederbuechern) gleich, so wie ein Mensch sie markieren wuerde.
    erlaubt = [zlib.crc32(normalisiere(l.titel).encode()) % 2 == 0 for l in lieder]
    bib = Bibliothek(e.bibliothek_ordner, lieder, erlaubt)
    abgleich = Abgleich.aus_einstellungen(bib, e)
    ocr = Texterkennung()
    bgs = hintergruende()
    print(f"Bibliothek: {len(lieder)} Lieder, {len(abgleich.folien_text)} Folien, "
          f"{sum(erlaubt)} testweise erlaubt, {len(bgs)} Hintergruende "
          f"(Einlesen + Index {time.perf_counter() - t:.1f} s)")

    # Grosse Bibliothek: gerendert wird nur eine Stichprobe, abgeglichen gegen alle
    stichprobe = list(range(len(lieder)))
    if "--stichprobe" in sys.argv:
        n = int(sys.argv[sys.argv.index("--stichprobe") + 1])
    else:
        n = 40 if len(lieder) > 60 else len(lieder)
    if n < len(lieder):
        stichprobe = sorted(random.Random(3).sample(stichprobe, n))
        print(f"Stichprobe: {n} Lieder werden gerendert")
    print()

    # --- 1. Einzelfolien aus dem Zustand "aus" ----------------------------
    helle = [b for b in bgs if helligkeit(b) > 140]
    einzelfolien(lieder, erlaubt, abgleich, ocr, e, bgs, "weiss", stichprobe)
    einzelfolien(lieder, erlaubt, abgleich, ocr, e, helle, "schwarz", stichprobe)
    ablaeufe_testen(lieder, erlaubt, abgleich, ocr, e, bgs, stichprobe)
    geschwindigkeit(lieder, abgleich, e)


def _fremd_sichtbar(abgleich, st, li) -> bool:
    """Sichtbar, obwohl Lied li nicht erlaubt ist - und der eingeblendete Treffer
    ist auch kein gleicher Text (dasselbe Lied aus einem anderen Liederbuch)."""
    if st.folie is None:
        return True
    return not any(abgleich.gleicher_text(st.folie, g) for g in abgleich.lied_folien[li])


def einzelfolien(lieder, erlaubt, abgleich, ocr, e, bgs, farbe, stichprobe):
    print(f"1) Jede Folie einzeln aus dem Zustand 'aus' - Schrift {farbe}, {len(bgs)} Hintergruende")
    falsch_an, falsch_aus, kurz, richtig, gleich = [], [], 0, 0, 0
    zeiten = []
    n = 0
    for li in stichprobe:
        lied = lieder[li]
        for fi, folie in enumerate(lied.folien):
            quelle, schalter = FakeQuelle(), FakeSchalter()
            st = Steuerung(abgleich, ocr, quelle, schalter, e)
            st.start()
            quelle.zeige(rendere_folie(folie, bgs[n % len(bgs)], farbe=farbe))
            n += 1
            t = time.perf_counter()
            st.schritt()
            zeiten.append((time.perf_counter() - t) * 1000)
            woerter = len(folie.split())
            if st.sichtbar and not erlaubt[li]:
                if _fremd_sichtbar(abgleich, st, li):
                    falsch_an.append(f"{lied.titel} / Folie {fi + 1} -> '{abgleich.titel(st.lied)}'")
                else:
                    gleich += 1
            elif not st.sichtbar and erlaubt[li]:
                if woerter < e.mindest_woerter_zum_einschalten:
                    kurz += 1
                else:
                    falsch_aus.append(f"{lied.titel} / Folie {fi + 1} ({bgs[(n - 1) % len(bgs)].name})")
            else:
                richtig += 1
    print(f"   {n} Folien: {richtig} richtig, {len(falsch_an)} FAELSCHLICH EIN, "
          f"{len(falsch_aus)} faelschlich aus, {kurz} bewusst aus (zu kurz)"
          + (f", {gleich} ein wegen gleichem Text in erlaubtem Lied" if gleich else ""))
    for x in falsch_an:
        print(f"   !! faelschlich ein: {x}")
    for x in falsch_aus:
        print(f"   -  faelschlich aus: {x}")
    print(f"   Zeit pro Folie (OCR + Abgleich): Median {statistics.median(zeiten):.0f} ms, "
          f"max {max(zeiten):.0f} ms\n")


def ablaeufe_testen(lieder, erlaubt, abgleich, ocr, e, bgs, stichprobe):
    print("2) Ablaeufe wie im Gottesdienst")
    rnd = random.Random(1)
    erl = [i for i in stichprobe if erlaubt[i]]
    nerl = [i for i in stichprobe if not erlaubt[i]]
    ablaeufe = [
        ("erlaubt, Leerfolie, nicht erlaubt", [rnd.choice(erl), None, rnd.choice(nerl)]),
        ("erlaubt, Leerfolie, erlaubt", [rnd.choice(erl), None, rnd.choice(erl)]),
        ("erlaubt -> direkt nicht erlaubt", [rnd.choice(erl), rnd.choice(nerl)]),
        ("nicht erlaubt -> direkt erlaubt", [rnd.choice(nerl), rnd.choice(erl)]),
        ("erlaubt -> direkt anderes erlaubtes", rnd.sample(erl, 2)),
        ("erlaubt mit Zurueckblaettern", [("zurueck", rnd.choice(erl))]),
    ]
    for name, ablauf in ablaeufe:
        quelle, schalter = FakeQuelle(), FakeSchalter()
        st = Steuerung(abgleich, ocr, quelle, schalter, e)
        st.start()
        st.schritt()
        bg = rnd.choice(bgs)
        protokoll, fehler, verzoegert = [], [], []
        for eintrag in ablauf:
            if eintrag is None:  # Leerfolie: Hintergrund ohne Text
                quelle.zeige(rendere_folie(" ", rnd.choice(bgs)))
                st.schritt()
                protokoll.append("leer:" + ("EIN" if st.sichtbar else "aus"))
                continue
            zurueck = isinstance(eintrag, tuple)
            li = eintrag[1] if zurueck else eintrag
            folien = list(range(len(lieder[li].folien)))
            if zurueck and len(folien) > 2:
                folien = folien + [1, 0, 1, 2]
            # derselbe Hintergrund fuer alle Lieder eines Ablaufs (wie in SongBeamer
            # ueblich) - so muss der Folienwechsel allein am Text erkannt werden
            for fi in folien:
                vorher = st.sichtbar
                quelle.zeige(rendere_folie(lieder[li].folien[fi], bg))
                st.schritt()
                kurz = len(lieder[li].folien[fi].split()) < e.mindest_woerter_zum_einschalten
                if st.sichtbar and not erlaubt[li] and _fremd_sichtbar(abgleich, st, li):
                    fehler.append(f"'{lieder[li].titel}' Folie {fi + 1} sichtbar")
                if vorher and not erlaubt[li] and not st.sichtbar:
                    verzoegert.append(fi + 1)
                if not st.sichtbar and erlaubt[li] and not kurz and fi > 0:
                    fehler.append(f"'{lieder[li].titel}' Folie {fi + 1} faelschlich aus")
                protokoll.append(("EIN" if st.sichtbar else "aus"))
            protokoll.append("|")
        ergebnis = "OK" if not fehler else "FEHLER: " + "; ".join(fehler)
        print(f"   {name:38s} {' '.join(protokoll)}  -> {ergebnis}")
        if verzoegert:
            print(f"   {'':38s} (ohne Leerfolie: fremde Folie {verzoegert[0]} war fuer die Lesezeit "
                  f"sichtbar, dann aus)")
    print()


def geschwindigkeit(lieder, abgleich, e):
    if len(lieder) >= 3000:
        # Die Bibliothek ist schon gross genug; Tests 3/4 sind fuer kleine Bibliotheken
        # gedacht (4 vergleicht jedes Folienpaar und wuerde Stunden dauern).
        print("3) Geschwindigkeit: siehe Zeiten oben - Bibliothek ist bereits gross")
        return
    rnd = random.Random(2)
    print("3) Geschwindigkeit des Abgleichs mit kuenstlicher Bibliothek")
    alle_zeilen = [z for l in lieder for f in l.folien for z in f.splitlines()]
    kuenstlich = list(lieder)
    for k in range(3000 - len(lieder)):
        folien = ["\n".join(rnd.sample(alle_zeilen, 4)) for _ in range(rnd.randint(3, 8))]
        kuenstlich.append(Lied(datei=Path(f"kuenstlich_{k}.sng"), kopf={"Title": f"K{k}"}, folien=folien))
    gross = Bibliothek(e.bibliothek_ordner, kuenstlich, [i % 2 == 0 for i in range(len(kuenstlich))])
    t = time.perf_counter()
    ab_gross = Abgleich.aus_einstellungen(gross, e)
    print(f"   {len(kuenstlich)} Lieder / {len(ab_gross.folien_text)} Folien, Aufbau {(time.perf_counter() - t) * 1000:.0f} ms")
    stufen: dict[str, list[float]] = {}
    for li, lied in enumerate(lieder):
        for folie in lied.folien:
            ent = ab_gross.klassifiziere(folie)
            stufen.setdefault(ent.stufe, []).append(ent.dauer_ms)
    for stufe, z in sorted(stufen.items()):
        print(f"   Stufe {stufe:28s} {len(z):3d}x  Median {statistics.median(z):5.1f} ms  max {max(z):5.1f} ms")
    z = []
    for li, lied in enumerate(lieder):
        for fi, folie in enumerate(lied.folien):
            t = time.perf_counter()
            ab_gross.passt_zu_lied(folie, li, None)
            z.append((time.perf_counter() - t) * 1000)
    print(f"   Zustand 'an', Pruefung laufendes Lied: Median {statistics.median(z):.2f} ms, max {max(z):.2f} ms\n")

    # --- 4. Sicherheitsabstand der milderen Schwelle im laufenden Lied ------
    print("4) Hoechste Aehnlichkeit zwischen Folien VERSCHIEDENER Lieder (echte Bibliothek)")
    from abgleich import aehnlichkeit
    paare = []
    for a in range(len(abgleich.folien_text)):
        for b in range(len(abgleich.folien_text)):
            if abgleich.folie_lied[a] != abgleich.folie_lied[b]:
                paare.append((aehnlichkeit(abgleich.folien_text[a], abgleich.folien_text[b]), a, b))
    paare.sort(reverse=True)
    for wert, a, b in paare[:3]:
        print(f"   {wert:5.1f}  '{abgleich.titel(abgleich.folie_lied[a])}' / "
              f"'{abgleich.titel(abgleich.folie_lied[b])}'")
    print(f"   Schwelle im laufenden Lied: {e.mindest_aehnlichkeit_im_lied:.0f}")


if __name__ == "__main__":
    main()
