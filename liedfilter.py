"""Liedfilter: blendet die Liedtext-Quelle in OBS nur fuer erlaubte Lieder ein.

Start:   eigenstaendig per Autostart (autostart_einrichten.ps1, Nutzer 23.12.2026): laeuft unabhaengig von OBS,
         verbindet sich, sobald OBS laeuft, und laeuft weiter, wenn OBS endet oder abstuerzt.
         Oder mit OBS ueber das Skript liedfilter_obs.lua (--mit-obs: endet mit OBS). Laeuft schon eines,
         beendet sich ein zweites sofort - beides zusammen ist also kein Problem.
         Von Hand: .venv\\Scripts\\python.exe liedfilter.py [einstellungen.toml]
Beenden: ueber das Bedienfeld, Strg+C, oder mit OBS (nur wenn mit --mit-obs gestartet)
"""

from __future__ import annotations

import logging
import os
import sys
import threading
import time
from pathlib import Path

from abgleich import Abgleich
from ablauf import Ablauf
from bibliothek import lade_bibliothek
from einstellungen import lade_einstellungen
from obs_anbindung import Obs
from ocr import Texterkennung
from obs_dock import dock_eintragen, nach_obs_ende_eintragen, obs_laeuft
from panel import starte_panel
from sitzung import Sitzung
from songbeamer import SongBeamer
from steuerung import Steuerung

log = logging.getLogger("liedfilter")


def protokoll_einrichten(datei) -> None:
    fmt = logging.Formatter("%(asctime)s  %(message)s", "%Y-%m-%d %H:%M:%S")
    log.setLevel(logging.INFO)
    if sys.stdout is not None:  # ohne Konsole (pythonw, Start aus OBS) gibt es kein stdout
        konsole = logging.StreamHandler(sys.stdout)
        konsole.setFormatter(fmt)
        log.addHandler(konsole)
    if datei:
        f = logging.FileHandler(datei, encoding="utf-8")
        f.setFormatter(fmt)
        log.addHandler(f)


def main() -> None:
    argumente = [a for a in sys.argv[1:] if not a.startswith("--")]
    # Vom OBS-Skript gestartet: endet, wenn OBS weg ist - ausser der eigenstaendige Autostart ist eingerichtet.
    # Beim Anmelden starten OBS und Autostart gleichzeitig; gewinnt OBS, soll das Plugin trotzdem weiterlaufen.
    mit_obs = "--mit-obs" in sys.argv and not autostart_eingerichtet()
    e = lade_einstellungen(argumente[0] if argumente else None)
    protokoll_einrichten(e.protokoll)
    # Neueste Commits holen (Nutzer, 02.01.2027), nur am Regie-Rechner und nie kurz vor/in einem Gottesdienst
    try:
        import aktualisieren
        darf = bool(e.aktualisieren.get("von_selbst", True)) and autostart_eingerichtet() \
            and aktualisieren.NACH_UPDATE not in sys.argv
        if aktualisieren.beim_start(e, darf):
            log.info("UPDATE: neuer Stand - Regie-Plugin startet neu")
            aktualisieren.neu_starten()
            return
    except Exception as fehler:  # nie am Update scheitern
        log.warning("UPDATE: %s", fehler)
    try:
        _lauf(e, mit_obs)
    except Exception:  # ohne Konsole sonst unsichtbar
        log.exception("Liedfilter abgestuerzt")
        raise


def autostart_eingerichtet() -> bool:
    """Regie-Plugin.lnk im Autostart (autostart_einrichten.ps1)."""
    a = os.environ.get("APPDATA", "")
    return bool(a) and (Path(a) / "Microsoft/Windows/Start Menu/Programs/Startup/Regie-Plugin.lnk").is_file()


