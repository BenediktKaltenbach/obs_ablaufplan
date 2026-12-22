"""Starter fuer den Pfarrer: Gottesdienst einrichten, ohne OBS und ohne Dock.

Liegt (als Starter.exe oder starter.cmd) im gemeinsamen Ordner im OneDrive:
``<Ablauf-Ordner>\\Regie-Plugin\\Starter\\``. Beim Start:

1. Ablauf-Ordner finden (der Ordner ueber ``Regie-Plugin``; sonst ``--ordner`` oder
   ``[ablauf] ordner`` aus den Einstellungen),
2. die Liedbibliothek von SongBeamer lesen (Liedordner aus SongBeamer.ini),
3. eine eigene, kleine Instanz des Ablaufs starten (nur 127.0.0.1, freier Port) - sie schaltet
   nichts: kein OBS, kein SongBeamer, kein Mischpult,
4. den Assistenten im Browser oeffnen (``/assistent?starter=1``): Ablauf waehlen, Fragen
   beantworten, Lieder/Bilder hinzufuegen, SongBeamer-Ablaufplan (.col) neben die Ablauf-Datei
   schreiben und den Ordner zeigen. SongBeamer oeffnet der Pfarrer selbst.

Alles, was er waehlt, landet im Plan im gemeinsamen Ordner - am Kirchenrechner gilt es dann auch.
Das Programm endet, wenn die Seite eine Minute nicht mehr nachfragt (Browser zu) oder mit
"Beenden" auf der Seite.

    .venv\\Scripts\\python.exe starter.py [--ordner PFAD] [--kein-browser]
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import threading
import time
import webbrowser
from pathlib import Path

log = logging.getLogger("liedfilter")

PORTS = range(8770, 8790)
OHNE_ABFRAGE_ENDE_S = 60  # so lange ohne Abfrage der Seite -> beenden


def _hier() -> Path:
    """Ordner der exe bzw. dieses Skripts (fuer die Suche nach dem gemeinsamen Ordner)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def ablauf_ordner_finden(start: Path, name: str) -> Path | None:
    """Der Ordner ueber dem gemeinsamen Ordner (``...\\Regie-Plugin\\Starter`` -> ``...``), oder der
    Ordner, in dem die exe liegt, wenn darin ``Regie-Plugin`` ist (Starter direkt im Ablauf-Ordner)."""
    for o in [start, *start.parents]:
        if o.name.casefold() == name.casefold():
            return o.parent
    if (start / name).is_dir():
        return start
    return None


def _sagen(text: str, fehler: bool = False) -> None:
    """Ausgabe auf der Konsole; als exe ohne Konsole bei Fehlern ein Meldungsfenster."""
    if sys.stdout is not None:
        print(text, flush=True)
    elif fehler and os.name == "nt":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, "Gottesdienst einrichten", 0x10)


def _daten_ordner() -> Path:
    basis = Path(os.environ.get("LOCALAPPDATA") or Path.home())
    d = basis / "Regie-Plugin-Starter"
    d.mkdir(parents=True, exist_ok=True)
    return d


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Gottesdienst einrichten (Assistent fuer den Pfarrer)")
    ap.add_argument("--ordner", help="Ablauf-Ordner (sonst: Ordner ueber Regie-Plugin)")
    ap.add_argument("--kein-browser", action="store_true", help="Browser nicht oeffnen (Test)")
    args = ap.parse_args(argv)

    daten = _daten_ordner()
    logging.basicConfig(filename=daten / "starter.log", level=logging.INFO, encoding="utf-8",
                        format="%(asctime)s %(levelname)s %(message)s")
    from ablauf import Ablauf, GEMEINSAM_NAME
    from einstellungen import lade_einstellungen
    from panel import starte_panel

    e = lade_einstellungen()
    if args.ordner:
        ordner = Path(args.ordner)
    else:
        ordner = ablauf_ordner_finden(_hier(), GEMEINSAM_NAME) or e.ablauf_ordner
    if not ordner or not Path(ordner).is_dir():
        log.error("STARTER: Ablauf-Ordner nicht gefunden (%s)", ordner)
        _sagen("Ablauf-Ordner nicht gefunden. Der Starter muss im Ablauf-Ordner im OneDrive liegen (oder darin im Ordner Regie-Plugin).", fehler=True)
        return 2
    einst = dict(e.ablauf or {})
    einst["gemeinsamer_ordner"] = "auto"
    ablauf = Ablauf(Path(ordner), daten / "stand.json", einst)
    ablauf.pruefung_anstossen = lambda *a, **k: None  # kein Abgleich mit SongBeamers offenem Plan
    ablauf.lied_ordner = e.bibliothek_ordner
    ablauf.medien_ordner = e.bibliothek_ordner.parent

    panel = None
    for port in PORTS:
        panel = starte_panel(port, warten_s=0)
        if panel is not None:
            break
    if panel is None:
        log.error("STARTER: kein freier Port")
        _sagen("Kein freier Port (8770-8789) - laeuft der Starter schon?", fehler=True)
        return 3
    panel.ablauf = ablauf
    log.info("STARTER: Ablauf-Ordner %s, Lieder %s, Port %d", ordner, e.bibliothek_ordner, port)

    def bibliothek() -> None:
        from abgleich import Abgleich
        from bibliothek import lade_bibliothek
        try:
            laden = lambda: Abgleich.aus_einstellungen(lade_bibliothek(e.bibliothek_ordner, e.whitelist), e)
            ablauf.bereit(laden())
            ablauf.bibliothek_laden = laden
        except Exception as fehler:  # ohne Bibliothek geht der Rest trotzdem
            log.warning("STARTER: Liedbibliothek nicht gelesen: %s", fehler)

    threading.Thread(target=bibliothek, name="bibliothek", daemon=True).start()
    url = f"http://127.0.0.1:{port}/assistent?starter=1"
    if not args.kein_browser:
        webbrowser.open(url)
    _sagen(f"Assistent: {url}  (Fenster schliesst sich, wenn die Seite zu ist)")
    panel.zuletzt_abgefragt = time.monotonic() + 60  # erste Minute: Browser startet noch
    try:
        while not panel.ende.is_set():
            if time.monotonic() - panel.zuletzt_abgefragt > OHNE_ABFRAGE_ENDE_S:
                log.info("STARTER: Seite geschlossen - Ende")
                break
            panel.ende.wait(2)
    finally:
        if panel.server is not None:
            panel.server.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
