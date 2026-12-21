"""Test: Docks in OBS eintragen (obs_dock.py) - mit einer Kopie von user.ini im Temp-Ordner.

Aufruf: .venv\\Scripts\\python.exe test_docks.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import obs_dock as od

fehler = 0


def pruefe(bedingung, text: str) -> None:
    global fehler
    print(("  ok    " if bedingung else "  FEHLER ") + text)
    fehler += not bedingung


def docks(datei: Path) -> list[dict]:
    for z in datei.read_text(encoding="utf-8-sig").splitlines():
        if z.startswith("ExtraBrowserDocks="):
            return json.loads(z.split("=", 1)[1])
    return []


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        ini, merker = Path(tmp) / "user.ini", Path(tmp) / "merker"
        alt = [{"title": "Ablauf", "url": "http://localhost:8765/ablauf", "uuid": "a1"},
               {"title": "Chat", "url": "https://example.org", "uuid": "c1"}]
        ini.write_text("[General]\nx=1\n[BasicWindow]\nExtraBrowserDocks=" + json.dumps(alt) + "\n", encoding="utf-8")

        print("1) Erstes Eintragen")
        was = od.dock_eintragen(ini, merker)
        d = {x["title"]: x for x in docks(ini)}
        pruefe(set(d) == {"Liedfilter", "Ablauf", "Ablauf-Einstellungen", "Chat"}, f"alle Docks da: {sorted(d)}")
        pruefe(d["Ablauf"]["uuid"] == "a1" and d["Ablauf"]["url"] == od.ABLAUF_ADRESSE, "Ablauf-Dock übernommen (Position bleibt)")
        pruefe(d["Ablauf-Einstellungen"]["url"].endswith("dock.html?seite=einstellungen"), "Einstellungs-Dock zeigt auf dock.html")
        pruefe(merker.exists() and "Ablauf-Einstellungen-Dock eingetragen" in was, "eingetragen und gemerkt")
        pruefe(od.dock_eintragen(ini, merker) is None, "zweiter Lauf ändert nichts")

        print("2) Nutzer entfernt das Einstellungs-Dock in OBS")
        rest = [x for x in docks(ini) if x["title"] != "Ablauf-Einstellungen"]
        ini.write_text("[BasicWindow]\nExtraBrowserDocks=" + json.dumps(rest) + "\n", encoding="utf-8")
        pruefe(od.dock_eintragen(ini, merker) is None, "kommt nicht wieder")
        pruefe("Ablauf-Einstellungen" not in {x["title"] for x in docks(ini)}, "bleibt weg")

        print("3) Von Hand angelegtes Einstellungs-Dock wird erkannt, nicht als Ablauf")
        hand = rest + [{"title": "Einst", "url": "http://localhost:8765/ablauf?ansicht=einstellungen", "uuid": "e1"}]
        ini.write_text("[BasicWindow]\nExtraBrowserDocks=" + json.dumps(hand) + "\n", encoding="utf-8")
        od.dock_eintragen(ini, merker)
        d = {x["uuid"]: x for x in docks(ini)}
        pruefe(d["e1"]["title"] == "Ablauf-Einstellungen" and d["a1"]["title"] == "Ablauf", "beide getrennt erkannt")
        pruefe(len(docks(ini)) == 4, f"keine doppelten Docks ({len(docks(ini))})")
        print("4) Von Hand angelegt, bevor der Liedfilter es eintragen konnte")
        merker.unlink()
        od.dock_eintragen(ini, merker)
        pruefe(merker.exists(), "gilt als eingetragen (kommt nach dem Löschen nicht wieder)")
    print("\nAlles in Ordnung" if not fehler else f"\n{fehler} FEHLER")
    return 1 if fehler else 0


if __name__ == "__main__":
    sys.exit(main())
