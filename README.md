# Regie-Plugin

Die Gottesdienst-Regie für OBS: der **Liedfilter** (Liedtexte im Stream nur für erlaubte
Lieder), das **Ablauf-Dock** (Kameras, SongBeamer, Mikros, Stream) und Tasten fürs Stream Deck.
Ordner, Dateien und Kennungen heißen aus Kompatibilitätsgründen weiter `liedfilter`.

Die Bedienung im Gottesdienst steht in [ANLEITUNG.md](ANLEITUNG.md).

## Was es ist

- SongBeamer zeigt die Liedtexte. OBS streamt sie auf YouTube.
- Die Lizenz deckt nicht jedes Lied im Stream ab.
- Der Liedfilter liest per Texterkennung mit, was SongBeamer zeigt.
- Er blendet die Liedtexte in OBS nur ein, wenn das Lied in `whitelist.csv` erlaubt ist.
- Alles läuft lokal auf dem Rechner.

## Teile

- **Liedfilter mit Bedienfeld** (`liedfilter.py`, `panel.html`)
  - Startet mit OBS über das OBS-Skript `liedfilter_obs.lua`.
  - Das Bedienfeld ist das OBS-Dock „Liedfilter“: Zeigen, Ausblenden, Freigeben.
- **Ablauf-Dock** (`ablauf.py`, `ablauf.html`)
  - Zeigt den Ablaufplan des Gottesdienstes.
  - Ein Weiter-Knopf für alles: Folien, Liedende, nächster Punkt, Kamera.
- **Stream-Deck-Plugin** (`streamdeck\`)
  - Tasten „Weiter“, „Zurück“ und „Punkt überspringen“, wie im Ablauf-Dock.
- **SongBeamer-Starter** (`songbeamer_starten.py`)
  - Startet SongBeamer erst, wenn der Liedfilter mithört.
  - Wird über den Autostart gestartet (`autostart_umstellen.ps1`).
- **Whitelist-Werkzeug** (`bibliothek.py`)
  - Baut `whitelist.csv` aus der SongBeamer-Bibliothek.
  - Fragt Wikidata und hymnary.org nach Lebensdaten der Textdichter.
  - Trägt nie selbst `ja` in die Spalte `erlaubt` ein. Das tun nur Menschen.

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

- **Vor jedem Gottesdienst:** `git pull`.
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

## Was nicht ins Repo kommt

Steht alles in `.gitignore`:

- `.venv\`, `__pycache__\`
- `einstellungen.lokal.toml` und Sicherungen (`*.vor-*`)
- Protokolle (`*.log`) und `einrichtung_bericht.txt`
- Laufzeitstand: `ablauf_stand.json`, `ablauf_listen\`, `cue*.txt`, `verlauf\`
- Ablaufpläne in `ablaeufe\`
- gebaute Pakete (`streamdeck\*.streamDeckPlugin`)
- `autostart_sicherung\`

## Tests

```powershell
.venv\Scripts\python.exe test_ablauf.py
.venv\Scripts\python.exe test_offline.py --stichprobe 20
```

`test_offline.py` braucht den Ordner `Hintergrund` von SongBeamer.
