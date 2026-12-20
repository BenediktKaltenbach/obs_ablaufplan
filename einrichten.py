"""Einrichtungsassistent fuer den Liedfilter - einmal auf dem Rechner ausfuehren,
auf dem OBS und SongBeamer laufen. Start ueber einrichten.cmd.

Prueft Schritt fuer Schritt, was der Liedfilter braucht, traegt Ergebnisse in
einstellungen.lokal.toml ein (nur dieser Rechner, nicht im Git-Repo; vorher gesichert) und
schreibt einrichtung_bericht.txt. einstellungen.toml (allgemein, im Repo) bleibt unveraendert.
An OBS selbst aendert er nichts: Szenen, Quellen und Skripte bleiben, wie sie sind.
Am Ende bietet er an, das Stream-Deck-Plugin zu bauen, und prueft den Autostart (nur nachsehen).

    --probe   nichts ausserhalb dieses Ordners anfassen (kein Dock-Eintrag,
              kein Programmstart) - zum Testen einer Kopie
"""

from __future__ import annotations

import ctypes
import csv
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import uuid
from collections import Counter
from pathlib import Path

ORDNER = Path(__file__).resolve().parent
TOML = ORDNER / "einstellungen.toml"          # allgemein, im Git-Repo - wird nie geaendert
LOKAL = ORDNER / "einstellungen.lokal.toml"   # nur dieser Rechner - hier traegt der Assistent ein
BERICHT = ORDNER / "einrichtung_bericht.txt"
PROBE = "--probe" in sys.argv
LUA = ORDNER / "liedfilter_obs.lua"

ergebnisse: list[tuple[str, str, str]] = []  # (schritt, OK/HINWEIS/FEHLER, text)
offen: list[str] = []  # was der Mensch noch tun muss


# --- kleine Helfer -------------------------------------------------------

def titel(text: str) -> None:
    print("\n" + "=" * 70 + f"\n  {text}\n" + "=" * 70)


def melde(schritt: str, status: str, text: str) -> None:
    zeichen = {"OK": "[OK]    ", "HINWEIS": "[HINWEIS]", "FEHLER": "[FEHLER]"}[status]
    print(f"{zeichen} {text}")
    ergebnisse.append((schritt, status, text))


def frage(text: str, standard: bool = True) -> bool:
    vorgabe = "J/n" if standard else "j/N"
    while True:
        try:
            a = input(f"{text} [{vorgabe}] ").strip().lower()
        except EOFError:
            return standard
        if not a:
            return standard
        if a in ("j", "ja", "y", "yes"):
            return True
        if a in ("n", "nein", "no"):
            return False


class EingabeEnde(Exception):
    """Keine Eingabe mehr moeglich (Fenster ohne Tastatur, Eingabe umgeleitet)."""


def eingabe(text: str) -> str:
    try:
        return input(text).strip()
    except EOFError:
        raise EingabeEnde from None


LOKAL_KOPF = """\
# Liedfilter - Einstellungen NUR fuer diesen Rechner (nicht im Git-Repo, siehe .gitignore)
#
# Ueberschreibt einstellungen.toml abschnittsweise: nur die abweichenden Schluessel unter
# ihrer [Ueberschrift] eintragen. Relative Pfade gelten relativ zum Liedfilter-Ordner.
# einrichten.cmd traegt Liedordner, Liedtext-Quelle und Probebetrieb hier ein.
"""


def lokal_anlegen() -> None:
    """einstellungen.lokal.toml anlegen, falls es sie noch nicht gibt (nur der Kopf)."""
    if not LOKAL.exists():
        LOKAL.write_text(LOKAL_KOPF, encoding="utf-8", newline="\n")
        print(f"Angelegt: {LOKAL.name} (Einstellungen nur fuer diesen Rechner)")


def setze(abschnitt: str, schluessel: str, wert: str) -> None:
    """Einen Wert in einstellungen.lokal.toml setzen (wert als TOML-Literal). Gibt es den
    Schluessel dort schon, wird nur seine Zeile ersetzt (Kommentare bleiben), sonst wird er
    im Abschnitt ergaenzt bzw. der Abschnitt angehaengt. einstellungen.toml bleibt, wie sie ist."""
    lokal_anlegen()
    zeilen = LOKAL.read_text(encoding="utf-8").splitlines(keepends=True)
    if zeilen and not zeilen[-1].endswith("\n"):
        zeilen[-1] += "\n"
    neu = f"{schluessel} = {wert}\n"
    aktuell, ende_abschnitt = None, None  # ende_abschnitt: hinter der letzten Wertzeile im Abschnitt
    for i, z in enumerate(zeilen):
        s = z.strip()
        if s.startswith("[") and s.endswith("]"):
            aktuell = s.strip("[]").strip()
            if aktuell == abschnitt:
                ende_abschnitt = i + 1
        elif aktuell == abschnitt:
            if re.match(rf"{re.escape(schluessel)}\s*=", s):
                zeilen[i] = neu
                break
            if s and not s.startswith("#"):
                ende_abschnitt = i + 1
    else:
        if ende_abschnitt is not None:
            zeilen.insert(ende_abschnitt, neu)
        else:
            zeilen += ["\n", f"[{abschnitt}]\n", neu]
    sicherung = ORDNER / "einstellungen.vor-einrichtung-lokal.toml"
    if not sicherung.exists():
        shutil.copy2(LOKAL, sicherung)
    LOKAL.write_text("".join(zeilen), encoding="utf-8", newline="\n")