def _lauf(e, mit_obs: bool) -> None:

    # Bedienfeld zuerst: es zeigt "laedt ..." und verhindert einen zweiten Liedfilter
    panel = None
    if e.panel_port:
        try:  # Handy-Bedienung (immer an, mit PIN); nie den Liedfilter verhindern
            from fernbedienung import Fernbedienung
            fern = Fernbedienung()
        except Exception as fehler:
            log.warning("HANDY: nicht geladen: %s", fehler)
            fern = None
        panel = starte_panel(e.panel_port, fern=fern)
        if panel is None:
            log.warning("Port %d ist belegt - es laeuft wohl schon ein Liedfilter. Beende.", e.panel_port)
            return
    ende = panel.ende if panel else threading.Event()
    if panel:
        panel.eigenstaendig = not mit_obs
        panel.einst = e
        if not mit_obs and e.programm.get("mit_start", True):  # Fenster „Regie“ gleich mit oeffnen
            try:
                import programm
                programm.oeffnen()  # laeuft es schon, kommt es nur nach vorne
            except Exception as fehler:
                log.warning("Programmfenster nicht geoeffnet: %s", fehler)
    symbol = None
    if panel:  # Symbol unten rechts (Nutzer, 23.12.2026): man sieht, dass es laeuft; oeffnen/beenden
        import symbolleiste

        def zustand() -> str:
            obs_z = "OBS verbunden" if getattr(sitzung_halter, "verbunden", False) else "wartet auf OBS"
            sb_z = ("SongBeamer läuft" if songbeamer.laeuft() else "SongBeamer läuft nicht") if songbeamer else ""
            return " · ".join(z for z in (obs_z, sb_z) if z)
        sitzung_halter = None
        symbol = symbolleiste.starten(adresse=f"http://127.0.0.1:{e.panel_port}/app", protokoll=e.protokoll,
                                      beenden=ende.set, zustand=zustand)
        try:  # Regie-Plugin.exe fuer den naechsten Start (eigener Name im Task-Manager)
            import regie_exe
            threading.Thread(target=regie_exe.alle, name="regie_exe", daemon=True).start()
        except Exception as fehler:
            log.info("Regie-Plugin.exe: %s", fehler)
    # Ablauf-Dock: sofort bedienbar, Lieder werden zugeordnet, sobald die Bibliothek geladen ist
    ablauf = Ablauf(e.ablauf_ordner, e.ablauf_stand, e.ablauf)
    ablauf.eigenstaendig = not mit_obs
    try:  # Ergebnis des Updates beim Start (aktualisieren.py) einmal im Dock zeigen
        import aktualisieren
        m = aktualisieren.meldung()
        if m:
            ablauf._melden(m["text"], fehler=m["fehler"])
    except Exception as fehler:
        log.info("UPDATE: Meldung: %s", fehler)
    if panel:
        panel.ablauf = ablauf
        try:  # Live-Bild fuers Handy (eigene Verbindung, nur solange jemand hinschaut)
            from livebild import LiveBild
            from obs_anbindung import neuer_client
            panel.livebild = LiveBild(lambda: neuer_client(e), naechste=ablauf.vorschau_szene)
        except Exception as fehler:
            log.warning("Live-Bild nicht verfuegbar: %s", fehler)
    # Direkte Verbindung zu SongBeamer (Mailslots, rein lokal)
    songbeamer = SongBeamer(e.songbeamer) if e.songbeamer.get("aktiv", True) else None
    ablauf.songbeamer = songbeamer
    if songbeamer is not None:
        songbeamer.beobachter.append(ablauf.sb_meldung)  # H/B von Hand in SongBeamer
    # SongBeamer minimiert = Beamer schwarz: sofort zurueckholen, ohne es nach vorne zu holen (sbfenster.py)
    import sbfenster
    sbfenster.waechter = sbfenster.Waechter(bool(e.songbeamer.get("minimieren_abfangen", True)))
    sbfenster.waechter.start()
    # Mischpult (01V96 per USB-MIDI): Mikro-Kanaele je Kategorie
    mikros = None
    if e.mischpult.get("aktiv", True):
        from mikros import Mikros
        from mischpult import Mischpult
        from ablauf import MIKRO_KATEGORIEN
        from hilfen import mischpult_datei
        mikros = Mikros(mischpult_datei(Path(__file__).parent), Mischpult(e.mischpult.get("name", "01V96")),
                        MIKRO_KATEGORIEN)
        mikros.start()
        ablauf.mikros = mikros
        mikros.kategorie_namen = ablauf.mikro_kategorie_namen()  # im Dock bearbeitbar (kategorien.json)
    if panel:  # Handy-App: Ton- und SongBeamer-Teil (nie den Liedfilter verhindern)
        try:
            from sbteil import SbTeil
            panel.sbteil = SbTeil(songbeamer)
            ablauf.ton_quelle = panel.sbteil.tonspieler  # Ton im Ablauf: derselbe Spieler wie in der App
            ablauf.plan_quelle = panel.sbteil.plan  # mit eben hinzugefuegten Liedern, die noch nicht in Autosave.col stehen
            from mischer import Mischer
            from obs_anbindung import neuer_client
            from obs_ton import ObsTon
            from obs_anbindung import neuer_pegel_client
            panel.obston = ObsTon(lambda: neuer_client(e), lambda melden: neuer_pegel_client(e, melden))  # OBS-Audioquellen als Kanaele
            panel.mischer = Mischer(mikros, obs=panel.obston)
            ablauf.pult_abfragen, ablauf.pult_an = panel.mischer.stand_holen, panel.mischer.kanaele_an
            panel.mischer.gemeinsam = ablauf.gemeinsam  # EQ-Vorlagen fuer alle Rechner (OneDrive)
            from abhoeren import Abhoeren
            panel.abhoeren = Abhoeren(str(e.ton.get("abhoeren_geraet", "")), obs=panel.obston)
        except Exception as fehler:
            log.warning("App-Teile nicht geladen: %s", fehler)
    # Stream-Ton: Uebersteuerung live erkennen
    ton = None
    if e.ton.get("aktiv", True):
        try:
            from ton import TonWaechter
            ton = TonWaechter(e.ton)
            ton.start()
            ablauf.ton = ton
            if panel and panel.abhoeren is not None:
                panel.abhoeren.waechter = ton  # kennt Tonquelle und Eingang von OBS
        except Exception as fehler:  # nie den Liedfilter verhindern
            log.warning("TON: nicht gestartet: %s", fehler)
            ton = None
    ablauf.medien_ordner = e.bibliothek_ordner.parent  # SongBeamer-Ordner (ohne Songs/Hintergrund)
    ablauf.lied_ordner = e.bibliothek_ordner  # Songs: Pfade im gemeinsamen Plan relativ dazu
    frei_typen = set(e.songbeamer.get("kein_lied_zeigen", ["bild", "praesentation", "video"])) if songbeamer else set()
    if panel and not mit_obs and not obs_laeuft():
        try:
            dock_eintragen()
        except OSError as fehler:
            log.warning("Dock nicht eingetragen: %s", fehler)

    bib = lade_bibliothek(e.bibliothek_ordner, e.whitelist)
    abgleich = Abgleich.aus_einstellungen(bib, e)
    log.info("Bibliothek: %d Lieder, %d Folien, %d erlaubt (%s)", len(bib.lieder),
             len(abgleich.folien_text), sum(bib.erlaubt), e.whitelist.name)
    if not any(bib.erlaubt):
        log.warning("Kein Lied ist erlaubt - die Quelle bleibt immer aus. "
                    "Whitelist mit 'python bibliothek.py' anlegen und 'ja' eintragen.")
    ocr = Texterkennung()
    sitzung = Sitzung(abgleich, e.verlauf_ordner)
    sitzung_halter = sitzung  # Zustand fuers Symbol unten rechts
    ablauf.bereit(abgleich)
    # beim Laden eines Ablaufs die Bibliothek frisch lesen (neue Lieder ohne OBS-Neustart)
    ablauf.bibliothek_laden = lambda: Abgleich.aus_einstellungen(lade_bibliothek(e.bibliothek_ordner, e.whitelist), e)
    sitzung.ablauf = ablauf  # Bedienfeld zeigt die Lieder des Ablaufplans
    sitzung.bei_lied = ablauf.lied_erkannt
    sitzung.bei_leer = ablauf.leer_erkannt
    if panel:
        panel.sitzung = sitzung

    st = obs = None
    getrennt_seit = None  # nur mit --mit-obs: seit wann OBS nach einer Verbindung weg ist
    war_verbunden = False  # eigenstaendig: nach dem Ende von OBS die Docks eintragen (einmal je OBS-Lauf)
    letzter_fehler, fehler_um = "", 0.0
    try:
        while not ende.is_set():
            # Eigenstaendig: OBS ist zu -> still warten (kein Verbindungsversuch, kein Protokoll alle 5 s)
            if not mit_obs and not obs_laeuft():
                ablauf.obs_zustand(False)
                sitzung.verbunden = False
                ablauf.getrennt()
                if war_verbunden:
                    war_verbunden = False
                    log.info("OBS ist beendet - das Regie-Plugin laeuft weiter und wartet auf OBS.")
                    if panel:
                        try:
                            dock_eintragen()  # geht nur, solange OBS nicht laeuft
                        except OSError as fehler:
                            log.warning("Dock nicht eingetragen: %s", fehler)
                ablauf.pruefung_anstossen(sofort=False)  # Aenderungen am SongBeamer-Plan auch ohne OBS sehen
                ende.wait(5)
                continue
            if not mit_obs:
                ablauf.obs_zustand(True)
            try:
                obs = Obs(e)
                war_verbunden = True
                st = Steuerung(abgleich, ocr, obs, obs, e, sitzung)
                st.songbeamer, st.frei_typen = songbeamer, frei_typen
                sitzung.verbunden = True
                getrennt_seit = None
                st.start()
                while not ende.is_set():
                    t = time.monotonic()
                    st.schritt()
                    ablauf.hotkeys_pruefen()
                    ablauf.obs_ausfuehren(obs)
                    if ton is not None:
                        ton.obs_pruefen(obs)  # Geraet der OBS-Audioquelle
                    obs.nachlauf()
                    ablauf.anzeige_schreiben()
                    time.sleep(max(0.0, e.intervall_ms / 1000 - (time.monotonic() - t)))
            except KeyboardInterrupt:
                raise
            except Exception as fehler:  # Verbindung weg, OBS neu gestartet, ...
                sitzung.verbunden = False
                ablauf.getrennt()
                # Code 207 = OBS ist nicht bereit, meist weil es gerade beendet wird. Dann nicht
                # nach 5 s neu verbinden: Das OBS-Skript beendet den Liedfilter ohnehin ca. 5 s
                # nach Beginn des Herunterfahrens, und jede Verbindung in dieser Zeit ging in den
                # OBS-Protokollen mit 15-120 s Haengen beim Stoppen des WebSocket-Servers einher.
                pause = 15 if "code 207" in str(fehler).lower() else 5
                if str(fehler) != letzter_fehler or time.monotonic() - fehler_um > 600:  # nicht alle 5 s dasselbe
                    log.warning("OBS-Verbindung: %s - neuer Versuch in %d s", fehler, pause)
                    letzter_fehler, fehler_um = str(fehler), time.monotonic()
                if obs is not None:
                    obs.schliessen()
                    obs = st = None
                    getrennt_seit = getrennt_seit or time.monotonic()
                if mit_obs and getrennt_seit and time.monotonic() - getrennt_seit > 60:
                    log.info("OBS seit 60 s nicht erreichbar - Liedfilter endet mit OBS.")
                    break
                ende.wait(pause)
    except KeyboardInterrupt:
        pass
    sitzung.speichern(sofort=True)
    if panel and panel.livebild is not None:
        panel.livebild.ende.set()
    for teil in ("obston", "abhoeren"):
        if panel and getattr(panel, teil, None) is not None:
            getattr(panel, teil).ende.set()
    if mikros is not None:
        mikros.schliessen()
    if st is not None and obs is not None:
        try:
            st.stopp()
        except Exception:
            pass
        obs.schliessen()
    log.info("Beendet.")
    if symbol is not None:
        symbol.stoppen()
    # Bedienfeld als OBS-Dock eintragen - geht nur, solange OBS nicht laeuft
    if panel is not None:
        if panel.server6 is not None:
            panel.server6.shutdown()
            panel.server6.server_close()
        panel.server.shutdown()
        panel.server.server_close()  # Port frei fuer einen neu gestarteten Liedfilter
        if panel.fern is not None:
            panel.fern.stoppen()
    if mit_obs:
        nach_obs_ende_eintragen()


if __name__ == "__main__":
    main()
