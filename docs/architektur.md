# Aufbau und Abläufe

Diese Seite erklärt, wie die Teile des Regie-Plugins zusammenspielen. Die Bedienung im
Gottesdienst steht in [ANLEITUNG.md](../ANLEITUNG.md), die Funktionen mit Bildern in
[funktionen.md](funktionen.md).

## Überblick

Das Regie-Plugin ist ein Python-Programm, das auf dem Streaming-Rechner läuft. Es spricht mit
OBS, SongBeamer und dem Mischpult. Bedient wird es über Browser-Oberflächen: als Dock in OBS,
im eigenen Programmfenster, am Handy oder Tablet und über ein Stream Deck.

```mermaid
flowchart LR
    subgraph Rechner["Streaming-Rechner"]
        direction TB
        P["Regie-Plugin<br/>(Python, liedfilter.py)"]
        OBS["OBS Studio"]
        SB["SongBeamer"]
        OCR["Windows-Texterkennung"]
        KI["Ollama<br/>(freiwillig)"]
    end
    Pult["Digitalpult<br/>(MIDI über USB)"]
    YT["YouTube"]
    Handy["Handy / Tablet<br/>Web-App oder Android-App"]
    SD["Stream Deck"]
    Datei["Ablauf als Word-Datei<br/>(z. B. im OneDrive)"]

    P <-- "WebSocket 5<br/>Szenen, Quellen, Stream" --> OBS
    P <-- "Mailslots<br/>Folien, Lieder, Medien" --> SB
    P <-- "MIDI über USB<br/>Kanäle, Fader, EQ" --> Pult
    P -- "Bild der Liedquelle" --> OCR
    P -. "Ablauf einordnen" .-> KI
    Datei --> P
    OBS -- "Stream" --> YT
    Handy <-- "HTTP im WLAN<br/>Port 8766, PIN" --> P
    SD <-- "HTTP lokal<br/>Port 8765" --> P
```

Alles läuft lokal. Das Plugin schickt keine Daten ins Internet, mit zwei Ausnahmen: Für die
Whitelist fragt `bibliothek.py` auf Wunsch Wikidata und hymnary.org nach Lebensdaten von
Textdichtern, und den Stream schickt OBS selbst zu YouTube.

## Kern und Anbindungen

Der Kern (Ablauf, Weiter-Knopf, Kategorien, Mikro-Logik, Oberflächen) ist weitgehend
gerätunabhängig. Er spricht über schmale Anbindungen mit OBS, dem Präsentationsprogramm und dem Pult.
Wer ein anderes Gerät nutzt, ersetzt nur die passende Anbindung.

```mermaid
flowchart TB
    subgraph Kern["Kern – gerätunabhängig"]
        direction LR
        A["Ablauf und Weiter-Knopf"]
        K["Kategorien und Regeln"]
        M["Mikro-Logik je Punkt"]
        U["Oberflächen: Dock, App,<br/>Programmfenster, Stream Deck"]
    end
    subgraph Anb["Anbindungen – austauschbar"]
        direction LR
        O["obs_anbindung.py<br/>OBS WebSocket"]
        S["songbeamer.py, sbplan.py<br/>SongBeamer"]
        P["mischpult.py<br/>MIDI allgemein, Lernen per Tastendruck"]
        T["pult_tabelle.py<br/>Parameter des Yamaha 01V96"]
    end
    Kern --> O
    Kern --> S
    Kern --> P
    P --> T
    style T stroke-dasharray: 5 5
```

- **Mikros schalten** geht mit jedem Pult, das seine ON-Tasten als MIDI-Nachricht meldet und
  annimmt: Das Plugin lernt die Nachricht, wenn man im Dock „Lernen“ klickt und die Taste drückt.
  Den Namen des MIDI-Geräts stellt man in `[mischpult] name` ein.
- **Die Ton-App** (Fader, EQ, Pegel ohne Lernen) braucht die Parametertabelle des Pults. Heute gibt
  es sie für den Yamaha 01V96 (`pult_tabelle.py`, Abfrage-Adressen in `mischer.py`). Für ein anderes
  Pult kommt eine Tabelle gleicher Form dazu; die Ton-App selbst bleibt, wie sie ist.