def toml_text(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)  # JSON-Strings sind gueltige TOML-Strings


def dokumente_ordner() -> Path:
    """Der echte Dokumente-Ordner (kann umgeleitet sein, z. B. nach OneDrive)."""
    try:
        class GUID(ctypes.Structure):
            _fields_ = [("a", ctypes.c_ulong), ("b", ctypes.c_ushort), ("c", ctypes.c_ushort),
                        ("d", ctypes.c_ubyte * 8)]
        g = GUID()
        ctypes.memmove(ctypes.byref(g), uuid.UUID("{FDD39AD0-238F-46AF-ADB4-6C85480369C7}").bytes_le, 16)
        p = ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(p)) == 0:
            pfad = Path(p.value)
            ctypes.windll.ole32.CoTaskMemFree(p)
            return pfad
    except (OSError, AttributeError):
        pass
    return Path.home() / "Documents"


def lies_text(pfad: Path) -> str:
    roh = pfad.read_bytes()
    if roh.startswith((b"\xff\xfe", b"\xfe\xff")):
        return roh.decode("utf-16")
    if roh.startswith(b"\xef\xbb\xbf"):
        return roh.decode("utf-8-sig")
    try:
        return roh.decode("utf-8")
    except UnicodeDecodeError:
        return roh.decode("cp1252")


# --- Schritte ------------------------------------------------------------

def schritt_umgebung() -> None:
    titel("1. Python und Pakete")
    s = "Umgebung"
    melde(s, "OK", f"Python {sys.version.split()[0]} ({sys.executable})")
    fehlend = []
    for modul in ("rapidfuzz", "obsws_python", "PIL", "numpy", "winrt.windows.media.ocr"):
        try:
            __import__(modul)
        except ImportError:
            fehlend.append(modul)
    if fehlend:
        melde(s, "FEHLER", "Pakete fehlen: " + ", ".join(fehlend) + " - einrichten.cmd erneut starten")
    else:
        melde(s, "OK", "alle Pakete installiert")
    if "onedrive" in str(ORDNER).lower():
        melde(s, "HINWEIS", f"Der Liedfilter liegt in einem OneDrive-Ordner ({ORDNER}). Das geht, "
              "aber OneDrive synchronisiert dann tausende Dateien aus .venv. Besser z. B. nach "
              "C:\\Liedfilter verschieben und einrichten.cmd dort neu starten.")
    if shutil.which("curl.exe") is None:
        melde(s, "HINWEIS", "curl.exe fehlt - beim Beenden von OBS blendet der Liedfilter die "
              "Liedtexte dann erst nach 60 s aus (Windows 10 ab 1803 hat curl).")


def songbeamer_ini() -> Path | None:
    kandidaten = [Path(os.environ.get("APPDATA", "")) / "SongBeamer" / "SongBeamer.ini"]
    for basis in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if basis:
            kandidaten.append(Path(basis) / "SongBeamer" / "SongBeamer.ini")
    return next((k for k in kandidaten if k.exists()), None)


