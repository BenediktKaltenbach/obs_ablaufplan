"""Lokale KI (Ollama auf diesem Rechner) fuer das Ablauf-Dock.

Nur beim Laden eines Ablaufs, nie waehrend des Gottesdienstes: das Modell wird danach
sofort wieder entladen (keep_alive 0), damit OBS den Speicher und die Rechenzeit hat.
Kein Internet, keine Daten verlassen den Rechner (Ollama laeuft auf 127.0.0.1).

Die KI entscheidet nur, was die Stichworte nicht koennen:
  - Kategorie fuer Punkte ohne Stichwort-Treffer
  - ob eine Zeile ueberhaupt ein Ablaufpunkt ist oder angehaengter Text (ausformulierte
    Fuerbitten, Gebete, Lesungstexte, Liedstrophen, Notizen)
Sie aendert nie etwas, das ein Mensch im Dock eingestellt hat.
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request

log = logging.getLogger("liedfilter")

ADRESSE = "http://127.0.0.1:11434"
KATEGORIEN = ["lied", "liturgie", "pult", "predigt", "abendmahl", "sonstiges"]

ANWEISUNG = """Du hilfst bei der Technik eines evangelischen Gottesdienstes (Livestream).
Du bekommst die Zeilen eines Gottesdienst-Ablaufs, nummeriert. Gib fuer JEDE Zeile an:

1. "ablaufpunkt": fast immer true - im Ablauf ist normalerweise jede Zeile ein Programmpunkt
   (z. B. "Begruessung", "Lied: EG 1", "Predigt", "Fuerbitten", "Segen", "Orgelvorspiel",
   "Interview mit N. N.", "Fragen an N. N.", "Hoeret den Trost", "Der Herr sei mit euch").
   Im Zweifel true. false nur, wenn es angehaengter oder ausformulierter Text ist, der zu einem Punkt gehoert,
   aber selbst kein Programmpunkt ist: ausgeschriebene Gebete und Fuerbitten-Texte
   ("Wir bitten dich fuer ..."), Bibeltexte im Wortlaut, Liedstrophen, Antworten der Gemeinde,
   Notizen fuer Mitwirkende, Namen-Listen. Programmpunkte sind meist kurz (wenige Woerter),
   angehaengte Texte meist ganze Saetze und stehen oft am Ende nach dem eigentlichen Ablauf.

2. "kategorie", eine von:
   lied       = Lied, Musik, Instrumental, Chor, Orgel, Band
   liturgie   = liturgische Stuecke am Altar: Votum, Gruss, Psalm, Kyrie, Gloria, Gebete,
                Glaubensbekenntnis, Vaterunser, Segen
   pult       = am Lesepult/Ambo: Lesungen, Begruessung, Abkuendigungen, Fuerbitten, Ansagen
   predigt    = Predigt, Ansprache, Impuls
   abendmahl  = alles zum Abendmahl
   sonstiges  = passt nirgends (z. B. Taufe, Einzug, Film, Theaterstueck)

