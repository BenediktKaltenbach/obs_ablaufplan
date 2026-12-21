"""Test: mit "Liste speichern" gemerkte Ablaeufe im Laden-Menue oeffnen (ablauf.py).
Aufruf: .venv\\Scripts\\python.exe test_listen.py"""

from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path

import ablauf as ab

fehler = 0


def pruefe(ok, text):
    global fehler
    print(("  ok    " if ok else "  FEHLER ") + text)
    if not ok:
        fehler += 1


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        ordner = Path(tmp) / "ablaeufe"
        ordner.mkdir()
        datei = ordner / "Gottesdienst 2026-12-28.txt"
        datei.write_text("Gottesdienst am 28.12.2026, 10:00 Uhr\nBegrüßung\nLied: EG 1\nPredigt\nSegen\n",
                         encoding="utf-8")
        a = ab.Ablauf(ordner, Path(tmp) / "stand.json", {"anfang_szene": ""})

        print("1) Laden, bearbeiten, gemerkt")
        a.laden(datei.name)
        time.sleep(0.2)
        pruefe([p["text"] for p in a.punkte] == ["Begrüßung", "Lied: EG 1", "Predigt", "Segen"], "geladen")
        a.befehl({"nr": a.nr, "aktion": "ablauf_punkt_loeschen", "index": 0})
        a.befehl({"nr": a.nr, "aktion": "ablauf_kategorie", "index": 2, "wert": "liturgie"})
        a.befehl({"aktion": "ablauf_startzeit", "wert": "10:30"})
        listen = a.gespeicherte_listen()
        pruefe(len(listen) == 1 and listen[0]["datei"] == datei.name and listen[0]["da"],
               f"im Menü: Datei mit gespeicherten Änderungen ({listen})")
        s = a.schnappschuss()
        pruefe(s["listen"] == listen and datei.name in s["dateien"], "Dock bekommt Dateien und Listen")

        print("2) Wieder laden: mit Änderungen; Original: ohne")
        a.laden(datei.name)
        pruefe([p["text"] for p in a.punkte] == ["Lied: EG 1", "Predigt", "Segen"]
               and a.punkte[2]["kategorie"] == "liturgie", "normal laden: Änderungen gelten")
        a.befehl({"aktion": "ablauf_laden", "datei": datei.name, "original": True})
        pruefe([p["text"] for p in a.punkte] == ["Begrüßung", "Lied: EG 1", "Predigt", "Segen"],
               "„Original ohne Änderungen laden“: alle Punkte wieder da")
        pruefe(a.gespeicherte_listen()[0]["datei"] == datei.name, "gemerkte Liste bleibt, bis etwas geändert wird")
        a.laden(datei.name)
        pruefe(len(a.punkte) == 3, "danach normal laden: Änderungen wieder da")

        print("3) Ablauf-Datei weg: gemerkte Liste trotzdem öffnen")
        datei.unlink()
        listen = a.gespeicherte_listen()
        pruefe(len(listen) == 1 and not listen[0]["da"] and listen[0]["ueberschrift"].startswith("Gottesdienst am 28.12."),
               f"Liste ohne Datei erscheint eigens ({listen})")
        a.punkte = []
        a.befehl({"aktion": "ablauf_laden", "datei": ab.LISTE_PREFIX + listen[0]["datei"]})
        pruefe([p["text"] for p in a.punkte] == ["Lied: EG 1", "Predigt", "Segen"]
               and a.punkte[2]["kategorie"] == "liturgie", f"Punkte aus der Liste ({[p['text'] for p in a.punkte]})")
        pruefe(a.startzeit == "10:30" and a.datum == "2026-12-28" and a.datei == datei.name,
               f"Startzeit/Datum aus der Liste ({a.startzeit}, {a.datum})")
        a.befehl({"aktion": "ablauf_laden", "datei": ab.LISTE_PREFIX + "gibtsnicht.docx"})
        pruefe(a.meldung and a.meldung["fehler"], "unbekannte Liste: Meldung")

    print()
    print("Alles in Ordnung" if not fehler else f"{fehler} FEHLER")
    sys.exit(1 if fehler else 0)


if __name__ == "__main__":
    main()