def schritt_liedordner() -> Path | None:
    titel("2. SongBeamer-Liedordner")
    s = "Liedordner"
    from einstellungen import lade_einstellungen
    bisher = lade_einstellungen(TOML).bibliothek_ordner
    ordner = None
    aus_songbeamer = None  # Ordner, den SongBeamer selbst eingestellt hat
    ini = songbeamer_ini()
    if ini:
        m = re.search(r"^FolienBaseDir=(.*)$", lies_text(ini), re.M)
        if m:
            roh = m.group(1).strip()
            wert = roh.replace("%My Documents%", str(dokumente_ordner()))
            wert = os.path.expandvars(wert)
            ordner = Path(wert)
            if not ordner.is_absolute():
                ordner = ini.parent / ordner
            aus_songbeamer = ordner
            print(f"SongBeamer-Einstellung ({ini}): FolienBaseDir={roh}")
    else:
        print("SongBeamer.ini nicht gefunden.")
    while ordner is None or not ordner.is_dir():
        if ordner is not None:
            print(f"Ordner gibt es nicht: {ordner}")
        if bisher.is_dir() and frage(f"Stattdessen den eingestellten Ordner {bisher} nehmen?"):
            ordner = bisher
            break
        wert = eingabe("Pfad zum Liedordner (mit den .sng-Dateien), leer = ueberspringen: ").strip('"')
        if not wert:
            melde(s, "FEHLER", "kein Liedordner - ohne Lieder kann der Liedfilter nichts erkennen")
            offen.append("Liedordner in einstellungen.lokal.toml bei [bibliothek] ordner eintragen")
            return None
        ordner = Path(wert)
    folgt_songbeamer = aus_songbeamer is not None and ordner == aus_songbeamer
    ordner = ordner.resolve()
    anzahl = sum(1 for _ in ordner.rglob("*.sng"))
    if ordner != bisher.resolve():
        # Ordner aus SongBeamer: "auto" eintragen - dann folgt der Liedfilter, wenn SongBeamer
        # spaeter umgestellt wird. Nur ein von Hand gewaehlter Ordner wird fest eingetragen.
        setze("bibliothek", "ordner", toml_text("auto" if folgt_songbeamer else ordner.as_posix()))
        melde(s, "OK", f"{ordner} ({anzahl} Lieder) in einstellungen.lokal.toml eingetragen"
              + (" (\"auto\": wie in SongBeamer)" if folgt_songbeamer else ""))
    else:
        melde(s, "OK", f"{ordner} ({anzahl} Lieder)")
    if anzahl == 0:
        melde(s, "FEHLER", "keine .sng-Dateien im Liedordner")
    return ordner


def schritt_ocr() -> bool:
    titel("3. Texterkennung (deutsche Windows-OCR)")
    s = "OCR"
    for versuch in range(2):
        try:
            from ocr import Texterkennung
            Texterkennung()
            melde(s, "OK", "deutsche Texterkennung vorhanden")
            return True
        except Exception as fehler:
            print(f"Texterkennung nicht verfuegbar: {fehler}")
        if versuch == 0 and not PROBE and frage(
                "Deutsche Texterkennung jetzt nachinstallieren? (Windows fragt nach Administratorrechten)"):
            befehl = ("Add-WindowsCapability -Online -Name 'Language.OCR~~~de-DE~0.0.1.0'; "
                      "Write-Host 'Fertig - Fenster schliesst in 5 s'; Start-Sleep 5")
            subprocess.run(["powershell", "-NoProfile", "-Command",
                            f"Start-Process powershell -Verb RunAs -Wait -ArgumentList "
                            f"'-NoProfile','-Command',\"{befehl}\""])
            continue
        break
    melde(s, "FEHLER", "deutsche Texterkennung fehlt. Einstellungen -> Zeit und Sprache -> Sprache -> "
          "Deutsch -> Sprachoptionen -> 'Optische Zeichenerkennung' installieren, dann "
          "einrichten.cmd erneut starten.")
    offen.append("Deutsche Texterkennung installieren (siehe Bericht)")
    return False


def schritt_whitelist(ordner: Path | None) -> None:
    titel("4. Whitelist")
    s = "Whitelist"
    from einstellungen import lade_einstellungen
    e = lade_einstellungen(TOML)
    if ordner is None:
        melde(s, "HINWEIS", "uebersprungen (kein Liedordner)")
        return
    vorhanden = e.whitelist.exists()
    print("Die Whitelist enthaelt pro Lied einen Vorschlag (ja/nein/pruefen) mit Begruendung.\n"
          "Fuer neue Lieder fragt das Werkzeug Wikidata (Lebensdaten der Textdichter); die schon\n"
          "geprueften Daten liegen bei. Je nach Zahl neuer Lieder dauert das 2 bis 30 Minuten.\n"
          "Die Spalte 'erlaubt' fuellt das Werkzeug nie selbst - das entscheidet ihr.")
    if frage("Whitelist jetzt fuer die Lieder dieses Rechners aktualisieren?"):
        if vorhanden:
            sicherung = e.whitelist.with_name(f"whitelist.vor-einrichtung-{time.strftime('%Y%m%d-%H%M')}.csv")
            shutil.copy2(e.whitelist, sicherung)
            print(f"Sicherung: {sicherung.name}")
        from bibliothek import schreibe_whitelist
        while True:
            try:
                schreibe_whitelist(ordner, e.whitelist, internet=True)
                break
            except PermissionError:
                if not frage("whitelist.csv ist gesperrt (in Excel offen?). Schliessen und nochmal?"):
                    melde(s, "FEHLER", "Whitelist nicht geschrieben (Datei gesperrt)")
                    return
            except Exception as fehler:
                melde(s, "FEHLER", f"Whitelist nicht aktualisiert: {fehler}")
                return
    if not e.whitelist.exists():
        melde(s, "FEHLER", "keine whitelist.csv")
        offen.append("Whitelist anlegen: .venv\\Scripts\\python.exe bibliothek.py")
        return
    with e.whitelist.open(encoding="utf-8-sig", newline="") as f:
        zeilen = list(csv.DictReader(f, delimiter=";"))
    v = Counter(z["vorschlag"] for z in zeilen)
    erlaubt = sum(1 for z in zeilen if z["erlaubt"].strip().lower() == "ja")
    melde(s, "OK", f"{len(zeilen)} Lieder: Vorschlag {v['ja']} ja, {v['nein']} nein, {v['pruefen']} pruefen; "
          f"{erlaubt} freigegeben (Spalte erlaubt = ja)")
    if erlaubt == 0:
        melde(s, "HINWEIS", "Noch kein Lied freigegeben: Der Liedfilter laesst die Liedtexte dann immer "
              "aus. Freigeben: im Bedienfeld zweimal 'Zeigen' klicken, oder in whitelist.csv (Excel) "
              "nach vorschlag = ja filtern, pruefen und in 'erlaubt' ja eintragen.")
        offen.append("Lieder freigeben (whitelist.csv, Spalte erlaubt, oder Bedienfeld)")


