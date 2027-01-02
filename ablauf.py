"""Ablaufplan fuer den Gottesdienst - zweites OBS-Dock "Ablauf".

Eingabe: eine .docx- (oder .txt-)Datei im Ablauf-Ordner. Die erste nicht leere
Zeile ist die Ueberschrift (darin Datum und Uhrzeit, z. B. "4. Advent, 21.12.2026,
10:00 Uhr"), danach steht ein Ablaufpunkt pro Zeile.

Jeder Punkt gehoert zu einer Kategorie (Stichwortliste, im Dock aenderbar) und kann
eine Kamera haben (= OBS-Szene; ohne eigene Wahl gilt die Standardkamera der
Kategorie). Wird ein Punkt "jetzt", schaltet das Dock seine Kamera sofort live.

Weiterschalten:
  - "Weiter" (Knopf im Dock oder OBS-Hotkey, z. B. vom Stream Deck): der laufende Punkt
    ist erledigt, der naechste OFFENE Punkt kommt dran. "Zurueck" geht im Lied eine Folie zurueck, sonst einen Punkt.
  - Abhaken markiert nur als erledigt (auch Punkte weiter unten, wenn die Reihenfolge
    spontan geaendert wird). Nur das Abhaken des laufenden Punkts schaltet weiter.
  - Einen beliebigen Punkt auf "jetzt" setzen.
  - automatisch: erkennt der Liedfilter ein Lied, das im Ablauf weiter unten steht,
    springt der Ablauf dorthin. Nie vor der Startzeit und nur mit Automatik an.
    Das schuetzt davor, dass das Durchklicken vor dem Gottesdienst schaltet.

Die Startzeit wird in den Text der Szene "Anfang" uebernommen ("Um 10:00 geht es los").

Faeden: Das Dock (HTTP-Faden) aendert nur den Zustand unter self.lock. OBS wird
ausschliesslich aus dem Hauptfaden angesprochen (obs_ausfuehren).

Hotkeys: liedfilter_obs.lua meldet in OBS "Ablauf: Weiter" und "Ablauf: Zurueck" an
und haengt bei Tastendruck eine Zeile "weiter <Zeit>" an ablauf_befehl.txt an (kein
Programmstart, also kein Fenster, das SongBeamer den Fokus nehmen koennte). Der
Hauptfaden liest die Datei bei jedem Durchlauf (hotkeys_pruefen).
"""

from __future__ import annotations

import datetime
import json
import logging
import os
import re
import threading
import time
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from rapidfuzz import fuzz, process

from abgleich import normalisiere
from songbeamer import ENDUNGEN, typ_von

# Bilder/Praesentationen/Videos, die zu einem Ablaufpunkt gehoeren ("Medien")
_PLUGIN_ORDNER = Path(__file__).resolve().parent
# MIDI spielt der Tonspieler (MCI mpegvideo) nicht: im Ablauf nicht anbieten
MEDIEN_ENDUNGEN = ENDUNGEN["bild"] | ENDUNGEN["praesentation"] | ENDUNGEN["video"] | (ENDUNGEN["audio"] - {".mid", ".midi"})
MEDIEN_WORT_RE = re.compile(r"\b(bild|bilder|foto|fotos|powerpoint|ppt|pr(ä|ae)sentation|video|film|clip)\b", re.I)
MEDIEN_FUELLWOERTER = {"eine", "einer", "einem", "einen", "dazu", "ueber", "über", "nach", "von", "mit", "und",
                       "der", "die", "das", "dem", "den", "zum", "zur", "fuer", "für", "auf", "beamer", "zeigen",
                       "anschliessend", "danach", "dann", "kurze", "kurzes", "kurzer"}
# Liturgie-Punkt mit ausdruecklichem Psalm oder Liednummer: SongBeamer zeigt ihn als .sng
PSALM_ODER_NUMMER_RE = re.compile(r"\bpsalm|\b(eg|gl|fl|fuel|feiern\s*&?\s*loben)\s*\d", re.I)
# Gemeinsamer Ordner im Ablauf-Ordner (OneDrive): Plaene je Ablauf, Kategorien, Lied-Statistik
GEMEINSAM_NAME = "Regie-Plugin"
INDEX_ALTER_TAGE = 1  # Lied-Statistik von selbst neu aufbauen, wenn aelter (Dock und Starter, beim Start)
INDEX_SCHRUMPFEN_TAGE = 30  # erst dann darf eine Statistik mit weniger Plaenen die alte ersetzen
DATUM_DATEI_RE = re.compile(r"^\d{6}.*\.docx$", re.I)  # 261220.docx, 261220PoCo.docx (nicht ~$...)
MEDIEN_ORDNER_AUSLASSEN ={"hintergrund"}  # SongBeamer-Hintergruende sind keine Medien zum Zeigen

log = logging.getLogger("liedfilter")

KATEGORIEN = [("lied", "Lied/Instrumental"), ("liturgie", "Liturgie"), ("pult", "Pult"),
              ("predigt", "Predigt"), ("abendmahl", "Abendmahl"), ("sonstiges", "Sonstiges")]
# "Sonstiges" hat keine Stichworte: nur von Hand waehlbar (Unerkanntes bleibt "Kategorie?")
KATEGORIE_NAMEN = dict(KATEGORIEN)
# Im Dock bearbeitbar (kategorien.json): umbenennen, Stichworte, neue Kategorien, loeschen.
# Diese beiden haben eigene Logik und lassen sich nicht loeschen (nur umbenennen).
KATEGORIEN_FEST = ("lied", "sonstiges")
# Farben fuer neue Kategorien (die festen haben ihre Farbe im Dock)
KATEGORIE_FARBEN = ["#17a2b8", "#e67e22", "#c0392b", "#16a085", "#8e44ad", "#d35400", "#2980b9", "#7f8c8d"]
# Mikros: zusaetzlich fest "Film" - gilt, solange ein Video laeuft (z. B. PC-Ton an, Kanzel aus)
MIKRO_KATEGORIEN = KATEGORIEN + [("film", "Film (Video läuft)")]

# Reihenfolge der Pruefung: zuerst Lied (sonst wird "Predigtlied" zur Predigt),
# dann die spezielleren Kategorien, Liturgie zuletzt. Teilwort-Treffer, damit auch
# Zusammensetzungen passen ("Schriftlesung", "Eingangsgebet"); ein "=" vorn heisst:
# nur als ganzes Wort (kurze Woerter wie "amen" stecken sonst in "Sakrament").
STICHWORTE = {
    "lied": ["lied", "orgel", "vorspiel", "nachspiel", "zwischenspiel", "musik", "instrumental",
             "chor", "=band", "posaune", "choral", "kanon", "lobpreis", "worship", "=song", "=solo",
             "praeludium", "postludium", "gesang"],
    # Nur die Austeilung ist "Abendmahl" (eigene Szene, Mikros); alle anderen Teile des Abendmahls
    # sind Liturgie (Nutzer, 21.12.2026)
    "abendmahl": ["austeilung", "kommunion"],
    "predigt": ["predigt", "ansprache", "impuls", "auslegung", "andacht"],
    "pult": ["lesung", "evangelium", "epistel", "altes testament", "abkuendigung", "mitteilung",
             "bekanntmachung", "ansage", "information", "fuerbitte", "kollekte", "begruessung", "bibeltext"],
    "liturgie": ["votum", "gruss", "psalm", "kyrie", "gloria", "glaubensbekenntnis", "credo",
                 "vaterunser", "vater unser", "segen", "gebet", "suendenbekenntnis", "gnadenzusage",
                 "halleluja", "sendung", "stille", "glocke", "=amen", "taufe", "einzug", "auszug",
                 "abendmahl", "einsetzungsworte", "sanctus", "agnus dei", "brotbrechen", "friedensgruss",
                 "praefation"],
}
# kategorien.json bis Version 1 hatte diese Stichworte bei "abendmahl": einmalig zu "liturgie"
ABENDMAHL_ZU_LITURGIE = ["abendmahl", "einsetzungsworte", "sanctus", "agnus dei", "brotbrechen",
                         "friedensgruss", "praefation"]
KATEGORIEN_VERSION = 2

# Uhrzeit ("10:00", "9.30"), aber kein Teil eines Datums ("14.12.2026")
ZEIT_RE = re.compile(r"(?<![\d.:])(\d{1,2})[:.](\d{2})(?![\d.:])")
UHR_RE = re.compile(r"(?<![\d.:])(\d{1,2})\s*Uhr", re.IGNORECASE)
DATUM_RE = re.compile(r"(?<!\d)(\d{1,2})\.\s?(\d{1,2})\.\s?(\d{4}|\d{2})(?!\d)")
# Liedbuch-Angabe im normalisierten Text: "eg 13", "fj2 65", "eg13"
BUCH_RE = re.compile(r"\b([a-z]{1,5}\d?)\s?(\d{1,4})\b")
KAMERA_STANDARD = ""
LISTE_PREFIX = "liste:"  # im Laden-Menue: gemerkte Liste, deren Ablauf-Datei es nicht mehr gibt   # Punkt nutzt die Standardkamera seiner Kategorie
KAMERA_KEINE = "-"     # Punkt schaltet keine Kamera
def _anzeige(name: str) -> str:
    """Dateiname fuer die Anzeige (SongBeamer-Zeichensalat wie "T³r" -> "Tür")."""
    try:
        import sbplan
        return sbplan.anzeige(name)
    except Exception:
        return name


PRUEF_ABSTAND_S = 20  # so oft wird der SongBeamer-Ablaufplan neu geprueft
KAMERA_FRIST_S = 5     # aeltere Umschaltwuensche (OBS war weg) verfallen
VORSCHAU_NACH_S = 2.0  # Vorschau erst nach der Ueberblendung setzen (OBS tauscht sonst evtl. zurueck)
GODI_VORLAUF_MIN = 10  # „Nur Godi“: Kanaele, die ab so vielen Minuten vor Beginn an waren, gehoeren dazu
KI_NACHHOLEN_S = 20  # nach dem Start erst OBS und Liedbibliothek, dann die KI
NAH_PRUEFEN_S = 20   # so oft wird geschaut, ob eine Kamera mit Nahaufnahme verstellt wurde
NAH_SPERRE_VOR_MIN = 5  # ab so vielen Minuten vor Beginn aendert sich an den Nahaufnahmen nichts mehr von selbst
NAH_VORLAGEN = "nah_vorlagen"  # Ordner neben dem Stand: Kamerabilder je Nahaufnahme (beim Einstellen gemerkt)
NAH_MAX_VORLAGEN = 6  # so viele bestaetigte Kamerabilder je Nahaufnahme (nie selbst nachgefuehrte: kein Moving Target)
NAH_EINIG = 0.012     # so weit duerfen die Ergebnisse der Vergleichsbilder auseinander liegen (Anteil Bildbreite)
DATEI_PRUEFEN_S = 5  # so oft wird nachgesehen, ob die geladene Ablauf-Datei geaendert wurde
DATEI_RUHE_S = 2     # so lange muss sie danach in Ruhe sein (Word und OneDrive schreiben in Schritten)
KI_TEXT_WORTE = 14  # laengere Zeilen unter einem Punkt legt das Plugin der KI nicht vor (sicher Text)
HEUTE_PRUEFEN_S = 60  # so oft wird nachgesehen, ob der heutige Ablauf von selbst geladen werden kann
HEUTE_ALTER_TAGE = 120  # aeltere Ablauf-Dateien werden dafuer nicht geoeffnet
GOTTESDIENST_DAUER_H = 6  # so lange nach der Startzeit gilt der Tag des Ablaufs noch als "heute" (ueber Mitternacht)
HOTKEY_FRIST_S = 5     # aeltere Tastendruecke (Liedfilter war nicht verbunden) verfallen


def _erkenn_reihenfolge(stichworte: dict[str, list[str]]) -> list[str]:
    """Lied zuerst (sonst wird "Predigtlied" zur Predigt), dann eigene Kategorien (meist
    speziell), dann die festen in ihrer bewaehrten Reihenfolge, Liturgie zuletzt."""
    fest = ["abendmahl", "predigt", "pult", "liturgie"]
    return (["lied"] + [k for k in stichworte if k != "lied" and k not in fest]
            + [k for k in fest if k in stichworte])


def kategorie_erkennen(text: str, stichworte: dict[str, list[str]] = STICHWORTE) -> str:
    """Kategorie ueber Stichworte. Was in Klammern steht, zaehlt erst, wenn der Rest nichts
    ergibt: "Abkuendigungen (Danke Orgel, Technik)" ist keine Instrumentalmusik."""
    ohne = re.sub(r"\([^)]*\)?", " ", text)
    if ohne.strip() and ohne != text:
        kat = _kategorie(normalisiere(ohne), stichworte)
        if kat:
            return kat
    return _kategorie(normalisiere(text), stichworte)


def _kategorie(norm: str, stichworte: dict[str, list[str]]) -> str:
    # "!vorspiel" geht vor allen anderen (Nutzer, 02.01.2027: "Choralvorspiel" ist Instrumental, nicht Lied) -
    # ausser davor steht ein Lied: "Lied 36 mit Orgelvorspiel" bleibt ein Lied
    for kat, worte in stichworte.items():
        for wort in worte:
            n = norm.find(normalisiere(wort[1:])) if wort.startswith("!") and normalisiere(wort[1:]) else -1
            if n >= 0 and not re.search(r"lied(er)?\b", norm[:n]):
                return kat
    for kat in _erkenn_reihenfolge(stichworte):
        for wort in stichworte.get(kat, []):
            if wort.startswith("="):
                if re.search(rf"\b{re.escape(normalisiere(wort[1:]))}\b", norm):
                    return kat
            elif normalisiere(wort) in norm:
                return kat
    return ""


def startzeit_finden(zeilen: list[str]) -> str | None:
    """Erste Uhrzeit in Ueberschrift oder Text, als "HH:MM"."""
    for z in zeilen:
        m = ZEIT_RE.search(z)
        if m and int(m.group(1)) < 24 and int(m.group(2)) < 60:
            return f"{int(m.group(1)):02d}:{m.group(2)}"
        m = UHR_RE.search(z)
        if m and int(m.group(1)) < 24:
            return f"{int(m.group(1)):02d}:00"
    return None


def datum_finden(zeilen: list[str]) -> str | None:
    for z in zeilen:
        m = DATUM_RE.search(z)
        if m:
            jahr = int(m.group(3))
            jahr += 2000 if jahr < 100 else 0
            try:
                return datetime.date(jahr, int(m.group(2)), int(m.group(1))).isoformat()
            except ValueError:
                continue
    return None


def _datei_stand(zeilen: list[str], texte: dict[int, list[str]]) -> dict:
    return {"zeilen": list(zeilen), "texte": {str(k): list(v) for k, v in texte.items() if v}}


def _laengste_folge(werte: list[int]) -> list[int]:
    """Laengste aufsteigende Teilfolge: diese Zeilen stehen noch in der alten Reihenfolge."""
    beste: list[list[int]] = []
    for w in werte:
        davor = max((f for f in beste if f[-1] < w), key=len, default=[])
        beste.append(davor + [w])
    return max(beste, key=len, default=[])


def _ki_schluessel(*teile: str) -> str:
    """Schluessel in ki_cache.json. "2": seit 02.01.2027 gilt eine Zeile fuer die KI im Zweifel als Punkt."""
    return "2|" + "|".join(normalisiere(t) for t in teile)


def lese_zeilen(pfad: Path) -> list[str]:
    """Nicht leere Zeilen einer .docx- oder .txt-Datei. In Word zaehlt auch ein
    weicher Zeilenumbruch (Umschalt+Enter) als neue Zeile."""
    if pfad.suffix.lower() == ".docx":
        w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        import ordnen
        with zipfile.ZipFile(ordnen.datei_oeffnen(pfad)) as z:  # auch wenn sie in Word offen ist
            wurzel = ElementTree.fromstring(z.read("word/document.xml"))
        zeilen: list[str] = []
        for absatz in wurzel.iter(w + "p"):
            teile = [""]
            for el in absatz.iter():
                if el.tag == w + "t":
                    teile[-1] += el.text or ""
                elif el.tag == w + "tab":
                    teile[-1] += " "
                elif el.tag in (w + "br", w + "cr"):
                    teile.append("")
            zeilen += teile
    else:
        import ordnen
        roh = ordnen.datei_bytes(pfad)
        try:
            text = roh.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = roh.decode("cp1252")
        zeilen = text.splitlines()
    return [" ".join(z.split()) for z in zeilen if z.strip()]


def _mikro_listen(z) -> dict | None:
    """Eigene Mikro-Listen eines Punkts aus einer Datei lesen (None = Standard der Kategorie)."""
    if not isinstance(z, dict):
        return None
    def listen(d: dict) -> dict:
        return {s: [n for n in d.get(s) or [] if isinstance(n, str)] for s in ("an", "aus")}
    e = listen(z)
    if isinstance(z.get("basis"), dict):  # Standard der Kategorie beim Aendern, siehe Mikros.zuordnung
        e["basis"] = listen(z["basis"])
    return e


def _dfm_wert(text: str) -> list[str]:
    """Text als Delphi-DFM-String: 'St'#228'rke'; lange Texte in Stuecken (Zeilen mit +)."""
    stuecke, buf = [], ""
    for ch in text:
        if 32 <= ord(ch) < 127:
            buf += "''" if ch == "'" else ch
            if len(buf) >= 60:
                stuecke.append("'" + buf + "'")
                buf = ""
        else:
            if buf:
                stuecke.append("'" + buf + "'")
                buf = ""
            stuecke.append(f"#{ord(ch)}")
    if buf or not stuecke:
        stuecke.append("'" + buf + "'")
    zeilen, z = [], ""
    for s in stuecke:
        if z and len(z) + len(s) > 64:
            zeilen.append(z)
            z = ""
        z += s
    zeilen.append(z)
    return zeilen


def _dfm_eigenschaft(name: str, text: str) -> list[str]:
    w = _dfm_wert(text)
    if len(w) == 1:
        return [f"      {name} = {w[0]}"]
    return [f"      {name} = "] + [f"        {x} +" for x in w[:-1]] + [f"        {w[-1]}"]

# Warnungen aus sbplan.pruefe_lied, die nur gelten, wenn jemand in SongBeamer selbst weiterblaettert
STROPHEN_HINWEIS_RE = re.compile(r"^Ablauf nennt .*, SongBeamer zeigt |ohne STOP: danach folgen vermutlich")