- **Präsentationsprogramm:** Die Fernsteuerung von SongBeamer steckt in `songbeamer.py`, das Lesen
  von Ablaufplan und Liedern in `sbplan.py`. Der Ablauf selbst fragt nur „öffne dieses Lied“,
  „nächste Folie“, „schwarz“.
- **Ohne Code** passt man an: Kategorien und Stichworte, Szenen je Kategorie, Mikros je Kategorie
  und Punkt, Kanalnamen, Anfangs- und Schluss-Szene, Stream-Zeiten. Was man an mehreren Abläufen
  von Hand ändert, lernt das Plugin als Regel für die nächsten.

## Die Teile im Code

| Teil | Dateien | Aufgabe |
|---|---|---|
| Kern und Server | `liedfilter.py`, `panel.py`, `steuerung.py` | Startet alles, Webserver auf 127.0.0.1:8765, Befehle von allen Oberflächen |
| Liedfilter | `ocr.py`, `abgleich.py`, `sng.py`, `bibliothek.py`, `rechte.py` | Folie lesen, Lied erkennen, Whitelist |
| Ablauf | `ablauf.py`, `ablauf.html`, `gliederung.py`, `ordnen.py`, `lernen.py`, `ki.py` | Word-Ablauf lesen, Punkte, Weiter-Knopf, Kameras |
| SongBeamer | `songbeamer.py`, `sbplan.py`, `sbteil.py`, `strophen.py`, `songbeamer_starten.py` | Fernsteuerung, Ablaufplan lesen, Folien für die App |
| Mischpult | `mischpult.py`, `mikros.py`, `mischer.py`, `pult_tabelle.py` | Mikros je Punkt schalten, Ton-Teil der App |
| OBS | `obs_anbindung.py`, `obs_ton.py`, `livebild.py`, `nahaufnahme.py`, `ton.py` | Szenen, Live-Bild, Pegel, Nahaufnahmen, Übersteuerung |
| Fernbedienung | `fernbedienung.py`, `app.html`, `android/` | Zweiter Server fürs WLAN mit PIN, Handy-App |
| Programmfenster | `programm.py`, `programm.html` | Eigenes Fenster „Regie“ (pywebview) |
| Stream Deck | `streamdeck/` | Tasten für Weiter, Zurück, Automatik-Schalter, SongBeamer |

## Der Weiter-Knopf

Im Gottesdienst gibt es einen Knopf für alles. Was er tut, hängt davon ab, was gerade läuft.

```mermaid
flowchart TD
    W(["Weiter"]) --> A{"Läuft das Lied<br/>dieses Punkts?"}
    A -- ja --> B{"Letzte Folie<br/>der Strophenfolge?"}
    B -- nein --> C["Nächste Folie<br/>(auch Sprünge, z. B. Refrain)"]
    B -- ja --> D{"Schon abgeblendet (H)?"}
    D -- nein --> E["H: Folie aus, Hintergrund bleibt<br/>Mikros des nächsten Punkts schon an"]
    D -- ja --> F["Nächster Punkt"]
    A -- nein --> G{"Medium am Punkt?<br/>(Bild, Video, PowerPoint, Ton)"}
    G -- "noch nicht gezeigt" --> H["Medium zeigen bzw. abspielen"]
    G -- "nein oder fertig" --> F
    F --> I["Kamera des Punkts live,<br/>nächste Kamera in die Vorschau"]
    F --> J["Mikros des Punkts an,<br/>übrige nach kurzer Verzögerung aus"]
    F --> K["SongBeamer öffnet das Lied<br/>bzw. das Medium des Punkts"]
```

Nach dem letzten Punkt schaltet das Plugin auf die Schluss-Szene und beendet Stream und
Aufnahme nach einem Countdown, den man abbrechen kann. Vor Beginn zeigt es die
Anfangsszene und startet den Stream rechtzeitig.

## Der Liedfilter

Die Lizenz einer Gemeinde deckt oft nicht jedes Lied im Stream ab. Deshalb liest das Plugin
mit, was SongBeamer gerade zeigt, und blendet die Liedtexte in OBS nur für freigegebene Lieder
ein.

