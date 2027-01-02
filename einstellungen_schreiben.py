"""Einstellungen aus dem Programmfenster aendern: schreibt nur einzelne Werte in einstellungen.lokal.toml
(Kommentare und alles andere bleiben) und wendet sie gleich am laufenden Plugin an."""
from __future__ import annotations

import json
import logging
import re
import shutil
import threading
import tomllib
from pathlib import Path

from einstellungen import lade_toml, lokal_pfad

log = logging.getLogger("liedfilter")
_sperre = threading.Lock()

# name: (Abschnitt, Schluessel, Art, Standard, Gruppe, Beschriftung, Erklaerung[, (von, bis, Einheit)])
FELDER = {
    "stream_start_vor_min": ("ablauf", "stream_start_vor_min", "zahl", 20, "Stream und Aufnahme", "Stream starten",
                             "So lange vor Beginn startet der Stream von selbst. 0 = nie.", (0, 120, "min vor Beginn")),
    "stream_beenden_nach_s": ("ablauf", "stream_beenden_nach_s", "zahl", 20, "Stream und Aufnahme", "Stream beenden",
                              "So lange nach der Schluss-Szene endet der Stream (abbrechbar). 0 = nie.", (0, 600, "s nach Schluss")),
    "aufnahme_mit_stream": ("ablauf", "aufnahme_mit_stream", "schalter", True, "Stream und Aufnahme",
                            "Aufnahme folgt dem Stream", "Stream an, Aufnahme an – und umgekehrt."),
    "aufnahme_beenden": ("ablauf", "aufnahme_beenden", "schalter", True, "Stream und Aufnahme",
                         "Aufnahme am Schluss beenden", "Beim automatischen Ende auch die Aufnahme stoppen."),
    "anfang_vorlauf_min": ("ablauf", "anfang_vorlauf_min", "zahl", 5, "Szenen am Anfang und Ende", "Anfangsszene zeigen",
                           "So lange vor Beginn geht die Anfangsszene live.", (0, 60, "min vor Beginn")),
    "anfang_szene": ("ablauf", "anfang_szene", "szene", "Anfang", "Szenen am Anfang und Ende", "Anfangsszene",
                     "Gilt ab dem nächsten Laden eines Ablaufs."),
    "schluss_szene": ("ablauf", "schluss_szene", "szene", "Schluss", "Szenen am Anfang und Ende", "Schluss-Szene",
                      "Kommt nach dem letzten Punkt."),
    "film_szene": ("ablauf", "film_szene", "szene", "Film", "Szenen am Anfang und Ende", "Szene für Videos",
                   "Solange an einem Punkt ein Video läuft."),
    "tagesplan": ("songbeamer", "tagesplan", "schalter", True, "Beim Start", "SongBeamer mit dem Plan von heute öffnen",
                  "Nimmt die .col mit dem heutigen Datum. Der alte Plan wird vorher gesichert."),
    "minimieren_abfangen": ("songbeamer", "minimieren_abfangen", "schalter", True, "SongBeamer", "Beamer-Bild beim Minimieren behalten",
                            "Wird SongBeamer minimiert, ist auch das Bild auf dem Beamer weg. Das Plugin holt SongBeamer "
                            "dann sofort zurück – hinter das Programm, zu dem du wechseln wolltest. Der Beamer bleibt an."),
    "von_selbst_aktualisieren": ("aktualisieren", "von_selbst", "schalter", True, "Beim Start", "Updates holen",
                                 "Holt die neueste Version, nie kurz vor oder im Gottesdienst."),
    "programm_mit_start": ("programm", "mit_start", "schalter", True, "Beim Start", "Dieses Fenster öffnen",
                           "Beim Anmelden am PC, zusammen mit dem Regie-Plugin."),
    "nur_protokollieren": ("betrieb", "nur_protokollieren", "schalter", False, "Liedfilter", "Probebetrieb",
                           "Der Liedfilter schaltet nichts, er schreibt nur ins Protokoll. Im Gottesdienst aus lassen."),
}


# Wer so einen Schalter ausschaltet, sieht erst diese Warnung und muss nochmal klicken (Nutzer, 01.01.2027:
# niemand soll es aus Versehen abschalten)
WARNUNG_AUS = {
    "von_selbst_aktualisieren": "Dann kommen Änderungen vom Laptop nur noch an, wenn jemand sie von Hand holt "
                                "(git pull). Ausschalten nur, wenn ein Stand bewusst eingefroren bleiben soll.",
    "minimieren_abfangen": "Ohne das wird der Beamer schwarz, sobald jemand SongBeamer minimiert – im Gottesdienst "
                           "schon passiert. Zum Wechseln in ein anderes Programm musst du nichts abschalten. "
                           "Ausschalten nur, wenn SongBeamer wirklich ganz weg soll.",
}