class Ablauf:
    def __init__(self, ordner: Path, stand_datei: Path, einstellungen: dict | None = None):
        e = einstellungen or {}
        self.lock = threading.RLock()
        self.ordner = ordner
        self.stand_datei = stand_datei
        self.startzeit_szene: str = e.get("startzeit_szene", "Anfang")
        self.kamera_ausblenden: list[str] = list(e.get("kamera_ausblenden", ["Szene für"]))
        # Vor dem Gottesdienst (ab x Minuten vor der Startzeit) und nach dem letzten Punkt
        # (Nachspiel/Schlusslied) - nur mit "Kameras automatisch". Leer = nicht umschalten.
        self.anfang_szene: str = e.get("anfang_szene", self.startzeit_szene)
        self.anfang_vorlauf_min: float = float(e.get("anfang_vorlauf_min", 5))
        self.schluss_szene: str = e.get("schluss_szene", "Schluss")
        # Video zeigen: SongBeamer spielt es ab, OBS geht auf diese Szene; Stop schaltet zurueck
        self.film_szene: str = e.get("film_szene", "Film")
        self._video_laeuft = False
        self._anfang_fuer = ""  # fuer welchen Ablauf (Datei/Datum/Zeit) die Anfangsszene schon kam
        self._von_hand_am = ""  # Tag, an dem zuletzt jemand einen Ablauf selbst geladen hat
        self._datum_cache: dict[str, tuple[float, str | None]] = {}  # Pfad -> (mtime, Datum der Datei)
        # So viele Sekunden nach der Schluss-Szene Stream (und Aufnahme) beenden; 0 = nie.
        # Die YouTube-Uebertragung endet mit, wenn sie mit "Automatisches Beenden" angelegt ist.
        self.stream_beenden_nach_s: float = float(e.get("stream_beenden_nach_s", 20))
        self.aufnahme_beenden: bool = bool(e.get("aufnahme_beenden", True))
        self._stream_ende_um: float | None = None  # time.monotonic(), wann beendet wird
        # Stream spaetestens x min vor Beginn von selbst starten (0 = nie); Aufnahme folgt dem Stream
        self.stream_start_vor_min: float = float(e.get("stream_start_vor_min", 20))
        self.aufnahme_mit_stream: bool = bool(e.get("aufnahme_mit_stream", True))
        self._stream_start_fuer = ""  # fuer welchen Ablauf (Datei|Datum|Startzeit) schon erledigt
        self._stream_start_aus_fuer = ""  # im Dock "heute nicht"
        self._stream_start_offen = False
        self._stream_start_versucht: float | None = None
        self.sendung = {"stream": None, "aufnahme": None}  # laeuft gerade? (None = unbekannt)
        # Gemeinsamer Ordner (OneDrive, im Ablauf-Ordner): dort liegen der Plan je Ablauf (was im Dock
        # oder am Starter eingerichtet wurde), die Kategorien und die Lied-Statistik. "" = nur lokal.
        self.gemeinsam_einstellung = str(e.get("gemeinsamer_ordner", "auto"))
        self._listen_lokal = stand_datei.with_name("ablauf_listen")
        self._listen_fest: Path | None = None
        # "Gottesdienst ohne Headset": Mikros mit diesem Wort im Namen werden durch das Ersatz-Mikro
        # ersetzt (z. B. Predigt an der Kanzel). Namen am Kirchenrechner pruefen.
        self.headset_wort = str(e.get("headset_mikro", "headset")).casefold()
        self.ersatz_wort = str(e.get("ersatz_mikro", "kanzel")).casefold()
        # Wer das Headset traegt (Nutzer, 02.01.2027; Namen nur in einstellungen.lokal.toml): steht so ein Name in
        # Klammern am Punkt ("Begruessung (Name)"), spricht er ins Headset. Allein: Headset statt der Sprechplatz-
        # Mikros der Kategorie (kein Doppel-Mikro, er steht ja dort). Mit anderen: Headset zusaetzlich.
        self.headset_personen = [str(n).strip().casefold() for n in e.get("headset_personen", []) if str(n).strip()]
        self.sprech_worte = [str(w).casefold() for w in e.get("sprech_mikros", ["pult", "altar", "kanzel"])]
        self.optionen: dict = {}            # je Ablauf, z. B. {"headset": False}
        # Namen fuer diesen Gottesdienst (Nutzer, 25.12.2026): Mikro/Kanal -> Name, z. B. {"Kanal1": "Solo Gesang"}.
        # Nur Anzeige (Ton-Teil, Mikro-Chips); geschaltet wird weiter ueber den festen Namen.
        self.kanal_namen: dict[str, str] = {}
        # Kanaele, die im Gottesdienst (ab 10 min davor) an waren, auch ohne Plan (fuer „Nur Godi“)
        self.waren_an: list[str] = []
        self.pult_abfragen = None  # vom Mischer: Stand aller Kanaele beim Pult erfragen
        self.pult_an = None        # vom Mischer: Namen der Kanaele, die laut Pult an sind (auch ohne gelernte ON-Taste)
        self._pult_gefragt_fuer = ""
        self._waren_an_um = 0.0
        self._optionen_weg: set[str] = set()  # weggeklickte allgemeine Fragen
        self.fragen_offen = True            # Fragen-Kasten im Dock (nach dem Laden offen)
        # SongBeamer-Ablaufplan (.col) aus dem Plan: je Punkt eine Ueberschrift-Zeile (ohne Datei)?
        self.col_ueberschriften = bool(e.get("col_ueberschriften", True))
        self.col_datei = ""                 # zuletzt geschriebene .col
        # Kameras ohne Kameramann: welche Szene ist die Totale, welche die Nah-Kamera und fuer welche
        # Kategorien ist die Nah-Kamera da (Fragen nach dem Laden; "fertig" = nicht mehr fragen)
        self.kamera_aufteilung: dict = {}
        # Nahaufnahme je Kategorie (nahaufnahme.py): {kat: {basis, zoom, mx, my, szene}}
        self.nah: dict = {}
        self._obs_auftraege: list = []  # (Funktion(obs), Ereignis, Ergebnis-Liste) fuer den Hauptfaden
        # Fenster "Nahaufnahme einstellen" offen: Kamera dafuer in die Vorschau (Studiomodus), damit
        # sie wirklich laeuft; danach die alte Vorschau zurueck
        self._nah_ansicht_bis = 0.0
        self._nah_vorschau_alt: str | None = None
        self.nah_zustand: dict = {}  # {"szene", "zustand": aktiv|vorschau|aus}
        self.nah_szenen: list[str] = []  # vom Plugin angelegte Szenen (nur die raeumt es auf)
        # Nahaufnahmen gelten nur bis zum naechsten Neustart des Rechners (Nutzer, 02.01.2027)
        self._nah_alt: list[str] = []        # Szenen von vor dem Neustart, noch zu loeschen
        self._nah_basis: dict[str, str] = {}  # geloeschte Nah-Szene -> Kamera dahinter (fuer gespeicherte Listen)
        import hilfen
        self._rechner_start = hilfen.anmeldezeit()
        # Nahaufnahmen der Kamera nachfuehren (Nutzer, 02.01.2027): beim Start immer, danach bis kurz vor Beginn
        self._nah_start_geprueft = False  # erst danach setzt die Neustart-Regel zurueck (nur was nicht sicher war)
        self._nah_letzt: dict[str, tuple] = {}  # Kategorie -> letztes Ergebnis (Kamera steht erst, wenn es gleich bleibt)
        self.nah_hinweise: dict[str, dict] = {}  # Kategorie -> {"art": nachgefuehrt|vorschlag, "text", "neu", "alt"}
        self._schon_geladen: list[str] = []  # Ablauf-Dateien, die hier schon geladen waren (neueste zuerst)
        self.fragen_popup = False            # Fragen als Pop-up ueber dem Dock (erstes Laden)
        self._fragen_cache: tuple | None = None
        self._kand_cache: dict = {}
        self._titel_dateien: dict[str, list[str]] = {}  # normalisierter Titel -> alle .sng
        self.lied_ordner: Path | None = None  # Songs-Ordner (von liedfilter.py), sonst aus SongBeamer.ini
        self._index: dict | None = None
        self._index_stand = 0.0
        self._index_laeuft = False
        self.stichworte = {k: list(e.get("stichworte", {}).get(k, v)) for k, v in STICHWORTE.items()}
        # Nach dem ersten Punkt, der hierauf passt, ist der Gottesdienst zu Ende: Rest = Anhang
        # (% = beliebiger Text). Ein Anhang danach wird Text zu den Punkten (ordnen.py).
        import ordnen
        self.ende_muster: list[str] = [str(m) for m in e.get("ende_stichworte", ordnen.ENDE_MUSTER)]
        # Kategorien (im Dock bearbeitbar, gilt fuers Ganze, nicht je Ablauf): [{key, label, farbe}]
        self.kategorien: list[dict] = [{"key": k, "label": n, "farbe": ""} for k, n in KATEGORIEN]
        self.kategorien_datei = Path(stand_datei).with_name("kategorien.json")
        self._kategorien_laden()
        self.standard_kameras: dict[str, str] = {k["key"]: "" for k in self.kategorien}
        self.standard_kameras.update({k: v for k, v in e.get("kameras", {}).items() if k in self.standard_kameras})
        # Stichwort im Punkt -> Szene, geht vor der Kategorie: Die Abendmahl-Szene gehoert zur
        # Austeilung ("Musik zur Austeilung" ist sonst Kategorie Lied)
        self.stichwort_kameras: dict[str, str] = dict(e.get("stichwort_kameras", {"austeilung": "Abendmahl"}))

        self.nr = 0                 # wird beim Laden hochgezaehlt - Befehle fuer alte Listen verfallen
        self.datei = ""
        self.ueberschrift = ""
        self.startzeit: str | None = None   # "HH:MM"
        self.datum: str | None = None       # "JJJJ-MM-TT"
        self.punkte: list[dict] = []
        self.aktuell: int | None = None
        self.automatik = True

        self.kameras: list[str] = []
        self.live = ""
        self.verbunden = False
        self.obs_laeuft: bool | None = None   # None = unbekannt (mit OBS gestartet), False = OBS ist zu
        self.eigenstaendig = False            # per Autostart gestartet: Knopf „OBS starten“
        self.obs_start_text: tuple[str, float] | None = None
        self.sb_start_text: tuple[str, float] | None = None
        self.meldung: dict | None = None
        self.version = 0

        self._abgleich = None
        self._buch: dict[str, set[str]] = {}
        self._titel: list[str] = []
        self._kamera_offen: tuple[str, float] | None = None
        self._startzeit_offen = False
        self._szenen_geholt = 0.0
        self._dialog_offen = False
        self._lied_fertig: str | None = None  # Titel, dessen letzte Folie zu sehen war
        # Kameras automatisch (Punkt dran -> Kamera live, naechste in die Vorschau) oder von Hand.
        # Gilt nur, solange auch die Automatik insgesamt an ist.
        self.kameras_auto = bool(e.get("kameras_auto", True))
        self.songbeamer = None      # songbeamer.SongBeamer (fuer den Cue-Knopf), optional
        self.ton_quelle = None      # () -> tonspieler.Tonspieler: Audio-Medien spielt das Plugin selbst
        self.plan_quelle = None  # Funktion -> SongBeamers Plan (sbteil.SbTeil.plan), von liedfilter.py gesetzt
        self._datei_titel: dict[str, str] = {}  # "eg 13.sng" -> normalisierter Titel
        self._titel_datei: dict[str, str] = {}  # normalisierter Titel -> voller Pfad der .sng
        self.medien_ordner: Path | None = None  # SongBeamer-Ordner: dort werden Medien gesucht
        # weitere Ordner fuer die Bildauswahl im Dock (z. B. OneDrive\Bilder); relativ = zum SongBeamer-Ordner
        self.weitere_ordner: list[str] = list(e.get("weitere_ordner", []))
        self.medien_ordner_extra: list[str] = list(e.get("medien_ordner", ["../../Bilder"]))
        self._medium: int | None = None  # welches Medium des laufenden Punkts geoeffnet ist
        self._medium_gezeigt = False
        self._video_laeuft = False  # Video in SongBeamer gestartet (Szene Film ist live)
        # Strophenfolge: Stelle in der Soll-Folge des laufenden Lieds (Index der Folie) und fuer
        # welchen Punkt/welche Datei sie gilt; Aufnahme einer Folge (Knopf im Dock)
        self._soll_pos: int | None = None
        self._soll_fuer: tuple | None = None
        self._aufnahme: dict | None = None  # {"i": Punkt, "namen": [...]}
        self._seite_beim_druck: int | None = None  # PowerPoint: Seite beim letzten Weiter
        self._pp_seite = 0  # PowerPoint: welche Folie wir zuletzt gezeigt haben (SongBeamer meldet keine)
        self._datei_folien: dict[str, int | None] = {}
        # selbst mitgezaehlte SongBeamer-Folie: (Dateiname, Folie) - fuer den Fall, dass
        # SongBeamers eigene Seitenmeldungen nicht ankommen
        self._gezaehlt: tuple[str, int] | None = None
        self._abgeblendet: str | None = None  # Datei, bei der am Liedende schon H (nur Hintergrund) kam
        self._begonnen_bei: int | None = None  # Punkt, bei dem schon Liedtext gezeigt wurde
        # Im Dock bearbeitete Liste je Ablauf-Datei (Kameras, Bilder, geloeschte Punkte) - wird beim
        # naechsten Laden derselben Datei wieder angewendet, auch wenn die Datei inzwischen geaendert wurde
        # Lernmodus: Kategorien, die Menschen mehrmals gleich gewaehlt haben (lernen.py)
        from lernen import Lernen
        self.lernen = Lernen(stand_datei.with_name("gelernt.json"), self.listen_ordner,
                             lambda text: kategorie_erkennen(text, self.stichworte))
        self._listen_cache: dict[str, tuple[float, dict]] = {}
        # KI-Nachpruefung (ki.py, lokales Ollama): nach dem Laden im Hintergrund, nur fuer Punkte
        # ohne Kategorie. Leer = aus. Ergebnisse je Zeile gemerkt (beim naechsten Laden sofort da).
        self.ki_modell: str = str(e.get("ki_modell", ""))
        self.ki_cache_datei = Path(stand_datei).with_name("ki_cache.json")
        self.ki_laeuft = False
        # Lieder, die der normale Abgleich nicht findet (z. B. uebersetzte Titel): (Zeile, freie Lieder) -> Datei oder None
        self._ki_lieder: dict[tuple, str | None] = {}
        self._ki_lieder_laeuft = False
        self._startzeit_von_hand = False  # Startzeit im Dock geaendert (gilt dann auch beim naechsten Laden)
        # Abgleich mit dem SongBeamer-Ablaufplan (Autosave.col): genaue Lieddateien, Strophen,
        # Warnungen. Laeuft im Hintergrund, blockiert nie den Weiter-Knopf.
        self.pruefung: dict = {"global": [], "zeit": None, "plan": ""}
        self._pruefung_laeuft = False
        self._pruefung_um = 0.0
        self._name_pfad: dict[str, str] = {}  # "eg 1.sng" -> voller Pfad (aus der Bibliothek)
        # liefert einen frischen Abgleich (Liedbibliothek neu gelesen) - gesetzt von liedfilter.py
        self.bibliothek_laden = None
        self._geloescht: set[str] = set()
        # Inhalt der Ablauf-Datei beim letzten Lesen (Vergleich bei Aenderungen), Aenderungsdatum, offene Aenderung
        self._datei_zeilen: dict | None = None
        self._datei_zeit = 0.0
        self._datei_neu: dict | None = None
        self._quittiert_global: set[str] = set()  # weggeklickte allgemeine Hinweise der Pruefung
        self.mikros = None  # mikros.Mikros: Pult-Kanaele je Kategorie (optional)
        self.ton = None  # ton.TonWaechter: Uebersteuerung im Stream-Ton (optional)
        self._mikros_fuer: tuple | None = None
        # Kamera des naechsten Punkts in die OBS-Vorschau (Studiomodus); live geschaltet wird
        # trotzdem direkt, damit Handgriffe an der Vorschau nichts kaputt machen
        self.vorschau_an = bool(e.get("vorschau", True))
        self.vorschau = ""          # zuletzt von uns in die Vorschau gelegt
        self._vorschau_ab = 0.0
        self.ordner_aus_dock = False  # True: im Dock gewaehlt (statt aus einstellungen.toml)
        self.hotkey_datei = stand_datei.with_name("ablauf_befehl.txt")
        self.hotkey_datei.unlink(missing_ok=True)  # Tastendruecke von vor dem Start gelten nicht
        self._laden_stand()
        if self.gemeinsam() is not None:  # Ordner kann erst aus dem Stand kommen: Kategorien von dort
            self._kategorien_laden()
            for k in self.kategorien:
                self.standard_kameras.setdefault(k["key"], "")

    # --- Gemeinsamer Ordner (OneDrive) ---------------------------------------------
    def gemeinsam(self) -> Path | None:
        """Gemeinsamer Ordner (Standard: <Ablauf-Ordner>/Regie-Plugin) oder None (aus/Ordner fehlt).
        Wird beim ersten Mal angelegt; die bisher lokal gemerkten Listen kommen mit."""
        e = self.gemeinsam_einstellung.strip()
        if not e:
            return None
        o = self.ordner / GEMEINSAM_NAME if e == "auto" else Path(e)
        if not o.is_absolute():
            o = self.ordner / o
        if o.is_dir():
            return o
        if not o.parent.is_dir():
            return None
        try:
            (o / "Abläufe").mkdir(parents=True)
            for q in (self._listen_lokal.glob("*.json") if self._listen_lokal.is_dir() else []):
                (o / "Abläufe" / q.name).write_bytes(q.read_bytes())
            if self.kategorien_datei.is_file():
                (o / "kategorien.json").write_bytes(self.kategorien_datei.read_bytes())
            log.info("ABLAUF: gemeinsamer Ordner angelegt: %s", o)
        except OSError as fehler:
            log.warning("ABLAUF: gemeinsamer Ordner %s nicht angelegt: %s", o, fehler)
            return o if o.is_dir() else None
        return o

    @property
    def listen_ordner(self) -> Path:
        """Ordner der Plaene je Ablauf: im gemeinsamen Ordner, sonst lokal (ablauf_listen)."""
        if self._listen_fest is not None:
            return self._listen_fest
        g = self.gemeinsam()
        return g / "Abläufe" if g is not None else self._listen_lokal

    @listen_ordner.setter
    def listen_ordner(self, wert) -> None:
        self._listen_fest = Path(wert)

    def _songs(self) -> Path | None:
        if self.lied_ordner:
            return Path(self.lied_ordner)
        try:
            import sbplan
            return Path(sbplan.sb_ordner()["songs"])
        except Exception:
            return None

    def _wurzeln(self) -> list[tuple[str, Path]]:
        w = []
        songs = self._songs()
        if songs:
            w.append(("songs", songs))
        if self.medien_ordner:
            w.append(("songbeamer", Path(self.medien_ordner)))
        w.append(("ablaeufe", self.ordner))
        return w

    def _portabel(self, pfad: str) -> str:
        """Pfad fuer den gemeinsamen Plan: "{songs}/EG/EG 1.sng" statt C:\\Users\\..., damit er auf
        jedem Rechner (Kirchenrechner, Rechner des Pfarrers) passt."""
        import liederindex
        for name, w in self._wurzeln():
            r = liederindex.relativ(pfad, w)
            if r:
                return "{" + name + "}/" + r
        return pfad

    def lied_datei(self, pfad: str) -> Path | None:
        """Pfad aus der Liedsuche (portabel oder voll) als Datei dieses Rechners - nur Lieder, die in der
        geladenen Bibliothek stehen (Handy-App: Lied in den SongBeamer-Plan nehmen)."""
        if self._abgleich is None or not pfad:
            return None
        ziel = str(Path(self._lokal(str(pfad)))).casefold()
        for lied in self._abgleich.bib.lieder:
            if str(lied.datei).casefold() == ziel:
                return lied.datei if lied.datei.is_file() else None
        return None

    def medien_datei(self, pfad: str) -> Path | None:
        """Bild/Praesentation/Video aus der Medien-Auswahl (Handy-App): nur mit Medien-Endung, vorhanden und
        in den Medien-Ordnern oder im SongBeamer-Plan - nie beliebige Dateien."""
        if not pfad:
            return None
        q = Path(self._lokal(str(pfad)))
        if q.suffix.lower() not in MEDIEN_ENDUNGEN or not q.is_file():
            return None
        try:
            r = q.resolve()
        except OSError:
            return None
        if any(r.is_relative_to(o.resolve()) for o in self._auswahl_ordner()):
            return q
        try:
            import sbplan
            _, items = sbplan.aktueller_plan([self.ordner])
            if any(str(it.get("datei", "")).casefold() == str(q).casefold() for it in items):
                return q
        except Exception:
            pass
        return None

    def medien_bild(self, pfad: str, breite: int = 320) -> bytes | None:
        """Kleines JPEG eines Bilds aus der Medien-Auswahl (Vorschau in der App), sonst None."""
        q = self.medien_datei(pfad)
        if q is None or typ_von(str(q)) != "bild":
            return None
        cache = self.__dict__.setdefault("_medien_bilder", {})
        k = (str(q), q.stat().st_mtime, breite)
        if k not in cache:
            try:
                from hilfen import jpeg_verkleinert
                bild = jpeg_verkleinert(q, breite, qualitaet=75, quadrat=True)
                if len(cache) > 200:
                    cache.clear()
                cache[k] = bild
            except Exception as fehler:
                log.debug("Vorschaubild %s: %s", q, fehler)
                return None
        return cache[k]

    def _lokal(self, pfad: str) -> str:
        m = re.match(r"\{(\w+)\}/(.*)", pfad or "")
        if m:
            for name, w in self._wurzeln():
                if name == m.group(1):
                    return str(w / m.group(2))
        return pfad or ""

    # --- Lied-Statistik und Liedwahl ---------------------------------------------
    def _index_pfad(self) -> Path:
        import liederindex
        g = self.gemeinsam()
        return (g if g is not None else self.stand_datei.parent) / liederindex.INDEX_NAME

    def _index_holen(self) -> dict | None:
        import liederindex
        pfad = self._index_pfad()
        try:
            zeit = pfad.stat().st_mtime
        except OSError:
            return None
        if zeit != self._index_stand:
            self._index, self._index_stand = liederindex.lesen(pfad), zeit
            self._kand_cache.clear()
        return self._index

    def index_bauen(self, nur_wenn_alt: bool = False) -> None:
        """Lied-Statistik aus den alten Ablaeufen und SongBeamer-Plaenen (im Hintergrund)."""
        with self.lock:
            if self._index_laeuft:
                return
            if nur_wenn_alt:
                try:
                    alter = time.time() - self._index_pfad().stat().st_mtime
                except OSError:
                    alter = None
                if alter is not None and alter < INDEX_ALTER_TAGE * 86400:
                    return
            self._index_laeuft = True
        threading.Thread(target=self._index_lauf, name="liederindex", daemon=True).start()

    def _plan_ordner(self, ablaeufe: list[Path] | None = None) -> list[Path]:
        """Wo SongBeamer-Plaene (.col) liegen: Ablauf-Ordner (OneDrive), weitere Ordner, SongBeamer-Ordner,
        SongBeamers Datenordner und sein zuletzt benutzter Ordner (Lied-Statistik und Tagesplan)."""
        import sbplan
        if ablaeufe is None:
            with self.lock:
                ablaeufe = [self.ordner] + self._such_ordner()
        plaene = list(ablaeufe)
        try:
            o = sbplan.sb_ordner()
            plaene += [Path(o["daten"]), Path(o["recent_dir"])]
        except Exception:
            pass
        return plaene

    def _index_lauf(self) -> None:
        import liederindex
        import sbplan
        try:
            with self.lock:
                ablaeufe = [self.ordner] + self._such_ordner()
                stichworte = dict(self.stichworte)
            plaene = self._plan_ordner(ablaeufe)

            def ist_lied(z: str) -> bool:
                return kategorie_erkennen(z, stichworte) in ("lied", "") or bool(PSALM_ODER_NUMMER_RE.search(z))

            self._lieder_pruefen(ablaeufe, plaene, stichworte)
            index = liederindex.bauen(ablaeufe, plaene, self._songs(), lese_zeilen, ist_lied, datum_finden,
                                      liederindex.umzug_lesen(self._index_pfad().with_name(liederindex.UMZUG_NAME)))
            # Der Starter des Pfarrers sieht meist weniger alte SongBeamer-Plaene als der Kirchenrechner:
            # dann die gemeinsame Statistik nicht verschlechtern (nur wenn die alte lange nicht erneuert wurde)
            alt = liederindex.lesen(self._index_pfad())
            try:
                alt_tage = (time.time() - self._index_pfad().stat().st_mtime) / 86400
            except OSError:
                alt_tage = 0
            if alt and index["plaene"] < int(alt.get("plaene") or 0) and alt_tage < INDEX_SCHRUMPFEN_TAGE:
                log.info("ABLAUF: Lied-Statistik behalten (%s Plaene, hier nur %d)", alt.get("plaene"), index["plaene"])
                try:
                    os.utime(self._index_pfad())  # nicht bei jedem Start neu versuchen
                except OSError:
                    pass
                return
            liederindex.schreiben(self._index_pfad(), index)
            log.info("ABLAUF: Lied-Statistik: %d Plaene, %d Ablaeufe zugeordnet, %d Lieddateien",
                     index["plaene"], index["ablaeufe"], len(index["dateien"]))
            with self.lock:
                self._melden(f"Lied-Statistik neu: {index['plaene']} alte SongBeamer-Pläne, "
                             f"{index['ablaeufe']} davon mit Ablauf zugeordnet", nur_pc=True)  # Handy: unwichtig
                self._geaendert(speichern=False)
        except Exception as fehler:
            log.warning("ABLAUF: Lied-Statistik nicht gebaut: %s", fehler)
        finally:
            with self.lock:
                self._index_laeuft = False

    def _lieder_pruefen(self, ordner: list[Path], plaene: list[Path], stichworte: dict) -> None:
        """Mit der Lied-Statistik (hoechstens taeglich): Findet der Vergleich die Lieder und Strophen der alten
        Ablaeufe? Bericht in lieder_pruefung.txt neben dem Stand, eine Zeile im Protokoll (lieder_pruefen.py)."""
        try:
            import liederindex
            import lieder_pruefen as lp
            import sbplan
            with self.lock:
                dateien = [q for q in self._ablauf_pfade() if q.suffix.lower() == ".docx"]
            erg = lp.pruefen(dateien, liederindex.plan_dateien(plaene, self._songs()),
                             lambda z: kategorie_erkennen(z, stichworte), sbplan.sb_ordner()["recent_dir"])
            self.stand_datei.with_name(lp.BERICHT).write_text(lp.bericht(erg), encoding="utf-8")
            log.info("ABLAUF: Lieder geprueft: %s (%s)", lp.zusammenfassung(erg), lp.BERICHT)
        except Exception as fehler:  # nur eine Kontrolle: nie die Statistik oder den Ablauf stoeren
            log.warning("ABLAUF: Lieder-Pruefung nicht moeglich: %s", fehler)

    def _ohne_lied(self, p: dict) -> bool:
        """Instrumentalstueck („Oh, du fröhliche (Instrumental)“ oder Kategorie Instrumental): kein Liedtext, also nie
        ein Lied verknuepfen, oeffnen oder vermissen (Nutzer, 23.12.2026) - ausser es wurde hier von Hand gewaehlt."""
        if p.get("lied"):
            return False
        if re.search(r"\binstrumental\b", p.get("text", ""), re.I):
            return True
        return any(k["key"] == p.get("kategorie") and k["label"].strip().lower().startswith("instrumental") for k in self.kategorien)

    def _titel_von(self, p: dict) -> list[str]:
        return [] if self._ohne_lied(p) else p["titel"]

    def _sb_von(self, p: dict) -> dict | None:
        return None if self._ohne_lied(p) else p.get("sb")

    def _ist_liedpunkt(self, p: dict) -> bool:
        return bool(self._titel_von(p)) and not p.get("anfang") and (
            p["kategorie"] in ("lied", "") or bool(PSALM_ODER_NUMMER_RE.search(p["text"])))

    def _kandidaten(self, p: dict) -> list[dict]:
        """Moegliche Lieddateien fuer einen Liedpunkt, beste zuerst (liederindex.kandidaten)."""
        import liederindex
        dateien = sorted({d for t in self._titel_von(p) for d in self._titel_dateien.get(t, [])})
        if not dateien:
            return []
        index = self._index_holen()
        k = (p["text"], tuple(dateien), self._index_stand)
        if k not in self._kand_cache:
            if len(self._kand_cache) > 500:
                self._kand_cache.clear()
            self._kand_cache[k] = liederindex.kandidaten(p["text"], dateien, index, self._songs())
        return self._kand_cache[k]

    def _gewaehlt(self, p: dict) -> str | None:
        """Im Dock/am Starter gewaehlte Lieddatei des Punkts (falls es sie gibt)."""
        d = self._lokal(p.get("lied") or "")
        return d if d and Path(d).is_file() else None

    # --- Fragen nach dem Laden ---------------------------------------------------
    def _fragen(self) -> list[dict]:
        """Offene Fragen zum geladenen Ablauf (Multiple Choice im Dock; unter Sperre)."""
        import liederindex
        schl = (self.nr, self._abgleich is not None, self._index_stand, json.dumps(self.optionen, sort_keys=True),
                tuple(sorted(self._optionen_weg)), tuple(k["key"] for k in self.kategorien),
                tuple(self.kameras), json.dumps(self.kamera_aufteilung, sort_keys=True),
                json.dumps(self.standard_kameras, sort_keys=True),
                json.dumps(self.pruefung.get("plan")),
                tuple((p["text"], p["kategorie"], p.get("lied"), tuple(p["titel"]), bool(p["erledigt"]),
                       (p.get("sb") or {}).get("datei"), json.dumps(p.get("vorschlag")), bool((p.get("sb") or {}).get("vers_order")),
                       tuple(p.get("folge") or ()), tuple(p.get("fragen_weg") or ())) for p in self.punkte))
        if self._fragen_cache and self._fragen_cache[0] == schl:
            return self._fragen_cache[1]
        fr: list[dict] = []
        if ("headset" not in self.optionen and "headset" not in self._optionen_weg
                and any(p["kategorie"] == "predigt" and not p["erledigt"] for p in self.punkte)):
            fr.append({"id": "headset", "art": "headset", "frage": "Ist der Gottesdienst mit Headset?",
                       "optionen": [{"wert": True, "text": "Ja, mit Headset"},
                                    {"wert": False, "text": f"Nein – {self.ersatz_wort.capitalize()}-Mikro statt Headset"}]})
        fr += self._kamera_fragen()
        for i, p in enumerate(self.punkte):
            if p.get("anfang") or p["erledigt"]:
                continue
            weg = set(p.get("fragen_weg") or [])
            basis = {"index": i, "text": p["text"]}
            if not p["kategorie"] and "kategorie" not in weg:
                fr.append({**basis, "id": f"kategorie:{i}", "art": "kategorie", "frage": "Was ist das für ein Punkt?",
                           "optionen": [{"wert": k["key"], "text": k["label"]} for k in self.kategorien]})
            v = p.get("vorschlag")
            if v and v.get("ki") and self._kandidaten(p):
                v = None  # die Lied-Statistik weiss mehr als die KI
            if v and "lied" not in weg and not p.get("sb") and not self._gewaehlt(p) and not self._ohne_lied(p):
                name = _anzeige(Path(v["datei"]).stem) + (f" – Strophe {v['strophe']}" if v["strophe"] else "")
                fr.append({**basis, "id": f"lied:{i}", "art": "lied", "frage": "Ist vielleicht dieses Lied gemeint?" if v.get("ki") else "Ist dieses Lied gemeint?",
                           "optionen": [{"wert": self._portabel(v["datei"]), "text": name,
                                         "ordner": "Vermutung der KI, oft falsch – bitte prüfen" if v.get("ki")
                                         else "beginnt so wie im Ablauf", "anzahl": None, "passend": False,
                                         "wechsel": False, "vorschau": liederindex.vorschau(v["datei"])}], "mehr": 0})
                continue
            if self._abgleich is None or not self._ist_liedpunkt(p):
                continue
            if not p.get("sb") and not self._gewaehlt(p) and "lied" not in weg:
                k = self._kandidaten(p)
                if len(k) >= 2 and not liederindex.sicher(k):
                    fr.append({**basis, "id": f"lied:{i}", "art": "lied",
                               "frage": "Welche Datei ist gemeint?" + (" (Psalm im Wechsel)" if k[0]["wechsel"] else ""),
                               "optionen": [{"wert": self._portabel(x["datei"]), "text": x["name"], "ordner": x["ordner"],
                                             "anzahl": x["anzahl"], "passend": x["passend"], "wechsel": x["wechsel"],
                                             "vorschau": liederindex.vorschau(x["datei"])} for x in k[:4]],
                               "mehr": max(0, len(k) - 4)})
                    continue  # Strophen erst, wenn die Datei klar ist
            f = self._strophen_frage(p, weg)
            if f:
                fr.append({**basis, **f, "id": f"strophen:{i}"})
        self._fragen_cache = (schl, fr)
        return fr

    def _kamera_szenen(self) -> list[str]:
        """Szenen, die als Kamera in Frage kommen (ohne Anfang/Schluss/Film)."""
        aus = {self.anfang_szene, self.schluss_szene, self.film_szene, self.startzeit_szene} - {""}
        return [k for k in self.kameras if k not in aus]

    def _kamera_fragen(self) -> list[dict]:
        """Fuer die Kirche (ort "kirche", nicht im Assistenten des Pfarrers): Steht jemand an der
        Kamera? Wenn nein (einmal): Totale, Nah-Kamera, Kategorien der Nah-Kamera."""
        szenen = self._kamera_szenen()
        if len(szenen) < 2 or "kameramann" in self._optionen_weg or not self.punkte:
            return []
        basis = {"ort": "kirche"}
        if "kameramann" not in self.optionen:
            return [{**basis, "id": "kameramann", "art": "kameramann", "frage": "Steht heute jemand an der Kamera?",
                     "optionen": [{"wert": True, "text": "Ja – die Kameras schaltet jemand von Hand (Automatik aus)"},
                                  {"wert": False, "text": "Nein – die Kameras schalten automatisch"}]}]
        a = self.kamera_aufteilung
        if self.optionen["kameramann"] or a.get("fertig"):
            return []
        if a.get("totale") not in szenen:
            return [{**basis, "id": "totale", "art": "kamera", "frage": "Welche Kamera ist die Totale? Sie zeigt das meiste.",
                     "optionen": [{"wert": k, "text": k} for k in szenen]}]
        if a.get("nah") not in szenen or a.get("nah") == a["totale"]:
            return [{**basis, "id": "nah", "art": "kamera", "frage": "Welche Kamera macht die Nahaufnahmen?",
                     "optionen": [{"wert": k, "text": k} for k in szenen if k != a["totale"]]}]
        vor = [k["key"] for k in self.kategorien if self.standard_kameras.get(k["key"]) == a["nah"]]
        return [{**basis, "id": "nah_kategorien", "art": "mehrfach",
                 "frage": f"Wofür ist die Nah-Kamera „{a['nah']}“ da? Alles andere zeigt die Totale „{a['totale']}“.",
                 "optionen": [{"wert": k["key"], "text": k["label"]} for k in self.kategorien], "vorauswahl": vor}]

    def _kamera_antwort(self, fid: str, b: dict) -> None:
        """Antwort auf eine Kamera-Frage (unter Sperre)."""
        a = self.kamera_aufteilung
        if fid == "kameramann":
            if b.get("zurueck"):
                self.optionen.pop("kameramann", None)
                self._optionen_weg.discard("kameramann")
            elif b.get("weg"):
                self._optionen_weg.add("kameramann")
            else:
                self.optionen["kameramann"] = bool(b.get("wert"))
                self.kameras_auto = not self.optionen["kameramann"]
                log.info("ABLAUF: %s an der Kamera - Kameras %s", "jemand" if self.optionen["kameramann"] else "niemand",
                         "von Hand" if self.optionen["kameramann"] else "automatisch")
        elif b.get("zurueck"):
            for k in {"totale": ("totale", "nah", "fertig"), "nah": ("nah", "fertig"),
                      "nah_kategorien": ("fertig",)}[fid]:
                a.pop(k, None)
        elif b.get("weg"):
            a["fertig"] = True  # Aufteilung bleibt, wie sie ist
        elif fid in ("totale", "nah"):
            w = str(b.get("wert", ""))
            if w not in self._kamera_szenen():
                return
            a[fid] = w
            andere = [k for k in self._kamera_szenen() if k != a.get("totale")]
            if fid == "totale" and len(andere) == 1:
                a["nah"] = andere[0]  # nur zwei Kameras: die andere ist die Nah-Kamera
        else:  # nah_kategorien
            nah = {str(x) for x in (b.get("wert") or [])}
            for k in self.kategorien:
                self.standard_kameras[k["key"]] = a["nah"] if k["key"] in nah else a["totale"]
            a["fertig"] = True
            log.info("ABLAUF: Kameras aufgeteilt: Totale %s, Nah %s fuer %s", a["totale"], a["nah"], sorted(nah))
            self._melden(f"Kameras eingetragen: „{a['nah']}“ für {len(nah)} Kategorie(n), sonst „{a['totale']}“")
            self._kategorien_speichern()
        self._liste_speichern()

    def _strophen_frage(self, p: dict, weg: set) -> dict | None:
        """Lied mit vielen Strophen, der Ablauf nennt keine: welche singen wir?"""
        import sbplan
        import strophen as st
        if "strophen" in weg or p.get("folge") or (p.get("sb") or {}).get("vers_order"):
            return None
        if sbplan.strophen_aus_text(p["text"]):
            return None
        pfad = self._lied_datei(p)
        if not pfad or Path(pfad).suffix.lower() != ".sng":
            return None
        try:
            info = sbplan.sng_info(pfad)
        except OSError:
            return None
        nummern = sorted({n for n in (sbplan._vers_nr(x) for x in st.teilnamen(info)) if n is not None})
        if len(nummern) < 4:
            return None
        return {"art": "strophen", "frage": f"Welche Strophen von „{_anzeige(Path(pfad).stem)}“?",
                "optionen": [{"wert": n, "text": str(n)} for n in nummern]}

    def _frage_beantworten(self, b: dict) -> None:
        """Antwort im Fragen-Kasten (unter Sperre): {id, wert} oder {id, weg: true}."""
        import sbplan
        import strophen as st
        fid = str(b.get("id", ""))
        zurueck = bool(b.get("zurueck"))  # Assistent "Zurueck": Antwort aufheben, Frage kommt wieder
        if fid in ("kameramann", "totale", "nah", "nah_kategorien"):
            self._kamera_antwort(fid, b)
            return
        if fid == "headset":
            if zurueck:
                self.optionen.pop("headset", None)
                self._optionen_weg.discard("headset")
                self._mikros_fuer = None
            elif b.get("weg"):
                self._optionen_weg.add("headset")
            else:
                self.optionen["headset"] = bool(b.get("wert"))
                self._mikros_fuer = None
                log.info("ABLAUF: Gottesdienst %s Headset", "mit" if self.optionen["headset"] else "ohne")
            self._liste_speichern()
            return
        art, _, nr = fid.partition(":")
        i = int(nr) if nr.isdigit() else -1
        if not 0 <= i < len(self.punkte) or (b.get("text") is not None and self.punkte[i]["text"] != b.get("text")):
            self._melden("Der Ablauf hat sich inzwischen geändert – bitte nochmal", fehler=True)
            return
        p = self.punkte[i]
        if zurueck:
            p["fragen_weg"] = [x for x in p.get("fragen_weg") or [] if x != art]
            if art == "kategorie" and p.get("kategorie_hand"):
                p["kategorie"] = ""
                p.pop("kategorie_hand", None)
            elif art == "lied":
                p.pop("lied", None)
                if p.pop("lied_hand", None):  # die Strophen galten diesem Lied (kamen mit dem Vorschlag)
                    p.pop("folge", None)
                self._pruefung_um = 0.0
            elif art == "strophen":
                p.pop("folge", None)
        elif b.get("weg"):
            p["fragen_weg"] = sorted(set(p.get("fragen_weg") or []) | {art})
        elif art == "kategorie" and b.get("wert") in self.kategorie_namen():
            p["kategorie"], p["kategorie_hand"] = b["wert"], True
            p.pop("kategorie_gelernt", None)
            self.lernen.neu_lesen()
        elif art == "lied":
            d = self._lokal(str(b.get("wert", "")))
            if not (d.lower().endswith(".sng") and Path(d).is_file()):
                self._melden("Lieddatei nicht gefunden", fehler=True)
                return
            p["lied"] = self._portabel(d)
            log.info("ABLAUF: Lied fuer '%s' gewaehlt: %s", p["text"], Path(d).name)
            v = p.get("vorschlag")
            if v and Path(v["datei"]).name.lower() == Path(d).name.lower():  # ueber den Strophenanfang gefunden
                p["lied_hand"] = True  # der Titel im Ablauf passt nicht zum Lied: genau diese Datei im Plan suchen
                self._pruefung_um = 0.0
                if v["strophen"]:
                    p["folge"] = st.aus_strophen(sbplan.sng_info(d), v["strophen"])[0] or None
        elif art == "strophen":
            nummern = [int(x) for x in (b.get("wert") or []) if str(x).isdigit()]
            pfad = self._lied_datei(p)
            if not nummern or not pfad:
                return
            namen, _ = st.aus_strophen(sbplan.sng_info(pfad), nummern)
            if namen:
                p["folge"] = namen
        else:
            return
        self._liste_speichern()

    # --- Liedbibliothek: welche Punkte sind welche Lieder? ---------------------
    def bereit(self, abgleich) -> None:
        """Liedbibliothek ist geladen: Punkte den Liedern zuordnen."""
        buch: dict[str, set[str]] = {}
        for i, lied in enumerate(abgleich.bib.lieder):
            for teil in re.split(r"[,;/]", lied.kopf.get("Songbook", "")):
                m = BUCH_RE.fullmatch(normalisiere(teil))
                if m:
                    buch.setdefault(m.group(1) + m.group(2), set()).add(abgleich.titel_norm[i])
        with self.lock:
            self._abgleich = abgleich
            self._buch = buch
            self._datei_titel = {lied.datei.name.lower(): abgleich.titel_norm[i]
                                 for i, lied in enumerate(abgleich.bib.lieder)}
            # Folienzahl je Datei - die Datei, die SongBeamer zeigt, ist massgeblich (gleiche Lieder
            # liegen oft mehrfach mit anderer Aufteilung in der Bibliothek). Mit VerseOrder
            # (Wiederholungen) weicht SongBeamers Seitenzahl ab -> dort unbekannt.
            self._datei_folien = {lied.datei.name.lower(): (None if lied.kopf.get("VerseOrder") else len(lied.folien))
                                  for lied in abgleich.bib.lieder}
            self._name_pfad = {lied.datei.name.lower(): str(lied.datei) for lied in abgleich.bib.lieder}
            self._titel_datei = {}  # normalisierter Titel -> .sng zum Oeffnen in SongBeamer
            self._titel_dateien = {}  # normalisierter Titel -> alle .sng (fuer die Liedwahl)
            for i, lied in enumerate(abgleich.bib.lieder):
                self._titel_datei.setdefault(abgleich.titel_norm[i], str(lied.datei))
                self._titel_dateien.setdefault(abgleich.titel_norm[i], []).append(str(lied.datei))
            self._kand_cache.clear()
            self._titel = sorted({t for t in abgleich.titel_norm if t})
            for p in self.punkte:
                p["titel"] = [] if p.get("anfang") else self._lieder_zu(p["text"])
            self._geaendert(speichern=False)
        self.pruefung_anstossen()
        self.index_bauen(nur_wenn_alt=True)

    # --- Kategorien bearbeiten ----------------------------------------------------
        if not getattr(self, "_heute_faden", None):
            self._heute_faden = threading.Thread(target=self._heute_schleife, name="heute-laden", daemon=True)
            self._heute_faden.start()
            threading.Thread(target=self._nah_schleife, name="nah-folgen", daemon=True).start()
            threading.Thread(target=self._datei_schleife, name="ablauf-datei", daemon=True).start()
            with self.lock:
                self._speichern()  # Anmeldezeit festhalten
            threading.Thread(target=self._ki_nachholen, name="ki", daemon=True).start()

    def _ki_nachholen(self) -> None:
        """Nach dem Start: Hat ein Neustart die KI-Nachpruefung des geladenen Ablaufs abgebrochen, jetzt nachholen.
        Schon Geprueftes steht im Zwischenspeicher, dann kostet das nichts."""
        time.sleep(KI_NACHHOLEN_S)
        with self.lock:
            nr, los = self.nr, bool(self.ki_modell and self.punkte and self.aktuell is None and self._ki_erlaubt())
        if los:
            self._ki_nachpruefen(nr)

    # --- Ablauf-Datei in Word geaendert (Nutzer, 02.01.2027) ------------------------------------------------
    def _datei_schleife(self) -> None:
        while True:
            time.sleep(DATEI_PRUEFEN_S)
            try:
                self.datei_pruefen()
            except Exception as fehler:  # nie den Faden verlieren
                log.warning("ABLAUF: Ablauf-Datei nicht geprueft: %s", fehler)

    def _datei_pfad(self) -> Path | None:
        """Die Datei des geladenen Ablaufs, None ohne Datei (Scan, gemerkte Liste)."""
        name = self.datei
        if not name:
            return None
        pfad = Path(name) if Path(name).is_absolute() else self.ordner / name
        return pfad if pfad.is_file() else None

    def _laeuft_gerade(self) -> bool:
        """Mitten im Gottesdienst (unter Sperre): dann aendert sich die Liste nur auf Knopfdruck."""
        return self.aktuell is not None and not self.punkte[self.aktuell].get("anfang") \
            and not all(p["erledigt"] for p in self.punkte) and (not self.datum or self.datum == self._heute())

    def datei_pruefen(self) -> bool:
        """Hat sich die Datei des geladenen Ablaufs geaendert? Vorher gleich uebernehmen, im Gottesdienst nur
        im Dock anzeigen. True = etwas getan."""
        with self.lock:
            pfad, nr, alt = self._datei_pfad(), self.nr, self._datei_zeilen
            zeit_alt = self._datei_zeit
        if pfad is None:
            return False
        try:
            zeit = pfad.stat().st_mtime
            if zeit == zeit_alt or time.time() - zeit < DATEI_RUHE_S:  # gerade erst gespeichert: noch kurz warten
                return False
            zeilen, texte = self._zeilen_ordnen(pfad)
        except (OSError, zipfile.BadZipFile, ElementTree.ParseError, KeyError):
            return False  # Word/OneDrive schreibt gerade: beim naechsten Mal
        if len(zeilen) < 2:
            return False
        stand = _datei_stand(zeilen, texte)
        with self.lock:
            if nr != self.nr:
                return False
            self._datei_zeit = zeit
            if not alt or stand == alt:  # noch kein Vergleich moeglich (aelterer Stand) oder Inhalt gleich
                self._datei_zeilen, self._datei_neu = stand, None
                self._speichern()
                return False
            if self._laeuft_gerade():
                self._datei_neu = {"zeilen": zeilen, "texte": texte, **self._datei_unterschied(alt["zeilen"], zeilen)}
                log.info("ABLAUF: Ablauf-Datei waehrend des Gottesdiensts geaendert - nur angezeigt")
                self._geaendert(speichern=False)
                return True
        self._datei_uebernehmen(nr, zeilen, texte)
        return True

    @staticmethod
    def _datei_unterschied(alt: list[str], neu: list[str]) -> dict:
        """Fuer die Anzeige: {"neu": [...], "weg": [...], "anders": [[alt, neu], ...]} (ohne Ueberschrift)."""
        import dateivergleich
        a, n = alt[1:], neu[1:]
        paare = dateivergleich.vergleichen(a, n)
        return {"neu": [z for k, z in enumerate(n) if k not in paare],
                "weg": [z for k, z in enumerate(a) if k not in paare.values()],
                "anders": [[a[v], n[k]] for k, v in sorted(paare.items()) if a[v] != n[k]]}

    def _umformuliert(self, p: dict, neu: str) -> None:
        """Zeile hat einen neuen Text: Einstellungen bleiben, das Lied nur, wenn es noch dasselbe ist."""
        import dateivergleich
        lied, strophen = dateivergleich.gleiches_lied(p["text"], neu)
        p["text"] = neu
        if not lied:
            for k in ("lied", "lied_hand", "fragen_weg", "sb", "vorschlag"):
                p.pop(k, None)
        if not strophen:
            p.pop("folge", None)
            p["fragen_weg"] = [x for x in p.get("fragen_weg") or [] if x != "strophen"]
        p.pop("quittiert", None)
        p.pop("ki_kein_punkt", None)

    def _datei_uebernehmen(self, nr: int, zeilen: list[str], texte: dict[int, list[str]]) -> None:
        """Geaenderte Datei in die laufende Liste einarbeiten: Reihenfolge und Einstellungen aus dem Dock bleiben."""
        import dateivergleich
        with self.lock:
            if nr != self.nr or not self._datei_zeilen:
                return
            alt, neu = self._datei_zeilen["zeilen"][1:], zeilen[1:]
            paare = dateivergleich.vergleichen(alt, neu)
            u = self._datei_unterschied(self._datei_zeilen["zeilen"], zeilen)
            vorher, laufend = list(self.punkte), self.punkte[self.aktuell] if self.aktuell is not None else None
            # alte Zeile -> Punkt in der Liste (None: im Dock geloescht)
            vergeben: list[dict] = []
            punkt_alt: list[dict | None] = []
            for z in alt:
                p = next((p for p in self.punkte if p["text"] == z and not p.get("eigen") and not p.get("anfang")
                          and not any(p is q for q in vergeben)), None)
                punkt_alt.append(p)
                if p is not None:
                    vergeben.append(p)
            for k, p in enumerate(punkt_alt):
                if p is not None and k not in paare.values() and p is not laufend:
                    self.punkte.pop(next(j for j, q in enumerate(self.punkte) if q is p))
            # verschobene Zeilen: alles, was nicht mehr in der Reihenfolge der Datei steht, neu einsetzen
            folge = [paare[k] for k in sorted(paare)]
            bleiben, hoechste = set(), _laengste_folge(folge)
            bleiben.update(hoechste)
            davor: dict | None = None
            for k, z in enumerate(neu):
                a = paare.get(k)
                p = punkt_alt[a] if a is not None else None
                if a is not None and p is None and alt[a] == z:
                    continue  # im Dock geloescht, unveraendert: bleibt weg
                if p is None:  # neu (oder geloescht und jetzt umformuliert: lieber wieder zeigen)
                    p = self._punkt_aus_datei(z)
                    einsetzen = True
                else:
                    einsetzen = a not in bleiben and p is not laufend
                    if einsetzen:
                        self.punkte.pop(next(j for j, q in enumerate(self.punkte) if q is p))
                    if p["text"] != z:
                        self._umformuliert(p, z)
                        frisch = self._punkt_aus_datei(z)
                        p["titel"] = frisch["titel"]
                        if not p.get("kategorie_hand"):
                            p["kategorie"] = frisch["kategorie"]
                            for m in ("kategorie_ki", "kategorie_gelernt"):
                                p.pop(m, None)
                            if frisch.get("kategorie_gelernt"):
                                p["kategorie_gelernt"] = True
                if einsetzen:
                    if davor is not None:
                        pos = next(j for j, q in enumerate(self.punkte) if q is davor) + 1
                    else:
                        pos = 1 if self.punkte and self.punkte[0].get("anfang") else 0
                    self.punkte.insert(pos, p)
                davor = p
                eigene = {q["text"] for q in self.punkte if q.get("eigen")}
                notiz = [t for t in texte.get(k + 1, []) if t not in eigene]
                if notiz:
                    p["notiz"] = notiz
                else:
                    p.pop("notiz", None)
            self._geloescht -= set(u["neu"])
            self._indizes_umrechnen(vorher)
            self.ueberschrift = zeilen[0]
            beginn = startzeit_finden(zeilen[:1]) or startzeit_finden(zeilen)
            if beginn and beginn != self.startzeit and not self._startzeit_von_hand:
                self.startzeit, self._startzeit_offen = beginn, True
            self.datum = self._datum_von(self.datei, zeilen) or self.datum
            self._datei_zeilen, self._datei_neu = _datei_stand(zeilen, texte), None
            teile = [f"{len(u[k])} {wort}" for k, wort in (("neu", "neu"), ("anders", "geändert"), ("weg", "entfernt")) if u[k]]
            self._melden("Ablauf-Datei wurde geändert – übernommen" + (": " + ", ".join(teile) if teile else ""))
            log.info("ABLAUF: geaenderte Datei uebernommen: neu %s, anders %s, weg %s", u["neu"], u["anders"], u["weg"])
            self.fragen_offen = True
            self._pruefung_um = 0.0
            self._liste_speichern()
            self._geaendert()
        threading.Thread(target=self._medien_vorschlagen, args=(nr,), name="medien", daemon=True).start()
        if self.ki_modell and not self._laeuft_gerade():
            threading.Thread(target=self._ki_nachpruefen, args=(nr,), name="ki", daemon=True).start()
        self.pruefung_anstossen()

    @staticmethod
    def _datum_von(name: str, zeilen: list[str]) -> str | None:
        """Tag des Ablaufs: aus dem Text, sonst aus dem Dateinamen ("261225Weihnachten.docx")."""
        import liederindex
        return datum_finden(zeilen[:1]) or datum_finden(zeilen) or liederindex.datum_aus_name(Path(name).name)

    def _punkt_aus_datei(self, z: str) -> dict:
        """Zeile der Ablauf-Datei -> Punkt mit Kategorie (Stichworte, Lied, Gelerntes)."""
        kat = kategorie_erkennen(z, self.stichworte)
        titel = self._lieder_zu(z)
        if not kat and titel:
            kat = "lied"
        punkt = {"text": z, "kategorie": kat, "kamera": KAMERA_STANDARD, "erledigt": False, "titel": titel, "medien": []}
        gelernt = self.lernen.kategorie(z)
        if gelernt and gelernt != kat and gelernt in self.kategorie_namen():  # Kategorie evtl. geloescht
            punkt["kategorie"], punkt["kategorie_gelernt"] = gelernt, True
        return punkt

    # --- Heutigen Ablauf von selbst laden (Nutzer, 02.01.2027) --------------------------------------------
    def _heute_schleife(self) -> None:
        while True:
            try:
                self.heute_laden()
            except Exception as fehler:  # nie den Faden verlieren
                log.warning("ABLAUF: heutigen Ablauf nicht geprueft: %s", fehler)
            time.sleep(HEUTE_PRUEFEN_S)

    def _datei_datum(self, pfad: Path) -> str | None:
        """Datum eines Ablaufs wie beim Laden (aus dem Text, sonst aus dem Dateinamen), je Datei gemerkt."""
        try:
            zeit = pfad.stat().st_mtime
        except OSError:
            return None
        alt = self._datum_cache.get(str(pfad))
        if alt and alt[0] == zeit:
            return alt[1]
        datum = None
        if time.time() - zeit < HEUTE_ALTER_TAGE * 86400:
            try:
                zeilen = lese_zeilen(pfad)
                datum = datum_finden(zeilen[:1]) or datum_finden(zeilen)
            except Exception:  # in Word offen, kaputt, ...: dann nur der Name
                datum = None
        import liederindex
        datum = datum or liederindex.datum_aus_name(pfad.name)
        self._datum_cache[str(pfad)] = (zeit, datum)
        return datum

    def heute_ablaeufe(self) -> list[str]:
        """Ablaeufe mit dem heutigen Datum (Namen wie in dateien())."""
        heute = datetime.date.today().isoformat()
        haupt = self.ordner.resolve() if self.ordner.is_dir() else None
        return [p.name if haupt and p.parent.resolve() == haupt else str(p)
                for p in self._ablauf_pfade() if self._datei_datum(p) == heute]

    def heute_laden(self) -> bool:
        """Gibt es heute genau einen Ablauf und ist noch keiner von heute geladen, diesen laden (mit der
        gespeicherten Liste, wie "Ablauf laden"). Nie mitten im Gottesdienst, nie nachdem heute jemand selbst
        einen Ablauf geladen hat, nie ein Ablauf ohne Datum, den jemand geladen hat."""
        heute = datetime.date.today().isoformat()
        with self.lock:
            if self._von_hand_am == heute:
                return False
            if self.punkte and (not self.datum or self.datum == self._heute()):
                return False  # schon der von heute (auch nach Mitternacht noch), oder ohne Datum bewusst gewaehlt
        kandidaten = self.heute_ablaeufe()
        if len(kandidaten) != 1:
            return False
        name = kandidaten[0]
        log.info("ABLAUF: einziger Ablauf von heute wird von selbst geladen: %s", name)
        self.laden(name)
        with self.lock:
            ok = self.datum == heute
        if ok:
            self._melden(f"Heutigen Ablauf geladen: {self.ueberschrift or Path(name).stem}")
        return ok

    def kategorie_namen(self) -> dict[str, str]:
        return {k["key"]: k["label"] for k in self.kategorien}

    def mikro_kategorie_namen(self) -> dict[str, str]:
        """Fuer die Mikros: die Kategorien plus fest "film" (gilt, solange ein Video laeuft)."""
        return {**self.kategorie_namen(), "film": "Film (Video läuft)"}

    def _kategorien_dateien(self) -> list[Path]:
        g = self.gemeinsam() if hasattr(self, "_listen_lokal") else None
        return ([g / "kategorien.json"] if g is not None else []) + [self.kategorien_datei]

    def _kategorien_laden(self) -> None:
        datei = next((q for q in self._kategorien_dateien() if q.is_file()), self.kategorien_datei)
        try:
            d = json.loads(datei.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError) as fehler:
            log.warning("kategorien.json nicht lesbar (%s) - nehme die Standard-Kategorien", fehler)
            return
        liste, worte = [], {}
        for k in d.get("kategorien", []):
            if not isinstance(k, dict) or not re.fullmatch(r"[a-z0-9_]{1,30}", str(k.get("key", ""))):
                continue
            key = k["key"]
            if any(x["key"] == key for x in liste):
                continue
            liste.append({"key": key, "label": str(k.get("label") or key)[:40], "farbe": str(k.get("farbe", ""))[:9]})
            if isinstance(k.get("stichworte"), list):
                worte[key] = [str(w) for w in k["stichworte"] if str(w).strip()]
            elif key in self.stichworte:
                worte[key] = self.stichworte[key]
        for fest in KATEGORIEN_FEST:  # nie verlieren
            if not any(x["key"] == fest for x in liste):
                liste.append({"key": fest, "label": KATEGORIE_NAMEN[fest], "farbe": ""})
        self.kategorien = liste
        self.stichworte = {k: v for k, v in worte.items() if k != "sonstiges"}
        if int(d.get("version", 1)) < 2 and self.stichworte.get("abendmahl"):
            weg = [w for w in self.stichworte["abendmahl"] if w in ABENDMAHL_ZU_LITURGIE]
            if weg:
                self.stichworte["abendmahl"] = [w for w in self.stichworte["abendmahl"] if w not in weg]
                lit = self.stichworte.setdefault("liturgie", [])
                lit += [w for w in weg if w not in lit]
                log.info("ABLAUF: Abendmahl-Stichworte zur Liturgie verschoben: %s", ", ".join(weg))
                self._kategorien_speichern()

    def _kategorien_speichern(self) -> None:
        daten = {"version": KATEGORIEN_VERSION,
                 "kategorien": [dict(k, stichworte=self.stichworte.get(k["key"], [])) for k in self.kategorien]}
        for datei in self._kategorien_dateien():  # gemeinsam (OneDrive) und lokal
            try:
                neu = datei.with_suffix(".tmp")
                neu.write_text(json.dumps(daten, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
                neu.replace(datei)
            except OSError as fehler:
                log.warning("Kategorien nicht gespeichert (%s): %s", datei, fehler)
        if getattr(self, "mikros", None) is not None:
            self.mikros.kategorie_namen = self.mikro_kategorie_namen()

    @staticmethod
    def _stichworte_aus(text) -> list[str]:
        teile = text if isinstance(text, list) else re.split(r"[,;\n]", str(text))
        erg = []
        for w in teile:
            w = " ".join(str(w).split()).lower()
            if w and w not in erg:
                erg.append(w[:40])
        return erg[:60]

    def _kategorie_befehl(self, aktion: str, b: dict) -> None:
        """ablauf_kat_neu / _aendern / _loeschen (unter Sperre)."""
        key = str(b.get("key", ""))
        k = next((x for x in self.kategorien if x["key"] == key), None)
        if aktion == "ablauf_kat_neu":
            label = " ".join(str(b.get("label", "")).split())[:40]
            if not label:
                return
            if any(x["label"].casefold() == label.casefold() for x in self.kategorien):
                self._melden(f"Kategorie „{label}“ gibt es schon", fehler=True)
                return
            basis = re.sub(r"[^a-z0-9]+", "_", normalisiere(label)).strip("_")[:20] or "kategorie"
            key, n = "k_" + basis, 2
            while any(x["key"] == key for x in self.kategorien):
                key, n = f"k_{basis}_{n}", n + 1
            eigene = sum(1 for x in self.kategorien if x["key"].startswith("k_"))
            self.kategorien.insert(len(self.kategorien) - 1 if self.kategorien[-1]["key"] == "sonstiges"
                                   else len(self.kategorien),
                                   {"key": key, "label": label, "farbe": KATEGORIE_FARBEN[eigene % len(KATEGORIE_FARBEN)]})
            self.stichworte[key] = self._stichworte_aus(b.get("stichworte", ""))
            self.standard_kameras.setdefault(key, "")
            log.info("ABLAUF: Kategorie angelegt: %s (%s)", label, key)
            self._melden(f"Kategorie „{label}“ angelegt")
        elif k is None:
            return
        elif aktion == "ablauf_kat_aendern":
            if "label" in b:
                label = " ".join(str(b["label"]).split())[:40]
                if not label or any(x is not k and x["label"].casefold() == label.casefold() for x in self.kategorien):
                    self._melden("Name leer oder schon vergeben", fehler=True)
                    return
                k["label"] = label
            if "stichworte" in b and key != "sonstiges":
                self.stichworte[key] = self._stichworte_aus(b["stichworte"])
            if "farbe" in b and re.fullmatch(r"#[0-9a-fA-F]{6}", str(b["farbe"])):
                k["farbe"] = str(b["farbe"])
            log.info("ABLAUF: Kategorie %s geaendert", key)
        elif aktion == "ablauf_kat_loeschen":
            if key in KATEGORIEN_FEST:
                self._melden(f"„{k['label']}“ lässt sich nicht löschen (nur umbenennen)", fehler=True)
                return
            self.kategorien.remove(k)
            self.stichworte.pop(key, None)
            self.standard_kameras.pop(key, None)
            neu = 0
            for p in self.punkte:  # Punkte dieser Kategorie neu einordnen
                if p.get("kategorie") == key:
                    p["kategorie"] = kategorie_erkennen(p["text"], self.stichworte) or ("lied" if p.get("titel") else "")
                    neu += 1
            if self.mikros is not None:
                with self.mikros.lock:
                    self.mikros.kategorien.pop(key, None)
                self.mikros.speichern()
            log.info("ABLAUF: Kategorie %s geloescht (%d Punkte neu eingeordnet)", key, neu)
            self._melden(f"Kategorie „{k['label']}“ gelöscht" + (f" – {neu} Punkt(e) neu eingeordnet" if neu else ""))
            self._liste_speichern()
        self._kategorien_speichern()

    def _punkt_neu(self, text: str, kategorie: str | None = None) -> dict:
        """Im Dock angelegter Punkt (steht nicht in der Ablauf-Datei, wird je Datei gemerkt)."""
        kat = kategorie if kategorie in self.kategorie_namen() else kategorie_erkennen(text, self.stichworte)
        titel = self._lieder_zu(text)
        if not kat and titel:
            kat = "lied"
        return {"text": text, "kategorie": kat, "kamera": KAMERA_STANDARD, "erledigt": False,
                "titel": titel, "medien": [], "eigen": True}

    def _lieder_zu(self, text: str) -> list[str]:
        """Liedtitel (normalisiert), die zu diesem Ablaufpunkt passen."""
        if self._abgleich is None:
            return []
        norm = normalisiere(text)
        titel = set()
        for m in BUCH_RE.finditer(norm):
            titel |= self._buch.get(m.group(1) + m.group(2), set())
        psalm = re.search(r"\bpsalm (\d+)\b", norm)
        if psalm:  # die Nummer entscheidet - "Psalm 24" ist nicht "Psalm 124"
            n = psalm.group(1)
            return sorted(titel | {t for t in self._titel if re.match(rf"psalm {n}\b", t)
                                   or re.search(rf"\bpsalm {n}$", t)})
        # Titel: Bezeichnung vor ":" ("Wochenlied:"), Liedbuch-Angaben, Klammern und
        # Strophenangaben weglassen
        rest = text.split(":", 1)[1] if ":" in text and len(text.split(":", 1)[0].split()) <= 3 else text
        rest = re.sub(r"\(.*?\)", " ", rest)
        rest = BUCH_RE.sub(" ", normalisiere(rest))
        rest = " ".join(w for w in rest.split() if not w.isdigit())
        if len(rest) >= 5:
            titel |= {t for t, _, _ in process.extract(rest, self._titel, scorer=fuzz.ratio,
                                                       score_cutoff=90, limit=5)}
            if len(rest) >= 12:  # Ablauf nennt die erste Zeile laenger als den Titel
                titel |= {t for t, _, _ in process.extract(rest, self._titel, scorer=fuzz.partial_ratio,
                                                           score_cutoff=96, limit=10) if len(t) >= 12}
        return sorted(titel)

    # --- Laden -----------------------------------------------------------------
    def _such_ordner(self) -> list[Path]:
        """Weitere Ordner mit Ablaeufen: der SongBeamer-Ordner (dort liegen die .col) und was in
        [ablauf] weitere_ordner steht. Dort zaehlen nur Dateien wie 261220.docx (JJMMTT...)."""
        ordner = [Path(o) for o in self.weitere_ordner]
        if self.medien_ordner:
            ordner.append(Path(self.medien_ordner))
        try:
            import sbplan
            ordner.append(Path(sbplan.sb_ordner()["daten"]))
        except Exception:
            pass
        gesehen, liste = {str(self.ordner.resolve()).casefold()}, []
        for o in ordner:
            k = str(o.resolve()).casefold()
            if k not in gesehen and o.is_dir():
                gesehen.add(k)
                liste.append(o)
        return liste

    def _ablauf_pfade(self) -> list[Path]:
        liste = []
        if self.ordner.is_dir():
            liste += [p for p in self.ordner.iterdir()
                      if p.suffix.lower() in (".docx", ".txt") and not p.name.startswith("~$")]
        for o in self._such_ordner():
            liste += [p for p in o.iterdir() if DATUM_DATEI_RE.match(p.name)]
        return sorted(liste, key=lambda p: p.stat().st_mtime, reverse=True)

    def dateien(self) -> list[str]:
        """Ablaeufe, neueste zuerst: aus dem Ablauf-Ordner nur der Name, aus den weiteren
        Ordnern der volle Pfad."""
        haupt = self.ordner.resolve() if self.ordner.is_dir() else None
        return [p.name if haupt and p.parent.resolve() == haupt else str(p) for p in self._ablauf_pfade()]

    def gespeicherte_listen(self) -> list[dict]:
        """Mit "Liste speichern" gemerkte Ablaeufe (neueste zuerst); da = die Ablauf-Datei gibt es noch."""
        dateien = set(self.dateien())
        aus = []
        try:
            pfade = list(self.listen_ordner.glob("*.json"))
        except OSError:
            pfade = []
        for q in pfade:
            try:
                zeit = q.stat().st_mtime
                d = self._listen_cache.get(q.name)
                if d is None or d[0] != zeit:  # nur neu lesen, wenn sich die Datei geaendert hat
                    d = (zeit, json.loads(q.read_text(encoding="utf-8")))
                    self._listen_cache[q.name] = d
                d = d[1]
            except (OSError, ValueError):
                continue
            if not isinstance(d, dict) or not d.get("datei") or not isinstance(d.get("punkte"), list):
                continue
            aus.append({"datei": d["datei"], "gespeichert": str(d.get("gespeichert", "")),
                        "ueberschrift": str(d.get("ueberschrift") or Path(d["datei"]).stem),
                        "da": d["datei"] in dateien})
        return sorted(aus, key=lambda x: x["gespeichert"], reverse=True)

    HOCHLADEN_MAX = 20 * 1024 * 1024

    def hochladen(self, name: str, daten: bytes) -> str:
        """Hochgeladene .docx in den Ablauf-Ordner legen; gibt den Dateinamen zurueck (zum Laden).
        Gleicher Name mit anderem Inhalt: " (2)" usw. anhaengen, nie ueberschreiben."""
        name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", Path(name or "").name).strip(" .")
        if not name.lower().endswith(".docx") or name.startswith("~$"):
            raise ValueError("Nur Word-Dateien (.docx)")
        if not daten.startswith(b"PK") or len(daten) > self.HOCHLADEN_MAX:
            raise ValueError("Keine gültige Word-Datei")
        if not self.ordner.is_dir():
            raise ValueError("Ablauf-Ordner nicht gefunden")
        ziel, n = self.ordner / name, 2
        while ziel.exists():
            try:
                if ziel.read_bytes() == daten:
                    return ziel.name
            except OSError:
                pass
            ziel = self.ordner / f"{Path(name).stem} ({n}).docx"
            n += 1
        tmp = ziel.with_name(ziel.name + ".neu")
        tmp.write_bytes(daten)
        tmp.replace(ziel)
        log.info("ABLAUF: hochgeladen: %s (%d Bytes)", ziel.name, len(daten))
        return ziel.name

    MEDIUM_MAX = 4 * 1024 ** 3  # Videos vom Handy koennen gross sein
    HANDY_MEDIEN = "Medien vom Handy"

    def medien_ablage(self) -> Path:
        """Ordner fuer Medien vom Handy: im Ablauf-Ordner (Kirche: OneDrive, also auf allen Rechnern; die
        Mediensuche findet ihn), sonst in SongBeamers Datenordner."""
        if self.ordner.is_dir():
            return self.ordner / self.HANDY_MEDIEN
        import sbplan
        return Path(sbplan.sb_ordner()["daten"]) / self.HANDY_MEDIEN

    def medium_ablegen(self, name: str, lesen, laenge: int) -> Path:
        """Bild/PowerPoint/Video/Ton vom Handy (Nutzer, 23.12.2026) stueckweise in die Ablage schreiben.
        lesen(n) -> bytes (HTTP-Rumpf). Nie ueberschreiben: gleicher Name -> " (2)" usw."""
        name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", Path(name or "").name).strip(" .")
        if Path(name).suffix.lower() not in MEDIEN_ENDUNGEN:
            raise ValueError("Nur Bilder, PowerPoint/PDF, Videos und Tondateien")
        if not 0 < laenge <= self.MEDIUM_MAX:
            raise ValueError("Datei zu groß")
        ablage = self.medien_ablage()
        ablage.mkdir(parents=True, exist_ok=True)
        ziel, n = ablage / name, 2
        while ziel.exists():
            ziel = ablage / f"{Path(name).stem} ({n}){Path(name).suffix}"
            n += 1
        tmp = ziel.with_name(ziel.name + ".teil")
        rest = laenge
        try:
            with open(tmp, "wb") as f:
                while rest > 0:
                    stueck = lesen(min(rest, 1 << 20))
                    if not stueck:
                        raise ValueError("Übertragung abgebrochen")
                    f.write(stueck)
                    rest -= len(stueck)
            tmp.replace(ziel)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        log.info("ABLAUF: vom Handy: %s (%d Bytes)", ziel, laenge)
        return ziel

    def laden(self, name: str) -> None:
        """Ablauf-Datei laden (mit den gemerkten Aenderungen) oder, mit
        name "liste:<datei>", eine gemerkte Liste, deren Datei es nicht mehr gibt."""
        if name.startswith(LISTE_PREFIX):
            self._gespeicherte_laden(name[len(LISTE_PREFIX):])
            return
        pfad = (self.ordner / name).resolve()
        if pfad.parent != self.ordner.resolve() and not (
                Path(name).is_absolute() and any(pfad == q.resolve() for q in self._ablauf_pfade())):
            pfad = Path("/gibt/es/nicht")
        if not pfad.is_file():
            self._melden(f"Datei nicht gefunden: {name}", fehler=True)
            return
        try:
            zeilen, texte = self._zeilen_ordnen(pfad)
        except (OSError, zipfile.BadZipFile, ElementTree.ParseError, KeyError) as fehler:
            self._melden(f"„{name}“ nicht lesbar: {fehler}", fehler=True)
            return
        if not zeilen:
            self._melden(f"„{name}“ ist leer", fehler=True)
            return
        self._aus_zeilen(name, zeilen, texte=texte)

    def _zeilen_ordnen(self, pfad: Path) -> tuple[list[str], dict[int, list[str]]]:
        """Zeilen der Datei -> (Ueberschrift + Punkte, Text je Punkt). Eine Zeile = ein Punkt; nur
        Aufzaehlungen, lange Texte und der Anhang werden Text zum Punkt (ordnen.py)."""
        import ordnen
        try:
            import gliederung
            eintraege = gliederung.lese_gliederung(pfad)  # mit Einrueckung
        except (OSError, zipfile.BadZipFile, ElementTree.ParseError, KeyError):
            raise
        except Exception as fehler:  # Einrueckung nicht lesbar: dann ohne
            log.warning("ABLAUF: Einrueckung von %s nicht gelesen: %s", pfad.name, fehler)
            eintraege = [{"text": z, "ebene": 0} for z in lese_zeilen(pfad)]
        eintraege = [{"text": " ".join(str(e["text"]).split()), "ebene": e.get("ebene", 0),
                      "tiefe": e.get("tiefe", 0), "liste": e.get("liste", False)}
                     for e in eintraege if str(e.get("text", "")).strip()]
        zeilen, texte = ordnen.ordnen(eintraege, self.ende_muster)
        weg = sum(len(t) for t in texte.values())
        if weg:
            log.info("ABLAUF: %d Zeilen als Text zu Punkten gelegt (Fliesstext/Eingerueckt/nach dem Ende)", weg)
        return zeilen, texte

    def _gespeicherte_laden(self, datei: str) -> None:
        """Gemerkte Liste ohne ihre Ablauf-Datei laden: die Punkte stehen in der Liste."""
        q = self.listen_ordner / (Path(datei).name + ".json")
        try:
            d = json.loads(q.read_text(encoding="utf-8"))
            texte = [str(g["text"]) for g in d["punkte"] if isinstance(g, dict) and not g.get("anfang")]
        except (OSError, ValueError, KeyError, TypeError) as fehler:
            self._melden(f"Gespeicherte Liste „{Path(datei).name}“ nicht lesbar: {fehler}", fehler=True)
            return
        ueberschrift = str(d.get("ueberschrift") or Path(datei).stem)
        log.info("ABLAUF: gespeicherte Liste '%s' (ohne Ablauf-Datei)", datei)
        self._aus_zeilen(str(d["datei"]), [ueberschrift] + texte,
                         startzeit=d.get("startzeit"), datum=d.get("datum"))

    def _aus_zeilen(self, name: str, zeilen: list[str],
                    startzeit: str | None = None, datum: str | None = None,
                    texte: dict[int, list[str]] | None = None) -> None:
        with self.lock:
            if self.gemeinsam() is not None:  # am Starter/anderen Rechner geaenderte Kategorien
                self._kategorien_laden()
                for k in self.kategorien:
                    self.standard_kameras.setdefault(k["key"], "")
            self.nr += 1
            # Zustand des bisherigen Punkts gilt nicht mehr (Video, Ton, Lied, Aufnahme)
            self._video_stoppen(zurueck=False)
            self._ton_stoppen()
            self._video_laeuft = False
            self._medium = None
            self._abgeblendet = None
            self._begonnen_bei = None
            self._soll_pos = self._soll_fuer = None
            self._aufnahme = None
            self.datei = name
            self.ueberschrift = zeilen[0]
            self.optionen, self._optionen_weg, self.fragen_offen = {}, set(), True
            self.kanal_namen, self.waren_an = {}, []
            # neuer Ablauf: SongBeamer und Mikros automatisch (Nutzerwunsch 22.12.2026)
            self.automatik = True
            if self.mikros is not None and not self.mikros.automatisch:
                self.mikros.befehl({"aktion": "mikro_auto", "wert": True})
            # Pop-up mit den Fragen nur beim ersten Laden dieses Ablaufs auf diesem Rechner
            schl = Path(name).name.casefold()
            self.fragen_popup = schl not in self._schon_geladen
            if self.fragen_popup:
                self._schon_geladen = [schl] + self._schon_geladen[:299]
            self.startzeit = startzeit or startzeit_finden(zeilen[:1]) or startzeit_finden(zeilen)
            self.datum = datum or self._datum_von(name, zeilen)
            self._startzeit_von_hand = bool(startzeit)
            self.punkte = []
            if self.anfang_szene:
                # erster Punkt: die Anfangsszene - 5 min vor Beginn von selbst, sonst mit Weiter
                self.punkte.append({"text": "Vor Beginn", "kategorie": "sonstiges", "kamera": self.anfang_szene,
                                    "erledigt": False, "titel": [], "medien": [], "anfang": True})
            self.lernen.listen_ordner = self.listen_ordner
            self.lernen.neu_lesen()
            for nr, z in enumerate(zeilen[1:], 1):
                punkt = self._punkt_aus_datei(z)
                if texte and texte.get(nr):
                    punkt["notiz"] = list(texte[nr])  # Fliesstext/Eingeruecktes dazu
                self.punkte.append(punkt)
            self.aktuell = None
            self._startzeit_offen = self.startzeit is not None
            self._datei_zeilen, self._datei_neu, self._datei_zeit = _datei_stand(zeilen, texte or {}), None, 0.0
            uebernommen = self._liste_anwenden()
            eigene = {p["text"] for p in self.punkte if p.get("eigen")}  # schon aus dem Text zum Punkt gemacht
            for p in self.punkte:
                if p.get("notiz"):
                    p["notiz"] = [z for z in p["notiz"] if z not in eigene]
            ohne = sum(1 for p in self.punkte if not p["kategorie"])
            log.info("ABLAUF geladen: %s (%d Punkte, Beginn %s%s)", name, len(self.punkte),
                     self.startzeit or "unbekannt", f", {ohne} ohne Kategorie" if ohne else "")
            self._melden(f"„{self.ueberschrift}“ geladen: {len(self.punkte)} Punkte"
                         + (f" – gespeicherte Änderungen übernommen ({uebernommen})" if uebernommen else "")
                         + ("" if self.startzeit else " – keine Startzeit gefunden, bitte oben eintragen"),
                         fehler=not self.startzeit)
            self._geaendert()
            nr = self.nr
        threading.Thread(target=self._medien_vorschlagen, args=(nr,), name="medien", daemon=True).start()
        if self.ki_modell:
            threading.Thread(target=self._ki_nachpruefen, args=(nr,), name="ki", daemon=True).start()
        if self.bibliothek_laden is not None:  # neue/geaenderte Lieder finden (dauert ~2 s)
            threading.Thread(target=self._bibliothek_neu, name="bibliothek", daemon=True).start()
        else:
            self.pruefung_anstossen()

    def _bibliothek_neu(self) -> None:
        try:
            abgleich = self.bibliothek_laden()
        except Exception as fehler:
            log.warning("ABLAUF: Liedbibliothek nicht neu gelesen: %s", fehler)
            self.pruefung_anstossen()
            return
        log.info("ABLAUF: Liedbibliothek neu gelesen (%d Lieder)", len(abgleich.bib.lieder))
        self.bereit(abgleich)  # ordnet die Punkte neu zu und stoesst die Pruefung an

    # --- Medien (Bilder/PowerPoint/Videos) je Punkt ---------------------------
    @staticmethod
    def _bestaetigte(p: dict) -> list[str]:
        return [m["datei"] for m in p.get("medien", []) if not m.get("vorschlag")]

    def _medien_dateien(self) -> list[Path]:
        """Alle Bilder/Praesentationen/Videos im SongBeamer-Ordner und im Ablauf-Ordner."""
        dateien, gesehen = [], set()
        for basis in (self.medien_ordner, self.ordner):
            if not basis or not Path(basis).is_dir():
                continue
            for ordner, unter, namen in os.walk(basis):
                unter[:] = [u for u in unter if u.lower() not in MEDIEN_ORDNER_AUSLASSEN
                            and (Path(ordner) / u).resolve() != _PLUGIN_ORDNER]  # nie das Plugin selbst (Stream-Deck-Symbole)
                for n in namen:
                    if Path(n).suffix.lower() in MEDIEN_ENDUNGEN:
                        pfad = Path(ordner) / n
                        if str(pfad).lower() not in gesehen:
                            gesehen.add(str(pfad).lower())
                            dateien.append(pfad)
        return dateien

    @staticmethod
    def medium_suchworte(text: str) -> list[str]:
        """Suchworte fuer einen Punkt, der ein Bild/eine Praesentation/ein Video erwaehnt -
        sonst []. Beispiel: "Bild Krippe zur Begruessung" -> ["krippe", "begruessung"]."""
        if not MEDIEN_WORT_RE.search(text):
            return []
        worte = re.findall(r"[a-zäöüß0-9]+", MEDIEN_WORT_RE.sub(" ", text.lower()))
        return [w for w in worte if len(w) >= 4 and w not in MEDIEN_FUELLWOERTER]

    # --- KI-Nachpruefung der offenen Punkte ---------------------------------------
    def _ki_offene(self) -> list[dict]:
        """Punkte aus der Datei, fuer die keine Regel eine Kategorie fand und die kein Mensch
        eingestellt hat (unter Sperre)."""
        return [p for p in self.punkte if not p["kategorie"] and not p.get("anfang") and not p.get("eigen")
                and not p.get("kategorie_hand") and not p.get("kategorie_gelernt") and not p["titel"]]

    def _ki_cache(self) -> dict:
        try:
            d = json.loads(self.ki_cache_datei.read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def _ki_nachpruefen(self, nr: int) -> None:
        """Eigener Faden nach dem Laden: offene Punkte der KI vorlegen und einordnen. Haelt sie eine Zeile
        fuer keinen Programmpunkt, wird das nur angezeigt - sie versteckt nie etwas (am 01.01.2027 war so
        ein Interview verschwunden). Umgekehrt prueft sie den Text unter den Punkten: Was doch ein
        Programmpunkt ist, wird einer."""
        import ki
        import ordnen
        with self.lock:
            if nr != self.nr:
                return
            texte = list(dict.fromkeys(p["text"] for p in self._ki_offene()))
            ueberschrift = self.ueberschrift
            # was hinter dem Nachspiel stand, sind Notizen (Nutzer, 02.01.2027): nie wieder Punkte daraus machen
            paare = list(dict.fromkeys((p["text"], z) for p in self.punkte for z in p.get("notiz") or []
                                       if len(z.split()) <= KI_TEXT_WORTE and not ordnen.ist_nachspiel(p["text"])))
        if not texte and not paare:
            return
        cache = self._ki_cache()
        fehlt = [t for t in texte if _ki_schluessel(t) not in cache]
        paare_fehlt = [x for x in paare if _ki_schluessel(*x) not in cache]
        if fehlt or paare_fehlt:
            vorhanden = ki.modelle()
            if vorhanden is None or not any(m == self.ki_modell or m.split(":")[0] == self.ki_modell for m in vorhanden):
                log.info("ABLAUF: KI-Nachpruefung uebersprungen (%s)", "Ollama laeuft nicht" if vorhanden is None
                         else f"Modell {self.ki_modell} fehlt")
            else:
                with self.lock:
                    self.ki_laeuft = True
                    self._geaendert(speichern=False)
                t0 = time.monotonic()
                try:
                    with self.lock:
                        kats = [(k["key"], k["label"], list(self.stichworte.get(k["key"], []))) for k in self.kategorien]
                    if fehlt:
                        erg = ki.ablauf_einordnen(ueberschrift, fehlt, self.ki_modell, timeout=300, kategorien=kats)
                        for t, x in zip(fehlt, erg):
                            cache[_ki_schluessel(t)] = x
                        self._ki_cache_schreiben(cache)
                    if paare_fehlt:
                        for x, ja in zip(paare_fehlt, ki.text_pruefen(paare_fehlt, self.ki_modell, timeout=300)):
                            cache[_ki_schluessel(*x)] = {"punkt": ja}
                        self._ki_cache_schreiben(cache)
                    log.info("ABLAUF: KI hat %d offene Punkte und %d Textzeilen geprueft (%.0f s)", len(fehlt),
                             len(paare_fehlt), time.monotonic() - t0)
                except Exception as fehler:
                    log.warning("ABLAUF: KI-Nachpruefung fehlgeschlagen: %s", fehler)
                finally:
                    with self.lock:
                        self.ki_laeuft = False
                        self._geaendert(speichern=False)
        self._ki_anwenden(nr, cache)

    def _ki_cache_schreiben(self, cache: dict) -> None:
        neu = self.ki_cache_datei.with_suffix(".tmp")
        neu.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
        neu.replace(self.ki_cache_datei)

    def _text_zu_punkt(self, i: int, text: str) -> bool:
        """Zeile aus dem Text von Punkt i als eigenen Punkt dahinter setzen (unter Sperre)."""
        p = self.punkte[i]
        if text not in (p.get("notiz") or []):
            return False
        p["notiz"] = [z for z in p["notiz"] if z != text]
        vorher = list(self.punkte)
        self.punkte.insert(i + 1, self._punkt_neu(text))
        self._indizes_umrechnen(vorher)
        return True

    def _kein_schritt(self) -> list[dict]:
        """Punkte, die die KI nicht fuer Programmpunkte haelt und die noch niemand eingestellt hat."""
        return [p for p in self.punkte if p.get("ki_kein_punkt") and not p.get("kategorie_hand")]

    def _kein_schritt_befehl(self, weg: bool) -> None:
        """Knoepfe unter dem Hinweis (unter Sperre): alle entfernen oder alle behalten (merkt sich die KI)."""
        betroffen = self._kein_schritt()
        if weg:
            for p in betroffen:
                i = next(j for j, q in enumerate(self.punkte) if q is p)
                if i != self.aktuell:
                    self._punkt_loeschen(i)
        else:
            cache = self._ki_cache()
            for p in betroffen:
                p.pop("ki_kein_punkt", None)
                cache[_ki_schluessel(p["text"])] = {**(cache.get(_ki_schluessel(p["text"])) or {}), "ablaufpunkt": True}
            try:
                self._ki_cache_schreiben(cache)
            except OSError as fehler:
                log.warning("ABLAUF: KI-Antworten nicht gemerkt: %s", fehler)
        log.info("ABLAUF: %d Zeilen, die die KI fuer keine Schritte haelt: %s", len(betroffen), "entfernt" if weg else "behalten")
        self._liste_speichern()

    def _ki_anwenden(self, nr: int, cache: dict) -> None:
        import ordnen
        with self.lock:
            if nr != self.nr:
                return
            gestartet = self.aktuell is not None and not self.punkte[self.aktuell].get("anfang")
            kats = self.kategorie_namen()
            eingeordnet, fraglich, neue = 0, 0, 0
            for p in list(self._ki_offene()):
                x = cache.get(_ki_schluessel(p["text"]))
                if not isinstance(x, dict):
                    continue
                if x.get("ablaufpunkt") is False:  # nur anzeigen, der Punkt bleibt
                    p["ki_kein_punkt"] = True
                    fraglich += 1
                if x.get("kategorie") in kats:
                    p["kategorie"], p["kategorie_ki"] = x["kategorie"], True
                    eingeordnet += 1
            if not gestartet:  # nie mitten im Gottesdienst Punkte dazu
                for p in list(self.punkte):
                    for z in [] if ordnen.ist_nachspiel(p["text"]) else reversed(list(p.get("notiz") or [])):
                        x = cache.get(_ki_schluessel(p["text"], z))
                        if isinstance(x, dict) and x.get("punkt") is True and z not in self._geloescht:
                            neue += self._text_zu_punkt(next(j for j, q in enumerate(self.punkte) if q is p), z)
            if eingeordnet or fraglich or neue:
                def zahl(n, einzahl, mehrzahl):
                    return [f"{n} {einzahl if n == 1 else mehrzahl}"] if n else []
                teile = zahl(eingeordnet, "Punkt eingeordnet", "Punkte eingeordnet") \
                    + zahl(neue, "Zeile aus dem Text zum Punkt gemacht", "Zeilen aus dem Text zu Punkten gemacht") \
                    + zahl(fraglich, "Zeile ist vielleicht kein Schritt", "Zeilen sind vielleicht keine Schritte")
                self._melden("KI: " + ", ".join(teile) + " – bitte kurz prüfen")
                log.info("ABLAUF: KI: %s", ", ".join(teile))
                self._geaendert()

    def _medien_vorschlagen(self, nr: int) -> None:
        """Nach dem Laden (eigener Faden): Erwaehnt ein Punkt ein Bild/eine PowerPoint/ein
        Video, in den Ordnern nach einer passenden Datei suchen und sie VORSCHLAGEN. Geoeffnet
        wird ein Vorschlag erst, wenn ihn jemand im Dock uebernimmt."""
        with self.lock:
            auftraege = [(i, self.medium_suchworte(p["text"])) for i, p in enumerate(self.punkte)
                         if not p.get("medien")]
        auftraege = [(i, w) for i, w in auftraege if w]
        if not auftraege:
            return
        try:
            dateien = self._medien_dateien()
        except OSError as fehler:
            log.warning("ABLAUF: Mediensuche: %s", fehler)
            return
        funde = {}
        for i, worte in auftraege:
            bewertet = []
            for d in dateien:
                stamm = d.stem.lower()
                treffer = sum(1 for w in worte if w in stamm)
                if treffer:
                    bewertet.append((treffer, -len(stamm), d))
            if bewertet:
                funde[i] = str(max(bewertet)[2])
        with self.lock:
            if self.nr != nr:
                return  # inzwischen ein anderer Ablauf geladen
            for i, datei in funde.items():
                if not self.punkte[i].get("medien"):
                    self.punkte[i]["medien"] = [{"datei": datei, "vorschlag": True}]
                    log.info("ABLAUF: Vorschlag fuer '%s': %s", self.punkte[i]["text"], Path(datei).name)
            if funde:
                self._geaendert()

    def _auswahl_ordner(self) -> list[Path]:
        ordner = [Path(o) for o in (self.medien_ordner, self.ordner) if o]
        for x in self.medien_ordner_extra:
            q = Path(x) if Path(x).is_absolute() or not self.medien_ordner else Path(self.medien_ordner) / x
            ordner.append(q.resolve())
        try:  # SongBeamers Video- und Hintergrund-Ordner (VideoBaseDir/HintergrundBaseDir), falls woanders
            import sbplan
            o = sbplan.sb_ordner()
            ordner += [Path(o[k]) for k in ("videos", "hintergrund") if o.get(k)]
        except Exception:
            pass
        aus, gesehen = [], []
        for x in ordner:  # doppelte und Unterordner bereits genannter weglassen
            if not x.is_dir():
                continue
            r = x.resolve()
            if not any(r == g or r.is_relative_to(g) for g in gesehen):
                aus.append(x)
                gesehen.append(r)
        return aus

    def _sb_plan_eintraege(self, fehler_zeigen: bool = False) -> list[dict]:
        """SongBeamers Plan fuer die Auswahl: wie in der App (plan_quelle: mit eben hinzugefuegten Liedern, die
        SongBeamer noch nicht in Autosave.col geschrieben hat), sonst direkt aus der Datei. Jedes Mal frisch gelesen."""
        import sbplan
        try:
            if self.plan_quelle is not None:
                return list(self.plan_quelle())
            return list(sbplan.aktueller_plan([self.ordner])[1])
        except Exception:
            if fehler_zeigen:
                raise
            return []

    def medien_auswahl(self, suche: str = "", hoechstens: int = 40) -> dict:
        """Fuer die Bildauswahl im Dock (HTTP-Faden, ohne Sperre): Bilder/Praesentationen/Videos
        aus dem SongBeamer-Ablaufplan (Autosave.col: was das Team dort vorbereitet hat) zuerst,
        dann aus den Medien-Ordnern - neueste zuerst. suche: Woerter, die alle im Pfad vorkommen."""
        worte = [w for w in re.split(r"\s+", suche.casefold().strip()) if w]
        passt = lambda pfad: all(w in str(pfad).casefold() for w in worte)
        eintraege, gesehen = [], set()

        def dazu(pfad: Path, quelle: str) -> None:
            k = str(pfad).casefold()
            if k in gesehen or not passt(pfad):
                return
            gesehen.add(k)
            try:
                zeit = pfad.stat().st_mtime
            except OSError:
                return
            eintraege.append({"name": pfad.name, "pfad": str(pfad), "typ": typ_von(str(pfad)),
                              "quelle": quelle, "zeit": zeit,
                              "ordner": pfad.parent.name})
        try:
            for it in self._sb_plan_eintraege(fehler_zeigen=True):
                if it.get("existiert") and Path(it["datei"]).suffix.lower() in MEDIEN_ENDUNGEN:
                    dazu(Path(it["datei"]), "SongBeamer-Ablaufplan")
        except Exception as fehler:  # sbplan fehlt oder Plan nicht lesbar: nur die Ordner
            log.debug("Bildauswahl ohne SongBeamer-Ablaufplan: %s", fehler)
        aus_plan = len(eintraege)
        dateien = []
        for basis in self._auswahl_ordner():
            for ordner, unter, namen in os.walk(basis):
                unter[:] = [u for u in unter if u.lower() not in MEDIEN_ORDNER_AUSLASSEN
                            and (Path(ordner) / u).resolve() != _PLUGIN_ORDNER]  # nie das Plugin selbst (Stream-Deck-Symbole)
                dateien += [Path(ordner) / n for n in namen if Path(n).suffix.lower() in MEDIEN_ENDUNGEN]
        for d in dateien:
            dazu(d, "Ordner")
        rest = sorted(eintraege[aus_plan:], key=lambda e: e["zeit"], reverse=True)
        liste = eintraege[:aus_plan] + rest
        return {"eintraege": liste[:hoechstens], "gesamt": len(liste),
                "ordner": [str(o) for o in self._auswahl_ordner()]}

    def medium_setzen(self, i: int, pfad: str) -> bool:
        """Datei aus der Bildauswahl an Punkt i haengen (unter Sperre)."""
        q = Path(pfad)
        if q.suffix.lower() not in MEDIEN_ENDUNGEN or not q.is_file() or not 0 <= i < len(self.punkte):
            return False
        p = self.punkte[i]
        p["medien"] = [m for m in p.get("medien", []) if not m.get("vorschlag")]
        if str(q).lower() not in (m["datei"].lower() for m in p["medien"]):
            p["medien"].append({"datei": str(q), "vorschlag": False})
        log.info("ABLAUF: '%s' bekommt %s", p["text"], q.name)
        self._medium_nachtraeglich(i, p)
        self._liste_speichern()
        return True

    def medium_waehlen(self, i: int) -> None:
        """Windows-Dialog "Datei oeffnen" fuer ein Bild/eine PowerPoint/ein Video zu Punkt i."""
        with self.lock:
            if self._dialog_offen:
                return
            self._dialog_offen = True
            nr = self.nr
            self._geaendert(speichern=False)
        threading.Thread(target=self._medium_dialog, args=(i, nr), name="medienwahl", daemon=True).start()

    def _medium_dialog(self, i: int, nr: int) -> None:
        wahl = ""
        start = next((str(o) for o in (self.medien_ordner, self.ordner) if o and Path(o).is_dir()), str(Path.home()))
        try:
            import tkinter
            from tkinter import filedialog
            root = tkinter.Tk()
            root.withdraw()
            root.attributes("-topmost", True)
            root.update()
            try:
                muster = " ".join("*" + e for e in sorted(MEDIEN_ENDUNGEN))
                wahl = filedialog.askopenfilename(
                    parent=root, title="Bild, PowerPoint oder Video für diesen Punkt wählen", initialdir=start,
                    filetypes=[("Bilder, Präsentationen, Videos", muster), ("Alle Dateien", "*.*")])
            finally:
                root.destroy()
        except Exception as fehler:
            log.warning("ABLAUF: Dateiwahl nicht moeglich: %s", fehler)
            with self.lock:
                self._melden(f"Dateiwahl nicht möglich: {fehler}", fehler=True)
        with self.lock:
            self._dialog_offen = False
            if wahl and Path(wahl).is_file() and self.nr == nr and 0 <= i < len(self.punkte):
                p = self.punkte[i]
                p["medien"] = [m for m in p.get("medien", []) if not m.get("vorschlag")]
                p["medien"].append({"datei": str(Path(wahl)), "vorschlag": False})
                log.info("ABLAUF: '%s' bekommt %s", p["text"], Path(wahl).name)
                self._medium_nachtraeglich(i, p)
                self._liste_speichern()
            self._geaendert()

    def _medium_nachtraeglich(self, i: int, p: dict, vorschlag: bool = False) -> None:
        """Am laufenden Punkt kam ein Medium dazu/weg (unter Sperre): nur vorbereiten, solange dort noch
        nichts zu sehen ist. Laeuft dort schon das Lied (oder ein Video), wartet es auf den
        naechsten Punktwechsel - sonst laedt SongBeamer mitten im Lied das Bild (25.12.2026)."""
        if i != self.aktuell or self._video_laeuft or self._begonnen_bei == i:
            return
        if (self._medium_gezeigt if vorschlag else self._medium is not None):
            return  # es laeuft schon ein Medium dieses Punkts
        self._medium_oeffnen(p)

    def _medium_oeffnen(self, p: dict) -> bool:
        """Punkt kommt dran und hat ein Bild/eine PowerPoint: gleich in SongBeamer oeffnen.
        Gezeigt wird es erst mit dem naechsten Druck auf Weiter (wie bei Liedern)."""
        self._medium, self._medium_gezeigt, self._seite_beim_druck = None, False, None
        self._pp_seite = 0
        sb = self.songbeamer
        med = self._bestaetigte(p)
        if med and typ_von(med[0]) == "audio" and self.songbeamer_koppeln() and self.ton_quelle is not None:
            self._medium = 0  # Ton: SongBeamer hat keinen Fernbefehl dafuer, das Plugin spielt ihn mit Weiter
            return True
        if sb is None or not self.songbeamer_koppeln() or not med or not sb.zustand()["verbunden"]:
            return False
        self._medium = 0
        if Path(med[0]).name.lower() != sb.zustand()["datei"].lower():  # sonst schon vorbereitet
            sb.senden("LoadItem", med[0])
            log.info("ABLAUF: %s in SongBeamer geöffnet (noch nicht gezeigt)", Path(med[0]).name)
        return True

    # --- Weiterschalten --------------------------------------------------------
    def _heute(self) -> str:
        """Der Tag, der fuer den Ablauf als "heute" gilt: nach Mitternacht (Christmette, Silvester) noch bis
        GOTTESDIENST_DAUER_H nach der Startzeit der Tag des Ablaufs - sonst schaltete die Automatik ab 0:00
        nichts mehr und das Dock nannte den laufenden Ablauf "vergangen" (25.12.2026)."""
        heute = datetime.date.today()
        if self.datum and self.startzeit:
            try:
                h, m = map(int, self.startzeit.split(":"))
                beginn = datetime.datetime.combine(datetime.date.fromisoformat(self.datum), datetime.time(h, m))
            except ValueError:
                return heute.isoformat()
            if beginn.date() < heute and datetime.datetime.now() < beginn + datetime.timedelta(hours=GOTTESDIENST_DAUER_H):
                return self.datum
        return heute.isoformat()

    def begonnen(self) -> bool:
        """Erst ab der Startzeit (am Tag des Ablaufs) wird automatisch weitergeschaltet."""
        if not self.startzeit:
            return False
        heute = self._heute()
        if self.datum and self.datum != heute:
            return False
        h, m = map(int, self.startzeit.split(":"))
        return datetime.datetime.now() >= datetime.datetime.combine(datetime.date.fromisoformat(heute), datetime.time(h, m))

    def anfang_ab(self) -> datetime.datetime | None:
        """Ab wann die Anfangsszene gezeigt wird (Startzeit minus Vorlauf), am Tag des Ablaufs."""
        if not self.startzeit or not self.anfang_szene:
            return None
        tag = datetime.date.fromisoformat(self.datum) if self.datum else datetime.date.today()
        h, m = map(int, self.startzeit.split(":"))
        return datetime.datetime.combine(tag, datetime.time(h, m)) - datetime.timedelta(minutes=self.anfang_vorlauf_min)

    def stream_start_ab(self) -> datetime.datetime | None:
        """Ab wann der Stream von selbst startet (Startzeit minus Vorlauf), am Tag des Ablaufs."""
        if not self.startzeit or self.stream_start_vor_min <= 0:
            return None
        tag = datetime.date.fromisoformat(self.datum) if self.datum else datetime.date.today()
        h, m = map(int, self.startzeit.split(":"))
        return datetime.datetime.combine(tag, datetime.time(h, m)) - datetime.timedelta(minutes=self.stream_start_vor_min)

    def _stream_schluessel(self) -> str:
        return f"{self.datei}|{self.datum}|{self.startzeit}"

    def stream_start_geplant(self) -> str | None:
        """Uhrzeit "HH:MM", zu der der Stream von selbst startet - nur wenn das heute noch ansteht."""
        ab = self.stream_start_ab()
        s = self._stream_schluessel()
        if (ab is None or ab.date() != datetime.date.today() or s in (self._stream_start_fuer, self._stream_start_aus_fuer)
                or self.sendung.get("stream") or datetime.datetime.now() >= ab + datetime.timedelta(minutes=self.stream_start_vor_min + 30)
                or (self.punkte and all(p["erledigt"] for p in self.punkte))):
            return None
        return ab.strftime("%H:%M")

    def _stream_start_pruefen(self) -> None:
        """Spaetestens x min vor Beginn: Stream starten, wenn er nicht laeuft (einmal je Ablauf -
        wer ihn danach von Hand beendet, dem startet er nicht wieder). Unter Sperre."""
        ab = self.stream_start_ab()
        if ab is None or self.sendung.get("stream") is not False or self.stream_start_geplant() is None:
            return
        if datetime.datetime.now() < ab:
            return
        self._stream_start_fuer = self._stream_schluessel()
        self._stream_start_offen = True
        self._geaendert()  # gemerkt, auch ueber einen Neustart des Liedfilters

    def _anfang_schluessel(self) -> str:
        return f"{self.datei}|{self.datum}|{self.startzeit}"

    def _anfang_pruefen(self) -> None:
        """Erster Punkt "Vor Beginn" (Anfangsszene): x Minuten vor der Startzeit kommt er von
        selbst dran - nur solange noch kein Punkt dran war und hoechstens bis eine halbe Stunde
        nach der Startzeit (Neustart mitten im Gottesdienst). Von Hand geht es mit Weiter."""
        ab = self.anfang_ab()
        if ab is None or not self.punkte or not self.punkte[0].get("anfang"):
            return
        if not (self.kameras_schalten() or self.automatik):
            return  # beides von Hand
        schluessel = self._anfang_schluessel()
        jetzt = datetime.datetime.now()
        if (self._anfang_fuer == schluessel or self.aktuell is not None or any(p["erledigt"] for p in self.punkte)
                or not ab <= jetzt < ab + datetime.timedelta(minutes=self.anfang_vorlauf_min + 30)):
            return
        self._anfang_fuer = schluessel
        self._setze_aktuell(0, f"{self.anfang_vorlauf_min:g} min vor Beginn")
        self._geaendert()

    def standard_kamera(self, p: dict) -> str:
        """Kamera, wenn am Punkt keine eigene gewaehlt ist: erst ein Stichwort im Text
        ("Musik zur Austeilung" -> Abendmahl), sonst die Standardkamera der Kategorie."""
        text = p["text"].lower()
        for wort, szene in self.stichwort_kameras.items():
            if wort.lower() in text:
                return szene
        return self.standard_kameras.get(p["kategorie"], "")

    def kamera_von(self, p: dict) -> str:
        if p["kamera"] == KAMERA_KEINE:
            return ""
        kamera = p["kamera"] or self.standard_kamera(p)
        return "" if kamera == KAMERA_KEINE else kamera

    def kameras_schalten(self) -> bool:
        """Schalter "Kameras": unabhaengig vom Schalter "SongBeamer"."""
        return self.kameras_auto

    def songbeamer_koppeln(self) -> bool:
        """Schalter "SongBeamer" (intern: automatik): Ablauf und SongBeamer arbeiten zusammen -
        Lied oeffnen, Folien weiterschalten, erkanntes Lied/Liedende schalten den Ablauf."""
        return self.automatik

    def _lied_datei(self, p: dict) -> str | None:
        """Die .sng-Datei, die SongBeamer fuer diesen Punkt oeffnen soll (oder None). Steht das
        Lied im SongBeamer-Ablaufplan, genau diese Datei (nicht der beste Treffer). Im Ablauf von Hand
        gewaehlt (lied_hand, Nutzer 24.12.2026) geht vor."""
        if p.get("lied_hand") and self._gewaehlt(p):
            return self._gewaehlt(p)
        sb = self._sb_von(p)
        if sb and sb.get("datei") and Path(sb["datei"]).is_file():
            return sb["datei"]
        gewaehlt = self._gewaehlt(p)  # im Fragen-Kasten / am Starter gewaehlt: kein Raten
        if gewaehlt:
            return gewaehlt
        if self.pruefung.get("plan"):
            # Es gibt einen SongBeamer-Ablaufplan, aber das Lied steht nicht darin: das hat meist
            # einen Grund (bewusst weggelassen, anderes Stueck) - dann nichts Geratenes oeffnen.
            return None
        if not self._titel_von(p):
            return None
        if p["kategorie"] not in ("lied", "") and not PSALM_ODER_NUMMER_RE.search(p["text"]):
            # z. B. "Glaubensbekenntnis": gibt es auch als Lied, ist hier aber Liturgie.
            # "Psalm 24 (EG 712)" dagegen wird als .sng mit Text gezeigt -> oeffnen
            return None
        import liederindex
        kand = self._kandidaten(p)
        if kand and liederindex.sicher(kand):  # eindeutig nach Lied-Statistik / Psalm im Wechsel
            return kand[0]["datei"]
        # mehrere Treffer: bevorzugt ein Titel, der ganz im Ablauftext steht ("Psalm 24", nicht
        # "Psalm 24 mit Kindergottesdienst"), davon der laengste
        norm = normalisiere(p["text"])
        im_text = [t for t in p["titel"] if re.search(rf"\b{re.escape(t)}\b", norm)]
        return self._titel_datei.get(max(im_text or p["titel"], key=len))

    def _warnungen(self, p: dict) -> list[str]:
        """Warnungen des Punkts. Schaltet das Plugin SongBeamer und springt selbst durch die gewuenschten
        Strophen, ist egal, was SongBeamer sonst noch zeigen wuerde (Nutzer, 24.12.2026: „macht kein Sinn“)."""
        w = list(p.get("warnungen") or [])
        if self.automatik and any(STROPHEN_HINWEIS_RE.search(x) for x in w):
            s = self._strophen(p)
            if s and s["quelle"] in ("eigen", "ablauf") and s["soll"] and not s["nicht_da"]:
                w = [x for x in w if not STROPHEN_HINWEIS_RE.search(x)]
        return w

    def _offene_warnungen(self, p: dict) -> list[str]:
        """Warnungen des Punkts ohne die im Dock weggeklickten (z. B. Instrumentalstueck, das
        bewusst nicht im SongBeamer-Ablaufplan steht)."""
        weg = set(p.get("quittiert") or [])
        return [w for w in self._warnungen(p) if w not in weg]

    def _ist_lied_des_punkts(self, p: dict, dateiname: str) -> bool:
        """Zeigt/oeffnet SongBeamer (Dateiname) das Lied dieses Punkts?"""
        if not dateiname:
            return False
        sb = self._sb_von(p)
        if sb and sb.get("datei") and Path(sb["datei"]).name.lower() == dateiname.lower():
            return True
        gewaehlt = self._gewaehlt(p)  # von Hand/im Fragen-Kasten gewaehlt (Titel kann ganz anders lauten)
        if gewaehlt and Path(gewaehlt).name.lower() == dateiname.lower():
            return True
        titel = self._datei_titel.get(dateiname.lower(), "")
        return bool(titel) and titel in self._titel_von(p)

    def _strophen(self, p: dict) -> dict | None:
        """Strophenfolge eines Liedpunkts (siehe strophen.py): None ohne .sng.
        sb_folge = Folien, wie SongBeamer sie zeigt; soll = Folien, wie sie gezeigt werden sollen
        (nur solche, die es in SongBeamers Folge gibt); soll_teil = Index in namen je Folie."""
        import sbplan
        import strophen as st
        sb = self._sb_von(p) or {}
        pfad = sb.get("datei") or self._lied_datei(p)
        if not pfad or Path(pfad).suffix.lower() != ".sng":
            return None
        try:
            info = sbplan.sng_info(pfad)
            sb_folge = sbplan.folien_folge(pfad, sb.get("vers_order"), sb.get("vers_stop"))
        except Exception as fehler:
            log.debug("Strophen von %s nicht gelesen: %s", pfad, fehler)
            return None
        if not any(n for n, z in info["teile"] if z):
            return None  # gar keine Ueberschriften (Vers/Refrain): keine Folge, einfach blaettern
        sb_namen = [n for n, k in sb_folge if k == 1]  # Teile, wie SongBeamer sie zeigt
        namen, quelle, fehlt = None, "songbeamer", []
        if p.get("folge"):
            namen, quelle = [n for n in (st._name_zu(info, x) for x in p["folge"]) if n is not None], "eigen"
        else:
            nummern = sbplan.strophen_aus_text(p["text"])
            if nummern and any(st.vers_nr(info, n) is not None for n in st.teilnamen(info)):
                namen, fehlt = st.aus_strophen(info, nummern)
                quelle = "ablauf"
        if not namen:
            # SongBeamers Folge - nur ein Refrain, aber mehrere Strophen: Refrain nach jeder Strophe
            # (steht er vor der ersten Strophe, beginnt das Lied mit ihm)
            namen = st.mit_refrain(info, sb_namen)
            quelle = "songbeamer" if namen == sb_namen else "refrain"
        soll, soll_teil = [], []
        anzahl = {n: z for n, z in reversed(info["teile"])}
        for j, n in enumerate(namen):
            for k in range(1, anzahl.get(n, 0) + 1):
                if (n, k) in sb_folge:
                    soll.append((n, k))
                    soll_teil.append(j)
        vorhanden = {n for n, _ in sb_folge}
        return {"pfad": pfad, "sb_folge": sb_folge, "namen": namen, "quelle": quelle, "fehlt": fehlt,
                "soll": soll, "soll_teil": soll_teil, "anzahl": anzahl,
                "nicht_da": [n for n in dict.fromkeys(namen) if n not in vorhanden],
                "abweichend": namen != sb_namen and bool(soll), "sb_text": st.text(sb_namen, info), "info": info}

    def _naechste_folie(self, p: dict, z: dict) -> dict | None:
        """Was der naechste Weiter-Druck im laufenden Lied zeigt: {teil, k, n, seite, pos, sprung}
        oder {"ende": True} (gewaehlte Strophen durch) - None: unbekannt (alte Logik)."""
        s = self._strophen(p)
        if s is None:
            return None
        seite = self._sb_seite(z) or 0
        if s["abweichend"]:
            pos = self._soll_pos if self._soll_fuer == (self.aktuell, z["datei"].lower()) else None
            np = 0 if pos is None else pos + 1
            if np >= len(s["soll"]):
                return {"ende": True}
            teil, k = s["soll"][np]
            st = __import__("strophen")
            ziel = st.seite_fuer(s["sb_folge"], (teil, k), seite)
            return {"teil": st.anzeige(s["info"], teil), "k": k, "n": s["anzahl"].get(teil, 1), "seite": ziel, "pos": np,
                    "sprung": ziel != seite + 1}
        if seite < len(s["sb_folge"]):
            teil, k = s["sb_folge"][seite]
            return {"teil": __import__("strophen").anzeige(s["info"], teil), "k": k, "n": s["anzahl"].get(teil, 1), "seite": seite + 1, "pos": None, "sprung": False}
        return None

    def naechste_sb_seite(self) -> int | None:
        """SongBeamer-Folie, die der naechste Weiter-Druck laut Ablauf zeigt - fuer die sanfte Markierung im
        SongBeamer-Teil der App (Nutzer, 24.12.2026: wichtig, wenn der Refrain im Lied nur einmal steht).
        None: Automatik aus, kein Lied-Punkt, SongBeamer zeigt ein anderes Lied oder das Lied ist durch."""
        with self.lock:
            if not self.automatik or self.aktuell is None or self.songbeamer is None:
                return None
            z = self.songbeamer.zustand()
            p = self.punkte[self.aktuell]
            try:
                soll = self._lied_datei(p)
            except Exception:
                return None
            if not soll or not z.get("datei") or Path(soll).name.lower() != str(z["datei"]).lower():
                return None
            nf = self._naechste_folie(p, z)
            return nf.get("seite") if nf and not nf.get("ende") and nf.get("seite") else None

    def _folien_anzahl(self, p: dict, dateiname: str) -> int | None:
        """Wie viele Folien SongBeamer fuer dieses Lied zeigt - jedes Mal frisch aus der Datei
        (geaenderte Lieder zaehlen sofort), mit der Strophenfolge aus dem SongBeamer-Ablaufplan
        bzw. der Datei (#VerseOrder, STOP)."""
        try:
            import sbplan
            sb = p.get("sb")
            if sb and sb.get("datei") and Path(sb["datei"]).name.lower() == dateiname.lower():
                return sbplan.folienzahl(sb["datei"], sb.get("vers_order"), sb.get("vers_stop")) or None
            pfad = self._name_pfad.get(dateiname.lower())
            if pfad:
                return sbplan.folienzahl(pfad) or None
        except Exception as fehler:
            log.debug("Folienzahl von %s nicht gelesen: %s", dateiname, fehler)
        return self._datei_folien.get(dateiname.lower())

    # --- Abgleich mit dem SongBeamer-Ablaufplan ----------------------------------
    def pruefung_anstossen(self, sofort: bool = True) -> None:
        """Pruefung im Hintergrund starten (wenn nicht schon eine laeuft)."""
        with self.lock:
            if self._pruefung_laeuft or not self.punkte or (not sofort and time.monotonic() < self._pruefung_um):
                return
            self._pruefung_laeuft = True
            self._pruefung_um = time.monotonic() + PRUEF_ABSTAND_S
        threading.Thread(target=self._pruefen, name="planpruefung", daemon=True).start()

    def _pruefen(self) -> None:
        try:
            self._pruefen_jetzt()
        except Exception as fehler:
            log.warning("ABLAUF: Pruefung gegen SongBeamer-Ablaufplan fehlgeschlagen: %s", fehler)
            with self.lock:
                self.pruefung = {"global": [f"Prüfung nicht möglich: {fehler}"],
                                 "zeit": datetime.datetime.now().strftime("%H:%M"), "plan": ""}
                self._geaendert(speichern=False)
        finally:
            with self.lock:
                self._pruefung_laeuft = False

    def _pruefen_jetzt(self) -> None:
        import sbplan
        with self.lock:
            nr = self.nr
            punkte = [(p["text"], p["kategorie"], bool(p["titel"]), bool(p.get("anfang")) or self._ohne_lied(p)) for p in self.punkte]
            gewaehlt = [bool(self._gewaehlt(p)) for p in self.punkte]
            hand = [self._gewaehlt(p) if p.get("lied_hand") else None for p in self.punkte]
            datum = self.datum
        col, items = sbplan.aktueller_plan([self.ordner])
        lieder = [e for e in items if e.get("typ") == "lied"]
        allgemein: list[str] = []
        if col is None:
            allgemein.append("SongBeamer-Ablaufplan nicht gefunden – Lieder werden über den Titel gesucht")
        elif not lieder:
            allgemein.append("Im SongBeamer-Ablaufplan stehen keine Lieder")
        zuordnung: list[dict | None] = []
        warnungen: list[list[str]] = []
        vorschlaege: list[dict | None] = []  # Lied ueber einen Strophenanfang gefunden: Frage im Dock
        benutzt: set[int] = set()
        for (text, kat, hat_titel, anfang), hat_wahl, von_hand in zip(punkte, gewaehlt, hand):
            zu, w = None, []
            nummer = PSALM_ODER_NUMMER_RE.search(text) or sbplan.buch_nummer_aus_text(text)
            if not anfang and (hat_titel or nummer or von_hand) and lieder:
                frei = [e for e in lieder if id(e) not in benutzt] or lieder
                e = None
                ps = re.search(r"\bpsalm\s*(\d+)\b", text, re.I)
                if von_hand:  # im Ablauf gewaehlt: nur genau diese Datei zaehlt
                    e = next((x for x in frei if x.get("datei") and Path(x["datei"]).name.lower()
                              == Path(von_hand).name.lower()), None) or False
                elif ps:  # "Psalm 24 (EG 712)" -> "Ps 24 mit Antiphon.sng"
                    e = next((x for x in frei if x.get("datei") and re.search(
                        rf"\bps(?:alm)?\.?\s*{ps.group(1)}\b", Path(x["datei"]).stem, re.I)), None)
                if e is None:
                    e = sbplan.suche_im_plan(frei, None, text)
                if e is False:
                    e = None
                if e is not None:
                    benutzt.add(id(e))
                    zu = {"datei": e["datei"], "vers_order": e.get("vers_order"),
                          "vers_stop": bool(e.get("vers_stop")), "caption": e.get("caption_anzeige", "")}
                    w = sbplan.pruefe_lied(e["datei"], e.get("vers_order"), e.get("vers_stop"),
                                           sbplan.strophen_aus_text(text))
                elif hat_wahl:
                    w = ["fehlt im SongBeamer-Ablaufplan – die gewählte Datei wird geöffnet"]
                elif kat == "lied" and (hat_titel or nummer) or nummer:
                    w = ["fehlt im SongBeamer-Ablaufplan – wird nicht geöffnet"]
            v = None
            if zu is None and not anfang and not von_hand and not hat_wahl and lieder:
                v = sbplan.suche_strophenanfang([e for e in lieder if id(e) not in benutzt] or lieder, text)
            zuordnung.append(zu)
            warnungen.append(w)
            vorschlaege.append(v and {"datei": v["eintrag"]["datei"], "strophe": v["strophe"], "strophen": v["strophen"]})
        uebrig = [e for e in lieder if id(e) not in benutzt]
        ki_frei = tuple(sorted({str(e["datei"]) for e in uebrig if str(e.get("datei") or "").lower().endswith(".sng")}))
        ki_offen = []
        for i, ((text, kat, _, anfang), hat_wahl, von_hand) in enumerate(zip(punkte, gewaehlt, hand)):
            if kat == "lied" and not (anfang or hat_wahl or von_hand or zuordnung[i] or vorschlaege[i]):
                if (text, ki_frei) not in self._ki_lieder:
                    # Schon bei mehr freien Liedern keins gefunden: bei weniger erst recht nicht
                    if not any(z == text and d is None and set(ki_frei) <= set(f) for (z, f), d in list(self._ki_lieder.items())):
                        ki_offen.append(text)
                elif self._ki_lieder[text, ki_frei]:
                    vorschlaege[i] = {"datei": self._ki_lieder[text, ki_frei], "strophe": None, "strophen": None, "ki": True}
        gesucht = sum(1 for w, zu in zip(warnungen, zuordnung) if zu or w)
        anderer_plan = bool(lieder and gesucht >= 2 and not any(zuordnung))
        # Fehlt ein Lied: die freien Lieder des offenen SongBeamer-Plans zum Antippen anbieten (Nutzer, 25.12.2026) -
        # nur wenn der Plan zu diesem Gottesdienst gehört: andere Lieder passen schon oder der Ablauf ist von heute,
        # nie bei einem vergangenen Ablauf oder dem Plan eines anderen Gottesdienstes
        heute = self._heute()
        gehoert = bool(col is not None and uebrig and not anderer_plan and not (datum and datum < heute)
                       and (any(zuordnung) or datum == heute))
        frei = [{"pfad": str(e["datei"]), "name": sbplan.anzeige(Path(e["datei"]).stem)}
                for e in uebrig if e.get("datei")] if gehoert else []
        if anderer_plan:
            # Kein einziges Lied passt: SongBeamer hat den Plan eines anderen Gottesdienstes offen
            with self.lock:
                passend = self.col_pfad()
                if passend is not None and self.datei:  # gleichnamige .col (auch von Hand angelegt) zuerst
                    gleich = passend.with_name(Path(self.datei).stem + ".col")
                    passend = gleich if gleich.is_file() else passend
            hinweis = "SongBeamer hat einen anderen Ablaufplan offen"
            if passend is not None and passend.is_file():
                hinweis += f" – öffne in SongBeamer „{passend.name}“ (im Ordner {passend.parent.name})"
            allgemein.insert(0, hinweis + ". Die Hinweise an den Liedern beziehen sich auf den offenen Plan.")
        if uebrig and col is not None:
            namen = ", ".join(sbplan.anzeige(Path(e["datei"]).stem) if e.get("datei") else e.get("caption_anzeige", "")
                              for e in uebrig[:4])
            allgemein.append(f"Im SongBeamer-Ablaufplan, aber nicht im Ablauf: {namen}"
                             + (f" und {len(uebrig) - 4} weitere" if len(uebrig) > 4 else ""))
        with self.lock:
            if self.nr != nr or len(self.punkte) != len(punkte):
                self._pruefung_um = 0.0  # Liste hat sich inzwischen geaendert: bald nochmal
                return
            def bild() -> list:
                return [(p.get("sb"), p.get("warnungen"), p.get("vorschlag")) for p in self.punkte]
            vorher = (self.pruefung.get("global"), bild())
            for p, zu, w, v in zip(self.punkte, zuordnung, warnungen, vorschlaege):
                p["sb"], p["warnungen"], p["vorschlag"] = zu, w, v
            frei_vorher = self.pruefung.get("frei")
            self.pruefung = {"global": allgemein, "zeit": datetime.datetime.now().strftime("%H:%M"),
                             "plan": col.name if col else "", "frei": frei}
            if frei != frei_vorher:
                self._geaendert(speichern=False)
            if vorher != (allgemein, bild()):
                anzahl = sum(1 for w in warnungen if w)
                log.info("ABLAUF: SongBeamer-Ablaufplan geprueft: %d Zuordnungen, %d Punkte mit Warnung%s",
                         sum(1 for z in zuordnung if z), anzahl, f", {len(allgemein)} allgemein" if allgemein else "")
                self._geaendert(speichern=False)
            if (self.ki_modell and ki_offen and frei and ki_frei and not self._ki_lieder_laeuft and self._ki_erlaubt()):
                self._ki_lieder_laeuft = True
                threading.Thread(target=self._ki_lieder_suchen, args=(nr, list(dict.fromkeys(ki_offen)), ki_frei),
                                 name="ki-lieder", daemon=True).start()

    def _ki_erlaubt(self) -> bool:
        """Nie im Gottesdienst und nie, waehrend OBS sendet oder aufnimmt: das Modell braucht viel Rechenzeit."""
        return not (self.im_gottesdienst() or self.sendung.get("stream") or self.sendung.get("aufnahme"))

    def _ki_lieder_suchen(self, nr: int, zeilen: list[str], frei: tuple[str, ...]) -> None:
        """Eigener Faden: Liedzeilen, zu denen der normale Abgleich nichts findet, der lokalen KI vorlegen (Nutzer,
        25.12.2026). Findet z. B. uebersetzte Titel, raet aber auch daneben - deshalb nur eine Frage im Dock."""
        import ki
        import sbplan
        gefunden = 0
        try:
            vorhanden = ki.modelle()
            if vorhanden is None or not any(m == self.ki_modell or m.split(":")[0] == self.ki_modell for m in vorhanden):
                log.info("ABLAUF: KI-Liedsuche uebersprungen (Ollama oder Modell %s fehlt)", self.ki_modell)
                for z in zeilen:
                    self._ki_lieder[z, frei] = None
                return
            lieder = [(sbplan.anzeige(Path(d).stem), [f[0][0] for f in sbplan.sng_info(d)["texte"] if f and f[0]]) for d in frei]
            for n, z in enumerate(zeilen):
                with self.lock:
                    if nr != self.nr or not self._ki_erlaubt():
                        return
                self._ki_lieder[z, frei] = None  # auch nach einem Fehler nicht alle 20 s neu fragen
                i = ki.lied_finden(z, lieder, self.ki_modell, behalten=0 if n == len(zeilen) - 1 else "1m")
                self._ki_lieder[z, frei] = None if i is None else frei[i]
                gefunden += i is not None
            log.info("ABLAUF: KI-Liedsuche: %d Zeilen, %d Vorschlaege", len(zeilen), gefunden)
        except Exception as fehler:
            log.warning("ABLAUF: KI-Liedsuche fehlgeschlagen: %s", fehler)
        finally:
            with self.lock:
                self._ki_lieder_laeuft = False
                if gefunden:
                    self._pruefung_um = 0.0  # Vorschlaege gleich uebernehmen

    def _lied_oeffnen(self, p: dict) -> bool:
        """Kommt ein Liedpunkt dran: das Lied in SongBeamer oeffnen. Der Text erscheint erst
        mit dem naechsten Druck auf Weiter (wie die Pfeiltaste in SongBeamer).
        True = der Punkt hat ein Lied (jetzt geoeffnet oder schon offen)."""
        sb = self.songbeamer
        if sb is None or not self.songbeamer_koppeln():
            return False
        datei = self._lied_datei(p)
        z = sb.zustand()
        if not datei or not z["verbunden"]:
            return False
        if self._ist_lied_des_punkts(p, z["datei"]):
            return True  # schon offen (vorbereitet) - nicht neu laden, sonst ginge die Folie verloren
        self._lied_fertig = None
        sb.senden("LoadItem", datei)
        self._gezaehlt = (Path(datei).name.lower(), 0)
        log.info("ABLAUF: Lied in SongBeamer geöffnet: %s", Path(datei).name)
        return True

    def plan_lieder(self) -> list[dict]:
        """Die Lieder des geladenen Ablaufs fuer das Liedfilter-Bedienfeld (thread-sicher):
        je Punkt mit Lied: index, text, titel (normalisierte Titel), datei (.sng, die geoeffnet
        wuerde, oder ""), erledigt, aktuell."""
        with self.lock:
            return [{"index": i, "text": p["text"], "titel": list(self._titel_von(p)),
                     "datei": self._lied_datei(p) or "", "erledigt": bool(p["erledigt"]),
                     "aktuell": i == self.aktuell, "warnungen": self._offene_warnungen(p),
                     "aus_songbeamer_plan": bool(self._sb_von(p))}
                    for i, p in enumerate(self.punkte) if self._titel_von(p) or self._sb_von(p)]

    def _naechstes_vorbereiten(self, ab: int) -> None:
        """Punkt ohne eigenes Lied/Bild (z. B. Lesung) ist dran und SongBeamer zeigt nichts
        (Schwarz): schon das naechste Lied oder Bild aus dem Ablauf oeffnen - noch nicht zeigen.
        Zeigt SongBeamer gerade etwas, bleibt es, wie es ist."""
        sb = self.songbeamer
        if sb is None or not self.songbeamer_koppeln():
            return
        z = sb.zustand()
        if not z["verbunden"] or not (z["schwarz"] or not z["datei"]):
            return
        for q in self.punkte[ab:]:
            if q["erledigt"]:
                continue
            lied = self._lied_datei(q)
            # wie beim Drankommen: erst das Bild, dann das Lied (Ton spielt das Plugin, nichts zu oeffnen)
            datei = ([m for m in self._bestaetigte(q) if typ_von(m) != "audio"] or [lied])[0]
            if not datei:
                continue
            if Path(datei).name.lower() != z["datei"].lower():
                sb.senden("LoadItem", datei)
                if datei == lied:
                    self._lied_fertig = None
                    self._gezaehlt = (Path(datei).name.lower(), 0)
                log.info("ABLAUF: für '%s' schon in SongBeamer geöffnet: %s", q["text"], Path(datei).name)
            return

    def vorschau_szene(self) -> str:
        """Was als Naechstes live kommt, fuer die Vorschau in OBS und am Handy ("" = Kameras von Hand).
        Bei Videos in der Reihenfolge des Weiter-Knopfs (Nutzer, 25.12.2026): Video wartet -> Film,
        Video laeuft -> Kamera dieses Punkts (Stopp bleibt am Punkt), danach die des naechsten Punkts."""
        with self.lock:
            if not self.kameras_schalten():
                return ""
            film = self._film_als_naechstes()
            if film == "video_stop":
                return self.kamera_von(self.punkte[self.aktuell])
            if film == "video" and self.film_szene:
                return self.film_szene
            j = self.naechster_index()
            return self.kamera_von(self.punkte[j]) if j is not None and j < len(self.punkte) else ""

    def _film_als_naechstes(self) -> str:
        """Was der naechste Weiter-Druck am Medium des Punkts tut (unter Sperre): "video"/"audio" = startet,
        "video_stop"/"ton_stop" = stoppt und bleibt am Punkt, "" = nichts davon."""
        if self.aktuell is None or self.aktuell >= len(self.punkte) or self._medium is None:
            return ""
        art, _ = self.cue_plan()
        if art in ("video_stop", "ton_stop"):
            return art
        med = self._bestaetigte(self.punkte[self.aktuell])
        k = {"medium_zeigen": self._medium, "medium_naechstes": self._medium + 1}.get(art)
        typ = typ_von(med[k]) if k is not None and k < len(med) else ""
        return typ if typ in ("video", "audio") else ""

    def naechste_mikros(self) -> list[str]:
        """An-Mikros nach dem naechsten Schritt (Ton-Teil der App: gestrichelt) - nur Anzeige, geschaltet wird in
        _mikros_melden. Wie die Bild-Vorschau (Nutzer, 25.12.2026): vor Video/Ton die Mikros von "Film",
        waehrenddessen die des laufenden Punkts, sonst die des naechsten Punkts."""
        with self.lock:
            if self.mikros is None:
                return []
            film = self._film_als_naechstes()
            if film in ("video", "audio"):
                return list(self.mikros.zuordnung("film")["an"])
            if film:
                p = self.punkte[self.aktuell]
                return list(self.mikros.zuordnung(p["kategorie"], self._ohne_headset(p["kategorie"], p.get("mikros"), p["text"]))["an"])
            return self.mikros.naechste_an()

    def naechster_index(self) -> int | None:
        """Der Punkt, der als Naechstes drankommt (fuer die Vorschau)."""
        return self._naechster_offener(0 if self.aktuell is None else self.aktuell + 1)

    def _setze_aktuell(self, i: int, grund: str) -> None:
        if self._stream_ende_um is not None:
            log.info("ABLAUF: Stream-Ende abgebrochen (Punkt '%s' ist wieder dran)", self.punkte[i]["text"])
            self._stream_ende_um = None
        if self.aktuell is None or i > self.aktuell:  # vorwaerts: was davor lag, ist vorbei
            for p in self.punkte[:i]:
                p["erledigt"] = True
        else:  # zurueck: was zwischen hier und dem bisherigen Punkt liegt, kommt noch
            for p in self.punkte[i:self.aktuell + 1]:
                p["erledigt"] = False
        self._video_stoppen(zurueck=False)  # Punktwechsel mitten im Video: Video aus, Kamera des neuen Punkts
        self._ton_stoppen()
        self.aktuell = i
        # Der Gottesdienst laeuft: die Anfangsszene nie mehr von selbst (auch nicht nach Neuladen
        # desselben Ablaufs oder Neustart; gespeichert im Stand)
        self._anfang_fuer = self._anfang_schluessel()
        p = self.punkte[i]
        p["erledigt"] = False
        kamera = self.kamera_von(p) if self.kameras_schalten() else ""
        if kamera:
            self._kamera_offen = (kamera, time.monotonic())
        log.info("ABLAUF jetzt: '%s' (%s)%s", p["text"], grund, f" - Kamera '{kamera}' live" if kamera else "")
        self._abgeblendet = None
        self._begonnen_bei = None
        self._soll_pos = self._soll_fuer = None
        if not self._medium_oeffnen(p) and not self._lied_oeffnen(p) and grund != "zurueck":
            self._naechstes_vorbereiten(i + 1)

    def _video_typ(self) -> bool:
        """Ist das Medium des laufenden Punkts ein Video? (unter Sperre)"""
        if self._medium is None or self.aktuell is None:
            return False
        med = self._bestaetigte(self.punkte[self.aktuell])
        return self._medium < len(med) and typ_von(med[self._medium]) == "video"

    def _video_starten(self) -> None:
        """Video in SongBeamer zeigen und abspielen, OBS auf die Film-Szene (unter Sperre)."""
        sb = self.songbeamer
        sb.senden(getattr(sb, "video_start", "Presenter_VideoPlay"))  # [songbeamer] video_start
        self._video_laeuft = True
        if self.film_szene and self.kameras_schalten():
            self._kamera_offen = (self.film_szene, time.monotonic())
        log.info("ABLAUF: Video gestartet%s", f", Szene '{self.film_szene}' live" if self.film_szene else "")

    def _video_stoppen(self, zurueck: bool = True, senden: bool = True) -> None:
        """Laufendes Video beenden (unter Sperre): SongBeamer Stop + Schwarz, OBS zurueck auf die
        Kamera des Punkts (zurueck=False: der Aufrufer schaltet selbst, z. B. beim Punktwechsel)."""
        if not self._video_laeuft:
            return
        self._video_laeuft = False
        self._medium = None
        if senden and self.songbeamer is not None:
            self.songbeamer.senden(getattr(self.songbeamer, "video_stop", "Presenter_VideoStop"))
            self.songbeamer.senden("Presenter_Black")
        if zurueck and self.aktuell is not None and self.kameras_schalten():
            kamera = self.kamera_von(self.punkte[self.aktuell])
            if kamera:
                self._kamera_offen = (kamera, time.monotonic())
        log.info("ABLAUF: Video beendet, zurueck zur Kamera des Punkts")

    def _ton_pfad(self, k: int | None = None) -> str:
        """Pfad des Audio-Mediums Nr. k (Standard: das laufende) des aktuellen Punkts, sonst "" (unter Sperre)."""
        k = self._medium if k is None else k
        if k is None or self.aktuell is None or self.aktuell >= len(self.punkte):
            return ""
        med = self._bestaetigte(self.punkte[self.aktuell])
        return med[k] if k < len(med) and typ_von(med[k]) == "audio" else ""

    def _pp_anzahl(self, pfad: str) -> int | None:
        """Folien einer PowerPoint: SongBeamers Vorschaubilder, sonst in der .pptx gezaehlt (ohne
        ausgeblendete); None = unbekannt (dann wie frueher: weiter, solange SongBeamer die Seite wechselt)."""
        if typ_von(pfad) != "praesentation":
            return None
        cache = self.__dict__.setdefault("_pp_anzahlen", {})
        try:
            schluessel = (pfad, Path(pfad).stat().st_mtime_ns)
        except OSError:
            return None
        if schluessel not in cache:
            n = None
            try:
                import sbplan
                n = len(sbplan.folien_vorschau(pfad)) or None
            except Exception:
                pass
            if n is None and Path(pfad).suffix.lower() in (".pptx", ".ppsx", ".pptm"):
                import zipfile
                try:
                    with zipfile.ZipFile(pfad) as z:
                        folien = [x for x in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", x)]
                        n = sum(1 for x in folien if b'show="0"' not in z.read(x)[:600]) or None
                except Exception:
                    n = None
            cache[schluessel] = n
        return cache[schluessel]

    def _pp_jetzt(self, z: dict) -> int:
        """Welche PowerPoint-Folie gerade zu sehen ist: SongBeamers Seite (auch von der App angesprungen), sonst selbst gezaehlt."""
        return z.get("seite") or self._pp_seite

    def _medium_zeit(self) -> dict | None:
        """Zeitanzeige fuer das laufende Ton/Video des Punkts: {"pos_s", "dauer_s"} oder None (unter Sperre)."""
        try:
            pfad = self._ton_pfad()
            if pfad and self.ton_quelle is not None:
                z = self.ton_quelle().zustand(pfad)
                return {"pos_s": z["pos_s"], "dauer_s": z["dauer_s"]} if z["laeuft"] else None
            if self._video_laeuft and self.songbeamer is not None:
                s = self.songbeamer.zustand().get("video_s")
                if s is None:
                    return None
                med = self._bestaetigte(self.punkte[self.aktuell])
                dauer = (self.ton_quelle().laenge_s(med[self._medium]) or 0) if self.ton_quelle is not None \
                    and self._medium is not None and self._medium < len(med) else 0
                return {"pos_s": min(s, dauer) if dauer else s, "dauer_s": dauer}
        except Exception:
            return None
        return None

    def _ton_laeuft(self) -> bool:
        pfad = self._ton_pfad()
        if not pfad or self.ton_quelle is None:
            return False
        try:
            return bool(self.ton_quelle().zustand(pfad)["laeuft"])
        except Exception:
            return False

    def _ton_starten(self) -> None:
        pfad = self._ton_pfad()
        try:
            ok = self.ton_quelle().abspielen(pfad)
        except Exception as fehler:
            ok = False
            log.warning("ABLAUF: Ton nicht abspielbar: %s", fehler)
        log.info("ABLAUF: Ton %s: %s", "gestartet" if ok else "NICHT gestartet", Path(pfad).name)

    def _ton_stoppen(self) -> None:
        """Spielt gerade der Ton dieses Punkts: stoppen (Ton, der von der App aus laeuft, bleibt)."""
        if self._ton_laeuft():
            try:
                self.ton_quelle().stoppen()
                log.info("ABLAUF: Ton gestoppt")
            except Exception:
                pass

    def _naechster_offener(self, ab: int) -> int | None:
        return next((j for j in range(ab, len(self.punkte)) if not self.punkte[j]["erledigt"]), None)

    def weiter(self) -> None:
        if self.aktuell is not None:
            self.punkte[self.aktuell]["erledigt"] = True
            j = self._naechster_offener(self.aktuell + 1)
        else:
            j = self._naechster_offener(0)
        if j is None:
            war_dran = self.aktuell is not None
            self._video_stoppen(zurueck=False)
            self._ton_stoppen()
            self.aktuell = None
            self._medium = None
            log.info("ABLAUF: alle Punkte erledigt")
            if war_dran and self.schluss_szene:
                # nach dem Nachspiel/Schlusslied: Schluss-Szene und Stream-Ende - auch wenn die Kameras von Hand
                # laufen (Kameramann; Nutzer, 25.12.2026: das Ende kommt trotzdem von selbst)
                self._kamera_offen = (self.schluss_szene, time.monotonic())
                log.info("ABLAUF: Schluss-Szene '%s' live%s", self.schluss_szene,
                         "" if self.kameras_schalten() else " (Kameras sonst von Hand)")
                if self.stream_beenden_nach_s > 0:
                    self._stream_ende_um = time.monotonic() + self.stream_beenden_nach_s
                    log.info("ABLAUF: Stream endet in %d s (abbrechbar im Dock)", self.stream_beenden_nach_s)
        else:
            self._setze_aktuell(j, "weiter")

    def _zurueck_im_punkt(self) -> bool:
        """Zurueck innerhalb des laufenden Punkts (Nutzer, 26.12.2026: sprang mitten im Lied zum Punkt davor):
        Lied des Punkts - nach H den Text wieder, sonst eine Folie zurueck (bei gewaehlten Strophen die
        vorige der Soll-Folge); PowerPoint - eine Folie zurueck. False: auf der ersten Folie, Schwarz, Video,
        anderes Lied in SongBeamer - dann geht Zurueck einen Punkt zurueck."""
        sb = self.songbeamer
        if sb is None or self.aktuell is None or not self.punkte or not self.songbeamer_koppeln():
            return False
        if self._video_laeuft or self._ton_laeuft():
            return False
        p = self.punkte[self.aktuell]
        z = sb.zustand()
        if not z["verbunden"] or not z["datei"]:
            return False
        datei = z["datei"].lower()
        if z["schwarz"] and not (z.get("hintergrund") and self._abgeblendet == datei):  # B: Punkt davor; H: Text wieder
            return False
        if self._medium is not None:  # Bild/PowerPoint des Punkts
            med = self._bestaetigte(p)
            if self._medium < len(med) and self._medium_gezeigt and typ_von(med[self._medium]) == "praesentation" \
                    and datei == Path(med[self._medium]).name.lower():
                s = self._pp_jetzt(z)
                if s and s > 1:
                    self._pp_seite = s - 1
                    sb.senden("Presenter_SetPage", str(s - 1))
                    log.info("ABLAUF Zurueck: PowerPoint Folie %d", s - 1)
                    return True
            return False
        if z["typ"] != "lied" or self._begonnen_bei != self.aktuell or not self._ist_lied_des_punkts(p, z["datei"]):
            return False
        seite = self._sb_seite(z) or 0
        if self._abgeblendet == datei:  # nach H (nur Hintergrund): die letzte Folie wieder mit Text
            if not seite:
                return False
            self._abgeblendet = None
            self._lied_fertig = None
            sb.senden("Presenter_SetPage", str(seite))
            log.info("ABLAUF Zurueck: Text wieder an (Folie %d)", seite)
            return True
        if seite <= 1:
            return False
        ziel = seite - 1
        s = self._strophen(p)
        if s is not None and s["abweichend"]:
            pos = self._soll_pos if self._soll_fuer == (self.aktuell, datei) else None
            if not pos:  # erste gewaehlte Folie (oder unbekannt): einen Punkt zurueck
                return False
            treffer = [i + 1 for i, f in enumerate(s["sb_folge"]) if f == s["soll"][pos - 1]]
            if treffer:
                ziel = max((x for x in treffer if x < seite), default=treffer[0])
            self._soll_pos = pos - 1
        self._lied_fertig = None
        self._gezaehlt = (datei, ziel)
        sb.senden("Presenter_SetPage", str(ziel))
        log.info("ABLAUF Zurueck: Folie %d", ziel)
        return True

    def zurueck(self) -> None:
        """Im laufenden Lied/PowerPoint eine Folie zurueck, sonst einen Punkt zurueck (in der Reihenfolge
        des Ablaufs) - fuer einen Druck zu viel."""
        if self._zurueck_im_punkt():
            return
        if self.aktuell is not None and self.aktuell > 0:
            j = self.aktuell - 1
        elif self.aktuell is None and self.punkte and all(p["erledigt"] for p in self.punkte):
            j = len(self.punkte) - 1
        else:
            return
        self._setze_aktuell(j, "zurueck")  # rueckwaerts: nur dieser Punkt wird wieder offen

    def hotkeys_pruefen(self) -> None:
        """Tastendruecke aus OBS (liedfilter_obs.lua) abarbeiten - Hauptfaden."""
        zeilen: list[str] = []
        if self.hotkey_datei.exists():
            arbeit = self.hotkey_datei.with_suffix(".wird_gelesen")
            try:
                self.hotkey_datei.replace(arbeit)  # OBS schreibt gerade? Dann beim naechsten Durchlauf
                zeilen += arbeit.read_text(encoding="utf-8", errors="replace").split()
                arbeit.unlink()
            except OSError:
                pass
        if not zeilen:
            return
        jetzt = time.time()
        for befehl, zeit in zip(zeilen[0::2], zeilen[1::2]):
            try:
                alt = jetzt - float(zeit)
            except ValueError:
                continue
            if alt > HOTKEY_FRIST_S:
                log.info("ABLAUF: Hotkey '%s' verworfen (%.0f s alt)", befehl, alt)
                continue
            with self.lock:
                if not self.punkte:
                    continue
                log.info("ABLAUF: Hotkey '%s'", befehl)
                if befehl in ("weiter", "cue"):  # Weiter = Cue: Folie oder Punkt, je nach Lage
                    log.info("ABLAUF Weiter: %s", self.cue())
                elif befehl == "punkt":          # Punkt sofort beenden, auch mitten im Lied
                    self.weiter()
                elif befehl == "zurueck":
                    self.zurueck()
                else:
                    continue
                self._geaendert()

    def lied_erkannt(self, titel_norm: str, folie: int | None = None, folien: int | None = None) -> None:
        """Vom Liedfilter (Hauptfaden) bei jeder Folie eines erkannten Lieds aufgerufen."""
        with self.lock:
            # letzte Folie gesehen? Dann schaltet die naechste Leerfolie/Schwarz weiter
            if self._lied_fertig and self._lied_fertig != titel_norm:
                self._lied_fertig = None
            if folie is not None and folien:
                # wieder eine fruehere Folie (Lied laeuft nochmal): nicht mehr „zu Ende“ - sonst nahm der erste
                # Weiter-Druck den Text weg und der zweite sprang zum naechsten Punkt (23.12.2026)
                self._lied_fertig = titel_norm if folie >= folien else None
            if self.aktuell is not None and self.punkte and titel_norm in self._titel_von(self.punkte[self.aktuell]):
                self._begonnen_bei = self.aktuell  # Text des Lieds ist zu sehen: Lied hat begonnen
            if not self.automatik or not self.punkte or not self.begonnen():
                return
            for j in range(self.aktuell or 0, len(self.punkte)):
                p = self.punkte[j]
                if titel_norm in self._titel_von(p):
                    if j == self.aktuell:
                        return
                    if p["erledigt"]:
                        continue
                    self._setze_aktuell(j, "Lied erkannt")
                    self._geaendert()
                    return

    def cue_plan(self) -> tuple[str, str]:
        """Was der naechste Druck auf Cue tut: (art, Beschreibung), art = folie | ende | punkt."""
        sb = self.songbeamer
        p = self.punkte[self.aktuell] if self.aktuell is not None and self.punkte else None
        if p is not None and self.songbeamer_koppeln() and self._ton_pfad():  # Ton (MP3 ...) spielt das Plugin
            med = self._bestaetigte(p)
            name = Path(med[self._medium]).name
            if not self._medium_gezeigt:
                return "medium_zeigen", f"{name} abspielen (über den PC)"
            if self._ton_laeuft():
                return "ton_stop", f"Ton stoppen ({name})"
            if self._medium + 1 < len(med):
                return "medium_naechstes", f"{Path(med[self._medium + 1]).name} " + (
                    "abspielen" if typ_von(med[self._medium + 1]) == "audio" else "zeigen")
        elif sb is not None and p is not None and self.songbeamer_koppeln() and self._medium is not None:
            med = self._bestaetigte(p)
            z = sb.zustand()
            if self._medium < len(med) and z["verbunden"] and not z["schwarz"] \
                    and z["datei"].lower() == Path(med[self._medium]).name.lower():
                name = Path(med[self._medium]).name
                if not self._medium_gezeigt:
                    return "medium_zeigen", f"{name} " + ("abspielen (Szene Film)" if self._video_typ() else "zeigen")
                if self._video_laeuft:
                    return "video_stop", f"Video stoppen ({name}) – zurück zur Kamera"
                if typ_von(med[self._medium]) == "praesentation":
                    # Folie fuer Folie wie beim Lied (Nutzer, 24.12.2026); SongBeamer meldet bei PowerPoint
                    # keine Seiten, deshalb zaehlen wir selbst und springen gezielt (Presenter_SetPage)
                    n = self._pp_anzahl(med[self._medium])
                    s = self._pp_jetzt(z)
                    if n and s < n:
                        return "medium_seite", f"Folie {s + 1}/{n} ({name})"
                    if not n and z["seite"] != self._seite_beim_druck:
                        return "medium_seite", f"nächste Seite ({name})"
                if self._medium + 1 < len(med):
                    return "medium_naechstes", f"{Path(med[self._medium + 1]).name} zeigen"
                # Bild ausblenden, bevor der Punkt zu Ende ist (z. B. Bild nur zur Begruessung):
                # erst Schwarz - der Punkt bleibt; der naechste Druck geht zum naechsten Punkt
                return "medium_aus", f"{name} ausblenden (Schwarz) – Punkt läuft weiter"
        if sb is not None and p is not None and self.songbeamer_koppeln():
            z = sb.zustand()
            titel = self._datei_titel.get(z["datei"].lower(), "")
            # nur ein Lied, das zu diesem Punkt gehoert - "Orgelvorspiel" (Musik ohne Folien) hat keins:
            # Weiter geht dort zum naechsten Punkt, auch wenn SongBeamer noch ein anderes Lied offen hat
            lied_des_punkts = self._ist_lied_des_punkts(p, z["datei"])
            # Liedende in zwei Schritten wie in SongBeamer: erst H (nur Hintergrund, Text weg),
            # dann B (Schwarz) - erst B beendet den Punkt
            if lied_des_punkts and self._abgeblendet == z["datei"].lower():
                return "ende", "Schwarz + nächster Punkt"
            # Vor dem ersten Liedtext pruefen: Hat SongBeamer wirklich das Lied dieses Punkts offen
            # (und nicht schwarz)? Sonst wurde dort inzwischen etwas anderes geladen - dann das
            # richtige Lied neu laden und gleich zeigen, statt den Punkt zu ueberspringen.
            # ... oder das Lied steht noch vom Proben auf der letzten Folie: von vorne
            am_ende = (lied_des_punkts and z["typ"] == "lied" and self._begonnen_bei != self.aktuell
                       and 1 < (self._folien_anzahl(p, z["datei"]) or 0) <= (z.get("seite") or 0))
            if z["verbunden"] and am_ende and not z["schwarz"]:
                return "lied_vorne", f"{Path(z['datei']).stem} von vorne zeigen"
            if z["verbunden"] and self._begonnen_bei != self.aktuell \
                    and (not lied_des_punkts or z["schwarz"] or z["typ"] != "lied"):
                soll = self._lied_datei(p)
                if soll:
                    return "lied_neu", (f"{Path(soll).stem} neu laden und zeigen "
                                        f"(SongBeamer hatte {z['datei'] or 'nichts'}{', Schwarz' if z['schwarz'] else ''})")
            if z["verbunden"] and z["typ"] == "lied" and not z["schwarz"] and lied_des_punkts:
                nf = self._naechste_folie(p, z)
                if nf is not None and nf.get("ende"):
                    return "abblenden", "Lied zu Ende (gewählte Strophen): Text weg (nur Hintergrund)"
                if nf is not None and nf["pos"] is not None:  # gewaehlte Strophen: ggf. springen
                    teil = nf["teil"] + (f" ({nf['k']}/{nf['n']})" if nf["n"] > 1 else "")
                    return "folie", f"▶ {teil}" + (f" – springt zu Seite {nf['seite']}" if nf["sprung"] else "")
                seite = self._sb_seite(z)
                anzahl = self._folien_anzahl(p, z["datei"])
                if (anzahl and seite and seite >= anzahl) or (
                        self._lied_fertig and (self._lied_fertig == titel or self._lied_fertig in self._titel_von(p))):
                    return "abblenden", "Lied zu Ende: Text weg (nur Hintergrund)"
                if nf is not None:
                    teil = nf["teil"] + (f" ({nf['k']}/{nf['n']})" if nf["n"] > 1 else "")
                    return "folie", f"▶ {teil}"
                if not seite:
                    return "folie", "1. Folie zeigen"
                return "folie", f"nächste Folie (jetzt {seite}{' von ' + str(anzahl) if anzahl else ''})"
        j = self.naechster_index()
        if j is None:
            return "punkt", "Ablauf zu Ende"
        return "punkt", f"nächster Punkt: {self.punkte[j]['text']}"

    def _sb_seite(self, z: dict) -> int | None:
        """Welche Folie SongBeamer zeigt: seine eigene Meldung, sonst selbst mitgezaehlt."""
        if z.get("seite"):
            return z["seite"]
        if self._gezaehlt and self._gezaehlt[0] == z["datei"].lower():
            return self._gezaehlt[1] or None
        return None

    def cue_taste_text(self) -> str:
        """Kurzer Text fuer eine Stream-Deck-Taste (wenige Zeichen je Zeile)."""
        if not self.punkte:
            return "kein\nAblauf"
        art, text = self.cue_plan()
        if art == "folie":
            z = self.songbeamer.zustand() if self.songbeamer is not None else None
            nf = self._naechste_folie(self.punkte[self.aktuell], z) if z else None
            if nf is not None and not nf.get("ende"):
                return f"▶ {nf['teil']}" + (f"\n{nf['k']}/{nf['n']}" if nf["n"] > 1 else "")
            seite = self._sb_seite(z) if z else None
            return f"Folie\n▶ {seite + 1}" if seite else "1. Folie"
        if art == "medium_aus":
            woerter = {"bild": "Bild", "praesentation": "PPT", "video": "Video"}
            med = self._bestaetigte(self.punkte[self.aktuell])
            return f"{woerter.get(typ_von(med[self._medium]), 'Datei')}\naus (B)"
        if art == "ende":
            return "Schwarz\n+ weiter"
        if art == "abblenden":
            return "Text\nweg (H)"
        if art == "lied_neu":
            return "Lied neu\nladen ▶"
        if art == "lied_vorne":
            return "Lied von\nvorne ▶"
        if art in ("medium_zeigen", "medium_naechstes"):
            woerter = {"bild": "Bild", "praesentation": "PPT", "video": "Video"}
            p = self.punkte[self.aktuell]
            med = self._bestaetigte(p)
            k = self._medium + (1 if art == "medium_naechstes" else 0)
            if typ_von(med[k]) == "audio":
                return "Ton\nstart ▶"
            return "Video\nstart ▶" if typ_von(med[k]) == "video" else f"{woerter.get(typ_von(med[k]), 'Datei')}\nzeigen"
        if art == "ton_stop":
            return "Ton\nStop ■"
        if art == "medium_seite":
            med = self._bestaetigte(self.punkte[self.aktuell])
            n = self._pp_anzahl(med[self._medium]) if self._medium is not None and self._medium < len(med) else None
            z = self.songbeamer.zustand() if self.songbeamer is not None else {}
            return f"Folie\n▶ {self._pp_jetzt(z) + 1}/{n}" if n else "Seite ▶"
        if art == "video_stop":
            return "Video\nStop ■"
        j = self.naechster_index()
        if j is None:
            return "Ende"
        woerter, zeilen, zeile = self.punkte[j]["text"].split(), [], ""
        for w in woerter:  # auf ~10 Zeichen je Zeile umbrechen, hoechstens 3 Zeilen
            if zeile and len(zeile) + 1 + len(w) > 10:
                zeilen.append(zeile)
                zeile = w
            else:
                zeile = f"{zeile} {w}".strip()
        zeilen.append(zeile)
        return "\n".join(zeilen[:3])

    def anzeige_schreiben(self) -> None:
        """cue_taste.txt (kurz, z. B. fuer eine Stream-Deck-Taste) und cue.txt (lang) neben
        ablauf_stand.json - nur bei Aenderung. Hauptfaden."""
        with self.lock:
            kurz = self.cue_taste_text()
            lang = self.cue_plan()[1] if self.punkte else ""
        if (kurz, lang) == getattr(self, "_anzeige", None):
            return
        self._anzeige = (kurz, lang)
        for name, text in (("cue_taste.txt", kurz), ("cue.txt", lang)):
            try:
                self.stand_datei.with_name(name).write_text(text, encoding="utf-8")
            except OSError:
                pass

    def cue(self) -> str:
        """Ein Knopf fuer alles (Dock, Hotkey, Stream Deck). Zeigt SongBeamer gerade das Lied
        des laufenden Punkts: naechste Folie - nach der letzten Folie Schwarz und naechster
        Punkt. Sonst: naechster Punkt im Ablauf. Rueckgabe: was passiert ist."""
        art, text = self.cue_plan()
        sb = self.songbeamer
        if art == "medium_zeigen" and self._ton_pfad():
            self._medium_gezeigt = True
            self._ton_starten()
        elif art == "ton_stop":
            self._ton_stoppen()
            self._naechstes_vorbereiten(self.aktuell + 1)
        elif art == "medium_naechstes" and self._ton_pfad(self._medium + 1):
            self._medium += 1  # Ton zum Bild davor: das Bild bleibt in SongBeamer stehen
            self._medium_gezeigt = True
            self._ton_starten()
        elif art == "medium_seite" and self._pp_anzahl(self._bestaetigte(self.punkte[self.aktuell])[self._medium]):
            self._pp_seite = self._pp_jetzt(sb.zustand()) + 1
            sb.senden("Presenter_SetPage", str(self._pp_seite))
        elif art in ("medium_zeigen", "medium_seite"):
            self._seite_beim_druck = sb.zustand()["seite"]
            self._medium_gezeigt = True
            med = self._bestaetigte(self.punkte[self.aktuell])
            if art == "medium_zeigen" and self._pp_anzahl(med[self._medium]):
                self._pp_seite = 1  # gezielt Folie 1 (stand die PowerPoint vom Proben woanders: von vorne)
                sb.senden("Presenter_SetPage", "1")
            else:
                sb.senden("Presenter_NextPage")
            if art == "medium_zeigen" and self._video_typ():
                self._video_starten()
        elif art == "video_stop":
            self._video_stoppen()
            self._naechstes_vorbereiten(self.aktuell + 1)
        elif art == "medium_naechstes":
            self._medium += 1
            self._seite_beim_druck = None
            self._pp_seite = 1
            self._medium_gezeigt = True
            sb.senden("LoadItem", self._bestaetigte(self.punkte[self.aktuell])[self._medium])
            sb.senden("Presenter_NextPage")
            if self._video_typ():
                self._video_starten()
        elif art == "medium_aus":
            self._medium = None  # vor dem Senden: SongBeamers Rueckmeldung "Schwarz" aendert nichts mehr
            sb.senden("Presenter_Black")
            log.info("ABLAUF: Bild/Praesentation ausgeblendet, Punkt laeuft weiter")
            self._naechstes_vorbereiten(self.aktuell + 1)
        elif art == "abblenden":
            self._abgeblendet = sb.zustand()["datei"].lower()
            sb.senden("Presenter_BGOnly")
        elif art == "lied_neu":
            soll = self._lied_datei(self.punkte[self.aktuell])
            log.info("ABLAUF: vor dem Lied stand in SongBeamer etwas anderes - %s", text)
            self._lied_fertig = None
            self._begonnen_bei = self.aktuell
            self._soll_pos = self._soll_fuer = None
            sb.senden("LoadItem", soll)
            self._gezaehlt = (Path(soll).name.lower(), 1)
            sb.senden("Presenter_NextPage")  # SongBeamer arbeitet die Befehle der Reihe nach ab
        elif art == "lied_vorne":
            self._lied_fertig = None
            self._begonnen_bei = self.aktuell
            self._soll_pos = self._soll_fuer = None
            self._gezaehlt = (sb.zustand()["datei"].lower(), 1)
            sb.senden("Presenter_SetPage", "1")
        elif art == "folie":
            z = sb.zustand()
            seite = self._sb_seite(z) or 0
            nf = self._naechste_folie(self.punkte[self.aktuell], z)
            self._begonnen_bei = self.aktuell
            if nf is not None and nf["pos"] is not None and nf["seite"]:
                self._soll_pos, self._soll_fuer = nf["pos"], (self.aktuell, z["datei"].lower())
                self._gezaehlt = (z["datei"].lower(), nf["seite"])
                if nf["sprung"]:
                    sb.senden("Presenter_SetPage", str(nf["seite"]))
                else:
                    sb.senden("Presenter_NextPage")
            else:
                self._gezaehlt = (z["datei"].lower(), seite + 1)
                sb.senden("Presenter_NextPage")
        elif art == "ende":
            self._abgeblendet = None  # vor dem Senden: SongBeamers Rueckmeldung "Schwarz" soll nicht nochmal weiterschalten
            self.songbeamer.senden("Presenter_Black")
            self._lied_fertig = None
            self.weiter()
        else:
            self.weiter()
        return text

    def sb_meldung(self, aktion: str, param: str) -> None:
        """Rueckmeldung von SongBeamer (Lesefaden): H/B von Hand in SongBeamer gedrueckt.
        H am Liedende = Text weg (der naechste Weiter-Druck macht Schwarz); B nach H = Punkt
        zu Ende, der naechste kommt dran - wie mit dem Weiter-Knopf."""
        with self.lock:
            if aktion == "Presenter_SetPage" and param.isdigit():
                self._seite_gemeldet(int(param))
            if aktion in ("Presenter_SetPage", "LoadItem") and self._abgeblendet:
                self._abgeblendet = None  # nach H wieder eine Folie/ein anderes Lied: Weiter blaettert, statt zu beenden
                self._geaendert(speichern=False)
            if not self.songbeamer_koppeln() or self.aktuell is None or not self.punkte:
                return
            p = self.punkte[self.aktuell]
            if aktion == "Presenter_SetPage" and param.isdigit() and self.songbeamer is not None:
                name = self.songbeamer.zustand()["datei"]
                if self._ist_lied_des_punkts(p, name):
                    self._begonnen_bei = self.aktuell  # am Handy/in SongBeamer geblaettert: Lied hat begonnen
                    if int(param) < (self._folien_anzahl(p, name) or 0):
                        self._lied_fertig = None
            datei = self.songbeamer.zustand()["datei"].lower() if self.songbeamer is not None else ""
            if aktion == "Presenter_BGOnly" and self._ist_lied_des_punkts(p, datei):
                self._abgeblendet = datei
                self._geaendert(speichern=False)
            elif self._video_laeuft and aktion in ("Presenter_VideoStop", "Remote_VideoStop", "Video_Stop", "Presenter_Black"):
                self._video_stoppen(senden=False)  # in SongBeamer gestoppt/Schwarz: Kamera zurueck
                self._geaendert(speichern=False)
            elif aktion == "Presenter_Black" and self._medium is not None and self._medium_gezeigt:
                self._medium = None  # Bild in SongBeamer von Hand ausgeblendet: Punkt laeuft weiter
                self._geaendert(speichern=False)
            elif aktion == "Presenter_Black" and self._abgeblendet and self._abgeblendet == datei:
                self._abgeblendet = None
                self._lied_fertig = None
                log.info("ABLAUF: in SongBeamer erst H, dann B gedrueckt - naechster Punkt")
                self.weiter()
                self._geaendert()

    def _folge_befehl(self, aktion: str, i: int, wert: str) -> None:
        """Strophenfolge eines Punkts eintippen (leer = automatisch) oder Aufnahme starten."""
        import sbplan
        import strophen as st
        p = self.punkte[i]
        s = self._strophen(p)
        if s is None:
            self._melden("Kein Lied (.sng) an diesem Punkt", fehler=True)
            return
        if aktion == "ablauf_folge_aufnehmen":
            self._aufnahme = {"i": i, "namen": []}
            self._melden("Aufnahme läuft: jetzt in SongBeamer das Lied durchklicken, dann „fertig“")
            return
        if not wert.strip():
            p.pop("folge", None)
            self._melden("Strophenfolge wieder automatisch")
        else:
            namen, unbekannt = st.lesen(wert, sbplan.sng_info(s["pfad"]))
            if unbekannt:
                self._melden("Unbekannt: " + ", ".join(unbekannt) + " – Teile: " + st.text(st.teilnamen(s["info"]), s["info"]),
                             fehler=True)
                return
            if not namen:
                return
            p["folge"] = namen
            self._melden(f"Strophenfolge: {st.text(namen, s['info'])}")
        if self.aktuell == i:
            self._soll_pos = self._soll_fuer = None
        self._liste_speichern()

    def _folge_anzeige(self, p: dict, i: int) -> dict | None:
        """Fuer das Dock: Strophenfolge eines Liedpunkts (unter Sperre)."""
        if not (self._titel_von(p) or self._sb_von(p)):
            return None
        s = self._strophen(p)
        if s is None:
            return None
        import strophen as st
        teil = None
        if i == self.aktuell and self.songbeamer is not None:
            z = self.songbeamer.zustand()
            if s["abweichend"] and self._soll_fuer == (i, z["datei"].lower()) and self._soll_pos is not None:
                teil = s["soll_teil"][self._soll_pos]
            elif not s["abweichend"] and self._ist_lied_des_punkts(p, z["datei"]) and not z["schwarz"]:
                seite = self._sb_seite(z)
                if seite and seite <= len(s["sb_folge"]):
                    n = s["sb_folge"][seite - 1][0]
                    teil = s["namen"].index(n) if n in s["namen"] else None
        a = self._aufnahme
        return {"teile": [st.kurz(n, s["info"]) for n in s["namen"]], "namen": s["namen"], "quelle": s["quelle"],
                "jetzt": teil, "abweichend": s["abweichend"], "songbeamer": s["sb_text"],
                "nicht_da": s["nicht_da"], "fehlt": s["fehlt"],
                "aufnahme": [st.kurz(n, s["info"]) for n in a["namen"]] if a and a["i"] == i else None}

    def _seite_gemeldet(self, seite: int) -> None:
        """SongBeamer zeigt Seite x (auch von Hand geblaettert, unter Sperre): Aufnahme der Folge
        fortschreiben und die Stelle in den gewaehlten Strophen nachziehen."""
        if self.aktuell is None or not self.punkte or self.songbeamer is None:
            return
        p = self.punkte[self.aktuell]
        datei = self.songbeamer.zustand()["datei"].lower()
        if not self._ist_lied_des_punkts(p, datei):
            return
        s = self._strophen(p)
        if s is None or not 0 < seite <= len(s["sb_folge"]):
            return
        folie = s["sb_folge"][seite - 1]
        a = self._aufnahme
        if a is not None and a["i"] == self.aktuell and (not a["namen"] or a["namen"][-1] != folie[0]):
            a["namen"].append(folie[0])  # neuer Teil (Folien innerhalb eines Teils zaehlen einmal)
            self._geaendert(speichern=False)
        if s["abweichend"]:
            treffer = [j for j, f in enumerate(s["soll"]) if f == folie]
            if treffer:
                pos = self._soll_pos if self._soll_fuer == (self.aktuell, datei) else -1
                self._soll_pos = next((j for j in treffer if j >= (pos or 0)), treffer[0])
                self._soll_fuer = (self.aktuell, datei)

    def leer_erkannt(self) -> None:
        """Leerfolie/Schwarz (Hauptfaden). War vorher die letzte Folie des Lieds zu sehen, das
        gerade dran ist, ist das Lied zu Ende: der naechste Punkt kommt dran."""
        with self.lock:
            if self._abgeblendet or (self.songbeamer is not None and self.songbeamer.zustand().get("hintergrund")):
                return  # nur Hintergrund (H): Text ist weg, der Punkt endet erst mit Schwarz (B)
            fertig, self._lied_fertig = self._lied_fertig, None
            if (not fertig or not self.automatik or self.aktuell is None or not self.begonnen()
                    or fertig not in self._titel_von(self.punkte[self.aktuell])):
                return
            log.info("ABLAUF: Lied zu Ende (letzte Folie, dann Schwarz)")
            self.weiter()
            self._geaendert()

    # --- Befehle aus dem Dock (HTTP-Faden) --------------------------------------
    def befehl(self, b: dict) -> None:
        aktion = b.get("aktion", "")
        if aktion.startswith("mikro_"):
            if self.mikros is not None:
                self.mikros.befehl(b)
                self._mikro_namen_nachziehen(b)
            return
        if aktion == "ablauf_ordner_waehlen":
            self.ordner_waehlen()
            return
        with self.lock:
            # Befehl fuer Punkt Nr. i aus einer veralteten Ansicht (am PC wurde inzwischen ein Punkt entfernt oder
            # verschoben, das Handy zeigt noch die alte Liste): ablehnen statt den Nachbarpunkt zu treffen
            i, text = b.get("index"), b.get("punkt_text")
            if isinstance(i, int) and isinstance(text, str) and not (
                    0 <= i < len(self.punkte) and self.punkte[i]["text"] == text):
                log.info("ABLAUF: Befehl %s fuer '%s' verworfen - die Liste hat sich inzwischen geaendert", aktion, text)
                self._melden("Der Ablauf hat sich inzwischen geändert – bitte nochmal tippen", fehler=True)
                self._geaendert(speichern=False)
                return
            if aktion == "ablauf_laden":
                self._von_hand_am = datetime.date.today().isoformat()  # heute nicht mehr von selbst tauschen
                self.laden(str(b.get("datei", "")))
                return
            if aktion == "ablauf_text_laden":  # gescannter (und im Dock geprüfter) Ablauf
                zeilen = [z.strip() for z in str(b.get("text", "")).splitlines() if z.strip()][:300]
                if len(zeilen) < 2:
                    self._melden("Zu wenig Text – erste Zeile Überschrift, darunter die Punkte", fehler=True)
                    return
                name = "Scan " + datetime.datetime.now().strftime("%Y-%m-%d %H-%M") + ".txt"
                import ordnen  # Fliesstext/Anhang nach dem Nachspiel wie bei einer Datei
                zeilen, texte = ordnen.ordnen([{"text": z[:200], "ebene": 0} for z in zeilen], self.ende_muster)
                self._aus_zeilen(name, zeilen, texte=texte)
                self._liste_speichern()  # steht danach unter „Gespeicherte Listen“ im Laden-Menü
                log.info("ABLAUF: gescannter Ablauf geladen (%d Zeilen)", len(zeilen))
                return
            if aktion == "ablauf_automatik":
                self.automatik = bool(b.get("wert"))
                if self.automatik:
                    self.pruefung_anstossen()
                log.info("ABLAUF: SongBeamer %s", "gekoppelt" if self.automatik else "nicht gekoppelt")
            elif aktion == "ablauf_kameras_auto":
                self.kameras_auto = bool(b.get("wert"))
                log.info("ABLAUF: Kameras %s", "automatisch" if self.kameras_auto else "von Hand")
            elif aktion == "ablauf_startzeit":
                wert = str(b.get("wert", ""))
                if not re.fullmatch(r"\d{2}:\d{2}", wert):
                    return
                self.startzeit = wert
                self._startzeit_offen = True
                self._startzeit_von_hand = True
                log.info("ABLAUF: Startzeit %s", wert)
                self._liste_speichern()
            elif aktion in ("ablauf_kat_neu", "ablauf_kat_aendern", "ablauf_kat_loeschen"):
                self._kategorie_befehl(aktion, b)
            elif aktion == "ablauf_index_neu":
                self.index_bauen()
                self._melden("Lied-Statistik wird neu aufgebaut …")
            elif aktion == "ablauf_fragen_offen":
                self.fragen_offen = bool(b.get("wert"))
                if not self.fragen_offen:
                    self.fragen_popup = False  # weggeklickt: spaeter nur noch als Kasten ("❓")
            elif aktion == "ablauf_col_schreiben":  # SongBeamer-Ablaufplan aus dem Plan (Starter)
                self.col_schreiben()
            elif aktion == "ablauf_col_ordner":  # Explorer mit der .col (nur am Rechner selbst)
                self._col_zeigen()
            elif aktion == "ablauf_kanal_name":  # Name fuer diesen Gottesdienst, leer = wieder der feste Name
                name, wert = str(b.get("name", ""))[:60], " ".join(str(b.get("wert", "")).split())[:40]
                if name:
                    if wert and wert != name:
                        self.kanal_namen[name] = wert
                    else:
                        self.kanal_namen.pop(name, None)
                    log.info("ABLAUF: Name fuer diesen Gottesdienst: %s = %s", name, wert or "(fester Name)")
                    self._liste_speichern()
            elif aktion == "ablauf_lied_setzen":  # Liedwahl im Medien-Kasten eines Liedpunkts
                i = b.get("index")
                if isinstance(i, int):
                    self._lied_setzen(i, str(b.get("pfad", "")))
            elif aktion == "ablauf_lied_neu":  # Zuordnung: Lied aus SongBeamer als neuer Punkt nach index (-1 = vorne)
                i = b.get("index", -1)
                if isinstance(i, int) and -1 <= i < len(self.punkte):
                    self._lied_neu(i, str(b.get("pfad", "")))
            elif aktion == "ablauf_einfuegen":  # Lied/Bild/Video aus der Suche an einen Punkt
                i = b.get("index")
                if isinstance(i, int) and 0 <= i < len(self.punkte):
                    self._einfuegen(i, str(b.get("pfad", "")))
            elif aktion == "ablauf_kameras_aufteilen":  # Kamera-Fragen nochmal stellen
                self.kamera_aufteilung = {}
                if self.optionen.get("kameramann") is not False:
                    self.optionen.pop("kameramann", None)
                self._optionen_weg.discard("kameramann")
                self.fragen_offen = True
                self._liste_speichern()
            elif aktion == "ablauf_nah_setzen":  # Nahaufnahme fuer eine Kategorie (Szene "Nah ...")
                self._nah_setzen(b)
            elif aktion == "ablauf_nah_zu":  # Fenster geschlossen: Vorschau gleich zurueck
                self._nah_ansicht_bis = 0.0
            elif aktion == "ablauf_nah_aus":  # Kategorie wieder auf die Ausgangs-Kamera
                n = self.nah.get(str(b.get("kategorie", "")))
                if n:
                    self.standard_kameras[str(b["kategorie"])] = n["basis"]
                    self._liste_speichern()
            elif aktion == "ablauf_nah_hinweis":  # Nahaufnahme nachgefuehrt/Vorschlag: uebernehmen, rueckgaengig, passt
                self._nah_hinweis(b)
            elif aktion == "ablauf_nah_aufraeumen":
                self._nah_aufraeumen()
            elif aktion == "ablauf_szenen_tauschen":
                self._szenen_tauschen(str(b.get("a", "")), str(b.get("b", "")))
            elif aktion == "ablauf_standardkamera":
                if b.get("kategorie") in self.standard_kameras:
                    self.standard_kameras[b["kategorie"]] = str(b.get("wert", ""))
            elif b.get("nr") != self.nr:
                self._melden("Der Ablauf wurde inzwischen neu geladen – bitte nochmal", fehler=True)
                return
            elif aktion == "ablauf_weiter":
                self.weiter()
            elif aktion == "ablauf_zurueck":
                self.zurueck()
            elif aktion == "ablauf_liste_speichern":
                self._liste_speichern()
                self._melden(f"Liste gespeichert – gilt wieder, wenn „{self.datei}“ geladen wird")
            elif aktion == "ablauf_stream_start":  # "heute nicht" / doch wieder
                self._stream_start_aus_fuer = self._stream_schluessel() if b.get("wert") == "aus" else ""
                log.info("ABLAUF: automatischer Stream-Start %s", "fuer heute aus" if self._stream_start_aus_fuer else "wieder an")
            elif aktion == "ablauf_stream_ende":  # Countdown nach der Schluss-Szene
                if b.get("wert") == "jetzt":
                    self._stream_ende_um = time.monotonic()
                else:
                    self._stream_ende_um = None
                    log.info("ABLAUF: Stream-Ende im Dock abgebrochen")
                    self._melden("Stream läuft weiter – zum Beenden in OBS „Stream beenden“ klicken")
            elif aktion == "ablauf_hinweis_weg":
                self._quittiert_global.add(str(b.get("text", "")))
                self._liste_speichern()
            elif aktion == "ablauf_hinweise_zeigen":
                self._quittiert_global.clear()
                for p in self.punkte:
                    p.pop("quittiert", None)
                self._liste_speichern()
            elif aktion == "ablauf_datei_neu":  # waehrend des Gottesdiensts geaenderte Datei: uebernehmen oder nicht
                d, self._datei_neu = self._datei_neu, None
                if d and b.get("wert") == "nehmen":
                    self._datei_uebernehmen(self.nr, d["zeilen"], d["texte"])
                elif d:
                    self._datei_zeilen = _datei_stand(d["zeilen"], d["texte"])
                    log.info("ABLAUF: geaenderte Datei nicht uebernommen")
            elif aktion == "ablauf_kein_schritt":  # Zeilen, die die KI fuer keine Schritte haelt
                self._kein_schritt_befehl(b.get("wert") == "weg")
                self._pruefung_um = 0.0
            elif aktion == "ablauf_text_zu_punkt":  # Zeile aus dem Text eines Punkts doch als eigener Punkt
                i = b.get("index")
                if isinstance(i, int) and 0 <= i < len(self.punkte) and self._text_zu_punkt(i, str(b.get("text", ""))):
                    log.info("ABLAUF: Text zum Punkt gemacht: %s", b.get("text"))
                    self._liste_speichern()
                    self._pruefung_um = 0.0
            elif aktion == "ablauf_punkt_neu":  # unten anhaengen
                text = " ".join(str(b.get("text", "")).split())[:200]
                if not text:
                    return
                self.punkte.append(self._punkt_neu(text))
                log.info("ABLAUF: Punkt im Dock angelegt: %s", text)
                self._liste_speichern()
                self._pruefung_um = 0.0
            elif aktion == "ablauf_cue":
                self._melden("Cue: " + self.cue())
            elif aktion == "ablauf_frage":
                self._frage_beantworten(b)
            elif aktion == "ablauf_lied_neu_waehlen":  # gewaehlte Datei vergessen: Frage kommt wieder
                i = b.get("index")
                if isinstance(i, int) and 0 <= i < len(self.punkte):
                    q = self.punkte[i]
                    q.pop("lied", None)
                    q.pop("lied_hand", None)
                    q["fragen_weg"] = [x for x in q.get("fragen_weg") or [] if x != "lied"]
                    self.fragen_offen = True
                    self._liste_speichern()
            elif aktion == "ablauf_folge_fertig":
                a, self._aufnahme = self._aufnahme, None
                if a and a["namen"] and 0 <= a["i"] < len(self.punkte):
                    import strophen as st
                    self.punkte[a["i"]]["folge"] = list(a["namen"])
                    self._liste_speichern()
                    self._melden(f"Folge aufgenommen: {st.text(a['namen'])}")
                    log.info("ABLAUF: Folge aufgenommen fuer '%s': %s", self.punkte[a["i"]]["text"], a["namen"])
                elif a:
                    self._melden("Nichts aufgenommen – in SongBeamer wurde nicht geblättert", fehler=True)
            elif aktion in ("ablauf_lernen_aus", "ablauf_lernen_wieder"):
                self.lernen.abschalten(str(b.get("schluessel", "")), wieder=aktion == "ablauf_lernen_wieder")
            elif aktion == "ablauf_lernen_an":
                self.lernen.schalter(bool(b.get("wert")))
            elif aktion == "ablauf_folge_abbrechen":
                self._aufnahme = None
            elif aktion == "ablauf_auf_anfang":  # z. B. nach dem Ausprobieren; schaltet keine Kamera
                for p in self.punkte:
                    p["erledigt"] = False
                self.aktuell = None
                self._kamera_offen = None
                self._medium = None
                self._video_laeuft = False
                log.info("ABLAUF: auf Anfang gesetzt")
            else:
                i = b.get("index")
                if aktion in ("ablauf_folge", "ablauf_folge_aufnehmen") and isinstance(i, int) and 0 <= i < len(self.punkte):
                    self._folge_befehl(aktion, i, str(b.get("wert", "")))
                    self._geaendert()
                    return
                if not isinstance(i, int) or not 0 <= i < len(self.punkte):
                    return
                p = self.punkte[i]
                if aktion == "ablauf_jetzt":
                    self._setze_aktuell(i, "von Hand gewaehlt")
                elif aktion == "ablauf_warnung_weg":
                    w = str(b.get("text", ""))
                    if w and w not in p.setdefault("quittiert", []):
                        p["quittiert"].append(w)
                        log.info("ABLAUF: Warnung bei '%s' weggeklickt: %s", p["text"], w)
                    self._liste_speichern()
                elif aktion == "ablauf_verschieben":
                    nach = b.get("nach")
                    if not isinstance(nach, int) or not 0 <= nach < len(self.punkte) or nach == i:
                        return
                    vorher = list(self.punkte)
                    self.punkte.insert(nach, self.punkte.pop(i))
                    self._indizes_umrechnen(vorher)
                    log.info("ABLAUF: '%s' verschoben auf Platz %d", p["text"], nach + 1)
                    self._liste_speichern()
                    self._pruefung_um = 0.0
                elif aktion == "ablauf_punkt_loeschen":
                    self._punkt_loeschen(i)
                    self._liste_speichern()
                    self._pruefung_um = 0.0
                elif aktion == "ablauf_erledigt":
                    if b.get("wert") and i == self.aktuell:
                        self.weiter()
                    else:
                        p["erledigt"] = bool(b.get("wert"))
                elif aktion == "ablauf_kategorie" and (b.get("wert") in self.kategorie_namen() or b.get("wert") == ""):
                    p["kategorie"] = b["wert"]
                    p["kategorie_hand"] = True  # zaehlt fuer den Lernmodus
                    p.pop("kategorie_gelernt", None)
                    self._liste_speichern()
                    self.lernen.neu_lesen()  # Liste im Reiter Kategorien gleich aktuell
                elif aktion == "ablauf_mikro" and self.mikros is not None:
                    # Mikro am Punkt: wert "an" / "aus" = hinzufuegen, "" = entfernen (x)
                    name, wert = str(b.get("name", "")), str(b.get("wert", ""))
                    if self.mikros._kanal(name) is None or wert not in ("an", "aus", ""):
                        return
                    # nur die Abweichung vom Standard zaehlt (basis), siehe Mikros.zuordnung
                    basis = self.mikros.zuordnung(p["kategorie"])
                    z = self.mikros.zuordnung(p["kategorie"], self._ohne_headset(p["kategorie"], p.get("mikros"), p["text"]))
                    z = {s: [n for n in z.get(s, []) if n != name] for s in ("an", "aus")}
                    if wert:
                        z[wert].append(name)
                    p["mikros"] = {**z, "basis": basis}
                    log.info("ABLAUF: '%s' Mikros an %s, aus %s", p["text"], z["an"] or "-", z["aus"] or "-")
                    self._liste_speichern()
                elif aktion == "ablauf_mikros_standard":
                    p.pop("mikros", None)
                    self._liste_speichern()
                elif aktion == "ablauf_kamera":
                    p["kamera"] = str(b.get("wert", ""))
                    self._liste_speichern()
                    if i == self.aktuell and self.kamera_von(p) and self.kameras_schalten():
                        # Kamera des laufenden Punkts geaendert
                        self._kamera_offen = (self.kamera_von(p), time.monotonic())
                elif aktion == "ablauf_medium_setzen":
                    if not self.medium_setzen(i, str(b.get("pfad", ""))):
                        self._melden("Datei nicht gefunden oder kein Bild/Video/PowerPoint", fehler=True)
                elif aktion == "ablauf_medium_waehlen":
                    self.medium_waehlen(i)  # oeffnet den Dialog in einem eigenen Faden
                    return
                elif aktion in ("ablauf_medium_weg", "ablauf_medium_ok"):
                    j = b.get("j")
                    medien = p.get("medien", [])
                    if not isinstance(j, int) or not 0 <= j < len(medien):
                        return
                    if aktion == "ablauf_medium_weg":
                        log.info("ABLAUF: '%s' ohne %s", p["text"], Path(medien[j]["datei"]).name)
                        del medien[j]
                    else:  # Vorschlag uebernehmen
                        medien[j]["vorschlag"] = False
                        log.info("ABLAUF: Vorschlag uebernommen: %s", Path(medien[j]["datei"]).name)
                    self._liste_speichern()
                    self._medium_nachtraeglich(i, p, vorschlag=True)
                else:
                    return
            self._geaendert()

    def _indizes_umrechnen(self, vorher: list[dict]) -> None:
        """Nach Loeschen/Verschieben/Einfuegen (unter Sperre): alles, was sich einen Punkt ueber seinen
        Platz merkt, wandert mit dem Punkt mit (laufender Punkt, Lied begonnen, Soll-Folie, Aufnahme).
        Vorher wurde manches verworfen: dann zeigte Weiter auf der letzten Strophe wieder Strophe 1."""
        def neu(i):
            if not isinstance(i, int) or not 0 <= i < len(vorher):
                return None
            return next((k for k, q in enumerate(self.punkte) if q is vorher[i]), None)
        if self.aktuell is not None:
            a = neu(self.aktuell)
            if a is None:  # der laufende Punkt ist weg: nichts schalten, nur vergessen
                self._video_laeuft = False
                self.aktuell, self._medium, self._abgeblendet = None, None, None
            else:
                self.aktuell = a
        self._begonnen_bei = neu(self._begonnen_bei)
        if self._soll_fuer is not None:
            k = neu(self._soll_fuer[0])
            self._soll_fuer = (k, self._soll_fuer[1]) if k is not None else None
            if k is None:
                self._soll_pos = None
        if self._aufnahme is not None:
            k = neu(self._aufnahme.get("i"))
            if k is None:
                self._aufnahme = None
            else:
                self._aufnahme["i"] = k

    def _punkt_loeschen(self, i: int) -> None:
        """Punkt i aus der Liste nehmen (unter Sperre). Der laufende Punkt verliert nur seine
        Markierung - es wird nichts geschaltet."""
        vorher = list(self.punkte)
        p = self.punkte.pop(i)
        log.info("ABLAUF: Punkt geloescht: %s", p["text"])
        self._indizes_umrechnen(vorher)
        self._geloescht.add(p["text"])

    # --- Ordner der Ablaeufe im Dock waehlen ------------------------------------
    def ordner_waehlen(self) -> None:
        """Oeffnet auf diesem Rechner den Windows-Dialog "Ordner auswaehlen" (eigener Faden,
        damit Bedienfeld und Liedfilter weiterlaufen, solange er offen ist)."""
        with self.lock:
            if self._dialog_offen:
                return
            self._dialog_offen = True
            self._geaendert(speichern=False)
        threading.Thread(target=self._ordner_dialog, name="ordnerwahl", daemon=True).start()

    def _ordner_dialog(self) -> None:
        wahl = ""
        try:
            import tkinter
            from tkinter import filedialog
            root = tkinter.Tk()
            root.withdraw()
            root.attributes("-topmost", True)  # sonst oeffnet er womoeglich hinter OBS
            root.update()
            try:
                wahl = filedialog.askdirectory(
                    parent=root, title="Ordner mit den Gottesdienst-Abläufen wählen", mustexist=True,
                    initialdir=str(self.ordner) if self.ordner.is_dir() else str(Path.home()))
            finally:
                root.destroy()
        except Exception as fehler:  # z. B. tkinter fehlt
            log.warning("ABLAUF: Ordnerwahl nicht moeglich: %s", fehler)
            with self.lock:
                self._melden(f"Ordnerwahl nicht möglich: {fehler}", fehler=True)
        with self.lock:
            self._dialog_offen = False
            if wahl and Path(wahl).is_dir():
                self.ordner = Path(wahl)
                self.ordner_aus_dock = True
                anzahl = len(self.dateien())
                log.info("ABLAUF: Ordner gewaehlt: %s (%d Ablaeufe)", self.ordner, anzahl)
                self._melden(f"Ordner gewählt – {anzahl} Abläufe gefunden")
            self._geaendert()

    # --- OBS (nur Hauptfaden) ---------------------------------------------------
    # --- Auftraege an OBS aus dem HTTP-Faden (nur der Hauptfaden spricht mit OBS) -----------
    def obs_auftrag(self, fn, warten_s: float = 0.0):
        """fn(obs) im Hauptfaden ausfuehren lassen. warten_s > 0: auf das Ergebnis warten
        (None bei Zeitueberschreitung/Fehler/ohne OBS)."""
        if not self.verbunden:
            return None
        fertig, erg = threading.Event(), []
        with self.lock:
            self._obs_auftraege.append((fn, fertig, erg))
        if warten_s and fertig.wait(warten_s):
            return erg[0] if erg else None
        return None

    def _auftraege_abarbeiten(self, obs) -> None:
        with self.lock:
            auftraege, self._obs_auftraege = self._obs_auftraege, []
        for fn, fertig, erg in auftraege:
            try:
                erg.append(fn(obs))
            except Exception as fehler:
                log.warning("OBS-Auftrag fehlgeschlagen: %s", fehler)
            finally:
                fertig.set()

    def kamerabild(self, szene: str, breite: int = 960) -> bytes | None:
        """Standbild einer Szene (JPEG) fuer das Fenster "Nahaufnahme einstellen" (HTTP-Faden)."""
        import base64
        if szene not in self.kameras:
            return None
        self._nah_ansicht_bis = time.monotonic() + 8

        def holen(obs):
            zustand = "aktiv"
            try:
                if not obs._anfrage("GetSourceActive", {"sourceName": szene}).get("videoShowing"):
                    # Szene ist weder live noch in der Vorschau: Kamera evtl. abgeschaltet
                    # ("Deaktivieren, wenn nicht angezeigt") -> im Studiomodus in die Vorschau legen
                    zustand = "aus"
                    if obs._anfrage("GetStudioModeEnabled").get("studioModeEnabled"):
                        if self._nah_vorschau_alt is None:
                            self._nah_vorschau_alt = obs._anfrage("GetCurrentPreviewScene").get("currentPreviewSceneName", "")
                        obs._anfrage("SetCurrentPreviewScene", {"sceneName": szene})
                        zustand = "vorschau"
                elif self._nah_vorschau_alt is not None:
                    zustand = "vorschau"
            except Exception as fehler:
                log.debug("Nahaufnahme: Zustand der Szene nicht abgefragt: %s", fehler)
            a = obs._anfrage("GetSourceScreenshot", {"sourceName": szene, "imageFormat": "jpg",
                                                     "imageWidth": int(breite), "imageCompressionQuality": 75})
            with self.lock:
                self.nah_zustand = {"szene": szene, "zustand": zustand}
            return base64.b64decode(a["imageData"].split(",", 1)[1])
        return self.obs_auftrag(holen, warten_s=6.0)

    def _nah_vorschau_zurueck(self, obs) -> None:
        """Fenster zu (oder seit 8 s kein Bild mehr geholt): die alte Vorschau wiederherstellen."""
        alt, self._nah_vorschau_alt = self._nah_vorschau_alt, None
        self.nah_zustand = {}
        if alt:
            try:
                obs._anfrage("SetCurrentPreviewScene", {"sceneName": alt})
            except Exception as fehler:
                log.debug("Nahaufnahme: alte Vorschau nicht zurueck: %s", fehler)

    def _nah_setzen(self, b: dict) -> None:
        """Nahaufnahme fuer eine Kategorie bauen (unter Sperre; OBS-Teil im Hauptfaden)."""
        import nahaufnahme
        kat = str(b.get("kategorie", ""))
        namen = self.kategorie_namen()
        basis = str(b.get("basis", ""))
        if kat not in namen or basis not in self.kameras or basis.startswith(nahaufnahme.SZENEN_PRAEFIX):
            self._melden("Kategorie oder Kamera unbekannt", fehler=True)
            return
        try:
            zoom = min(2.0, max(1.0, float(b.get("zoom", 1.4))))  # bis 2-fach (Schärfe)
            mx, my = (min(1.0, max(0.0, float(b.get(k, 0.5)))) for k in ("mx", "my"))
        except (TypeError, ValueError):
            return
        ziel = nahaufnahme.SZENEN_PRAEFIX + re.sub(r"[^\w äöüÄÖÜß/&+-]", "", namen[kat]).strip()
        if not self.verbunden:
            self._melden("OBS ist nicht verbunden", fehler=True)
            return

        def bauen(obs):
            try:
                erg = nahaufnahme.szene_bauen(obs._anfrage, basis, ziel, zoom, mx, my)
            except ValueError as fehler:
                with self.lock:
                    self._melden(f"Nahaufnahme nicht angelegt: {fehler}", fehler=True)
                return None
            # Liedtexte in der neuen Szene muss der Liedfilter mitschalten
            e = getattr(obs, "e", None)
            if e is not None and getattr(e, "szenen", None) and basis in e.szenen and ziel not in e.szenen:
                e.szenen.append(ziel)
            if hasattr(obs, "_finde_szenenelemente"):
                obs.ziele, obs._eltern, _ = obs._finde_szenenelemente()
            daten = self._quellbild(obs, erg["kamera"])
            try:
                video = obs._anfrage("GetVideoSettings", None)
                kam = nahaufnahme.kamera_element(obs._anfrage("GetSceneItemList", {"sceneName": basis})["sceneItems"])
                geo = (kam["sceneItemTransform"], float(video["baseWidth"]), float(video["baseHeight"]))
            except Exception:
                geo = None
            with self.lock:
                if ziel not in self.nah_szenen:
                    self.nah_szenen.append(ziel)
                self._nah_alt = [s for s in self._nah_alt if s != ziel]  # frisch eingestellt: bleibt
                alt = self.nah.get(kat) or {}
                vorlagen = alt.get("vorlagen", []) if alt.get("basis") == basis else []
                self.nah[kat] = {"basis": basis, "zoom": zoom, "mx": mx, "my": my, "szene": ziel,
                                 "quelle": erg["kamera"], "vorlagen": vorlagen}
                x, y, bb, hh = erg["ausschnitt"]  # was wirklich zu sehen ist (am Rand ins Bild geschoben)
                gezeigt = {"mx": (x + bb / 2) / geo[1], "my": (y + hh / 2) / geo[2], "zoom": geo[1] / bb} if geo else None
                if daten and geo:  # bestaetigt: Kamerabild dazunehmen, alte Bilder auf den neuen Ausschnitt umrechnen
                    self._nah_vorlagen_faden = threading.Thread(
                        target=self._nah_vorlage_dazu, args=(kat, daten, geo, gezeigt),
                        name="nah-vorlage", daemon=True)
                    self._nah_vorlagen_faden.start()
                self.nah_hinweise.pop(kat, None)
                self._nah_letzt.pop(kat, None)
                self.standard_kameras[kat] = ziel
                self._szenen_geholt = 0.0
                scharf = erg["hochskalierung"]
                self._melden(f"Szene „{ziel}“ angelegt ({erg['kamera']}, {zoom:g}-fach)"
                             + (f" – Achtung: {scharf:.1f}-fach hochgerechnet, wirkt unscharf" if scharf >= nahaufnahme.UNSCHARF_AB else ""),
                             fehler=scharf >= nahaufnahme.UNSCHARF_AB)
                log.info("ABLAUF: Nahaufnahme %s aus %s (%.2f-fach, Mitte %.2f/%.2f, hochgerechnet %.2f)",
                         ziel, basis, zoom, mx, my, scharf)
                self._geaendert()
            return erg
        self._obs_auftraege.append((bauen, threading.Event(), []))

    # --- Nahaufnahmen der Kamera nachfuehren (kamerafolge.py) ------------------------------------------------------
    def _nah_vorlagen_ordner(self) -> Path:
        return self.stand_datei.parent / NAH_VORLAGEN

    def _nah_vorlage_dazu(self, kat: str, daten: bytes, geo: tuple, rahmen: dict) -> None:
        """Bestaetigtes Kamerabild zu den Vergleichsbildern. Die alten bekommen den neuen Ausschnitt umgerechnet
        (dieselbe Stelle); was sich nicht sicher umrechnen laesst oder dieselbe Kamerastellung zeigt, faellt weg."""
        import kamerafolge
        neu = kamerafolge.bild(daten)
        if neu is None:
            log.info("Nahaufnahme: kein brauchbares Kamerabild als Vergleichsbild (%s)", kat)
            return
        t, breite, hoehe = geo
        ordner = self._nah_vorlagen_ordner()
        with self.lock:
            alte = [dict(v) for v in (self.nah.get(kat) or {}).get("vorlagen", [])]
        behalten, weg = [], []
        for v in alte:
            try:
                bild = kamerafolge.bild((ordner / v["datei"]).read_bytes())
            except OSError:
                continue
            erg = kamerafolge.vergleichen(neu, bild)
            ziel = kamerafolge.nachfuehren(t, breite, hoehe, rahmen, erg, neu.shape[1], neu.shape[0]) \
                if erg["sicher"] and not erg["gleich"] else None
            if ziel and ziel.get("roh"):  # darf ausserhalb dieses Bilds liegen: die Stelle ist trotzdem bekannt
                behalten.append({**v, **{k: round(ziel["roh"][k], 4) for k in ("mx", "my", "zoom")}})
            else:
                weg.append(v["datei"])
        name = f"{re.sub(r'[^\w-]', '_', kat)}-{int(time.time() * 1000)}.jpg"
        try:
            ordner.mkdir(exist_ok=True)
            (ordner / name).write_bytes(daten)
        except OSError as fehler:
            log.warning("Nahaufnahme: Vergleichsbild nicht gespeichert: %s", fehler)
            return
        liste = [{"datei": name, **rahmen}] + behalten
        weg += [v["datei"] for v in liste[NAH_MAX_VORLAGEN:]]
        with self.lock:
            if kat in self.nah:
                self.nah[kat]["vorlagen"] = liste[:NAH_MAX_VORLAGEN]
                self._speichern()
        for d in weg:
            try:
                (ordner / d).unlink()
            except OSError:
                pass
        log.info("Nahaufnahme: %s hat %d Vergleichsbild(er), %d verworfen", kat, min(len(liste), NAH_MAX_VORLAGEN), len(weg))

    @staticmethod
    def _quellbild(obs, quelle: str) -> bytes | None:
        import base64
        import kamerafolge
        try:
            a = obs._anfrage("GetSourceScreenshot", {"sourceName": quelle, "imageFormat": "jpg",
                                                     "imageWidth": kamerafolge.BREITE, "imageCompressionQuality": 85})
            return base64.b64decode(a["imageData"].split(",", 1)[1])
        except Exception as fehler:
            log.debug("Nahaufnahme: Bild von %s nicht geholt: %s", quelle, fehler)
            return None

    def _nah_gesperrt(self, start: bool) -> str:
        """Unter Sperre: Grund, warum gerade nichts nachgefuehrt wird ("" = darf). Nie im Gottesdienst, beim Stream
        oder bei Aufnahme; ausser beim Start auch nicht ab NAH_SPERRE_VOR_MIN vor Beginn bis zum Ende."""
        if not self.verbunden:
            return "OBS nicht verbunden"
        if self._laeuft_gerade() or self.sendung.get("stream") is not False or self.sendung.get("aufnahme") is not False:
            return "Gottesdienst, Stream oder Aufnahme"
        if self._nah_vorschau_alt is not None or time.monotonic() < self._nah_ansicht_bis:
            return "Nahaufnahme wird gerade eingestellt"
        if not start and self.startzeit and (not self.datum or self.datum == self._heute()):
            h, m = map(int, self.startzeit.split(":"))
            beginn = datetime.datetime.combine(datetime.date.fromisoformat(self._heute()), datetime.time(h, m))
            jetzt = datetime.datetime.now()
            if beginn - datetime.timedelta(minutes=NAH_SPERRE_VOR_MIN) <= jetzt \
                    < beginn + datetime.timedelta(hours=GOTTESDIENST_DAUER_H):
                return "kurz vor oder im Gottesdienst"
        return ""

    def _nah_schleife(self) -> None:
        """Beim Start einmal alle Nahaufnahmen mit der Kamera abgleichen, danach alle NAH_PRUEFEN_S."""
        import kamerafolge
        if not kamerafolge.VERFUEGBAR:
            log.info("Nahaufnahme: OpenCV fehlt – Nahaufnahmen werden nicht nachgeführt")
            self._nah_start_geprueft = True
            return
        while True:
            try:
                self.nah_pruefen()
            except Exception:
                log.exception("Nahaufnahme: Prüfen fehlgeschlagen")
                self._nah_start_geprueft = True
            time.sleep(NAH_PRUEFEN_S)

    def nah_pruefen(self) -> None:
        """Ein Durchgang: je Kamera ein Standbild, mit den Vorlagen vergleichen; sicher -> nachfuehren, sonst vorschlagen."""
        import kamerafolge
        start = not self._nah_start_geprueft
        with self.lock:
            if self._nah_gesperrt(start):
                return
            ordner = self._nah_vorlagen_ordner()
            je_basis: dict[str, list[str]] = {}
            for kat, n in self.nah.items():
                if n.get("vorlagen") and n.get("szene") in self.nah_szenen:
                    je_basis.setdefault(n["basis"], []).append(kat)
        if not je_basis:
            self._nah_start_geprueft = True
            return
        import nahaufnahme
        for basis, kats in je_basis.items():
            def holen(obs, basis=basis):
                video = obs._anfrage("GetVideoSettings", None)
                kam = nahaufnahme.kamera_element(obs._anfrage("GetSceneItemList", {"sceneName": basis})["sceneItems"])
                if kam is None:
                    return None
                return (kam["sceneItemTransform"], kam["sourceName"], float(video["baseWidth"]), float(video["baseHeight"]),
                        self._quellbild(obs, kam["sourceName"]))
            erg = self.obs_auftrag(holen, warten_s=8.0)
            if not erg:
                continue
            t, quelle, breite, hoehe, daten = erg
            aktuell = kamerafolge.bild(daten)
            for kat in kats:
                with self.lock:
                    n = dict(self.nah.get(kat) or {})
                if not n:
                    continue
                self._nah_bewerten(kat, n, t, breite, hoehe, aktuell, start, ordner)
        self._nah_start_geprueft = True

    def _nah_kandidaten(self, n, t, breite, hoehe, aktuell, ordner) -> tuple[list, list, dict | None]:
        """Jedes Vergleichsbild einzeln: -> (sichere Rahmen, Ergebnisse, bester unsicherer Vorschlag)."""
        import kamerafolge
        sicher, ergebnisse, bester = [], [], None
        for v in n.get("vorlagen", []):
            try:
                vorlage = kamerafolge.bild((ordner / v["datei"]).read_bytes())
            except OSError:
                continue
            erg = kamerafolge.vergleichen(vorlage, aktuell)
            rahmen = {k: v[k] for k in ("mx", "my", "zoom")}
            if erg["gleich"]:
                ziel = {"ok": True, **rahmen}
            elif erg["aussage"]:
                ziel = kamerafolge.nachfuehren(t, breite, hoehe, rahmen, erg, aktuell.shape[1], aktuell.shape[0])
            else:
                continue
            ergebnisse.append(erg)
            if ziel["ok"] and (erg["sicher"] or erg["gleich"]):
                sicher.append(ziel)
            elif bester is None or erg["punkte"] > bester[1]:
                bester = (ziel, erg["punkte"])
        return sicher, ergebnisse, bester[0] if bester else None

    def _nah_bewerten(self, kat, n, t, breite, hoehe, aktuell, start, ordner) -> None:
        name = self.kategorie_namen().get(kat, kat)
        nach_neustart = n["szene"] in self._nah_alt
        if aktuell is None:  # kein Bild (Kamera aus): nichts sagen; nach einem Neustart wie bisher zuruecksetzen
            return
        sicher, ergebnisse, bester = self._nah_kandidaten(n, t, breite, hoehe, aktuell, ordner)
        grund, ziel = "Kamerabild nicht sicher wiedererkannt", None
        if sicher:
            mitte = {k: sorted(z[k] for z in sicher)[len(sicher) // 2] for k in ("mx", "my", "zoom")}
            einig = all(abs(z["mx"] - mitte["mx"]) < NAH_EINIG and abs(z["my"] - mitte["my"]) < NAH_EINIG
                        and abs(z["zoom"] / mitte["zoom"] - 1) < 2 * NAH_EINIG for z in sicher)
            ziel = {"ok": True, **mitte}
            if not einig:
                grund = "die Vergleichsbilder sind sich nicht einig"
        elif bester:
            ziel, einig = bester, False
            grund = bester.get("grund") if not bester["ok"] else "Kamerabild nicht ganz sicher wiedererkannt"
        else:
            einig = False
        if ziel is not None:
            # Steht die Kamera schon? Beim Start ja, sonst erst, wenn zwei Durchgaenge dasselbe ergeben
            sig = tuple(round(ziel.get(k, 0), 3) for k in ("mx", "my", "zoom"))
            alt = self._nah_letzt.get(kat)
            self._nah_letzt[kat] = sig
            if not (start or (alt is not None and all(abs(x - y) < 0.006 for x, y in zip(alt, sig)))):
                return
        if ziel is not None and einig:
            schon = abs(ziel["mx"] - n["mx"]) < 0.004 and abs(ziel["my"] - n["my"]) < 0.004 \
                and abs(ziel["zoom"] - n["zoom"]) < 0.01
            if not schon:
                self._nah_nachbauen(kat, ziel, n, name)
                return
            with self.lock:
                self._nah_alt = [s for s in self._nah_alt if s != n["szene"]]
                if self.nah_hinweise.get(kat, {}).get("art") == "vorschlag":
                    self.nah_hinweise.pop(kat)
                    self._geaendert(speichern=False)
            return
        if nach_neustart:  # nach einem Neustart: dann wie bisher zuruecksetzen
            return
        with self.lock:
            neu = {k: round(ziel[k], 4) for k in ("mx", "my", "zoom")} if ziel and "mx" in ziel else None
            h = {"art": "vorschlag", "text": f"Kamera „{n['basis']}“ verstellt? Nahaufnahme „{name}“ prüfen – {grund}",
                 "neu": neu}
            alt = self.nah_hinweise.get(kat, {})
            if alt.get("text") != h["text"] or alt.get("neu") != neu:
                self.nah_hinweise[kat] = h
                log.info("Nahaufnahme: Vorschlag %s: %s (%s)", kat, grund,
                         [{k: e.get(k) for k in ("punkte", "anteil", "dx", "dy", "zoom")} for e in ergebnisse])
                self._geaendert(speichern=False)

    def _nah_nachbauen(self, kat: str, ziel: dict, n: dict, name: str) -> None:
        """Szene mit dem nachgefuehrten Rahmen neu bauen (Vorlage und Ur-Rahmen bleiben)."""
        import nahaufnahme
        mx, my, zoom = (round(ziel[k], 4) for k in ("mx", "my", "zoom"))

        def bauen(obs):
            try:
                nahaufnahme.szene_bauen(obs._anfrage, n["basis"], n["szene"], zoom, mx, my)
            except ValueError as fehler:
                log.warning("Nahaufnahme: %s nicht nachgeführt: %s", n["szene"], fehler)
                return False
            if hasattr(obs, "_finde_szenenelemente"):
                obs.ziele, obs._eltern, _ = obs._finde_szenenelemente()
            return True
        if not self.obs_auftrag(bauen, warten_s=10.0):
            return
        with self.lock:
            if kat in self.nah:
                self.nah[kat].update({"mx": mx, "my": my, "zoom": zoom})
            self._nah_alt = [s for s in self._nah_alt if s != n["szene"]]
            self.nah_hinweise[kat] = {"art": "nachgefuehrt", "text": f"Kamera „{n['basis']}“ verstellt – Nahaufnahme "
                                      f"„{name}“ nachgeführt", "alt": {k: n[k] for k in ("mx", "my", "zoom")}}
            log.info("Nahaufnahme: %s nachgeführt (%.3f/%.3f, %.2f-fach, vorher %.3f/%.3f, %.2f)",
                     n["szene"], mx, my, zoom, n["mx"], n["my"], n["zoom"])
            self._speichern()
            self._geaendert()

    def _nah_hinweis(self, b: dict) -> None:
        """Knopf am Hinweis (unter Sperre): uebernehmen (Vorschlag), rueckgaengig, passt (so lassen = neue Vorlage)."""
        kat, wert = str(b.get("kategorie", "")), str(b.get("wert", ""))
        h, n = self.nah_hinweise.get(kat), self.nah.get(kat)
        if not h or not n:
            return
        if wert == "ok":
            self.nah_hinweise.pop(kat)
            self._geaendert(speichern=False)
            return
        rahmen = h.get("neu") if wert == "uebernehmen" else h.get("alt") if wert == "rueckgaengig" else \
            {k: n[k] for k in ("mx", "my", "zoom")} if wert == "passt" else None
        if not rahmen:
            return
        self.nah_hinweise.pop(kat)
        # Wie selbst eingestellt: Szene bauen und das jetzige Kamerabild als neue Vorlage
        self._nah_setzen({"kategorie": kat, "basis": n["basis"], **rahmen})

    def nah_unbenutzt(self, mit_listen: bool = False) -> list[str]:
        """Vom Plugin angelegte Nah-Szenen, die es in OBS noch gibt und die nirgends mehr gebraucht
        werden: keine Kategorie, kein Stichwort, kein Punkt, nicht live/Vorschau. Mit `mit_listen`
        auch nicht in einer gespeicherten Liste eines anderen Ablaufs."""
        benutzt = set(self.standard_kameras.values()) | set(self.stichwort_kameras.values())
        benutzt |= {p.get("kamera") for p in self.punkte} | {self.live, self.vorschau}
        frei = [s for s in self.nah_szenen if s in self.kameras and s not in benutzt]
        if mit_listen and frei:
            try:
                texte = [f.read_text(encoding="utf-8", errors="replace")
                         for f in Path(self.listen_ordner).glob("*.json")]
            except OSError:
                texte = []
            frei = [s for s in frei if not any(json.dumps(s, ensure_ascii=False) in x or json.dumps(s) in x for x in texte)]
        return frei

    def _nah_aufraeumen(self) -> None:
        """Unbenutzte Nah-Szenen in OBS loeschen (unter Sperre; OBS-Teil im Hauptfaden)."""
        weg = self.nah_unbenutzt(mit_listen=True)
        rest = [s for s in self.nah_unbenutzt() if s not in weg]
        if not weg:
            self._melden("Nichts aufzuräumen" + (f" – {', '.join(rest)} steht noch in einem gespeicherten Ablauf" if rest else ""))
            return

        def loeschen(obs):
            geloescht = self._nah_szenen_loeschen(obs, weg)
            with self.lock:
                self._melden(f"In OBS gelöscht: {', '.join(geloescht) or 'nichts'}"
                             + (f" – {', '.join(rest)} bleibt (steht in einem gespeicherten Ablauf)" if rest else ""),
                             fehler=len(geloescht) < len(weg))
                self._geaendert()
        self._obs_auftraege.append((loeschen, threading.Event(), []))

    def _nah_szenen_loeschen(self, obs, weg: list[str]) -> list[str]:
        """Im Hauptfaden: Szenen in OBS loeschen. -> was wirklich geloescht ist."""
        geloescht = []
        for s in weg:
            try:
                obs._anfrage("RemoveScene", {"sceneName": s})
                geloescht.append(s)
            except Exception as fehler:
                log.warning("ABLAUF: Szene %s nicht geloescht: %s", s, fehler)
        e = getattr(obs, "e", None)
        if e is not None and getattr(e, "szenen", None):
            e.szenen[:] = [s for s in e.szenen if s not in geloescht]
        if hasattr(obs, "_finde_szenenelemente"):
            obs.ziele, obs._eltern, _ = obs._finde_szenenelemente()
        with self.lock:
            self.nah_szenen = [s for s in self.nah_szenen if s not in geloescht]
            self.kameras = [s for s in self.kameras if s not in geloescht]
            self._szenen_geholt = 0.0
            log.info("ABLAUF: Nah-Szenen geloescht: %s", geloescht)
        return geloescht

    def _nah_neustart_merken(self, letzter: int) -> None:
        """Beim Laden des Stands: Wurde der Rechner seither neu gestartet, sind die Nahaufnahmen veraltet."""
        self._rechner_start = self._rechner_start or letzter
        if letzter and self._rechner_start != letzter:
            self._nah_alt = list(dict.fromkeys(self._nah_alt + self.nah_szenen + [n["szene"] for n in self.nah.values()
                                                                                  if n.get("szene")]))

    def _nah_zuruecksetzen(self, obs) -> None:
        """Nahaufnahmen von vor dem Rechner-Neustart: Kategorien und Punkte zurueck auf die Kamera dahinter, Szenen
        in OBS loeschen (nur selbst angelegte). Nie mitten im Gottesdienst, beim Stream oder bei Aufnahme."""
        with self.lock:
            if (not self._nah_alt or not self._nah_start_geprueft  # erst nachfuehren, was sicher geht
                    or not self.kameras or self._laeuft_gerade() or self._nah_vorschau_alt is not None
                    or self.sendung.get("stream") is not False or self.sendung.get("aufnahme") is not False):
                return
            alt, self._nah_alt = self._nah_alt, []
            basis = {n["szene"]: n["basis"] for n in self.nah.values() if n.get("szene") in alt}
            self._nah_basis.update(basis)
            for kameras in (self.standard_kameras, self.stichwort_kameras):
                for k, v in kameras.items():
                    if v in alt:
                        kameras[k] = basis.get(v) or self._nah_basis.get(v, "")
            for p in self.punkte:
                if p.get("kamera") in alt:
                    p["kamera"] = basis.get(p["kamera"]) or self._nah_basis.get(p["kamera"], KAMERA_STANDARD)
            self.nah = {k: n for k, n in self.nah.items() if n.get("szene") not in alt}
            weg = [s for s in self.nah_szenen if s in alt and s in self.kameras]
            self.nah_szenen = [s for s in self.nah_szenen if s not in alt or s in weg]
            live = self.live
        if live in weg:  # OBS startet mit der letzten Szene
            ziel = basis.get(live) or self._nah_basis.get(live)
            if ziel:
                try:
                    obs._anfrage("SetCurrentProgramScene", {"sceneName": ziel})
                except Exception as fehler:
                    log.warning("ABLAUF: %s nicht live: %s", ziel, fehler)
        self._nah_szenen_loeschen(obs, weg)
        with self.lock:
            self._melden("Rechner neu gestartet: Nahaufnahmen, die nicht sicher zur Kamera passen, zurückgesetzt – "
                         "im Reiter Kategorien über 🔍 neu einstellen")
            if self.datei and self.punkte:
                self._liste_speichern()
            self._geaendert()

    def obs_ausfuehren(self, obs) -> None:
        """Nach jedem Durchlauf des Liedfilters: anstehende Umschaltungen ausfuehren."""
        if self._obs_auftraege:
            self._auftraege_abarbeiten(obs)
        jetzt = time.monotonic()
        if self._nah_vorschau_alt is not None and jetzt > self._nah_ansicht_bis:
            self._nah_vorschau_zurueck(obs)
        if self._nah_alt:
            self._nah_zuruecksetzen(obs)
        with self.lock:
            if not self.verbunden:  # frisch verbunden: Startzeit sicherheitshalber neu setzen
                self.verbunden = True
                self._startzeit_offen = self.startzeit is not None
                self._szenen_geholt = 0.0
                self.vorschau = ""
            self._anfang_pruefen()
            self._waren_an_merken()
            self._stream_start_pruefen()
            stream_start, self._stream_start_offen = self._stream_start_offen, False
            self._mikros_melden()
            if self.automatik:
                self.pruefung_anstossen(sofort=False)
            kamera, self._kamera_offen = self._kamera_offen, None
            startzeit = self.startzeit if self._startzeit_offen else None
            self._startzeit_offen = False
            sendung_ende = self._stream_ende_um is not None and jetzt >= self._stream_ende_um
            if sendung_ende:
                self._stream_ende_um = None
        if sendung_ende:
            self._sendung_beenden(obs)
        if stream_start:
            self._stream_starten(obs)
        if kamera and jetzt - kamera[1] < KAMERA_FRIST_S:
            try:
                obs.schalte_szene(kamera[0])
                self.live = kamera[0]
            except Exception as fehler:
                log.warning("ABLAUF: Kamera '%s' nicht geschaltet: %s", kamera[0], fehler)
                self._melden(f"Kamera „{kamera[0]}“ nicht geschaltet: {fehler}", fehler=True)
            with self.lock:  # nach der Ueberblendung die naechste Kamera neu in die Vorschau
                self.vorschau = ""
                self._vorschau_ab = jetzt + VORSCHAU_NACH_S
        self._vorschau_setzen(obs, jetzt)
        if startzeit:
            try:
                geaendert = obs.setze_startzeit(self.startzeit_szene, startzeit)
                if geaendert:
                    log.info("ABLAUF: Startzeit %s in Szene '%s' eingetragen (%s)", startzeit,
                             self.startzeit_szene, ", ".join(geaendert))
            except Exception as fehler:
                log.warning("ABLAUF: Startzeit nicht in '%s' eingetragen: %s", self.startzeit_szene, fehler)
                self._melden(f"Startzeit nicht in Szene „{self.startzeit_szene}“ eingetragen: {fehler}",
                             fehler=True)
        if jetzt - self._szenen_geholt > 2:
            self._szenen_geholt = jetzt
            try:
                sendung = obs.sendung_status()
            except Exception as fehler:
                log.debug("Stream-Status nicht abgefragt: %s", fehler)
                sendung = {"stream": None, "aufnahme": None}
            self._aufnahme_folgen(obs, self.sendung.get("stream"), sendung)
            szenen, live = obs.szenen()
            kameras = [s for s in szenen if not s.startswith(tuple(self.kamera_ausblenden))]
            with self.lock:
                if kameras != self.kameras or live != self.live or sendung != self.sendung:
                    self.kameras, self.live, self.sendung = kameras, live, sendung
                    self._geaendert(speichern=False)

    def _stream_starten(self, obs) -> None:
        """Stream x min vor Beginn starten - Hauptfaden."""
        try:
            obs.stream_starten()
        except Exception as fehler:
            log.warning("ABLAUF: Stream nicht gestartet: %s", fehler)
            self._melden(f"Stream nicht gestartet: {fehler}", fehler=True)
            return
        log.info("ABLAUF: Stream gestartet (%g min vor Beginn)", self.stream_start_vor_min)
        self._melden(f"Stream gestartet ({self.stream_start_vor_min:g} min vor Beginn)")
        self._stream_start_versucht = time.monotonic()
        with self.lock:
            self._szenen_geholt = 0.0

    def _aufnahme_folgen(self, obs, vorher: bool | None, jetzt: dict) -> None:
        """Aufnahme folgt dem Stream: Stream an -> Aufnahme an, Stream aus -> Aufnahme aus.
        Nur bei einem beobachteten Wechsel (nicht beim Start des Liedfilters)."""
        stream = jetzt.get("stream")
        if self._stream_start_versucht is not None:
            if stream:
                self._stream_start_versucht = None
            elif time.monotonic() - self._stream_start_versucht > 30:
                self._stream_start_versucht = None
                log.warning("ABLAUF: Stream laeuft 30 s nach dem Start noch nicht")
                self._melden("Stream läuft nicht – in OBS „Übertragung verwalten“ prüfen "
                             "(ist eine YouTube-Übertragung vorbereitet?)", fehler=True)
        if not self.aufnahme_mit_stream or vorher is None or stream is None or stream == vorher:
            return
        try:
            if obs.aufnahme_schalten(bool(stream)):
                jetzt["aufnahme"] = bool(stream)
                log.info("ABLAUF: Aufnahme %s (folgt dem Stream)", "gestartet" if stream else "beendet")
        except Exception as fehler:
            log.warning("ABLAUF: Aufnahme nicht geschaltet: %s", fehler)
            self._melden(f"Aufnahme nicht {'gestartet' if stream else 'beendet'}: {fehler}", fehler=True)

    def _sendung_beenden(self, obs) -> None:
        """Stream (und Aufnahme) in OBS beenden - Hauptfaden."""
        try:
            beendet = obs.sendung_beenden(self.aufnahme_beenden)
        except Exception as fehler:
            log.warning("ABLAUF: Stream nicht beendet: %s", fehler)
            self._melden(f"Stream nicht beendet: {fehler}", fehler=True)
            return
        log.info("ABLAUF: nach der Schluss-Szene beendet: %s", ", ".join(beendet) or "nichts (lief nicht)")
        self._melden("Beendet: " + (" und ".join(beendet) if beendet else "nichts – Stream lief nicht")
                     + (". YouTube beendet die Übertragung nach etwa 1 Minute, wenn sie mit "
                        "„Automatisches Beenden“ angelegt wurde." if "Stream" in beendet else ""))
        with self.lock:
            self._szenen_geholt = 0.0  # Status gleich neu holen

    def stream_ende_in(self) -> int | None:
        """Sekunden bis zum Beenden des Streams nach der Schluss-Szene (None: nichts geplant)."""
        if self._stream_ende_um is None:
            return None
        return max(0, round(self._stream_ende_um - time.monotonic()))

    def _vorschau_setzen(self, obs, jetzt: float) -> None:
        """Was als Naechstes live kommt (vorschau_szene) in die Vorschau - nur wenn sie sich geaendert hat, damit
        eine von Hand gewaehlte Vorschau nicht staendig ueberschrieben wird."""
        with self.lock:
            if (not self.vorschau_an or not self.kameras_schalten() or jetzt < self._vorschau_ab
                    or jetzt < self._nah_ansicht_bis):  # Fenster "Nahaufnahme" nutzt die Vorschau
                return
            # erst, wenn der Ablauf laeuft - sonst aendert schon der Start von OBS die Vorschau
            ziel = self.vorschau_szene() if self.aktuell is not None else ""
            if not ziel or ziel == self.vorschau:
                return
        try:
            if not obs.setze_vorschau(ziel):
                self._vorschau_ab = jetzt + 10  # Studiomodus aus: spaeter nochmal schauen
                return
            log.info("ABLAUF: Vorschau '%s' (kommt als Naechstes)", ziel)
        except Exception as fehler:
            log.warning("ABLAUF: Vorschau '%s' nicht gesetzt: %s", ziel, fehler)
        with self.lock:
            self.vorschau = ziel
            self._geaendert(speichern=False)

    def obs_zustand(self, laeuft: bool) -> None:
        """Eigenstaendiger Betrieb: ob OBS ueberhaupt laeuft (fuer den Hinweis mit „OBS starten“)."""
        with self.lock:
            if self.obs_laeuft != laeuft:
                self.obs_laeuft = laeuft
                self._geaendert(speichern=False)

    def getrennt(self) -> None:
        with self.lock:
            if self.verbunden:
                self.verbunden = False
                self._geaendert(speichern=False)

    # --- Zustand ----------------------------------------------------------------
    def _melden(self, text: str, fehler: bool = False, nur_pc: bool = False) -> None:
        with self.lock:
            self.meldung = {"text": text, "fehler": fehler, "zeit": time.time(), "nur_pc": nur_pc}
            self.version += 1

    def im_gottesdienst(self) -> bool:
        """Von GODI_VORLAUF_MIN vor der Startzeit bis alle Punkte erledigt sind, am Tag des Ablaufs."""
        if not self.punkte or not self.startzeit or all(p["erledigt"] for p in self.punkte):
            return False
        heute = self._heute()
        if self.datum and self.datum != heute:
            return False
        h, m = map(int, self.startzeit.split(":"))
        beginn = datetime.datetime.combine(datetime.date.fromisoformat(heute), datetime.time(h, m))
        return (beginn - datetime.timedelta(minutes=GODI_VORLAUF_MIN) <= datetime.datetime.now()
                < beginn + datetime.timedelta(hours=GOTTESDIENST_DAUER_H))

    def _waren_an_merken(self) -> None:
        """Hoechstens jede Sekunde: Kanaele festhalten, die im Gottesdienst an sind (Nutzer, 25.12.2026). Unter Sperre."""
        jetzt = time.monotonic()
        if self.mikros is None or jetzt - self._waren_an_um < 1 or not self.im_gottesdienst():
            return
        self._waren_an_um = jetzt
        schl = self._anfang_schluessel()
        if self._pult_gefragt_fuer != schl and self.pult_abfragen is not None and self.mikros.verbunden:
            self._pult_gefragt_fuer = schl  # einmal: was schon vorher an war, meldet das Pult nicht von selbst
            threading.Thread(target=self.pult_abfragen, daemon=True).start()
        laut_pult = self.pult_an() if self.pult_an is not None else set()
        neu = [n for n in (k["name"] for k in self.mikros.kanaele)
               if n not in self.waren_an and (self.mikros.ist(n) or n in laut_pult)]
        if neu:
            self.waren_an += neu
            self._geaendert()

    def relevante_mikros(self) -> list[str]:
        """Mikros, die in diesem Gottesdienst irgendwo angehen (An-Listen aller Punkte, mit „ohne Headset“;
        Video/Ton am Punkt: die von „Film“), und alle, die ab 10 min vor Beginn an waren - fuer „Nur Godi“ im Ton-Teil der App (Nutzer, 24.12.2026)."""
        if self.mikros is None:
            return []
        with self.lock:
            self._waren_an_merken()  # auch ohne OBS, solange die App schaut
            schl = (self.nr, self.version, json.dumps(self.optionen, sort_keys=True))
            if getattr(self, "_relevant_cache", (None,))[0] == schl:
                return self._relevant_cache[1]
            namen: set[str] = set()
            film = False
            for p in self.punkte:
                kat = p["kategorie"]
                eigen = self._ohne_headset(kat, p.get("mikros"), p["text"])
                namen.update(self.mikros.zuordnung(kat, eigen)["an"])
                film = film or any(typ_von(m) in ("video", "audio") for m in self._bestaetigte(p))
            if film:
                namen.update(self.mikros.zuordnung("film")["an"])
            # dazu, was an war, obwohl es nicht im Plan steht; zwei Namen fuer denselben Pult-Kanal: der im Plan gilt
            nummer = {k["name"]: str(k.get("kanal") or k["name"]) for k in self.mikros.kanaele}
            belegt = {nummer.get(n, n) for n in namen}
            for n in self.waren_an:
                if n in nummer and nummer[n] not in belegt:
                    namen.add(n)
                    belegt.add(nummer[n])
            aus = sorted(namen)
            self._relevant_cache = (schl, aus)
            return aus

    def _mikros_melden(self) -> None:
        """Dem Mikro-Baustein den laufenden Punkt melden, wenn er sich geaendert hat (unter Sperre)."""
        if self.mikros is None:
            return
        p = self.punkte[self.aktuell] if self.aktuell is not None and self.aktuell < len(self.punkte) else None
        n = self.naechster_index()
        q = self.punkte[n] if n is not None and n < len(self.punkte) else None
        naechste = q["kategorie"] if q else None
        eigen, naechste_eigen = (p.get("mikros") if p else None), (q.get("mikros") if q else None)
        kategorie, text = (p["kategorie"] if p else None), (p["text"] if p else "")
        if self._video_laeuft:  # Video: fest die Mikros von "Film" (z. B. PC-Ton)
            kategorie, eigen, text = "film", None, "Video: " + text
        elif self._ton_laeuft():  # Ton vom PC: dieselben Mikros wie beim Video (PC-Kanal)
            kategorie, eigen, text = "film", None, "Ton: " + text
        else:
            eigen = self._ohne_headset(kategorie, eigen, text)
        naechste_eigen = self._ohne_headset(naechste, naechste_eigen, q["text"] if q else "")
        # Lied mit H beendet (Text weg, gleich kommt B + naechster Punkt): Mikros des naechsten Punkts schon an
        # (Nutzer, 24.12.2026); kommt danach wieder eine Folie, ist _abgeblendet weg und sie gehen wieder aus
        vorab = bool(p is not None and q is not None and self._abgeblendet and not self._video_laeuft
                     and self._ist_lied_des_punkts(p, self._abgeblendet))
        # alle Punkte durch: Gottesdienst vorbei - dann geht auch ein Headset mit "anlassen" aus
        ende = bool(p is None and self.punkte and all(x["erledigt"] for x in self.punkte))
        fuer = (self.aktuell, text, kategorie, naechste, json.dumps(eigen), json.dumps(naechste_eigen), vorab, ende)
        if fuer != self._mikros_fuer:
            self._mikros_fuer = fuer
            if ende:
                self.mikros.punkt(kategorie, text, naechste, eigen=eigen, naechste_eigen=naechste_eigen, vorab=vorab, ende=True)
            else:
                self.mikros.punkt(kategorie, text, naechste, eigen=eigen, naechste_eigen=naechste_eigen, vorab=vorab)

    # --- SongBeamer-Ablaufplan (.col) schreiben, Lieder/Medien einfuegen ---------------
    def _col_datei_name(self, p: dict) -> str:
        """Eintrag fuer FileName: Lieder relativ zum Liedordner (wie SongBeamer selbst), Dateien im
        SongBeamer-Ordner als ..\\Hintergrund\\..., sonst der volle Pfad."""
        songs = self._songs()
        if songs:
            try:
                r = os.path.relpath(p, songs)
            except ValueError:  # anderes Laufwerk
                r = ""
            if r and not r.startswith(".." + os.sep + ".."):
                return r
        return str(p)

    def col_eintraege(self) -> list[dict]:
        """Eintraege des SongBeamer-Ablaufplans aus dem Plan (unter Sperre): je Punkt eine Zeile
        (Ueberschrift ohne Datei), dazu das Lied (mit Strophenfolge) und die Bilder/Videos."""
        aus = []
        for p in self.punkte:
            if p.get("anfang"):
                continue
            lied = self._lied_datei(p) if (self._ist_liedpunkt(p) or p.get("sb") or p.get("lied")) else None
            if not lied:
                # Ueberschrift nur fuer Punkte ohne Lied - ein Lied steht nicht doppelt im Plan
                # ("Lied: Fürchte dich nicht von …" / "Fürchte dich nicht"; Nutzer 22.12.2026)
                aus.append({"caption": p["text"], "datei": ""})
            if lied:
                e = {"caption": _anzeige(Path(lied).stem), "datei": lied}
                folge = p.get("folge")
                if isinstance(folge, list) and folge:
                    e["vers_order"] = [str(x) for x in folge]
                aus.append(e)
            for m in p.get("medien", []):
                if not m.get("vorschlag"):
                    aus.append({"caption": _anzeige(Path(m["datei"]).stem), "datei": m["datei"]})
        return aus

    def col_text(self) -> str:
        """Delphi-DFM wie SongBeamers .col (Text, Umlaute als #228)."""
        z = ["object AblaufPlanItems: TAblaufPlanItems", "  items = <"]
        eintraege = self.col_eintraege()
        for n, e in enumerate(eintraege):
            z.append("    item")
            z += _dfm_eigenschaft("Caption", e["caption"])
            if e["datei"]:
                z.append("      Color = clBlue")
                z += _dfm_eigenschaft("FileName", self._col_datei_name(e["datei"]))
                if e.get("vers_order"):
                    z += _dfm_eigenschaft("VerseOrder", ",".join(e["vers_order"] + ["STOP"]))
            else:
                z.append("      Color = clBlack")
            z.append("    end>" if n == len(eintraege) - 1 else "    end")
        if not eintraege:
            z[-1] = "  items = <>"
        z.append("end")
        return "\r\n".join(z) + "\r\n"

    def col_pfad(self) -> Path | None:
        """Wohin die .col kommt: in den SongBeamer-Ordner (Liedordner, dort liegen alle Plaene;
        Nutzer 22.12.2026), gleicher Name wie die Ablauf-Datei. Gibt es dort schon eine .col mit dem
        Namen, die nicht von hier stammt, wird sie nicht ueberschrieben (" (Regie-Plugin)" angehaengt).
        Ohne SongBeamer-Ordner: neben die Ablauf-Datei."""
        if not self.datei:
            return None
        d = Path(self.datei)
        q = d if d.is_absolute() else self.ordner / d
        songs = self._songs()
        ordner = songs if songs and songs.is_dir() else q.parent
        if not ordner.is_dir():
            return None
        ziel = ordner / (q.stem + ".col")
        if ziel.exists() and ziel.name not in self._col_eigene():
            ziel = ordner / (q.stem + " (Regie-Plugin).col")
        return ziel

    def tagesplan(self, heute: datetime.date | None = None) -> dict:
        """Welche .col soll SongBeamer beim Start oeffnen? (Autostart/„SongBeamer starten“; Nutzer 23.12.2026)
        SongBeamer uebernimmt eine .col als Plan nur beim Start (laeuft er schon, haengt er sie nur als Eintrag an).
        1. die gleichnamige .col zum geladenen Ablauf, wenn der von heute ist (Starter/„Ablaufplan speichern“/von Hand)
        2. sonst eine .col mit dem heutigen Datum im Namen - gesucht wie die Lied-Statistik: Ablauf-Ordner im
           OneDrive mit Unterordnern, weitere Ordner, SongBeamer-Ordner (oberste Ebene), SongBeamers Datenordner
        Steht schon die Mehrheit ihrer Lieder in SongBeamers Plan (Autosave.col), bleibt der: das Team hat ihn
        dann wohl selbst vorbereitet. Erzeugt wird nichts (ohne SongBeamer-Plan fehlen die genauen Lieddateien).
        Rueckgabe: {"col": Pfad oder "", "grund": Satz} - nur lesen, HTTP-Faden."""
        import liederindex
        import sbplan
        tag = (heute or datetime.date.today()).isoformat()
        kandidaten: list[Path] = []
        with self.lock:
            datei, datum = self.datei, self.datum
            eigen = self.col_pfad() if datei and datum == tag else None
        if eigen is not None:
            for k in (eigen.with_name(Path(datei).stem + ".col"), eigen):
                if k.is_file() and k not in kandidaten:
                    kandidaten.append(k)
        songs = self._songs()
        ordner = self._plan_ordner() + ([songs] if songs else [])  # wie die Lied-Statistik, auch Unterordner (OneDrive)
        alle = [c for c in liederindex.plan_dateien(ordner, songs) if c.name.casefold() != "autosave.col"]
        if eigen is not None:  # gleichnamig zum Ablauf von heute, wo sie auch liegt (z. B. neben der .docx im OneDrive)
            kandidaten += [c for c in alle if c.stem.casefold() == Path(datei).stem.casefold() and c not in kandidaten]
        datiert = [c for c in alle if liederindex.datum_aus_name(c.name) == tag]
        kandidaten += [c for c in sorted(datiert, key=lambda c: c.stat().st_mtime, reverse=True) if c not in kandidaten]
        if not kandidaten:
            return {"col": "", "grund": f"keine Plan-Datei für heute ({tag})"}
        col = kandidaten[0]
        try:
            soll = {str(e["datei"]).casefold() for e in sbplan.lese_col(col) if e.get("typ") == "lied" and e.get("datei")}
        except Exception as fehler:
            return {"col": "", "grund": f"{col.name} nicht lesbar: {fehler}"}
        try:
            _, offen = sbplan.aktueller_plan()
        except Exception:
            offen = []
        ist = {str(e["datei"]).casefold() for e in offen if e.get("typ") == "lied" and e.get("datei")}
        def naehe(lieder: set[str]) -> float:
            return len(lieder & ist) / max(1, len(lieder | ist))

        # Zwei Gottesdienste am selben Tag teilen sich oft Lieder (24.12.2026: „Stille Nacht“, „O du fröhliche“):
        # Passt der offene Plan besser zu einer anderen .col von heute, ist er deren Plan und wird ersetzt.
        anderer = False
        for k in datiert:
            if k == col:
                continue
            try:
                lieder = {str(e["datei"]).casefold() for e in sbplan.lese_col(k) if e.get("typ") == "lied" and e.get("datei")}
            except Exception:
                continue
            anderer = anderer or naehe(lieder) > naehe(soll)
        if soll and not anderer and len(soll & ist) * 2 >= len(soll):
            return {"col": "", "grund": f"SongBeamer hat den Plan schon ({len(soll & ist)} von {len(soll)} Liedern aus {col.name})"}
        return {"col": str(col), "grund": f"Plan für heute: {col.name}"}

    def _col_liste_pfad(self) -> Path:
        return self._index_pfad().parent / "col_geschrieben.json"

    def _col_eigene(self) -> set[str]:
        try:
            return set(json.loads(self._col_liste_pfad().read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            return set()

    def col_schreiben(self) -> Path | None:
        """Den Plan als SongBeamer-Ablaufplan speichern (unter Sperre)."""
        ziel = self.col_pfad()
        if ziel is None:
            self._melden("Erst einen Ablauf laden", fehler=True)
            return None
        text = self.col_text()
        try:
            tmp = ziel.with_suffix(".col.tmp")
            tmp.write_bytes(text.encode("cp1252", "replace"))  # #-Escapes: reines ASCII
            os.replace(tmp, ziel)
        except OSError as fehler:
            self._melden(f"Ablaufplan nicht gespeichert: {fehler}", fehler=True)
            return None
        self.col_datei = str(ziel)
        try:
            eigene = sorted(self._col_eigene() | {ziel.name})
            self._col_liste_pfad().write_text(json.dumps(eigene, ensure_ascii=False, indent=0), encoding="utf-8")
        except OSError:
            pass
        log.info("ABLAUF: SongBeamer-Ablaufplan geschrieben: %s", ziel)
        self._melden(f"SongBeamer-Ablaufplan gespeichert: {ziel.name}")
        return ziel

    def _col_zeigen(self) -> None:
        if self.col_datei and Path(self.col_datei).is_file():
            import subprocess
            subprocess.Popen(["explorer", "/select,", self.col_datei])

    def _einfuegen(self, i: int, pfad: str) -> None:
        """Am Starter gesucht: Lied an einen Liedpunkt ohne Datei, sonst als neuer Punkt danach;
        Bild/Video/PowerPoint an den Punkt."""
        q = Path(self._lokal(pfad))
        if not q.is_file():
            self._melden("Datei nicht gefunden", fehler=True)
            return
        if q.suffix.lower() != ".sng":
            if not self.medium_setzen(i, str(q)):
                self._melden("Kein Bild/Video/PowerPoint", fehler=True)
            return
        p = self.punkte[i]
        if p["kategorie"] == "lied" and not self._lied_datei(p) and not p.get("sb"):
            p["lied"] = self._portabel(str(q))
            p["fragen_weg"] = [x for x in p.get("fragen_weg") or [] if x != "strophen"]
        else:
            neu = self._punkt_neu(_anzeige(q.stem), "lied")
            neu["lied"] = self._portabel(str(q))
            vorher = list(self.punkte)
            self.punkte.insert(i + 1, neu)
            self._indizes_umrechnen(vorher)
        log.info("ABLAUF: Lied eingefuegt bei '%s': %s", p["text"], q.name)
        self.fragen_offen = True
        self._liste_speichern()

    def _suchindex(self) -> list[tuple[str, set[str], str, str]] | None:
        """Je Lied (wie bib.lieder): Titel+Dateiname, dessen Woerter, Ordner, ganzer Liedtext (normalisiert).
        Einmal je geladener Bibliothek."""
        ab = self._abgleich
        if ab is None:
            return None
        if getattr(self, "_suchindex_von", None) is not ab:
            texte: list[list[str]] = [[] for _ in ab.bib.lieder]
            for f, i in enumerate(getattr(ab, "folie_lied", [])):  # ohne Folientexte: nur Titel
                texte[i].append(ab.folien_text[f])
            idx = []
            for i, lied in enumerate(ab.bib.lieder):
                titel = normalisiere(f"{ab.titel_norm[i]} {lied.datei.stem}")
                idx.append((titel, set(titel.split()), normalisiere(lied.datei.parent.name), " ".join(texte[i])))
            self._suchindex_daten, self._suchindex_von = idx, ab
        return self._suchindex_daten

    def lied_wahl(self, i: int, nur_plan: bool = False) -> dict:
        """Fuer den Medien-Kasten eines Liedpunkts (Nutzer, 24.12.2026; HTTP-Faden): Lieder im SongBeamer-Plan und
        Vorschlaege mit Statistik; gesucht wird dazu mit lieder_suche."""
        import liederindex
        import sbplan
        with self.lock:
            if not 0 <= i < len(self.punkte):
                return {"plan": [], "vorschlaege": [], "aktuell": ""}
            p = self.punkte[i]
            jetzt = self._lied_datei(p) or ""
            kand = self._kandidaten(p) if self._abgleich is not None and not nur_plan else []  # nur_plan: z. B. Predigt
        items = self._sb_plan_eintraege()
        im_plan = {Path(e["datei"]).name.lower() for e in items if e.get("typ") == "lied" and e.get("datei")}
        gleich = lambda d: bool(jetzt) and Path(d).name.lower() == Path(jetzt).name.lower()
        plan = [{"name": sbplan.anzeige(Path(e["datei"]).stem), "ordner": sbplan.anzeige(Path(e["datei"]).parent.name),
                 "pfad": self._portabel(e["datei"]), "aktuell": gleich(e["datei"]), "im_plan": True}
                for e in items if e.get("typ") == "lied" and e.get("datei") and Path(e["datei"]).is_file()]
        vorschlaege = []
        for x in kand[:6]:
            try:
                vorschau = liederindex.vorschau(x["datei"])
            except Exception:
                vorschau = []
            vorschlaege.append({"name": x["name"], "ordner": x["ordner"], "pfad": self._portabel(x["datei"]),
                                "anzahl": x["anzahl"], "aktuell": gleich(x["datei"]), "vorschau": vorschau,
                                "im_plan": Path(x["datei"]).name.lower() in im_plan})
        return {"plan": plan, "vorschlaege": vorschlaege, "aktuell": Path(jetzt).stem if jetzt else "",
                "im_plan": sorted(im_plan)}

    def _lied_neu(self, nach: int, pfad: str) -> bool:
        """Neuer Liedpunkt mit genau diesem Lied nach Punkt nach (-1 = ganz vorne; unter Sperre)."""
        d = self.lied_datei(pfad)
        if d is None:
            self._melden("Lied nicht in der Bibliothek", fehler=True)
            return False
        neu = self._punkt_neu(_anzeige(d.stem), "lied")
        neu["lied"], neu["lied_hand"] = self._portabel(str(d)), True
        neu["fragen_weg"] = ["lied"]
        vorher = list(self.punkte)
        self.punkte.insert(nach + 1, neu)
        self._indizes_umrechnen(vorher)
        log.info("ABLAUF: Lied als neuer Punkt nach %d: %s", nach, d.name)
        self.fragen_offen = True
        self._pruefung_um = 0.0
        self._liste_speichern()
        return True

    # --- Zuordnung Ablauf <-> SongBeamer-Plan als Uebersicht (Nutzer, 02.01.2027) ---------------------------
    def zuordnung_uebersicht(self) -> dict:
        """Links die Punkte, rechts SongBeamers Plan, dazu die Verbindungen (HTTP-Faden).
        Idealerweise laufen alle Linien gerade nebeneinander; Kreuzungen (Reihenfolge passt nicht) und Luecken
        (auf beiden Seiten an derselben Stelle etwas ohne Partner = wohl dasselbe) sieht man sofort."""
        import sbplan
        plan = self._sb_plan_eintraege()
        rechts = []
        for k, e in enumerate(plan):
            datei = str(e.get("datei") or "")
            rechts.append({"k": k, "name": (sbplan.anzeige(Path(datei).stem) if datei else "")
                           or str(e.get("caption_anzeige") or e.get("caption") or "?"),
                           "typ": e.get("typ") or "", "pfad": datei, "neu": bool(e.get("neu")),
                           "existiert": bool(e.get("existiert", True))})
        with self.lock:
            links = []
            for i, p in enumerate(self.punkte):
                d = (p.get("sb") or {}).get("datei") or self._gewaehlt(p) or ""
                liedartig = bool(p["kategorie"] == "lied" or p.get("sb") or p.get("lied")
                                 or any(w.startswith("fehlt im SongBeamer") for w in p.get("warnungen") or []))
                v = p.get("vorschlag") or {}
                links.append({"i": i, "text": p["text"], "kategorie": p["kategorie"], "lied": liedartig and not p.get("anfang"),
                              "ohne_lied": self._ohne_lied(p), "datei": str(d), "hand": bool(p.get("lied_hand")),
                              "vorschlag": str(v.get("datei") or ""), "erledigt": p["erledigt"], "aktuell": i == self.aktuell})
        # Linien: gleiche Datei, in Reihenfolge (zweimal dasselbe Lied: erstes freies)
        belegt: set[int] = set()
        linien = []
        for l in links:
            if not l["datei"]:
                continue
            name = Path(l["datei"]).name.casefold()
            k = next((r["k"] for r in rechts if r["k"] not in belegt and r["pfad"]
                      and Path(r["pfad"]).name.casefold() == name), None)
            if k is not None:
                belegt.add(k)
                linien.append({"i": l["i"], "k": k})
        ks = [x["k"] for x in linien]
        for n, x in enumerate(linien):  # kreuzt eine andere Linie = Reihenfolge stimmt nicht
            x["kreuzt"] = any((ks[m] > x["k"]) if m < n else (ks[m] < x["k"]) for m in range(len(linien)) if m != n)
        # Luecken: zwischen zwei Linien links genau ein Liedpunkt ohne Lied, rechts genau ein freies Lied -> Vorschlag
        vorschlaege = []
        zu_i = {x["i"] for x in linien}
        grenzen = [(-1, -1)] + [(x["i"], x["k"]) for x in sorted(linien, key=lambda x: x["i"]) if not x["kreuzt"]] \
            + [(len(links), len(rechts))]
        for (i0, k0), (i1, k1) in zip(grenzen, grenzen[1:]):
            l_frei = [l for l in links[i0 + 1:i1] if l["lied"] and not l["ohne_lied"] and l["i"] not in zu_i]
            r_frei = [r for r in rechts[k0 + 1:k1] if r["typ"] == "lied" and r["k"] not in belegt]
            if len(l_frei) == 1 and len(r_frei) == 1:
                vorschlaege.append({"i": l_frei[0]["i"], "k": r_frei[0]["k"]})
        for l in links:  # Strophenanfang/KI hatte schon einen Vorschlag
            if l["vorschlag"] and l["i"] not in zu_i and not any(v["i"] == l["i"] for v in vorschlaege):
                k = next((r["k"] for r in rechts if r["k"] not in belegt and r["pfad"]
                          and Path(r["pfad"]).name.casefold() == Path(l["vorschlag"]).name.casefold()), None)
                if k is not None:
                    vorschlaege.append({"i": l["i"], "k": k})
        for r in rechts:
            r["frei"] = r["typ"] == "lied" and r["k"] not in belegt
            # wohin ein freies Lied als neuer Punkt kaeme: nach dem Punkt, dessen Lied im Plan davor steht
            davor = [x["i"] for x in linien if x["k"] < r["k"] and not x["kreuzt"]]
            r["nach"] = max(davor) if davor else -1
        return {"links": links, "rechts": rechts, "linien": linien, "vorschlaege": vorschlaege,
                "plan": self.pruefung.get("plan", ""), "zeit": self.pruefung.get("zeit")}

    def _lied_setzen(self, i: int, pfad: str) -> bool:
        """Lied eines Punkts von Hand festlegen (unter Sperre): nur Lieder der geladenen Bibliothek."""
        if not 0 <= i < len(self.punkte):
            return False
        d = self.lied_datei(pfad)
        if d is None:
            self._melden("Lied nicht in der Bibliothek", fehler=True)
            return False
        p = self.punkte[i]
        if (self._gewaehlt(p) or "").lower() != str(d).lower():
            p.pop("folge", None)  # Strophen galten dem alten Lied
        p["lied"], p["lied_hand"] = self._portabel(str(d)), True
        p["fragen_weg"] = sorted(set(p.get("fragen_weg") or []) - {"strophen"} | {"lied"})
        log.info("ABLAUF: Lied fuer '%s' von Hand: %s", p["text"], d.name)
        self.fragen_offen = True
        self._pruefung_um = 0.0  # gleich gegen den SongBeamer-Plan pruefen (Strophen von dort)
        if i == self.aktuell and self.songbeamer is not None and self.songbeamer_koppeln():
            self._begonnen_bei = None  # Weiter laedt das neue Lied
        self._liste_speichern()
        return True

    def lieder_suche(self, suche: str, hoechstens: int = 20) -> dict:
        """Liedsuche (Starter, Assistent, App „＋ Lied hinzufügen“; HTTP-Faden). Jedes Wort muss irgendwo
        vorkommen; Rangfolge (Nutzer, 23.12.2026: „Suche eher schlecht, Statistik mitbenutzen“):
        ganzes Wort im Titel > Wortanfang im Titel > Teilwort > Ordner > nur im Liedtext; Nummern exakt
        („187“ trifft nicht „1870“); dazu, wie oft und wie kuerzlich das Lied in alten SongBeamer-Plaenen
        stand (Lied-Statistik). Ohne Treffer: aehnliche Woerter (Tippfehler)."""
        import difflib
        import math
        import liederindex
        worte = [w for w in normalisiere(suche).split() if w]
        idx = self._suchindex()
        if not worte or idx is None:
            return {"eintraege": [], "gesamt": 0}
        lieder = self._abgleich.bib.lieder
        stat = (self._index_holen() or {}).get("dateien") or {}
        songs = self._songs()
        heute = datetime.date.today()

        def statistik(lied) -> tuple[int, str]:
            r = (liederindex.relativ(str(lied.datei), songs) or "").casefold()
            s = stat.get(r) or {}
            return int(s.get("anzahl", 0)), str(s.get("zuletzt", ""))

        def wert(w: str, titel: str, woerter: set[str], ordner: str, text: str) -> float | None:
            if w.isdigit():  # Liednummer: nur als ganze Zahl
                return 12.0 if w in woerter else (3.0 if re.search(rf"\b{w}\b", ordner) else None)
            if w in woerter:
                return 10.0
            if any(x.startswith(w) for x in woerter):
                return 7.0
            if w in titel:
                return 4.0
            if w in ordner:
                return 2.0
            if len(w) >= 3 and re.search(rf"\b{re.escape(w)}", text):
                return 1.5
            return None

        def suchen(ws: list[str]) -> list[tuple[float, int]]:
            treffer = []
            for i, (titel, woerter, ordner, text) in enumerate(idx):
                summe = 0.0
                for w in ws:
                    x = wert(w, titel, woerter, ordner, text)
                    if x is None:
                        break
                    summe += x
                else:
                    if " ".join(ws) in titel:  # Wortfolge wie eingegeben
                        summe += 3
                    if titel.startswith(ws[0]):
                        summe += 2
                    treffer.append((summe, i))
            return treffer

        treffer = suchen(worte)
        aehnlich = False
        if not treffer:  # Tippfehler: jedes unbekannte Wort durch das aehnlichste Titelwort ersetzen
            wortschatz = {x for _, woerter, _, _ in idx for x in woerter if len(x) >= 3}

            def naechstes(w: str) -> str:
                """Aehnlichstes Titelwort; vertauschte Buchstaben („zoin“) zaehlen fast wie richtig."""
                best, bester = w, 0.74
                sw = sorted(w)
                for x in wortschatz:
                    if abs(len(x) - len(w)) > 2:
                        continue
                    m = difflib.SequenceMatcher(None, w, x)
                    if m.real_quick_ratio() < 0.6:
                        continue
                    r = max(m.ratio(), 0.95 * difflib.SequenceMatcher(None, sw, sorted(x)).ratio())
                    if r > bester or (r == bester and len(x) < len(best)):
                        best, bester = x, r
                return best
            ersatz = [w if w.isdigit() or w in wortschatz else naechstes(w) for w in worte]
            if ersatz != worte:
                treffer, aehnlich = suchen(ersatz), True
        aus = []
        for summe, i in treffer:
            anzahl, zuletzt = statistik(lieder[i])
            bonus = 3 * math.log2(1 + anzahl)
            if zuletzt:
                try:
                    tage = (heute - datetime.date.fromisoformat(zuletzt[:10])).days
                    bonus += 2 if tage < 365 else (1 if tage < 3 * 365 else 0)
                except ValueError:
                    pass
            aus.append((summe + bonus, anzahl, zuletzt, lieder[i]))
        aus.sort(key=lambda x: (-x[0], -x[1], len(x[3].datei.stem), x[3].datei.stem.casefold()))
        gesehen, einmal = set(), []
        for x in aus:  # gleiche Datei-Namen im gleichen Ordner (Kopien): nur die beste
            k = (normalisiere(x[3].datei.stem), normalisiere(x[3].datei.parent.name))
            if k not in gesehen:
                gesehen.add(k)
                einmal.append(x)
        aus = einmal
        return {"eintraege": [{"name": _anzeige(l.datei.stem), "ordner": l.datei.parent.name,
                               "pfad": self._portabel(str(l.datei)), "anzahl": anzahl, "zuletzt": zuletzt,
                               "vorschau": liederindex.vorschau(str(l.datei), strophen=1, zeilen=4)}
                              for _, anzahl, zuletzt, l in aus[:hoechstens]],
                "gesamt": len(aus), "aehnlich": aehnlich}

    def _szenen_tauschen(self, a: str, b: str) -> None:
        """Zwei Szenen ueberall tauschen (unter Sperre): Standard je Kategorie, Stichwort-Szenen und
        die Punkte des geladenen Ablaufs - z. B. wenn die Kameras anders aufgestellt sind.
        Nochmal tauschen stellt es wieder her."""
        if not a or not b or a == b or KAMERA_KEINE in (a, b):
            self._melden("Zwei verschiedene Szenen wählen", fehler=True)
            return
        tausch = {a: b, b: a}
        n_kat = n_punkte = 0
        for k, v in list(self.standard_kameras.items()):
            if v in tausch:
                self.standard_kameras[k] = tausch[v]
                n_kat += 1
        for k, v in list(self.stichwort_kameras.items()):
            if v in tausch:
                self.stichwort_kameras[k] = tausch[v]
                n_kat += 1
        for p in self.punkte:
            if p.get("kamera") in tausch:
                p["kamera"] = tausch[p["kamera"]]
                n_punkte += 1
        alt = []  # Nah-Szenen haben die bisherige Kamera fest eingebaut: „Nahaufnahme einstellen“ schlaegt die neue vor
        for n in self.nah.values():
            neu = tausch.get(n.get("basis_neu") or n["basis"])
            if neu:
                n.pop("basis_neu", None)
                if neu != n["basis"]:
                    n["basis_neu"] = neu
                    alt.append(n["szene"])
        log.info("ABLAUF: Szenen getauscht: %s <-> %s (%d Standards, %d Punkte)", a, b, n_kat, n_punkte)
        self._melden(f"„{a}“ ⇄ „{b}“ getauscht: {n_kat} Kategorie(n)/Stichwort(e), {n_punkte} Punkt(e)"
                     + (f" – {', '.join(alt)} zeigt noch die bisherige Kamera: über 🔍 neu einstellen" if alt else ""))
        self._liste_speichern()

    def _klammer_personen(self, text: str) -> tuple[bool, bool]:
        """(Headset-Traeger steht in Klammern, dort stehen noch andere). "(Name)", "(Name, Lektorin)", "(Name und X)"."""
        if not self.headset_personen:
            return False, False
        for inhalt in re.findall(r"\(([^()]*)\)", text):
            leute = [t for t in re.split(r"\s*(?:,|;|/|&|\+|\bund\b|\bmit\b)\s*", inhalt.casefold()) if t.strip()]
            traeger = [t for t in leute if any(re.search(rf"\b{re.escape(n)}\b", t) for n in self.headset_personen)]
            if traeger:
                return True, len(leute) > len(traeger)
        return False, False

    def _headset_person(self, kategorie: str, text: str) -> dict | None:
        """Mikro-Listen, wenn der Headset-Traeger am Punkt in Klammern steht (siehe headset_personen)."""
        genannt, mehrere = self._klammer_personen(text)
        if not genannt:
            return None
        namen = [k["name"] for k in self.mikros.kanaele]
        hs = [n for n in namen if self.headset_wort and self.headset_wort in n.casefold()]
        if not hs:
            return None
        z = self.mikros.zuordnung(kategorie)
        sprech = [] if mehrere else [n for n in z["an"] if n not in hs and any(w in n.casefold() for w in self.sprech_worte)]
        return {"an": [n for n in z["an"] if n not in sprech] + [n for n in hs if n not in z["an"]],
                "aus": [n for n in z["aus"] if n not in hs] + [n for n in sprech if n not in z["aus"]]}

    def _ohne_headset(self, kategorie: str | None, eigen: dict | None, text: str = "") -> dict | None:
        """Mikro-Listen eines Punkts nach Headset-Traeger in Klammern (_headset_person) und "ohne Headset": Headset-Mikros
        bleiben aus, das Ersatz-Mikro (Kanzel) kommt an ihre Stelle - nur beim Standard der Kategorie. Was am
        Punkt selbst eingetragen ist, gilt (24.12.2026: Headset stand am Punkt und wurde trotzdem ausgeschaltet)."""
        if self.mikros is None or eigen is not None or kategorie is None:
            return eigen
        if self.optionen.get("headset") is not False:
            return self._headset_person(kategorie, text) if text else None
        z = self.mikros.zuordnung(kategorie, eigen)
        namen = [k["name"] for k in self.mikros.kanaele]
        hs = [n for n in namen if self.headset_wort and self.headset_wort in n.casefold()]
        er = [n for n in namen if self.ersatz_wort and self.ersatz_wort in n.casefold() and n not in hs]
        if not hs or not er or not any(n in z["an"] for n in hs):
            return eigen
        return {"an": [n for n in z["an"] if n not in hs] + [n for n in er if n not in z["an"]],
                "aus": [n for n in z["aus"] if n not in er] + [n for n in hs if n not in z["aus"]]}

    def _mikro_namen_nachziehen(self, b: dict) -> None:
        """Kanal im Dock umbenannt oder geloescht: eigene Mikro-Listen der Punkte anpassen."""
        a = b.get("aktion")
        if a not in ("mikro_kanal_aendern", "mikro_kanal_loeschen"):
            return
        alt = str(b.get("alt" if a == "mikro_kanal_aendern" else "name", "")).strip()
        neu = str(b.get("name", "")).strip() if a == "mikro_kanal_aendern" else ""
        if not alt or (a == "mikro_kanal_aendern" and (not neu or self.mikros._kanal(neu) is None
                                                         or self.mikros._kanal(alt) is not None)):
            return  # nichts umbenannt (Name vergeben, nur Kanalnummer geaendert ...)
        with self.lock:
            for p in self.punkte:
                z = p.get("mikros")
                for d in (z, z.get("basis")) if z else ():
                    for s in ("an", "aus") if d else ():
                        d[s] = [neu if x == alt else x for x in d[s] if neu or x != alt]
            self._liste_speichern()
            self._geaendert()

    def _geaendert(self, speichern: bool = True) -> None:
        self.version += 1
        self._mikros_melden()
        if speichern:
            self._speichern()

    def schnappschuss(self) -> dict:
        with self.lock:
            punkte = [{"text": p["text"], "kategorie": p["kategorie"], "kamera": p["kamera"],
                       "kamera_wirkt": self.kamera_von(p), "kamera_standard": self.standard_kamera(p),
                       "mikros": (self.mikros.zuordnung(p["kategorie"], self._ohne_headset(p["kategorie"], p.get("mikros"), p["text"]))
                                  if self.mikros is not None else None),
                       "mikros_eigen": p.get("mikros") is not None,
                       "anfang": bool(p.get("anfang")), "erledigt": p["erledigt"], "eigen": bool(p.get("eigen")),
                       "notiz": p.get("notiz") or [], "kein_schritt": bool(p.get("ki_kein_punkt")) and not p.get("kategorie_hand"),
                       "kategorie_ki": bool(p.get("kategorie_ki")) and not p.get("kategorie_hand"),
                       "lied": bool(self._titel_von(p)) or bool(self._sb_von(p)),
                       "warnungen": self._offene_warnungen(p),
                       "warnungen_quittiert": len(self._warnungen(p)) - len(self._offene_warnungen(p)),
                       "sb": ({"name": _anzeige(Path(p["sb"]["datei"]).stem), "caption": p["sb"]["caption"],
                               "strophen": ", ".join(p["sb"]["vers_order"] or []), "stop": p["sb"]["vers_stop"]}
                              if self._sb_von(p) else None),
                       "medien": [{"name": Path(m["datei"]).name, "typ": typ_von(m["datei"]),
                                   "vorschlag": bool(m.get("vorschlag")), "pfad": m["datei"]}
                                  for m in p.get("medien", [])],
                       "folge": self._folge_anzeige(p, i),
                       "gewaehlt": _anzeige(Path(self._gewaehlt(p)).stem) if self._gewaehlt(p) and not p.get("sb") else "",
                       # Lieddatei, die geoeffnet wird (auch automatisch gewaehlt) - fuer die Uebersicht im Assistenten
                       "lied_datei": _anzeige(Path(d).stem) if (self._ist_liedpunkt(p) or p.get("sb") or p.get("lied_hand"))
                       and (d := self._lied_datei(p)) else ""}
                      for i, p in enumerate(self.punkte)]
            index = self._index_holen()
            return {
                "nr": self.nr, "version": self.version, "datei": self.datei,
                "datei_neu": ({k: self._datei_neu[k] for k in ("neu", "weg", "anders")} if self._datei_neu else None),
                "ueberschrift": self.ueberschrift, "startzeit": self.startzeit, "datum": self.datum,
                "anfang_szene": self.anfang_szene, "schluss_szene": self.schluss_szene,
                "anfang_ab": self.anfang_ab().strftime("%H:%M") if self.anfang_ab() else None,
                "heute": self._heute(), "begonnen": self.begonnen(),
                "automatik": self.automatik, "aktuell": self.aktuell, "punkte": punkte, "ki_laeuft": self.ki_laeuft,
                "kategorien": [dict(k, stichworte=self.stichworte.get(k["key"], []),
                                    fest=k["key"] in KATEGORIEN_FEST) for k in self.kategorien],
                "gelernt": self.lernen.schnappschuss(),
                "fragen": self._fragen() if self.punkte else [], "fragen_offen": self.fragen_offen,
                "fragen_popup": self.fragen_popup and self.fragen_offen,
                "nah": self.nah, "nah_zustand": self.nah_zustand, "nah_unbenutzt": self.nah_unbenutzt(),
                "nah_hinweise": [{"kategorie": k, **h} for k, h in self.nah_hinweise.items()],
                "optionen": dict(self.optionen), "kanal_namen": dict(self.kanal_namen),
                "gemeinsam": str(self.gemeinsam() or ""),
                "col": {"datei": self.col_datei, "name": Path(self.col_datei).name} if self.col_datei else None,
                "statistik": {"laeuft": self._index_laeuft,
                              **({k: index.get(k) for k in ("plaene", "ablaeufe", "erstellt")} if index else {})},
                "standard_kameras": dict(self.standard_kameras),
                "kameras": list(self.kameras), "live": self.live, "verbunden": self.verbunden,
                "obs_laeuft": self.obs_laeuft, "eigenstaendig": self.eigenstaendig,
                "obs_start": self.obs_start_text[0] if self.obs_start_text and time.time() - self.obs_start_text[1] < 30 else "",
                "sb_start": self.sb_start_text[0] if self.sb_start_text and time.time() - self.sb_start_text[1] < 30 else "",
                "liedbibliothek": self._abgleich is not None,
                "dateien": self.dateien(), "ordner": str(self.ordner),
                "listen": self.gespeicherte_listen(),
                "ordner_da": self.ordner.is_dir(), "dialog_offen": self._dialog_offen,
                "vorschau": self.vorschau if self.kameras_schalten() else "",
                "naechster": self.naechster_index(),
                "kameras_auto": self.kameras_auto,
                "mikros": self.mikros.schnappschuss() if self.mikros is not None else None,
                "ton": self.ton.schnappschuss() if self.ton is not None else None,
                "pruefung": {**self.pruefung,
                             "global": [g for g in self.pruefung.get("global", []) if g not in self._quittiert_global],
                             "global_quittiert": sum(1 for g in self.pruefung.get("global", [])
                                                     if g in self._quittiert_global)},
                "stream_ende_in": self.stream_ende_in(), "sendung": dict(self.sendung),
                "stream_start_um": self.stream_start_geplant(),
                "stream_start_faellig": bool(self.stream_start_ab() and datetime.datetime.now() >= self.stream_start_ab()),
                "stream_start_aus": bool(self._stream_start_aus_fuer) and self._stream_start_aus_fuer == self._stream_schluessel(),
                "stream_start_vor_min": self.stream_start_vor_min,
                "aufnahme_beenden": self.aufnahme_beenden,
                "medium": None if self._medium is None else {"nr": self._medium, "gezeigt": self._medium_gezeigt,
                                                             "ton": self._ton_laeuft(), "zeit": self._medium_zeit()},
                "cue":self.cue_plan()[1] if self.punkte else "",
                "cue_taste": self.cue_taste_text(),  # kurz, fuer die Stream-Deck-Taste
                "songbeamer": self.songbeamer.zustand() if self.songbeamer is not None else None,
                "meldung": self.meldung if self.meldung and time.time() - self.meldung["zeit"] < 10 else None,
            }

    def _speichern(self) -> None:
        daten = {"datei": self.datei, "ueberschrift": self.ueberschrift, "startzeit": self.startzeit,
                 "datum": self.datum, "automatik": self.automatik, "aktuell": self.aktuell,
                 "kameras_auto": self.kameras_auto,
                 "standard_kameras": self.standard_kameras,
                 "kamera_aufteilung": self.kamera_aufteilung,
                 "schon_geladen": self._schon_geladen,
                 "nah": self.nah, "nah_szenen": self.nah_szenen,
                 "nah_alt": self._nah_alt, "nah_basis": self._nah_basis, "rechner_start": self._rechner_start,
                 "stream_start_fuer": self._stream_start_fuer, "stream_start_aus_fuer": self._stream_start_aus_fuer,
                 "anfang_fuer": self._anfang_fuer, "von_hand_am": self._von_hand_am,
                 "datei_zeilen": self._datei_zeilen, "datei_zeit": self._datei_zeit,
                 "ordner": str(self.ordner) if self.ordner_aus_dock else "",
                 "optionen": self.optionen, "optionen_weg": sorted(self._optionen_weg), "kanal_namen": self.kanal_namen,
                 "waren_an": self.waren_an,
                 "punkte": [{k: v for k, v in p.items() if k not in ("titel", "sb", "warnungen", "vorschlag")}
                            for p in self.punkte]}
        try:
            neu = self.stand_datei.with_suffix(".tmp")
            neu.write_text(json.dumps(daten, ensure_ascii=False, indent=1), encoding="utf-8")
            neu.replace(self.stand_datei)
        except OSError as fehler:
            log.warning("Ablauf-Stand nicht gespeichert: %s", fehler)

    # --- Bearbeitete Liste je Ablauf-Datei ------------------------------------------
    def _listen_datei(self) -> Path:
        return self.listen_ordner / (Path(self.datei).name + ".json")

    def _waren_an_lesen(self, d: dict) -> None:
        roh = d.get("waren_an")
        self.waren_an = [str(n)[:60] for n in roh[:64]] if isinstance(roh, list) else []

    @staticmethod
    def _namen_pruefen(roh) -> dict[str, str]:
        if not isinstance(roh, dict):
            return {}
        return {str(k)[:60]: " ".join(str(v).split())[:40] for k, v in list(roh.items())[:64] if str(v).strip()}

    def _liste_speichern(self) -> None:
        """Was im Dock an der Liste geaendert wurde, fuer diese Ablauf-Datei merken (unter Sperre)."""
        if not self.datei:
            return
        daten = {"datei": self.datei, "gespeichert": datetime.datetime.now().isoformat(timespec="seconds"),
                 "ueberschrift": self.ueberschrift, "startzeit": self.startzeit, "datum": self.datum,
                 "startzeit_von_hand": self._startzeit_von_hand, "datei_zeilen": self._datei_zeilen,
                 "geloescht": sorted(self._geloescht), "hinweise_quittiert": sorted(self._quittiert_global),
                 "optionen": self.optionen, "optionen_weg": sorted(self._optionen_weg), "kanal_namen": self.kanal_namen,
                 "waren_an": self.waren_an,
                 "punkte": [{"text": p["text"], "kategorie": p["kategorie"], "kamera": p["kamera"],
                             "mikros": p.get("mikros"), "folge": p.get("folge"),
                             "kategorie_hand": bool(p.get("kategorie_hand")),
                             "kategorie_gelernt": bool(p.get("kategorie_gelernt")),
                             "medien": [dict(m, datei=self._portabel(m["datei"])) for m in p.get("medien", [])],
                             "lied": p.get("lied"), "fragen_weg": list(p.get("fragen_weg") or []),
                             "lied_hand": bool(p.get("lied_hand")),
                             "anfang": bool(p.get("anfang")),
                             "eigen": bool(p.get("eigen")),
                             "quittiert": list(p.get("quittiert") or [])}
                            for p in self.punkte]}
        try:
            self.listen_ordner.mkdir(exist_ok=True)
            neu = self._listen_datei().with_suffix(".tmp")
            neu.write_text(json.dumps(daten, ensure_ascii=False, indent=1), encoding="utf-8")
            neu.replace(self._listen_datei())
        except OSError as fehler:
            log.warning("Ablauf-Liste nicht gespeichert: %s", fehler)

    def _liste_lesen(self) -> dict | None:
        """Plan dieser Ablauf-Datei: aus dem gemeinsamen Ordner oder (alt) lokal - der neuere."""
        beste = None
        for q in dict.fromkeys([self._listen_datei(), self._listen_lokal / self._listen_datei().name]):
            try:
                d = json.loads(q.read_text(encoding="utf-8"))
            except FileNotFoundError:
                continue
            except (OSError, ValueError) as fehler:
                log.warning("Ablauf-Liste nicht gelesen (%s): %s", q, fehler)
                continue
            if isinstance(d, dict) and (beste is None or str(d.get("gespeichert", "")) > str(beste.get("gespeichert", ""))):
                beste = d
        return beste

    def _liste_anwenden(self) -> str:
        """Gespeicherte Aenderungen auf die frisch eingelesene Liste anwenden (unter Sperre).
        Zuordnung ueber den Text des Punkts: Punkte, die es in der Datei nicht mehr gibt,
        fallen weg; neue Punkte bleiben, wie sie eingelesen wurden. Rueckgabe: Kurzbeschreibung."""
        self._geloescht = set()
        self._quittiert_global = set()
        d = self._liste_lesen()
        if not d:
            return ""
        self._geloescht = set(d.get("geloescht", []))
        alt = d.get("datei_zeilen")
        if isinstance(alt, dict) and isinstance(alt.get("zeilen"), list) and self._datei_zeilen:
            # seit dem Merken umformulierte Zeilen behalten ihre Einstellungen
            import dateivergleich
            a, n = [str(z) for z in alt["zeilen"][1:]], self._datei_zeilen["zeilen"][1:]
            for k, v in dateivergleich.vergleichen(a, n).items():
                g = next((g for g in d.get("punkte", []) if isinstance(g, dict) and g.get("text") == a[v]
                          and not g.get("eigen")), None) if a[v] != n[k] and n[k] not in a else None
                if g is not None:
                    self._umformuliert(g, n[k])
        self._quittiert_global = set(d.get("hinweise_quittiert", []))
        if isinstance(d.get("optionen"), dict):
            self.optionen = {k: v for k, v in d["optionen"].items() if k == "headset" and isinstance(v, bool)}
        self._optionen_weg = {str(x) for x in d.get("optionen_weg", [])}
        self.kanal_namen = self._namen_pruefen(d.get("kanal_namen"))
        self._waren_an_lesen(d)
        if d.get("startzeit_von_hand") and re.fullmatch(r"\d{2}:\d{2}", str(d.get("startzeit", ""))):
            self.startzeit, self._startzeit_von_hand = d["startzeit"], True  # im Dock korrigiert
            self._startzeit_offen = True  # auch in die Anfangsszene eintragen
        vorher = len(self.punkte)
        datei_punkte = [p for p in self.punkte if p.get("anfang") or p["text"] not in self._geloescht]
        geloescht = vorher - len(datei_punkte)
        # Reihenfolge der gemerkten Liste; im Dock angelegte Punkte dazu; neue Punkte der Datei
        # (seit dem Merken dazugekommen) hinter ihren Vorgaenger aus der Datei
        ergebnis: list[dict] = []
        paare: list[tuple[dict, dict]] = []
        eigene = 0
        for g in (g for g in d.get("punkte", []) if isinstance(g, dict)):
            p = next((p for p in datei_punkte if not any(p is q for q in ergebnis)
                      and p["text"] == g.get("text") and bool(p.get("anfang")) == bool(g.get("anfang"))), None)
            if p is None:
                if not (g.get("eigen") and str(g.get("text", "")).strip()):
                    continue
                p = self._punkt_neu(str(g["text"]), g.get("kategorie"))
                eigene += 1
            ergebnis.append(p)
            paare.append((p, g))
        for k, p in enumerate(datei_punkte):
            if any(p is q for q in ergebnis):
                continue
            vorg = next((datei_punkte[j] for j in range(k - 1, -1, -1)
                         if any(datei_punkte[j] is q for q in ergebnis)), None)
            pos = next(n for n, q in enumerate(ergebnis) if q is vorg) + 1 if vorg is not None else 0
            ergebnis.insert(pos, p)
        aus_datei = [q for q in ergebnis if not q.get("eigen")]
        verschoben = any(a is not b for a, b in zip(aus_datei, datei_punkte))
        self.punkte = ergebnis
        geaendert = 0
        for p, g in paare:
            if g.get("quittiert"):
                p["quittiert"] = [str(w) for w in g["quittiert"]]
            if g.get("kategorie_hand"):
                p["kategorie_hand"] = True
                p.pop("kategorie_gelernt", None)
            # vom Lernmodus gesetzt (nicht von Hand): gilt das, was jetzt gelernt bzw. erkannt ist
            kat = p["kategorie"] if g.get("kategorie_gelernt") and not g.get("kategorie_hand") else g.get("kategorie", p["kategorie"])
            kamera = g.get("kamera", p["kamera"])
            if kamera in self._nah_basis and kamera not in self.nah_szenen:  # Nahaufnahme gibt es nicht mehr
                kamera = self._nah_basis[kamera]
            neu = {"kategorie": kat, "kamera": kamera,
                   "mikros": _mikro_listen(g.get("mikros")),
                   "folge": [str(x) for x in g["folge"]] if isinstance(g.get("folge"), list) and g["folge"] else None,
                   "medien": [{"datei": self._lokal(str(m["datei"])), "vorschlag": bool(m.get("vorschlag"))}
                              for m in g.get("medien", []) if isinstance(m, dict) and m.get("datei")],
                   "lied": str(g["lied"]) if g.get("lied") else None,
                   "lied_hand": True if g.get("lied_hand") and g.get("lied") else None,
                   "fragen_weg": [str(x) for x in g.get("fragen_weg") or []] or None}
            for k in ("lied", "lied_hand", "fragen_weg"):  # leer: gar nicht erst anlegen
                if neu[k] is None and p.get(k) is None:
                    del neu[k]
            if any(neu[k] != p.get(k) for k in neu):
                geaendert += 1
                p.update(neu)
        teile = []
        if geloescht:
            teile.append(f"{geloescht} gelöscht")
        if eigene:
            teile.append(f"{eigene} im Dock angelegt")
        if verschoben:
            teile.append("Reihenfolge geändert")
        if geaendert:
            teile.append(f"{geaendert} bearbeitet")
        return ", ".join(teile) or "keine Abweichung"

    def _laden_stand(self) -> None:
        try:
            d = json.loads(self.stand_datei.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError) as fehler:
            log.warning("Ablauf-Stand nicht gelesen: %s", fehler)
            return
        self.datei = d.get("datei", "")
        self.ueberschrift = d.get("ueberschrift", "")
        self.startzeit = d.get("startzeit")
        self.datum = d.get("datum")
        self.automatik = d.get("automatik", True)
        self.kameras_auto = d.get("kameras_auto", self.kameras_auto)
        if isinstance(d.get("nah"), dict):
            self.nah = {str(k): dict(v) for k, v in d["nah"].items() if isinstance(v, dict) and v.get("basis")}
        if isinstance(d.get("nah_szenen"), list):
            self.nah_szenen = [str(x) for x in d["nah_szenen"]]
        if isinstance(d.get("nah_alt"), list):
            self._nah_alt = [str(x) for x in d["nah_alt"]]
        if isinstance(d.get("nah_basis"), dict):
            self._nah_basis = {str(k): str(v) for k, v in d["nah_basis"].items()}
        self._nah_neustart_merken(int(d.get("rechner_start") or 0))
        if isinstance(d.get("schon_geladen"), list):
            self._schon_geladen = [str(x) for x in d["schon_geladen"]][:300]
        if isinstance(d.get("kamera_aufteilung"), dict):
            self.kamera_aufteilung = dict(d["kamera_aufteilung"])
        # nach einem Neustart den Stream nicht nochmal starten, wenn er heute schon gestartet wurde
        self._stream_start_fuer = d.get("stream_start_fuer", "")
        self._stream_start_aus_fuer = d.get("stream_start_aus_fuer", "")
        self._anfang_fuer = str(d.get("anfang_fuer", ""))
        self._von_hand_am = str(d.get("von_hand_am", ""))
        z = d.get("datei_zeilen")
        if isinstance(z, dict) and isinstance(z.get("zeilen"), list):
            self._datei_zeilen, self._datei_zeit = z, float(d.get("datei_zeit") or 0)
        if d.get("ordner"):  # im Dock gewaehlter Ordner geht vor einstellungen.toml
            self.ordner = Path(d["ordner"])
            self.ordner_aus_dock = True
        # im Dock gewaehlte Standardkameras (leere Werte lassen die aus einstellungen.toml stehen)
        self.standard_kameras.update({k: v for k, v in d.get("standard_kameras", {}).items()
                                      if k in self.standard_kameras and v})
        self.punkte = [{"text": p.get("text", ""), "kategorie": p.get("kategorie", ""),
                        "kamera": p.get("kamera", ""), "erledigt": bool(p.get("erledigt")), "titel": [],
                        "mikros": _mikro_listen(p.get("mikros")),
                        "anfang": bool(p.get("anfang")), "quittiert": list(p.get("quittiert") or []),
                        "eigen": bool(p.get("eigen")),
                        "notiz": [str(x) for x in (p.get("notiz") or [])],
                        **{k: p[k] for k in ("lied", "lied_hand", "folge", "fragen_weg", "kategorie_hand", "ki_kein_punkt") if p.get(k)},
                        "medien": [{"datei": str(m["datei"]), "vorschlag": bool(m.get("vorschlag"))}
                                   for m in p.get("medien", []) if isinstance(m, dict) and m.get("datei")]}
                       for p in d.get("punkte", [])]
        if isinstance(d.get("optionen"), dict):
            self.optionen = {k: v for k, v in d["optionen"].items() if k == "headset" and isinstance(v, bool)}
        self._optionen_weg = {str(x) for x in d.get("optionen_weg", [])}
        self.kanal_namen = self._namen_pruefen(d.get("kanal_namen"))
        self._waren_an_lesen(d)
        a = d.get("aktuell")
        self.aktuell = a if isinstance(a, int) and 0 <= a < len(self.punkte) else None
        liste = self._liste_lesen() or {}
        self._geloescht = set(liste.get("geloescht", []))
        self._quittiert_global = set(liste.get("hinweise_quittiert", []))
        self.nr = 1 if self.punkte else 0