def obs_konfig() -> tuple[Path, dict]:
    pfad = Path(os.environ.get("APPDATA", "")) / "obs-studio/plugin_config/obs-websocket/config.json"
    from obs_anbindung import _obs_websocket_konfiguration  # liest auch global.ini (OBS 30.x)
    return pfad, _obs_websocket_konfiguration()


def schritt_obs():
    titel("5. OBS und Liedtext-Quelle")
    s = "OBS"
    if not (Path(os.environ.get("APPDATA", "")) / "obs-studio").exists():
        melde(s, "FEHLER", "OBS Studio ist fuer diesen Windows-Benutzer nicht eingerichtet")
        offen.append("OBS installieren bzw. einmal starten, dann einrichten.cmd erneut")
        return None
    import obsws_python as obsws
    import logging
    logging.getLogger("obsws_python").setLevel(logging.CRITICAL)
    while True:
        _, konf = obs_konfig()
        if not konf.get("server_enabled"):
            print("Der WebSocket-Server von OBS ist aus. In OBS: Werkzeuge -> WebSocket-Servereinstellungen\n"
                  "-> 'WebSocket-Server aktivieren' anhaken -> OK. (Port und Passwort liest der\n"
                  "Liedfilter selbst; nichts abschreiben.)")
            if eingabe("Erledigt? Enter = weiter pruefen, s = ueberspringen: ").lower() == "s":
                melde(s, "FEHLER", "WebSocket-Server in OBS nicht aktiviert")
                offen.append("OBS: Werkzeuge -> WebSocket-Servereinstellungen -> aktivieren")
                return None
            continue
        try:
            passwort = konf.get("server_password", "") if konf.get("auth_required") else ""
            client = obsws.ReqClient(host="localhost", port=int(konf.get("server_port", 4455)),
                                     password=passwort, timeout=3)
            break
        except Exception as fehler:
            print(f"OBS nicht erreichbar ({type(fehler).__name__}). Ist OBS gestartet?")
            if eingabe("OBS starten, dann Enter = nochmal, s = ueberspringen: ").lower() == "s":
                melde(s, "FEHLER", "keine Verbindung zu OBS")
                offen.append("OBS starten und einrichten.cmd erneut ausfuehren (Quelle und Test fehlen)")
                return None
    anfrage = lambda typ, daten=None: client.send(typ, daten, raw=True) or {}
    ver = anfrage("GetVersion")
    melde(s, "OK", f"verbunden mit OBS {ver.get('obsVersion')} (WebSocket {ver.get('obsWebSocketVersion')})")

    # Wo kommt welche Quelle vor (auch in Gruppen)?
    vorkommen: dict[str, list[str]] = {}
    for szene in anfrage("GetSceneList")["scenes"]:
        name = szene["sceneName"]
        for el in anfrage("GetSceneItemList", {"sceneName": name})["sceneItems"]:
            vorkommen.setdefault(el["sourceName"], []).append(name)
            if el.get("isGroup"):
                for gel in anfrage("GetGroupSceneItemList", {"sceneName": el["sourceName"]})["sceneItems"]:
                    vorkommen.setdefault(gel["sourceName"], []).append(name)
    quellen = [(q["inputName"], q.get("inputKind", "")) for q in anfrage("GetInputList")["inputs"]]
    from einstellungen import lade_einstellungen
    eingestellt = lade_einstellungen(TOML).quelle
    namen = [n for n, _ in quellen]
    if eingestellt in namen:
        vorschlag = namen.index(eingestellt)
    else:
        vorschlag = next((i for i, (n, k) in enumerate(quellen)
                          if re.search(r"lied|song|text|beamer", n, re.I) or "ndi" in k.lower()), None)
    print("\nQuellen in OBS:")
    for i, (n, k) in enumerate(quellen, 1):
        szenen = sorted(set(vorkommen.get(n, [])))
        markierung = "  <- Vorschlag" if vorschlag == i - 1 else ""
        print(f"  {i:2}. {n}  ({k}; Szenen: {', '.join(szenen) or 'keine'}){markierung}")
    if not quellen:
        melde(s, "FEHLER", "OBS hat keine Quellen")
        return None
    while True:
        a = eingabe("Welche Quelle zeigt die Liedtexte von SongBeamer? Nummer"
                    + (" (Enter = Vorschlag)" if vorschlag is not None else "") + ": ")
        if not a and vorschlag is not None:
            wahl = vorschlag
            break
        if a.isdigit() and 1 <= int(a) <= len(quellen):
            wahl = int(a) - 1
            break
    quelle = quellen[wahl][0]
    if quelle != eingestellt:
        setze("obs", "quelle", toml_text(quelle))
        melde(s, "OK", f"Liedtext-Quelle '{quelle}' in einstellungen.lokal.toml eingetragen")
    else:
        melde(s, "OK", f"Liedtext-Quelle '{quelle}'")
    szenen = sorted(set(vorkommen.get(quelle, [])))
    if not szenen:
        melde(s, "FEHLER", f"'{quelle}' kommt in keiner Szene vor - der Liedfilter haette nichts zu schalten")
    else:
        melde(s, "OK", f"wird geschaltet in: {', '.join(szenen)}")
        print("Hinweis: Beim ersten Start legt der Liedfilter in diesen Szenen eine 'Lesekopie' der\n"
              "Quelle weit ausserhalb des Bildes an (gesperrt, im Stream unsichtbar). Nicht loeschen.")
    return anfrage, quelle


