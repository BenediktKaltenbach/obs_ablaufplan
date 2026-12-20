"""Test: Lieder des Ablaufplans im Liedfilter-Bedienfeld (ohne OBS).

Prueft den Schnappschuss (Sitzung.schnappschuss()["plan"]) und den Whitelist-Knopf im
Ablaufplan. Geschrieben wird nur in eine KOPIE der Whitelist in einem Temp-Ordner.

    .venv\\Scripts\\python.exe test_panel_plan.py
"""

from __future__ import annotations

import datetime
import hashlib
import shutil
import sys
import re
import tempfile
import time
from pathlib import Path

import ablauf as ab
from abgleich import Abgleich, normalisiere
from bibliothek import lade_bibliothek, lese_whitelist
from einstellungen import lade_einstellungen
from sitzung import Sitzung
from test_ablauf import BEISPIEL, schreibe_docx

fehler = 0


def pruefe(bedingung: bool, text: str) -> None:
    global fehler
    print(("  ok    " if bedingung else "  FEHLER ") + text)
    fehler += not bedingung


def md5(pfad: Path) -> str:
    return hashlib.md5(pfad.read_bytes()).hexdigest()


def main() -> None:
    e = lade_einstellungen()
    echte_whitelist = e.whitelist
    vorher = md5(echte_whitelist)
    print("Liedbibliothek laedt ...")
    bib = lade_bibliothek(e.bibliothek_ordner, e.whitelist)
    abgleich = Abgleich.aus_einstellungen(bib, e)

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        kopie = tmp / "whitelist.csv"
        shutil.copy2(echte_whitelist, kopie)
        bib.whitelist = kopie  # ab hier schreibt setze_erlaubt nur in die Kopie

        sitzung = Sitzung(abgleich, tmp / "verlauf")

        print("1) Ohne Ablauf: kein Plan, Verlauf wie bisher")
        pruefe(sitzung.schnappschuss()["plan"] is None, "ohne Ablauf-Objekt: plan = None")
        leer = ab.Ablauf(tmp / "leer", tmp / "leer_stand.json")
        sitzung.ablauf = leer
        pruefe(sitzung.schnappschuss()["plan"] is None, "Ablauf ohne Punkte: plan = None")

        print("2) Ablauf laden: Lieder im Schnappschuss")
        heute = datetime.date.today()
        schreibe_docx(tmp / "ablaeufe" / "heute.docx", [f"Test {heute:%d.%m.%Y}, 10:00 Uhr"] + BEISPIEL[1:])
        a = ab.Ablauf(tmp / "ablaeufe", tmp / "ablauf_stand.json")
        a.bereit(abgleich)
        a.laden("heute.docx")
        for _ in range(100):  # Abgleich mit dem SongBeamer-Ablaufplan laeuft im Hintergrund
            if not a._pruefung_laeuft:
                break
            time.sleep(0.1)
        sitzung.ablauf = a
        s = sitzung.schnappschuss()
        plan = s["plan"]
        pruefe(plan is not None and plan["datum"] == heute.isoformat(), "Plan mit Datum von heute")
        lieder = plan["lieder"] if plan else []
        quelle = a.plan_lieder()
        pruefe(len(lieder) == len(quelle), f"alle {len(quelle)} Liedpunkte des Ablaufs im Plan")
        for x in lieder:
            print(f"        {'ja  ' if x['erlaubt'] else 'NEIN'} {'' if x['wird_geoeffnet'] else '(nicht geoeffnet) '}"
                  f"{x['titel']}  <-  {x['text']}" + (f"  [auch: {', '.join(x['auch'])}]" if x["auch"] else ""))
        nach_text = {x["text"]: x for x in lieder}
        eg1 = nach_text.get("Eingangslied: EG 1 Macht hoch die Tür")
        # steht es im SongBeamer-Ablaufplan, gilt genau dessen Datei ("Mach hoch die Tuer, die Tor ...")
        pruefe(eg1 is not None and re.match(r"macht? hoch die tue?r", normalisiere(eg1["titel"])),
               "EG 1 -> 'Macht hoch die Tuer' (oder die Datei aus dem SongBeamer-Ablaufplan)")
        # Massgeblich ist die Datei, die der Ablauf in SongBeamer oeffnet
        q_eg1 = next(q for q in quelle if q["text"] == "Eingangslied: EG 1 Macht hoch die Tür")
        i_eg1 = next(i for i, l in enumerate(bib.lieder) if str(l.datei) == q_eg1["datei"])
        pruefe(eg1 is not None and eg1["datei"] == bib.schluessel(bib.lieder[i_eg1]),
               f"Datei = die vom Ablauf geoeffnete ({eg1 and eg1['datei']})")
        pruefe(eg1 is not None and eg1["erlaubt"] == bib.erlaubt[i_eg1], "Whitelist-Stand dieser Datei")
        richtig = True
        for x in lieder:
            i = sitzung._datei_schluessel[x["datei"]]
            richtig &= x["erlaubt"] == bib.erlaubt[i] and x["vorschlag"] == bib.vorschlag[i]
        pruefe(richtig, "erlaubt/vorschlag aller Plan-Lieder stimmen mit der Whitelist ueberein")
        pruefe(plan["ausgeblendet"] == sum(1 for x in lieder if not x["erlaubt"] and x["wird_geoeffnet"]),
               f"Zaehler 'wird ausgeblendet' = {plan['ausgeblendet']}")
        glaube = nach_text.get("Glaubensbekenntnis")
        if glaube:
            pruefe(not glaube["wird_geoeffnet"], "Glaubensbekenntnis (Liturgie): wird nicht als Lied geoeffnet")
        pruefe(not any(x["aktuell"] or x["erledigt"] for x in lieder), "noch kein Punkt dran oder erledigt")

        print("3) Aktueller und erledigte Punkte")
        for _ in range(len(a.punkte)):
            a.befehl({"aktion": "ablauf_weiter", "nr": a.nr})
            if a.aktuell is not None and a.punkte[a.aktuell]["text"] == "Eingangslied: EG 1 Macht hoch die Tür":
                break
        s = sitzung.schnappschuss()
        x = {y["text"]: y for y in s["plan"]["lieder"]}
        pruefe(x["Eingangslied: EG 1 Macht hoch die Tür"]["aktuell"], "Eingangslied ist dran")
        a.befehl({"aktion": "ablauf_weiter", "nr": a.nr})
        a.befehl({"aktion": "ablauf_weiter", "nr": a.nr})
        x = {y["text"]: y for y in sitzung.schnappschuss()["plan"]["lieder"]}
        pruefe(x["Eingangslied: EG 1 Macht hoch die Tür"]["erledigt"]
               and not x["Eingangslied: EG 1 Macht hoch die Tür"]["aktuell"], "nach Weiter: Eingangslied erledigt")

        print("4) Erkanntes Lied: 'jetzt', Folien gesehen, Verlauf-Zuordnung")
        sitzung.melde("erlaubt" if bib.erlaubt[i_eg1] else "nicht_erlaubt", lied=i_eg1,
                      folie=abgleich.lied_folien[i_eg1][0], grund="Test", text="Macht hoch die Tuer")
        s = sitzung.schnappschuss()
        x = {y["text"]: y for y in s["plan"]["lieder"]}["Eingangslied: EG 1 Macht hoch die Tür"]
        pruefe(x["jetzt"], "Eingangslied ist 'jetzt' (gerade erkannt)")
        pruefe(x["gesehen"] is not None and x["gesehen"]["folien_gesehen"] == 1, "1 Folie gesehen")
        pruefe(any(v["schluessel"] in x["schluessel"] for v in s["verlauf"]),
               "Verlauf-Eintrag gehoert zum Plan (steht nicht unter 'Sonst heute')")
        sitzung.melde("leer")
        pruefe(not any(y["jetzt"] for y in sitzung.schnappschuss()["plan"]["lieder"]), "Leerfolie: nichts 'jetzt'")

        print("5) Whitelist-Knopf im Plan (nur Kopie der Whitelist)")
        ziel = next((y for y in lieder if not y["erlaubt"] and y["wird_geoeffnet"]), None) or lieder[0]
        war = ziel["erlaubt"]
        i = sitzung._datei_schluessel[ziel["datei"]]
        sitzung.befehl_ausfuehren({"aktion": "whitelist", "wert": not war, "datei": ziel["datei"]})
        zeile = lese_whitelist(kopie)[ziel["datei"]]
        pruefe(zeile["erlaubt"] == ("nein" if war else "ja"),
               f"'{ziel['titel']}': Kopie hat erlaubt = {zeile['erlaubt']}")
        pruefe("im Bedienfeld" in zeile["notiz"], "Notiz wie beim Zeigen-Knopf")
        y = next(y for y in sitzung.schnappschuss()["plan"]["lieder"] if y["datei"] == ziel["datei"])
        pruefe(y["erlaubt"] == (not war) and bib.erlaubt[i] == (not war), "Plan zeigt den neuen Stand sofort")
        sitzung.befehl_ausfuehren({"aktion": "whitelist", "wert": war, "datei": ziel["datei"]})
        pruefe(lese_whitelist(kopie)[ziel["datei"]]["erlaubt"] == ("ja" if war else "nein")
               and bib.erlaubt[i] == war, "zurueckgesetzt")
        n = md5(kopie)
        sitzung.befehl_ausfuehren({"aktion": "whitelist", "wert": True, "datei": "gibt/es/nicht.sng"})
        m = sitzung.schnappschuss()["meldung"]
        pruefe(md5(kopie) == n and m and m["fehler"], "unbekannte Datei: nichts geaendert, Fehlermeldung")

        print("6) Bisheriger Weg (2. Klick auf Zeigen/Ausblenden ohne Datei) geht weiter")
        sitzung.melde("nicht_erlaubt", lied=i_eg1, folie=abgleich.lied_folien[i_eg1][0], text="x")
        sitzung.befehl_ausfuehren({"aktion": "zeigen"})
        war_eg1 = bib.erlaubt[i_eg1]
        sitzung.befehl_ausfuehren({"aktion": "whitelist", "wert": not war_eg1})
        pruefe(bib.erlaubt[i_eg1] == (not war_eg1), "laufendes Lied umgestellt")
        sitzung.befehl_ausfuehren({"aktion": "whitelist", "wert": war_eg1})
        pruefe(bib.erlaubt[i_eg1] == war_eg1, "und zurueck")
        pruefe(sitzung.soll_sichtbar(False) is True, "Zeigen-Uebersteuerung gilt weiter")

    pruefe(md5(echte_whitelist) == vorher, "echte whitelist.csv unveraendert")
    print(f"\n{'Alles in Ordnung' if not fehler else f'{fehler} FEHLER'}")
    sys.exit(1 if fehler else 0)


if __name__ == "__main__":
    main()