Antworte nur mit JSON nach dem vorgegebenen Schema, ein Eintrag je Zeile, gleiche Nummern."""

SCHEMA = {
    "type": "object",
    "properties": {
        "zeilen": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "nr": {"type": "integer"},
                    "ablaufpunkt": {"type": "boolean"},
                    "kategorie": {"type": "string", "enum": KATEGORIEN},
                },
                "required": ["nr", "ablaufpunkt", "kategorie"],
            },
        }
    },
    "required": ["zeilen"],
}


def _anfrage(pfad: str, daten: dict | None, timeout: float, adresse: str = ADRESSE) -> dict:
    anf = urllib.request.Request(adresse + pfad, method="POST" if daten is not None else "GET",
                                 data=json.dumps(daten).encode() if daten is not None else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(anf, timeout=timeout) as antwort:
        return json.loads(antwort.read().decode("utf-8"))


def modelle(adresse: str = ADRESSE) -> list[str] | None:
    """Installierte Modelle - None, wenn Ollama nicht laeuft."""
    try:
        return [m["name"] for m in _anfrage("/api/tags", None, 3, adresse).get("models", [])]
    except (OSError, ValueError, urllib.error.URLError):
        return None


def _anweisung(kategorien: list[tuple[str, str, list[str]]] | None) -> tuple[str, dict, list[str]]:
    """Anweisung und Schema - mit den Kategorien des Docks (Schluessel, Name, Stichworte), wenn
    angegeben: dann kennt die KI auch eigene Kategorien wie "Instrumental"."""
    if not kategorien:
        return ANWEISUNG, SCHEMA, KATEGORIEN
    vorn, _, rest = ANWEISUNG.partition('2. "kategorie", eine von:')
    hinten = rest[rest.index("Antworte nur"):]
    zeilen = [f"   {k:<12} = {name}" + (f" (z. B. {', '.join(w.lstrip('=') for w in worte[:8])})" if worte else "")
              for k, name, worte in kategorien]
    text = (vorn + '2. "kategorie": die passendste von (Schluessel = Bedeutung):\n' + "\n".join(zeilen)
            + "\n   Musikstuecke von Gruppen (Chor, Floeten, Band, Kinder singen) sind Musik, nicht Liturgie.\n\n" + hinten)
    schluessel = [k for k, _, _ in kategorien]
    schema = json.loads(json.dumps(SCHEMA))
    schema["properties"]["zeilen"]["items"]["properties"]["kategorie"]["enum"] = schluessel
    return text, schema, schluessel


def ablauf_einordnen(ueberschrift: str, zeilen: list[str], modell: str,
                     adresse: str = ADRESSE, timeout: float = 300,
                     kategorien: list[tuple[str, str, list[str]]] | None = None) -> list[dict]:
    """-> je Zeile {"ablaufpunkt": bool, "kategorie": str} (gleiche Reihenfolge).
    kategorien: [(Schluessel, Name, Stichworte)] aus dem Dock, sonst die festen.
    Wirft eine Ausnahme, wenn Ollama nicht antwortet oder Unsinn liefert."""
    anweisung, schema, erlaubt = _anweisung(kategorien)
    text = f"Ueberschrift: {ueberschrift}\n\n" + "\n".join(f"{i + 1}. {z}" for i, z in enumerate(zeilen))
    antwort = _anfrage("/api/chat", {
        "model": modell,
        "messages": [{"role": "system", "content": anweisung}, {"role": "user", "content": text}],
        "format": schema,
        "stream": False,
        "think": False,
        "keep_alive": 0,                      # danach sofort entladen (Speicher fuer OBS)
        "options": {"temperature": 0, "num_ctx": 8192},
    }, timeout, adresse)
    daten = json.loads(antwort["message"]["content"])
    nach_nr = {int(e["nr"]): e for e in daten.get("zeilen", []) if isinstance(e, dict) and "nr" in e}
    erg = []
    for i in range(len(zeilen)):
        e = nach_nr.get(i + 1, {})
        kat = e.get("kategorie", "")
        erg.append({"ablaufpunkt": bool(e.get("ablaufpunkt", True)),
                    "kategorie": kat if kat in erlaubt else ""})
    return erg


TEXT_ANWEISUNG = """Du hilfst bei der Technik eines evangelischen Gottesdienstes (Livestream).
Im Ablauf stehen unter manchen Programmpunkten Zeilen, die als Notiz zum Punkt gelten. Pruefe jede
Zeile: Ist sie doch ein eigener Programmpunkt, bei dem etwas Neues passiert (ein Lied, eine Lesung, ein
Interview, ein Gebet, der Segen, Musik, eine Aktion einer anderen Person)?

"punkt": true  = eigener Programmpunkt, z. B. "Interview mit N. N.", "Lob, Anbetung, Ruhm und Ehre" (Lied),
                 "Einsetzung", "Austeilung", "Flötengruppe", "Kinder kommen nach vorn".
"punkt": false = Notiz: Stichworte fuer den Sprecher, Dank an Personen, Termine und Hinweise innerhalb der
                 Ansagen, Fragen innerhalb eines Gespraechs, Namen, ausformulierte Saetze.