def schritt_test(obs, ocr_da: bool) -> None:
    titel("6. Erkennung testen")
    s = "Test"
    if obs is None or not ocr_da:
        melde(s, "HINWEIS", "uebersprungen (OBS oder Texterkennung fehlt)")
        return
    anfrage, quelle = obs
    import base64
    import io
    from PIL import Image
    from abgleich import Abgleich
    from bibliothek import lade_bibliothek
    from einstellungen import lade_einstellungen
    from ocr import LESARTEN, Texterkennung
    e = lade_einstellungen(TOML)
    print("Lade die Liedbibliothek ...")
    bib = lade_bibliothek(e.bibliothek_ordner, e.whitelist)
    abgleich = Abgleich.aus_einstellungen(bib, e)
    ocr = Texterkennung()
    erkannt = 0
    for runde in range(1, 6):
        a = eingabe("\nIn SongBeamer eine Liedfolie (mit Text) zeigen, dann Enter "
                    "(s = Test beenden): ").lower()
        if a == "s":
            break
        try:
            antwort = anfrage("GetSourceScreenshot", {"sourceName": quelle, "imageFormat": "jpg",
                                                      "imageWidth": e.bild_breite,
                                                      "imageCompressionQuality": 85})
            bild = Image.open(io.BytesIO(base64.b64decode(antwort["imageData"].split(",", 1)[1]))).convert("RGB")
        except Exception as fehler:
            print(f"Kein Bild von '{quelle}' ({fehler}). Sendet SongBeamer gerade an diese Quelle?")
            continue
        bild.save(ORDNER / "einrichtung_testbild.jpg")
        bestes = None
        for lesart in LESARTEN:
            text = ocr.erkenne(bild, lesart)
            ent = abgleich.klassifiziere(text)
            treffer = [t for t in (ent.bester_erlaubt, ent.bester_andere) if t]
            t = max(treffer, key=lambda t: t.wert) if treffer else None
            if t and (bestes is None or t.wert > bestes[1].wert):
                bestes = (lesart, t, text)
            if t and t.wert >= e.mindest_aehnlichkeit:
                break
        if max(bild.convert("L").getextrema()) < 30:
            print(f"Das Bild von '{quelle}' ist schwarz. Zeigt SongBeamer gerade eine Folie, und ist\n"
                  "SongBeamer an diese Quelle angeschlossen (NDI bzw. das richtige Fenster)?")
            continue
        if bestes is None:
            print("Kein Liedtext erkannt. Ist die Folie leer/schwarz oder die falsche Quelle gewaehlt?\n"
                  "(Bild gespeichert: einrichtung_testbild.jpg)")
            continue
        lesart, t, text = bestes
        lied = bib.lieder[t.lied]
        zeile = " ".join(text.split())[:90]
        sicher = t.wert >= e.mindest_aehnlichkeit
        freigabe = "freigegeben" if bib.erlaubt[t.lied] else "NICHT freigegeben"
        print(f"Gelesen ({lesart}): {zeile}")
        print(f"Lied: {lied.titel}  ({lied.datei.name}), Folie {abgleich.folie_nr[t.folie] + 1}, "
              f"Aehnlichkeit {t.wert:.0f} {'- sicher' if sicher else '- zu unsicher'}")
        print(f"Whitelist: {freigabe}, Vorschlag {bib.vorschlag[t.lied] or '-'}")
        if sicher:
            erkannt += 1
            melde(s, "OK", f"Folie erkannt: {lied.titel} ({t.wert:.0f} %, {freigabe})")
        if not frage("Noch eine Folie testen?", standard=False):
            break
    if erkannt == 0:
        melde(s, "HINWEIS", "keine Folie sicher erkannt - Bild in einrichtung_testbild.jpg ansehen")
        offen.append("Erkennung pruefen: Liedfolie zeigen und einrichten.cmd erneut (Schritt 6)")