def lesen(szenen: list[str] = (), pfad: Path | None = None) -> list[dict]:
    d = lade_toml(pfad)
    aus = []
    for name, (abschnitt, schluessel, art, standard, gruppe, text, hilfe, *rest) in FELDER.items():
        wert = d.get(abschnitt, {}).get(schluessel, standard)
        f = {"name": name, "art": art, "gruppe": gruppe, "text": text, "hilfe": hilfe, "wert": wert}
        if name in WARNUNG_AUS:
            f["warnung_aus"] = WARNUNG_AUS[name]
        if art == "zahl":
            f["von"], f["bis"], f["einheit"] = rest[0]
        elif art == "szene":
            f["wahl"] = list(dict.fromkeys([*szenen, *([wert] if wert else [])]))
        aus.append(f)
    return aus


def _pruefen(name: str, wert):
    if name not in FELDER:
        raise ValueError("Diese Einstellung gibt es nicht.")
    art, rest = FELDER[name][2], FELDER[name][7:]
    if art == "schalter":
        if not isinstance(wert, bool):
            raise ValueError("An oder aus erwartet.")
        return wert
    if art == "zahl":
        von, bis, _ = rest[0]
        if isinstance(wert, bool) or not isinstance(wert, (int, float)) or not von <= wert <= bis:
            raise ValueError(f"Bitte eine Zahl von {von} bis {bis}.")
        return int(wert)
    if not isinstance(wert, str) or len(wert) > 200 or re.search(r"[\x00-\x1f\x7f]", wert):
        raise ValueError("Ungültiger Szenenname.")
    return wert


def _einsetzen(text: str, abschnitt: str, schluessel: str, toml: str) -> str:
    """Zeile „schluessel = …“ im Abschnitt ersetzen bzw. direkt unter der Ueberschrift ergaenzen."""
    zeilen = text.split("\n")
    kopf = next((i for i, z in enumerate(zeilen) if re.match(rf"\s*\[{re.escape(abschnitt)}\]\s*(#.*)?$", z)), None)
    neu = f"{schluessel} = {toml}"
    if kopf is None:
        return text.rstrip("\n") + f"\n\n[{abschnitt}]\n{neu}\n"
    for i in range(kopf + 1, len(zeilen)):
        if re.match(r"\s*\[", zeilen[i]):
            break
        if re.match(rf"\s*{re.escape(schluessel)}\s*=", zeilen[i]):
            zeilen[i] = neu
            return "\n".join(zeilen)
    zeilen.insert(kopf + 1, neu)
    return "\n".join(zeilen)


def setzen(name: str, wert, ablauf=None, einst=None, pfad: Path | None = None) -> None:
    """Pruefen, speichern, anwenden. ValueError mit Klartext, wenn etwas nicht passt."""
    wert = _pruefen(name, wert)
    abschnitt, schluessel = FELDER[name][:2]
    ziel = lokal_pfad(pfad)
    with _sperre:
        roh = ziel.read_bytes().decode("utf-8-sig") if ziel.exists() else ""
        crlf = "\r\n" in roh
        neu = _einsetzen(roh.replace("\r\n", "\n"), abschnitt, schluessel, json.dumps(wert, ensure_ascii=False))
        try:
            if tomllib.loads(neu).get(abschnitt, {}).get(schluessel) != wert:
                raise ValueError
        except ValueError:  # auch TOMLDecodeError: lieber nichts aendern als die Datei beschaedigen
            raise ValueError("Die Datei einstellungen.lokal.toml ließ sich nicht sicher ändern.") from None
        sicherung = ziel.with_name("einstellungen.vor-programm.toml")
        if ziel.exists() and not sicherung.exists():
            shutil.copyfile(ziel, sicherung)
        tmp = ziel.with_name(ziel.name + ".tmp")
        tmp.write_bytes((neu.replace("\n", "\r\n") if crlf else neu).encode("utf-8"))
        tmp.replace(ziel)
    if abschnitt == "ablauf" and ablauf is not None:
        with ablauf.lock:
            setattr(ablauf, name, float(wert) if FELDER[name][2] == "zahl" else wert)
            ablauf._geaendert(speichern=False)
    if name == "minimieren_abfangen":
        import sbfenster
        if sbfenster.waechter is not None:
            sbfenster.waechter.an = wert
    if name == "nur_protokollieren" and einst is not None:
        einst.nur_protokollieren = wert
    log.info("EINSTELLUNG: [%s] %s = %r", abschnitt, schluessel, wert)
