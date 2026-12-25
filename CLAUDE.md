# Regie-Plugin – Kontext für Claude

Antworten auf Deutsch. Programmtexte duzen.

## Worum es geht
- „Regie-Plugin“ für gestreamte Gottesdienste: verbindet OBS, SongBeamer und ein digitales Mischpult
  mit dem Ablaufplan. „Liedfilter“ heißt nur der Teil, der Liedtexte im Stream nach einer Whitelist
  ein- und ausblendet. Ordner, Dateinamen, `de.liedfilter`, Header `X-Liedfilter` bleiben so
  (Kompatibilität).
- Überblick, Funktionen und Schaubilder: `README.md`, `docs/funktionen.md`, `docs/architektur.md`.
  Bedienung: `ANLEITUNG.md`.
- **Interne Notizen liegen nicht im Repo:** `CLAUDE.local.md` (Stand, Entscheidungen, Erfahrungen mit
  den echten Geräten) und `KIRCHENRECHNER_TODO.md` (offene Punkte am Kirchenrechner). Beide liegen nur
  auf den Rechnern selbst und stehen in `.gitignore`. Gibt es sie, zuerst lesen.

## Erste Aufgabe hier: einrichten und prüfen
Der Nutzer startet `einrichten.cmd`, oder du führst die Schritte selbst aus. Der Assistent
`einrichten.py` ist interaktiv. Mit `--probe` fasst er nichts außerhalb dieses Ordners an.
1. **Python ≥ 3.11 und `.venv`:** `einrichten.cmd` legt beides an. Zuerst werden die festen
   Versionen aus `requirements-fest.txt` installiert. Passen sie nicht, nimmt es `requirements.txt`.
2. **Liedordner:** aus `%APPDATA%\SongBeamer\SongBeamer.ini` lesen (`FolienBaseDir`,
   `%My Documents%` = echter Dokumente-Ordner). Standard ist `[bibliothek] ordner = "auto"`
   (liest genau das). Rechnerspezifisches steht in `einstellungen.lokal.toml` (nicht im Git-Repo). Der Kirchenrechner hat mehr Lieder als der
   Laptop (dort 7.719).
3. **OCR:** Die deutsche Windows-OCR muss da sein (`Language.OCR~~~de-DE~0.0.1.0`).
4. **Whitelist:** Für die Lieder dieses Rechners neu aufbauen mit
   `.venv\Scripts\python.exe bibliothek.py`. Die Caches liegen bei: `wikidata_lieder.json`,
   `wikidata_cache.json`, `hymnary_cache.json`.
   - Lieder mit gleichem relativem Pfad behalten `erlaubt` und `notiz`.
   - Stand Laptop: 901 ja, 3.898 nein, 2.920 prüfen, 0 freigegeben.
   - `--hymnary` fragt hymnary.org für offene englische Lieder ab. Das dauert 6 s pro Seite.
5. **OBS:**
   - WebSocket-Server aktiv? Port und Passwort stehen in
     `%APPDATA%\obs-studio\plugin_config\obs-websocket\config.json`.
   - Den Namen der Liedtext-Quelle bei `[obs] quelle` eintragen.
   - Beim ersten Lauf legt der Filter je Szene eine gesperrte „Lesekopie“ außerhalb des Bildes an.
6. **Test:** Eine Liedfolie zeigen und prüfen, ob sie über `GetSourceScreenshot`, OCR und
   `Abgleich.klassifiziere` sicher erkannt wird. Offline-Test: `test_offline.py --stichprobe 20`.
   Er braucht den Ordner `..\Hintergrund`.
7. **OBS-Skript:** Werkzeuge → Skripte → + → `liedfilter_obs.lua`. Das muss der Mensch in OBS
   klicken.
   - Das Dock trägt sich nach dem Beenden von OBS selbst in `user.ini` ein.
   - `user.ini` nie bearbeiten, solange OBS läuft.
8. **Probebetrieb** für die ersten Gottesdienste: `[betrieb] nur_protokollieren = true`.
   Danach `liedfilter.log` auswerten.
9. Danach `einrichtung_bericht.txt` lesen und dem Nutzer zusammenfassen.

## Arbeitsweise
- Python-Umgebung `.venv`. Tests einzeln starten, z. B. `.venv\Scripts\python.exe test_ablauf.py`.
- Rechnerspezifisches nur in `einstellungen.lokal.toml` (nicht im Repo), Vorgaben in `einstellungen.toml`.
- Neue gemeinsame Hilfen nach `hilfen.py`, Einmal-Werkzeuge nach `werkzeuge\`, nichts kopieren.
- Keine Namen, Orte, Rechnernamen oder Pfade mit Benutzernamen in Dateien des Repos: das Repo soll
  öffentlich sein können. Beispiele neutral halten.

## Feste Regeln
- **Das Werkzeug trägt nie selbst `ja` in `erlaubt` ein.** Das tun nur Menschen: im Panel
  (2. Klick auf „Zeigen“) oder in Excel.
- Gemeinfrei heißt: Textdichter vor 1955 gestorben (Jahr − 71). Das EG ist nicht pauschal frei.
- Der Wikidata-Status „geschützt“ kann auch nur die Melodie betreffen und gibt deshalb nur „prüfen“.
- „Public Domain“ bei hymnary bedeutet US-Recht und nicht deutsches.
- Sperren respektieren:
  - Bei hymnary.org verbietet robots.txt `/search/`; Crawl-delay 5.
  - Das CDN antwortet oft mit 403. Das nicht umgehen, also keinen fremden User-Agent und keinen
    Browser einsetzen.
  - Ein Treffer ist verlässlich, „nicht gefunden“ sagt nichts.
- Abfragen ohne persönliche Daten. User-Agent „Liedfilter-Whitelist/0.1“.
- Das OBS-WebSocket-Passwort nie ausgeben oder protokollieren.
- Nur Prozesse beenden, die du selbst gestartet hast.
- Panel-Logik:
  - Der 1. Klick auf Zeigen oder Ausblenden wirkt sofort für das laufende Lied.
  - Der 2. Klick macht es dauerhaft (Whitelist).
  - Leerfolie oder Schwarz heißt: neues Lied.
- Titel auf den Folien nicht voraussetzen. Die Schrift ist weiß oder schwarz.
- Kamera-Funktionen und das Ablaufplan-Dock nur bauen, wenn der Nutzer es ausdrücklich will.