def schritt_skript() -> None:
    titel("7. OBS-Skript (startet den Liedfilter mit OBS)")
    s = "OBS-Skript"
    if not (ORDNER / ".venv" / "Scripts" / "pythonw.exe").exists():
        melde(s, "FEHLER", ".venv\\Scripts\\pythonw.exe fehlt - einrichten.cmd erneut starten")
    unser = str(LUA).lower().replace("/", "\\")
    gefunden, fremd = False, []
    for datei in (Path(os.environ.get("APPDATA", "")) / "obs-studio/basic/scenes").glob("*.json"):
        try:
            module = json.loads(datei.read_text(encoding="utf-8")).get("modules", {})
        except (OSError, ValueError):
            continue
        for eintrag in module.get("scripts-tool", []):
            pfad = str(eintrag.get("path", "")).lower().replace("/", "\\")
            if pfad == unser:
                gefunden = True
            elif pfad.endswith("liedfilter_obs.lua"):
                fremd.append(eintrag.get("path"))
    for f in fremd:
        melde(s, "HINWEIS", f"OBS laedt noch ein altes Liedfilter-Skript: {f} - in OBS unter Werkzeuge -> "
              "Skripte entfernen ('-'), sonst laufen zwei Fassungen.")
    if gefunden:
        melde(s, "OK", "liedfilter_obs.lua ist in OBS geladen")
    else:
        print(f"In OBS: Werkzeuge -> Skripte -> '+' -> diese Datei waehlen:\n  {LUA}")
        if not PROBE:
            try:
                subprocess.run("clip", input=("\ufeff" + str(LUA)).encode("utf-16-le"), check=True)
                print("(Der Pfad liegt in der Zwischenablage: im Dateidialog mit Strg+V einfuegen.)")
            except (OSError, subprocess.SubprocessError):
                pass
        melde(s, "HINWEIS", "Skript noch nicht in OBS geladen (OBS speichert das erst beim Beenden - "
              "wer es gerade geladen hat, kann das ignorieren)")
        offen.append(f"OBS: Werkzeuge -> Skripte -> + -> {LUA}")
    # Dock: traegt sich nach dem Beenden von OBS selbst ein; wenn OBS gerade zu ist, gleich jetzt
    if not PROBE:
        from obs_dock import dock_eintragen, obs_laeuft
        if not obs_laeuft():
            try:
                was = dock_eintragen()
                melde(s, "OK", was or "Bedienfeld-Dock ist eingetragen")
            except OSError as fehler:
                melde(s, "HINWEIS", f"Dock nicht eingetragen ({fehler}) - passiert beim naechsten OBS-Ende")
        else:
            print("Das Bedienfeld 'Liedfilter' traegt sich beim Beenden von OBS selbst als Dock ein\n"
                  "und erscheint ab dem naechsten Start (Ansicht -> Docks -> Liedfilter).")
    try:
        with socket.create_connection(("127.0.0.1", 8765), timeout=1):
            melde(s, "HINWEIS", "Port 8765 ist belegt - laeuft schon ein Liedfilter? Es laeuft immer nur einer.")
    except OSError:
        pass