```mermaid
flowchart LR
    Q["Liedtext-Quelle in OBS<br/>(z. B. NDI von SongBeamer)"] --> S["Bildschirmfoto<br/>der Lesekopie"]
    S --> O["Windows-Texterkennung"]
    O --> L{"Leerfolie?"}
    L -- ja --> N["Neues Lied beginnt"]
    L -- nein --> V["Vergleich mit allen<br/>.sng der Bibliothek"]
    V --> T{"Treffer sicher?"}
    T -- nein --> Z["Ausgeblendet lassen"]
    T -- ja --> WL{"In whitelist.csv<br/>erlaubt = ja?"}
    WL -- ja --> E["Liedtext einblenden"]
    WL -- nein --> Z
```

Wichtig dabei:

- Das Werkzeug trägt nie selbst `ja` in die Spalte `erlaubt` ein. Das tun nur Menschen, im
  Bedienfeld (zweiter Klick auf „Zeigen“) oder in Excel.
- `bibliothek.py` schlägt nur vor („ja“, „nein“, „prüfen“), etwa wenn der Textdichter vor mehr
  als 70 Jahren gestorben ist. Die Begründung steht in der Spalte `begruendung`.
- Das Bedienfeld zeigt schon vor dem Gottesdienst, welche Lieder des Ablaufs ausgeblendet würden.

## Mikros je Punkt

Jede Kategorie (Lied, Liturgie, Lesung, Predigt …) hat Standard-Mikros. Am einzelnen Punkt kann
man Mikros dazunehmen oder herausnehmen.

```mermaid
stateDiagram-v2
    direction LR
    [*] --> Aus
    Aus --> An: Punkt will das Mikro
    An --> Aus: nächster Punkt will es nicht<br/>(nach Verzögerung)
    An --> An: nächster Punkt will es auch
    An --> Bleibt: Mikro hat „nach dem Punkt anlassen“<br/>(z. B. Headset)
    Bleibt --> Aus: Punkt mit dem Mikro in der Aus-Liste<br/>oder Ende des Gottesdienstes
    Bleibt --> An: Punkt will es
```

Das Plugin merkt sich, was es selbst ans Pult geschickt hat, denn das Pult meldet eigene
Befehle nicht zurück. Ist die Verbindung unterbrochen, gilt der Stand als unbekannt, und die
Automatik schaltet beim nächsten Punkt sicherheitshalber alles neu.

## Vom Word-Ablauf zur Punkteliste

```mermaid
flowchart LR
    D["Word-Datei<br/>(.docx)"] --> G["Gliederung lesen<br/>Hauptpunkte, Unterpunkte"]
    G --> K["Kategorie je Punkt<br/>Stichworte, gelernte Regeln"]
    K -. "nur was offen bleibt" .-> KI["Lokale KI<br/>(Ollama)"]
    K --> L["Lied zuordnen<br/>Liederbuchnummer, Titel, Psalm"]
    L --> P["SongBeamer-Ablaufplan<br/>vergleichen und warnen"]
    P --> F["Fragen, wo etwas unklar ist<br/>(Assistent oder Dock)"]
    F --> A["Fertiger Ablauf"]
```

Die KI ist freiwillig und läuft nur beim Laden, nie während des Gottesdienstes. Was man von Hand
ändert, merkt sich das Plugin je Ablauf-Datei. Aus mehreren von Hand bearbeiteten Abläufen lernt
es Regeln für die nächsten.

## Sicherheit

- Der Hauptserver lauscht nur auf dem Rechner selbst (127.0.0.1 und ::1).
- Für Handys gibt es einen zweiten Server im WLAN. Er läuft nur, wenn man ihn im Dock einschaltet,
  und verlangt eine PIN. Nach fünf Fehlversuchen sperrt er. Beenden und Einstellungen der
  Fernbedienung gehen nur am Rechner selbst.
- Das OBS-Passwort liest das Plugin aus der OBS-Konfiguration. Es steht in keiner Datei des
  Plugins und nie im Protokoll.
- Rechnerspezifisches steht in `einstellungen.lokal.toml`, das nicht ins Repo kommt.