Antworte nur mit JSON nach dem vorgegebenen Schema, ein Eintrag je Zeile, gleiche Nummern."""

TEXT_SCHEMA = {
    "type": "object",
    "properties": {"zeilen": {"type": "array", "items": {
        "type": "object",
        "properties": {"nr": {"type": "integer"}, "punkt": {"type": "boolean"}},
        "required": ["nr", "punkt"]}}},
    "required": ["zeilen"],
}


def text_pruefen(paare: list[tuple[str, str]], modell: str, adresse: str = ADRESSE, timeout: float = 300) -> list[bool]:
    """[(Programmpunkt, Zeile darunter)] -> je Zeile: doch ein eigener Programmpunkt? Fehlendes = nein.
    Wirft eine Ausnahme, wenn Ollama nicht antwortet oder Unsinn liefert."""
    teile, davor = [], None
    for n, (punkt, zeile) in enumerate(paare, 1):
        if punkt != davor:
            teile.append(f"Unter dem Programmpunkt \"{punkt}\":")
            davor = punkt
        teile.append(f"{n}. {zeile}")
    antwort = _anfrage("/api/chat", {
        "model": modell,
        "messages": [{"role": "system", "content": TEXT_ANWEISUNG}, {"role": "user", "content": "\n".join(teile)}],
        "format": TEXT_SCHEMA, "stream": False, "think": False, "keep_alive": 0,
        "options": {"temperature": 0, "num_ctx": 8192},
    }, timeout, adresse)
    daten = json.loads(antwort["message"]["content"])
    ja = {int(e["nr"]) for e in daten.get("zeilen", []) if isinstance(e, dict) and "nr" in e and e.get("punkt") is True}
    return [n in ja for n in range(1, len(paare) + 1)]


LIED_ANWEISUNG = """Du hilfst bei der Technik eines evangelischen Gottesdienstes. Im Ablauf steht eine Liedzeile.
Du bekommst die Lieder, die fuer diesen Gottesdienst vorbereitet sind, nummeriert, mit Titel und den Anfaengen der Strophen.
Welches Lied ist mit der Zeile gemeint? Die Zeile kann Tippfehler haben, abgekuerzt sein, einen anderen Titel desselben
Lieds nennen (z. B. uebersetzt) oder eine Stelle aus dem Liedtext.
Oft ist das gemeinte Lied NICHT dabei. Dann antworte mit nr 0. Ein aehnliches Thema (Weihnachten, Lob, Gott, Segen) oder ein
einzelnes gleiches Wort reicht nicht. Im Zweifel 0.
"grund": in hoechstens 15 Worten, welche Woerter der Zeile in welchem Lied vorkommen. Danach "nr".
Antworte nur mit JSON nach dem vorgegebenen Schema."""


def lied_finden(zeile: str, lieder: list[tuple[str, list[str]]], modell: str, adresse: str = ADRESSE,
                timeout: float = 120, behalten: str | int = 0) -> int | None:
    """Welches der Lieder [(Titel, Strophenanfaenge)] meint die Ablauf-Zeile? -> Index oder None (keins davon).
    Nur ein Vorschlag, entscheiden soll ein Mensch. behalten: wie lange das Modell geladen bleibt (Ollama keep_alive)."""
    text = f"Zeile im Ablauf: {zeile}\n\nVorbereitete Lieder:\n" + "\n".join(
        f"{i + 1}. {titel}" + "".join(f"\n   - {a[:70]}" for a in anfaenge[:8]) for i, (titel, anfaenge) in enumerate(lieder))
    antwort = _anfrage("/api/chat", {
        "model": modell,
        "messages": [{"role": "system", "content": LIED_ANWEISUNG}, {"role": "user", "content": text}],
        "format": {"type": "object", "properties": {"grund": {"type": "string", "maxLength": 120}, "nr": {"type": "integer"}},
                   "required": ["grund", "nr"]},
        "stream": False, "think": False, "keep_alive": behalten,
        "options": {"temperature": 0, "num_ctx": 8192, "num_predict": 200},
    }, timeout, adresse)
    nr = json.loads(antwort["message"]["content"]).get("nr")
    return nr - 1 if isinstance(nr, int) and 1 <= nr <= len(lieder) else None