def schritt_betrieb() -> None:
    titel("8. Betriebsart")
    s = "Betrieb"
    print("Probebetrieb: Der Liedfilter schaltet nichts, schreibt aber in liedfilter.log, was er\n"
          "getan haette. Gut fuer die ersten Gottesdienste.")
    probe = frage("Probebetrieb einschalten?", standard=True)
    setze("betrieb", "nur_protokollieren", "true" if probe else "false")
    melde(s, "OK", "Probebetrieb (nur protokollieren)" if probe else "scharf: blendet wirklich aus")
    if probe:
        offen.append("Nach den ersten Gottesdiensten liedfilter.log ansehen, dann in "
                     "einstellungen.lokal.toml nur_protokollieren = false")


def schritt_onedrive() -> None:
    titel("9. OneDrive der Kirche (nur nachsehen)")
    s = "OneDrive"
    try:
        import winreg
    except ImportError:
        return
    konten = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\OneDrive\Accounts") as k:
            i = 0
            while True:
                try:
                    name = winreg.EnumKey(k, i)
                except OSError:
                    break
                i += 1
                with winreg.OpenKey(k, name) as konto:
                    def wert(n):
                        try:
                            return winreg.QueryValueEx(konto, n)[0]
                        except OSError:
                            return ""
                    if wert("UserFolder") or wert("DisplayName"):
                        konten.append((name, wert("DisplayName"), wert("UserFolder")))
    except OSError:
        pass
    laeuft = "onedrive.exe" in subprocess.run(["tasklist", "/FI", "IMAGENAME eq OneDrive.exe", "/NH"],
                                              capture_output=True, text=True).stdout.lower()
    melde(s, "OK" if laeuft else "HINWEIS", "OneDrive laeuft" if laeuft else
          "OneDrive laeuft NICHT - deshalb fehlt das Symbol unten rechts und nichts synchronisiert")
    for name, anzeige, ordner in konten:
        art = "privat" if name == "Personal" else "Organisation"
        da = ordner and Path(ordner).exists()
        juengste = ""
        if da:
            try:
                zeiten = [p.stat().st_mtime for p in Path(ordner).iterdir()]
                if zeiten:
                    juengste = ", zuletzt geaendert " + time.strftime("%d.%m.%Y", time.localtime(max(zeiten)))
            except OSError:
                pass
        melde(s, "OK" if da else "HINWEIS",
              f"Konto {name} ({art}): {anzeige or '-'} -> {ordner or 'kein Ordner'}"
              f"{'' if da else ' (Ordner fehlt)'}{juengste}")
    if not any(n != "Personal" for n, _, _ in konten):
        melde(s, "HINWEIS", "kein Organisations-Konto (Kirche) in OneDrive angemeldet")
    if not laeuft and not PROBE and frage("OneDrive jetzt starten?"):
        for exe in (Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft/OneDrive/OneDrive.exe",
                    Path(os.environ.get("ProgramFiles", "")) / "Microsoft OneDrive/OneDrive.exe"):
            if exe.exists():
                subprocess.Popen([str(exe)])
                print("Gestartet. Nach einer Minute unten rechts beim Wolken-Symbol nachsehen.")
                break
    print("Wenn es weiter nicht synchronisiert: Schritte in KIRCHENRECHNER_TODO.md, Abschnitt 2\n"
          "(erst sichern, dann onedrive.exe /reset, erst zuletzt neu verbinden).")


def streamdeck_ordner() -> Path | None:
    """Ordner der Stream-Deck-Software (Elgato) fuer diesen Benutzer, falls installiert."""
    daten = Path(os.environ.get("APPDATA", "")) / "Elgato" / "StreamDeck"
    programm = [Path(b) / "Elgato" / "StreamDeck" / "StreamDeck.exe"
                for b in (os.environ.get("ProgramFiles"), os.environ.get("ProgramW6432")) if b]
    if daten.is_dir() or any(p.exists() for p in programm):
        return daten
    return None


