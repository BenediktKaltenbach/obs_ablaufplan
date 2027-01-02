# Regie-Plugin

Gottesdienste streamen mit wenigen Ehrenamtlichen: Das Regie-Plugin verbindet **OBS**,
**SongBeamer** und ein **digitales Mischpult** mit dem **Ablaufplan** des Gottesdienstes. Ein
Weiter-Knopf schaltet Folien, Kameras und Mikros. Bedient wird es in OBS, am Handy oder Tablet
oder mit einem Stream Deck. Dazu kommt ein **Liedfilter**, der Liedtexte im Stream nur für Lieder
einblendet, deren Rechte das erlauben.

Gebaut ist es so, dass es sich mit wenig Aufwand an eine andere Gemeinde anpassen lässt: Kategorien,
Szenen, Mikros und Kanalnamen stellt man in der Oberfläche ein, Mikros lernt das Plugin per
Tastendruck am Pult, und alles Gerätespezifische steckt in einzelnen, austauschbaren Modulen.

![Die App auf dem Tablet: Ablauf, Ton und SongBeamer nebeneinander](docs/bilder/app-tablet.jpg)

*Alle Bilder zeigen erfundene Beispieldaten.*

## Was es kann

- **Ablauf aus Word:** liest den Ablauf als `.docx`, ordnet jedem Punkt eine Kategorie, ein Lied,
  eine Kamera und Mikros zu und fragt nur, wo etwas unklar ist.
- **Ein Knopf für alles:** Weiter blättert Folien (in der Strophenfolge des Ablaufs), blendet am
  Liedende ab, zeigt Medien und startet den nächsten Punkt.
- **Kameras:** Szene des Punkts live, die nächste schon in der OBS-Vorschau, Nahaufnahmen je
  Kategorie, Anfangs- und Schluss-Szene, Stream-Start und -Ende nach Zeitplan.
- **Mikros und Ton:** schaltet am Pult per MIDI die Mikros je Punkt. Jedes Mikro wird einmal
  gelernt: im Dock „Lernen“ klicken, am Pult die ON-Taste drücken. Die App hat dazu Fader, Pegel,
  EQ und Gruppen (heute mit der Parametertabelle des Yamaha 01V96).
- **SongBeamer fernsteuern:** Lieder, Folien, Bilder, PowerPoint, Videos und Ton, auch vom Handy.
- **Liedfilter:** erkennt per Windows-Texterkennung, welches Lied SongBeamer zeigt, und blendet
  den Text in OBS nur ein, wenn das Lied in `whitelist.csv` freigegeben ist.
- **Alles lokal:** keine Cloud, keine Konten. Handys verbinden sich im eigenen WLAN mit PIN.

## An eine andere Gemeinde anpassen

| Was | Wie | Code ändern? |
|---|---|---|
| Kategorien, Stichworte, Standard-Szene und -Mikros | Dock, Reiter „Kategorien“ | nein |
| OBS-Szenen, Anfangs- und Schluss-Szene, Stream-Zeiten | Dock bzw. `einstellungen.lokal.toml` | nein |
| Mikros und Kanäle | Dock, Reiter „Mikros“: Namen eintragen, ON-Taste lernen | nein |
| Ablauf-Ordner, Liedordner, Liedtext-Quelle | Assistent `einrichten.cmd` | nein |
| Kategorien aus alten Abläufen übernehmen | lernt das Plugin selbst aus von Hand bearbeiteten Abläufen | nein |
| Ton-App mit einem anderen Pult (Fader, EQ) | Parametertabelle und Abfrage-Adressen wie in `pult_tabelle.py` und `mischer.py` | eine Tabelle |
| anderes Präsentationsprogramm statt SongBeamer | Anbindung wie `songbeamer.py` und `sbplan.py` | eine Anbindung |