def schritt_streamdeck() -> None:
    titel("10. Stream-Deck-Plugin (freiwillig)")
    s = "Stream Deck"
    daten = streamdeck_ordner()
    if daten is None:
        melde(s, "HINWEIS", "Stream-Deck-Software nicht installiert - Plugin uebersprungen")
        return
    bauen = ORDNER / "streamdeck" / "paket_bauen.py"
    paket = ORDNER / "streamdeck" / "de.liedfilter.streamDeckPlugin"
    if not bauen.exists():
        melde(s, "HINWEIS", "streamdeck\\paket_bauen.py fehlt - Plugin uebersprungen")
        return
    installiert = (daten / "Plugins" / "de.liedfilter.sdPlugin").is_dir()
    print("Das Plugin bringt die Tasten 'Weiter', 'Zurueck' und 'Punkt ueberspringen' (wie im\n"
          "Ablauf-Dock) aufs Stream Deck. Bauen legt nur Dateien im Ordner streamdeck an;\n"
          "installieren tut ihr selbst per Doppelklick auf das fertige Paket.")
    if installiert:
        print("Das Plugin ist schon installiert. Neu bauen lohnt sich nach einem git pull, wenn\n"
              "sich im Ordner streamdeck etwas geaendert hat.")
    if not frage("Stream-Deck-Plugin jetzt bauen?", standard=not installiert):
        melde(s, "OK" if installiert else "HINWEIS",
              "Plugin installiert" if installiert else "Plugin nicht gebaut")
        return
    erg = subprocess.run([sys.executable, str(bauen)], cwd=ORDNER, capture_output=True, text=True)
    if erg.returncode != 0 or not paket.exists():
        melde(s, "FEHLER", "Plugin nicht gebaut: " + (erg.stderr.strip().splitlines() or ["?"])[-1])
        return
    melde(s, "OK", f"Plugin gebaut: {paket}")
    print("Zum Installieren doppelt auf diese Datei klicken (die Stream-Deck-Software fragt nach):\n"
          f"  {paket}")
    offen.append(f"Stream Deck: Doppelklick auf {paket}, dann die Liedfilter-Tasten aufs Deck ziehen")


def startup_ordner() -> Path:
    return Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs/Startup"


def schritt_autostart() -> None:
    titel("11. Autostart von SongBeamer (nur nachsehen)")
    s = "Autostart"
    print("SongBeamer meldet dem Liedfilter nur, was er zeigt, wenn der Liedfilter schon mithoert.\n"
          "Deshalb startet der Autostart besser songbeamer_starten.py statt SongBeamer selbst: Es\n"
          "wartet auf den Liedfilter (OBS) und startet dann SongBeamer.")
    lnk = startup_ordner() / "SongBeamer.lnk"
    try:
        roh = lnk.read_bytes()
    except OSError:
        roh = None
    if roh is not None and ("songbeamer_starten".encode("utf-16-le") in roh or b"songbeamer_starten" in roh):
        melde(s, "OK", "Autostart startet SongBeamer ueber songbeamer_starten.py")
        return
    befehl = f'powershell -ExecutionPolicy Bypass -File "{ORDNER / "autostart_umstellen.ps1"}"'
    melde(s, "HINWEIS", ("Im Autostart steht SongBeamer selbst" if roh is not None else
                         "Kein SongBeamer im Autostart") + " - freiwillig umstellen mit: " + befehl)
    if str(ORDNER).lower() != r"c:\liedfilter":
        melde(s, "HINWEIS", "autostart_umstellen.ps1 erwartet den Liedfilter in C:\\Liedfilter - "
              "vorher die Pfade darin anpassen")
    offen.append(f"Freiwillig: Autostart umstellen ({befehl}); rueckgaengig mit -Zurueck")


def bericht_schreiben() -> None:
    zeilen = [f"Liedfilter-Einrichtung {time.strftime('%d.%m.%Y %H:%M')} auf {os.environ.get('COMPUTERNAME', '?')}",
              f"Ordner: {ORDNER}", ""]
    for schritt, status, text in ergebnisse:
        zeilen.append(f"{status:8} {schritt:11} {text}")
    zeilen += ["", "Noch zu tun:"] + [f"  - {o}" for o in offen] if offen else ["", "Nichts mehr offen."]
    BERICHT.write_text("\n".join(zeilen) + "\n", encoding="utf-8")


def main() -> None:
    print("Liedfilter - Einrichtung" + ("  (PROBE: nichts ausserhalb dieses Ordners)" if PROBE else ""))
    print(f"Ordner: {ORDNER}")
    print(f"Einstellungen dieses Rechners: {LOKAL.name} (nicht im Git-Repo)")
    lokal_anlegen()
    schritt_umgebung()
    ordner = schritt_liedordner()
    ocr_da = schritt_ocr()
    schritt_whitelist(ordner)
    obs = schritt_obs()
    schritt_test(obs, ocr_da)
    schritt_skript()
    schritt_betrieb()
    schritt_onedrive()
    schritt_streamdeck()
    schritt_autostart()
    bericht_schreiben()
    titel("Fertig")
    fehler = sum(1 for _, st, _ in ergebnisse if st == "FEHLER")
    print(f"{len(ergebnisse)} Pruefungen, {fehler} Fehler. Bericht: {BERICHT}")
    if offen:
        print("Noch zu tun:")
        for o in offen:
            print(f"  - {o}")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EingabeEnde):
        print("\nAbgebrochen.")
        offen.append("Einrichtung wurde abgebrochen - einrichten.cmd erneut starten")
        bericht_schreiben()