Mehr dazu in [Aufbau und Abläufe](docs/architektur.md#kern-und-anbindungen).

## Dokumentation

- [Funktionen mit Bildern](docs/funktionen.md)
- [Aufbau und Abläufe mit Schaubildern](docs/architektur.md)
- [Bedienung im Gottesdienst](ANLEITUNG.md)

## Voraussetzungen

- Windows 10 oder 11 mit deutscher Texterkennung (Windows-Sprachpaket „Deutsch“, OCR)
- Python 3.11 oder neuer (`einrichten.cmd` richtet alles ein)
- OBS Studio 30 oder neuer mit eingeschaltetem WebSocket-Server
- SongBeamer, für Rückmeldungen mit eingeschaltetem Knopf „Netzwerk“
- Freiwillig: ein digitales Mischpult mit MIDI über USB (Mikro-Automatik mit jedem Pult, das
  ON-Tasten als MIDI meldet; die Ton-App kennt heute den Yamaha 01V96), Stream Deck, Ollama für die
  KI-Einordnung von Abläufen

## Teile

- **Liedfilter mit Bedienfeld** (`liedfilter.py`, `panel.html`)
  - Startet mit OBS über das OBS-Skript `liedfilter_obs.lua` oder eigenständig über den Autostart.
  - Das Bedienfeld ist das OBS-Dock „Liedfilter“: Zeigen, Ausblenden, Freigeben.
- **Ablauf-Dock** (`ablauf.py`, `ablauf.html`)
  - Zeigt den Ablaufplan des Gottesdienstes.
  - Ein Weiter-Knopf für alles: Folien, Liedende, nächster Punkt, Kamera, Mikros.
- **App** (`app.html`, `android/`): Ablauf, Ton und SongBeamer für Handy und Tablet.
- **Programmfenster „Regie“** (`programm.py`): eigenes Fenster statt Browser.
- **Stream-Deck-Plugin** (`streamdeck\`)
  - Tasten für Weiter, Zurück, Punkt überspringen, Automatik-Schalter und SongBeamer.
- **SongBeamer-Starter** (`songbeamer_starten.py`)
  - Startet SongBeamer erst, wenn das Plugin mithört.
- **Whitelist-Werkzeug** (`bibliothek.py`)
  - Baut `whitelist.csv` aus der SongBeamer-Bibliothek.
  - Fragt Wikidata und hymnary.org nach Lebensdaten der Textdichter.
  - Trägt nie selbst `ja` in die Spalte `erlaubt` ein. Das tun nur Menschen.

Ordner, Dateien und Kennungen heißen aus Kompatibilitätsgründen weiter `liedfilter`.

## Einstellungen: zwei Dateien

- `einstellungen.toml` liegt im Repo.
  - Sie enthält allgemeine Vorgaben für alle Rechner.
  - Jeder Schlüssel ist dort erklärt.
- `einstellungen.lokal.toml` gilt nur für diesen Rechner.
  - Sie ist **nicht** im Repo (steht in `.gitignore`).
  - Sie überschreibt `einstellungen.toml` abschnittsweise.
  - Es reichen die abweichenden Schlüssel unter ihrer `[Überschrift]`.
  - `einrichten.cmd` legt sie an und trägt dort ein.

Typischer Inhalt von `einstellungen.lokal.toml`:

```toml
[bibliothek]
ordner = "C:/Users/<Name>/Documents/SongBeamer/Songs"

[obs]
quelle = "Liedtexte"
lesequelle = ""
szenen = []

[betrieb]
nur_protokollieren = true
```

Ein OBS-Passwort gehört nie in `einstellungen.toml`. Der Liedfilter liest es selbst aus OBS.

## Neuer Rechner

1. Git für Windows installieren.
2. Repo holen, am besten nach `C:\Liedfilter`:
   ```powershell
   git clone <Adresse des Repos> C:\Liedfilter
   ```
3. `einrichten.cmd` doppelklicken. Der Assistent
   - legt Python-Umgebung `.venv` an und installiert die Pakete,
   - liest den Liedordner aus SongBeamer,
   - prüft die deutsche Texterkennung,
   - aktualisiert auf Wunsch die Whitelist für die Lieder dieses Rechners,
   - fragt nach der Liedtext-Quelle in OBS,
   - testet die Erkennung mit einer echten Folie,
   - schreibt alles Rechnerspezifische in `einstellungen.lokal.toml`,
   - baut auf Wunsch das Stream-Deck-Plugin,
   - schaut nach dem Autostart.
4. `einstellungen.lokal.toml` ansehen. Bei Bedarf weitere Werte eintragen, z. B. OBS-Szenen.
5. OBS-Skript laden: in OBS **Werkzeuge → Skripte → + →** `liedfilter_obs.lua`.
   - Das Dock „Liedfilter“ trägt sich beim Beenden von OBS selbst ein.
6. Stream Deck (falls vorhanden):
   ```powershell
   .venv\Scripts\python.exe streamdeck\paket_bauen.py
   ```
   Danach doppelt auf `streamdeck\de.liedfilter.streamDeckPlugin` klicken.
7. Autostart (freiwillig): SongBeamer erst nach dem Liedfilter starten.
   ```powershell
   powershell -ExecutionPolicy Bypass -File C:\Liedfilter\autostart_umstellen.ps1
   ```
   - Das Skript erwartet den Ordner `C:\Liedfilter`.
   - Rückgängig mit `-Zurueck`.
8. Die ersten Gottesdienste im Probebetrieb fahren:
   `[betrieb] nur_protokollieren = true` in `einstellungen.lokal.toml`.
   Danach `liedfilter.log` ansehen.

## Mit mehreren Rechnern arbeiten

- **Updates von selbst:** Am Regie-Rechner (Autostart eingerichtet) holt das Plugin beim Start die neuesten
  Commits (`aktualisieren.py`). Nie 30 min vor bis 6 h nach Beginn eines Gottesdienstes, nur „vorspulen“
  (`--ff-only`). Danach laufen einige schnelle Tests; scheitert einer neu, bleibt der alte Stand, und dieser
  Commit wird nicht noch einmal versucht. Geänderte Python-Pakete werden nachinstalliert. Ergebnis: Meldung im
  Dock und im Programmfenster (Einstellungen → Programm → Version, dort auch „Zur vorigen Version“).
  Abschalten: `[aktualisieren] von_selbst = false`.
  - Hat der Rechner eine Datei geändert, die auch das Update ändert (z. B. `whitelist.csv` nach Freigaben im
    Bedienfeld), wird das Update nicht übernommen, bis diese Änderung committet und gepusht ist.
- **An anderen Rechnern vor dem Gottesdienst:** `git pull`.
- **Nach Änderungen:** `git add`, `git commit`, `git push`.
- `einstellungen.lokal.toml` nie committen. Sie steht in `.gitignore`.
- **Whitelist (`whitelist.csv`):**
  - Freigaben im Bedienfeld ändern die Datei. Danach committen und pushen.
  - Git führt Änderungen an verschiedenen Liedern meist von selbst zusammen.
  - Bei einem Konflikt die Zeile des Liedes von Hand auswählen. Eine Freigabe (`ja`) nie
    ungeprüft übernehmen.
  - `whitelist.csv` darf nicht in Excel offen sein, während `git pull` läuft.
- **Caches** (`wikidata_cache.json`, `wikidata_lieder.json`, `hymnary_cache.json`):
  - Sie sparen Abfragen im Internet.
  - Bei einem Konflikt einfach eine Seite nehmen, z. B. `git checkout --theirs <Datei>`.
    Fehlendes holt `bibliothek.py` beim nächsten Lauf nach.
- Nach `git pull` mit Änderungen in `streamdeck\` das Plugin neu bauen und installieren.
- Nach `git pull` mit Änderungen in `requirements*.txt` noch einmal `einrichten.cmd` starten.
- OBS vor `git pull` schließen, wenn sich Python-Dateien ändern. Der Liedfilter lädt sie
  erst beim nächsten Start.
- **Pult-Einstellungen** (Kanäle, gelernte Tasten) stehen je Rechner in `mischpult.lokal.json`. `mischpult.json`
  im Repo ist nur die Vorlage für einen neuen Rechner. Ein älterer Stand zieht beim ersten Start von selbst um.

## Was nicht ins Repo kommt

Steht alles in `.gitignore`:

- `.venv\`, `__pycache__\`
- `einstellungen.lokal.toml` und Sicherungen (`*.vor-*`)
- Protokolle (`*.log`) und `einrichtung_bericht.txt`
- Laufzeitstand: `ablauf_stand.json`, `ablauf_listen\`, `cue*.txt`, `verlauf\`
- Ablaufpläne in `ablaeufe\`
- gebaute Pakete (`streamdeck\*.streamDeckPlugin`)
- `autostart_sicherung\`
- interne Notizen: `CLAUDE.local.md`, `KIRCHENRECHNER_TODO.md`

## Tests

```powershell
.venv\Scripts\python.exe test_ablauf.py
.venv\Scripts\python.exe test_offline.py --stichprobe 20
```

`test_offline.py` braucht den Ordner `Hintergrund` von SongBeamer.
