# Liedfilter – Kontext für Claude (Startguide für den Kirchenrechner)

Diese Datei kommt mit dem Paket vom Laptop. Wer hier eine Claude-Code-Sitzung im
Ordner `liedfilter` öffnet, hat damit den Stand der Arbeit vom Laptop. Antworten auf Deutsch.

## Worum es geht
- **Name (Nutzer, 21.12.2026): „Regie-Plugin“** für das Ganze (Liedfilter + Ablauf-Dock + Mikros +
  Stream Deck). „Liedfilter“ heißt nur noch der Teil, der Liedtexte filtert. Ordner `C:\Liedfilter`,
  Dateinamen, `de.liedfilter`, Header `X-Liedfilter` und Dock-Titel bleiben (Kompatibilität).
- Die Gemeinde streamt Gottesdienste mit OBS auf YouTube. SongBeamer liefert die Liedtexte als
  OBS-Quelle (NDI oder Fensteraufnahme, z. B. „Liedtexte“).
- Die Lizenz deckt das Streamen geschützter Liedtexte nicht. Der Liedfilter liest per Windows-OCR
  mit, erkennt das Lied über die SongBeamer-Bibliothek (`.sng`) und blendet die Quelle nur für
  Lieder ein, die in `whitelist.csv` in der Spalte `erlaubt` ein `ja` haben.
- Bedienung über das OBS-Dock „Liedfilter“ (`dock.html` → `panel.html`, Server 127.0.0.1:8765).
  Gestartet wird er von `liedfilter_obs.lua` zusammen mit OBS. Details stehen in `ANLEITUNG.md`.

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

## Stand Kirchenrechner (STREAMING_PC, eingerichtet am 19.12.2026)
- Liegt in `C:\Liedfilter`: Der Dokumente-Ordner ist hier ins Kirchen-OneDrive umgeleitet.
  Der Liedordner kommt per `"auto"` aus SongBeamer (`FolienBaseDir`). SongBeamer zieht gerade um
  nach `OneDrive - …\SongBeamer` (20.12.2026). Abläufe (.docx) liegen in `OneDrive - …\Abläufe als doxc`,
  dazu sucht das Dock im SongBeamer-Ordner nach `JJMMTT*.docx`.
- Python 3.14, `.venv` mit `requirements-fest.txt`, deutsche OCR vorhanden.
- OBS 30.1: Die WebSocket-Einstellungen stehen in `global.ini [OBSWebSocket]`, nicht in
  `config.json`. `obs_anbindung._obs_websocket_konfiguration` liest beides.
- Quelle `NDI via Songbeamer`. Sie steckt in der Unterszene „Szene für NDI-Bild - Songbeamer o.
  OBS …“ und in „Abendmahl“. Lesekopien sind in beiden angelegt. Die Kamera-Szenen binden die
  Liedtexte über „Szene für NDI-Ausrichtung“ ein, die von Hand geschaltet wird.
- „Abendmahl“ wird mitgeschaltet (Austeilung läuft dort, Nutzer 21.12.2026). Kategorien verfeinern: `KIRCHENRECHNER_TODO.md` Abschnitt 7.
- Test mit echter Folie bestanden (19.12.2026): „Tochter Zion“ mit 100 % in ca. 70 ms erkannt.
  Voraussetzung: In SongBeamer muss unter **Ausgabe → NDI** die NDI-Ausgabe an sein. Sonst gibt es
  den Sender „STREAMING_PC (SongBeamer)“ nicht, und der Filter sieht nur Schwarz.
- Bekannt: OBS wurde geschlossen und sofort neu gestartet. Das alte OBS hielt Port 4455 noch zwei
  Minuten. Das neue meldete „Listen failed“, und die Verbindung kam nicht zustande. Abhilfe: in OBS
  den WebSocket-Server aus- und wieder einschalten. Am 19.12.2026 um 18:07 ist es erneut passiert.
  Laut Protokoll ist der Liedfilter nicht die Ursache:
  - Der alte Liedfilter war um 18:07:49 beendet.
  - Der WebSocket-Server des alten OBS lief noch bis 18:07:56, sein Prozess bis 18:08:29.
  - Das neue OBS startete um 18:07:52.
  Also: Nach dem Schließen warten, bis OBS ganz weg ist (ca. 45 s).
- Probebetrieb ist an. Die ersten Freigaben macht der Nutzer selbst im Bedienfeld.
- Behoben (19.12.2026): Beim Beenden von OBS hing OBS 2 Minuten. Ursache war `Obs.__init__`:
  Scheiterte `GetSceneList` (Code 207, OBS fährt herunter), blieb die WebSocket-Verbindung
  offen, während der Liedfilter noch 120 s auf das Ende von OBS wartete. Jetzt wird sie
  geschlossen. Gegenprobe mit echtem OBS steht noch aus.
- **Ablauf-Dock** gebaut (19.12.2026, vom Nutzer ausdrücklich gewünscht, Kamera „sofort live“).
  Es gibt bisher nur ein Mockup, einen echten Ablauf noch nicht. Offene Wünsche stehen in
  `KIRCHENRECHNER_TODO.md` Abschnitt 3 und 4. Test: `test_ablauf.py`.
- Bedienfeld (19.12.2026): Die große Statuszeile oben ist weg, sie erscheint nur noch bei
  „OBS nicht verbunden“. Was gerade gilt, zeigt die Umrandung von Zeigen/Ausblenden mit dem
  Zusatz „automatisch“ oder „von Hand“.
- Stand 20.12.2026 (Ablauf, alles mit `test_ablauf.py` geprüft, mit echtem SongBeamer teils
  noch nicht):
  - Ein Weiter-Knopf für alles. SongBeamer wird per Mailslot gesteuert (`songbeamer.py`).
  - Liedende in zwei Schritten: erst H (`Presenter_BGOnly`, mit echtem SongBeamer ungetestet),
    dann B und der nächste Punkt.
  - Psalmen werden auch bei Kategorie Liturgie als .sng geöffnet.
  - Anfangsszene ab 5 min vor Beginn, Schluss-Szene nach dem letzten Punkt
    (`[ablauf] anfang_szene/anfang_vorlauf_min/schluss_szene`).
  - Eigenes Stream-Deck-Plugin `streamdeck\de.liedfilter.sdPlugin`. Stream Deck ist hier
    Version 8.0 mit Node 24. Bauen mit `streamdeck\paket_bauen.py`, installiert am 20.12.2026.
- SongBeamer-Meldungen (Mailslot RemoteSender) kommen nur, wenn in SongBeamer der
  Umschaltknopf „Netzwerk“ an ist: Werkzeugleiste „Allgemein“, ganz rechts.
  - Intern heißt er `btnIPCSender`, gespeichert als `General.EnableIPCSender` in
    `%APPDATA%\SongBeamer\SBConfig.sfs4`. Gefunden am 20.12.2026.
  - Am selben Tag war er aus, und es kam keine Meldung. Das passierte auch, wenn SongBeamer
    nach dem Liedfilter gestartet wurde. Die Startreihenfolge war also nicht die Ursache.
  - Trotzdem startet der Autostart seit 20.12.2026 `songbeamer_starten.py`. Es wartet auf den
    Mailslot des Liedfilters und startet dann SongBeamer.
  - Vorher setzt `songbeamer_starten.py` in `SBConfig.sfs4` das Byte nach
    `General.EnableIPCSender` auf 0x09 (an). 0x08 heißt aus, Delphi-Stream-Format.
    - Getestet an einer Kopie: Das Ergebnis ist byte-gleich mit dem, was SongBeamer selbst
      speichert.
    - Die Sicherung liegt in `SBConfig.sfs4.vor-liedfilter`. Nur bei beendetem SongBeamer ändern.
  - Der alte Autostart-Eintrag liegt in `autostart_sicherung\`.
  - Der Autostart-Ordner liegt in %APPDATA%: Änderungen daran über `run_in_terminal`
    vornehmen.
- Stand 20.12.2026 abends (alles getestet mit `test_ablauf.py`, `test_sbplan.py`, `test_panel_plan.py`;
  mit echtem OBS/SongBeamer noch nicht – braucht OBS-Neustart):
  - **Git:** Repo in `C:\Liedfilter`, Ziel https://github.com/BenediktKaltenbach/obs_ablaufplan (privat).
    Rechnerspezifisches nur in `einstellungen.lokal.toml` (ignoriert). Mehrere Rechner: vor dem
    Gottesdienst `git pull`.
  - `sbplan.py` liest SongBeamers Ablaufplan (`Autosave.col`, Delphi-DFM) und .sng
    (Teile, VerseOrder/STOP, alte Rechtschreibung). Der Ablauf nimmt die Lieder genau von dort,
    prüft alle 20 s und warnt im Dock (blockiert nie). Annahme ungeprüft: ohne STOP hängt
    SongBeamer die übrigen Teile an (`ANHANG_OHNE_STOP`).
  - Liedfilter-Bedienfeld zeigt die Lieder des Ablaufs mit Whitelist-Stand statt „Verlauf heute“.
  - Dock: Punkte entfernen, Warnungen wegklicken (je Ablauf gemerkt), Liste je Ablauf-Datei merken (`ablauf_listen\`), Bildauswahl,
    Bild ausblenden (B) ohne Punktende, „1. Folie“, veralteter Plan → Auswahl offen,
    Stream+Aufnahme 20 s nach Schluss beenden (Countdown, abbrechbar).
  - SongBeamer zieht um nach `OneDrive …\SongBeamer`; Abläufe in `OneDrive …\Abläufe als doxc`.
  - MIDI vom 01V96 läuft (USB, nach Umstellen am Pult). Weitere Ideen:
    `KIRCHENRECHNER_TODO.md` Abschnitt 5.
- Stand 20.12.2026 nachts:
  - **Mikros je Kategorie** (`mikros.py`, `mischpult.py`, `mischpult.json`, Test `test_mikros.py`):
    Aliase im Dock, Lernen per ON-Taste, Schalter automatisch/von Hand (nur Warnung), aus mit
    3 s Verzögerung. ON-Taste sendet CC (Kanal 1, z. B. CC 70: 127 an / 0 aus). Mitlesen und
    Schalten mit echtem Pult geprüft (20.12.2026). Schalten geht erst, seit am Pult MIDI → SETUP
    Control Change **Rx** an ist (vorher nur Tx). Im Dock mit echtem OBS noch nicht ausprobiert.
  - **Stand 21.12.2026 (auf dem Laptop gebaut, nur mit `test_mikros.py` geprüft):**
    - Pult-User-Tasten 7/8 als Zurück/Weiter: ausgebaut (Nutzer, 25.12.2026: brauchen wir nicht).
    - Soll-Szene 02 über Program Change; Fader „ganz unten“ warnt jetzt und für den nächsten Punkt.
    - Verbindungsdiagnose mit Klartext (Kabel gezogen, Treiber, belegt …), roter Hinweis oben.
    - Am echten Pult prüfen: `KIRCHENRECHNER_TODO.md` Abschnitt 5b.
  - **Stand 21.12.2026 abends (Laptop, Tests grün, mit echtem Pult/OBS noch nicht):**
    - Mikros je Punkt wie Kameras: je Kategorie Standard (An-/Aus-Mikros), am Punkt × / + / ↺.
      An-Mikro: für den Punkt an, danach immer aus (Nutzer, 24.12.2026), außer der nächste Punkt will es; Aus-Mikro: danach an, wenn vorher an; Video: wie vorher.
    - Fader: „normal“ wird beim Lernen gemerkt; Warnung nahe −∞, Hinweis deutlich unter normal.
    - `ton.py`: Live-Warnung bei Übersteuerung im Stream-Ton.
      „Gepresst“ (Nutzer, 25.12.2026; vermutet: Gain zu hoch, evtl. mit Kompressor im Pult): Spitze − Durchschnitt, 10-s-Median
      unter 7 dB (`Pressung`). An zehn Aufnahmen geprüft: Treffer nur am 29.11., 20.12. und 24.12. (17:12); sonst nie unter 9,6 dB.
      **Die Rauschunterdrückung in OBS war die Ursache für das Scheppern im Stream** (Nutzer,
      21.12.2026). Einen Hinweis darauf im Dock will der Nutzer nicht.
    - Laden-Menü: Abläufe mit gespeicherter Liste (✎) und Listen ohne Datei (`test_listen.py`).
      „Original ohne Änderungen laden“ will der Nutzer nicht.
    - Prüfen in der Kirche: `KIRCHENRECHNER_TODO.md` Abschnitt 5b und 5c.
    - Dock (21.12.2026): Kopf bleibt immer oben, darunter Reiter (Ablauf/Kategorien/Mikros/Laden).
      Freiwilliges Dock „Ablauf-Einstellungen“ (`ablauf?ansicht=einstellungen`, einmal eingetragen,
      `test_docks.py`); ist es sichtbar, rückt der Jetzt-Punkt nach oben. „Punkt überspringen“ nur
      noch Hotkey/Stream Deck. „Kamera wählen“ heißt „Szene wählen“, Entfernen ist ein ×.
      Fix: `mikro_`-Befehle kamen nie beim Dock an (`panel.py`).
    - Handy-Bedienung (`fernbedienung.py`, `test_handy.py`): zweiter Server auf Port 8766 (alle
      Netzwerkkarten) immer an, kein Schalter (Nutzer, 25.12.2026); PIN (4–8 Ziffern) → Cookie, Sperre nach 5
      Fehlversuchen; Beenden und `fern_`-Befehle nur lokal. QR-Codes (Adresse, WLAN) mit `segno`.
      Gespeichert in `fernbedienung.json` (ignoriert, enthält das WLAN-Passwort – nie protokollieren).
      Mobile Daten ohne VPN bewusst nicht gebaut (4-stellige PIN wäre im Internet zu schwach).
    - Stream-Deck-Plugin 1.3 (24.12.2026): SongBeamer-Tasten Folie zurück/weiter, nächstes Lied (`sb_naechstes_lied` →
      `Presenter_NextSong`), H, B (grün = aktiv) per Mailslot über das Plugin – ohne Fensterfokus (AutoHotkey holte SongBeamer
      nicht mehr zuverlässig nach vorne). Nur `paket_bauen.py` gelaufen; mit echtem Stream Deck/Node ungetestet.
    - Stream-Deck-Plugin 1.1: Schalter-Tasten Automatik SongBeamer/Kameras/Mikros mit Zustand
      (grün an, grau aus). Nur im Browser gegen Testdaten geprüft – Laptop hat kein Stream Deck/Node.
    - Video: am Kirchenrechner gebaut (`_video_starten`/`_video_stoppen`, `[ablauf] film_szene`).
      Vom Laptop dazu: Befehle umstellbar (`[songbeamer] video_start/video_stop`), `kein_lied_zeigen`
      mit `video`, Mikros beim Video = feste Mikro-Kategorie „film“ (`mikro_kategorie_namen`).
    - Strophen (`strophen.py`, `test_strophen.py`): Soll-Folge = eigene (✎/⏺ aufgenommen) > Ablauftext
      („1-3“, Refrain des Lieds dazwischen) > SongBeamer. Weiter springt per `Presenter_SetPage`
      (ungetestet). Teilnamen in Dock/Stream Deck. Gespeichert als `folge` am Punkt.
    - Strophenanfänge (Nutzer, 25.12.2026): `sbplan.suche_strophenanfang` („Lobvers: 37,4 Ich sehe dich …“ = Strophe 4 von
      „Ich steh an deiner Krippen hier“) → `vorschlag` am Punkt → Frage „Ist dieses Lied gemeint?“; setzt nie etwas von selbst.
      Rest: lokale KI (`ki.lied_finden`, `Ablauf._ki_lieder_suchen`, 25.12.2026) → Frage „Ist vielleicht dieses Lied gemeint?“,
      nie im Gottesdienst, beim Stream oder bei Aufnahme. Probe mit qwen3:8b: gut bei übersetzten Titeln, rät bei fehlenden Liedern manchmal.
      `lieder_pruefen.py` prüft täglich mit der Lied-Statistik alle alten Abläufe → `lieder_pruefung.txt`.
    - Lernmodus (`lernen.py`, `test_lernen.py`): Regeln aus `ablauf_listen\` (≥ 2 Abläufe von Hand,
      Mehrheit), abgeschaltete in `gelernt.json`. Nur im Reiter Kategorien sichtbar, nicht im Ablauf
      (Nutzerwunsch).
    - Plan scannen (`scan.py`, `test_scan.py`): POST `/ablauf/scan` (Bild) → Windows-OCR mit
      Wortlagen, Schräglage herausgerechnet → Text im Dock prüfen → `ablauf_text_laden`.
    - Plan im OneDrive (`gemeinsam()`, `<Ablauf-Ordner>\Regie-Plugin\`: `Abläufe\*.json`,
      `kategorien.json`, `liederindex.json`), Pfade portabel (`{songs}/…`). Lied-Statistik
      (`liederindex.py`) aus alten .col + docx (gleiches Datum). Fragen nach dem Laden (Lied mit
      Vorschau, Strophen, Headset, Kategorie; `test_plan.py`). Psalmen: Wechsel-Format (`##2`/`##1`)
      bevorzugt. Abendmahl = nur Austeilung, Rest Liturgie (kategorien.json Version 2 zieht um).
    - „Ohne Headset“ (`_ohne_headset`, 24.12.2026): ersetzt Headset durch Kanzel nur beim Standard der Kategorie; am Punkt
      selbst Eingetragenes gilt immer. Die Chips am Punkt zeigen, was wirklich geschaltet wird.
    - Pult-Stand (24.12.2026): `Mischpult.merken`/`mitleser` halten Mikro-Automatik (`letzte`) und Ton-Teil (`werte`) gleich.
      Selbst Gesendetes meldet das Pult nie zurück – nie an `merken` vorbei senden.
    - Assistent `assistent.html` (`/assistent`): dieselben Fragen klassisch, eine pro Seite, mit Zurück
      (`ablauf_frage` mit `zurueck`). Nutzer: die meisten Fragen (v. a. Lieder) beantwortet der Pfarrer
      dort Stück für Stück, ohne Dock drumherum; im Dock nur noch, was offen bleibt.
    - Kameras tauschen (Reiter Kategorien, `ablauf_szenen_tauschen`): zwei Szenen überall tauschen.
    - Nahaufnahme je Kategorie (`nahaufnahme.py`, `test_nahaufnahme.py`): Dock-Fenster (🔍) mit Standbild
      (`/ablauf/kamerabild`), Zoom und verschiebbarem Rahmen → Szene „Nah <Kategorie>“ (Kamera-Quelle mit
      Crop + Bounds Stretch, übrige Elemente unverändert darüber). OBS nur im Hauptfaden
      (`obs_auftrag`/`_auftraege_abarbeiten`). Nutzerwunsch 22.12.2026: Vorschläge/selbst wählen, keine
      Bilderkennung, die selbst schaltet. Mit echtem OBS ungetestet (`KIRCHENRECHNER_TODO.md` 6g).
      Aufräumen (`nah_unbenutzt`, `ablauf_nah_aufraeumen`): löscht nur Szenen aus `nah_szenen` (selbst
      angelegt), die nirgends mehr stehen, auch nicht in gespeicherten Listen.
    - Handy-Ansicht (`HANDY` in `ablauf.html`: Port 8766 oder `?handy=1`): Klasse `nur-pc` blendet
      Vorbereitungs-Knöpfe aus; Reiter Ablauf/Kategorien (Szene, Mikros)/Laden; nur `#inhalt` scrollt (Browserleiste Firefox); Weiter-Leiste `#handy-leiste`
      außerhalb von `#inhalt` (in der klebenden Karte verschwand sie beim Scrollen). Nutzerwunsch 22.12.2026.
    - Live-Bild am Handy (`livebild.py`, `test_livebild.py`, `/ablauf/livebild`): eigener Faden und eigene
      WebSocket-Verbindung (`obs_anbindung.neuer_client`), nur solange abgefragt, 5 s Leerlauf → zu
      (OBS wartet beim Beenden auf offene Verbindungen). Programm-Szene, 480 px. Bildrate je Handy
      (`?fps=`, Auto nach Ladezeit oder fest), OBS rechnet mit dem höchsten Wunsch, max. 15/s.
      Stream hat Vorrang (Nutzer, 22.12.2026): `GetStreamStatus` alle 2 s, Überlastung ≥ 5 % oder neue
      übersprungene Bilder → 30 s nur 1 Bild/s (`X-Live-Gedrosselt`, Hinweis am Bild).
      Vorschau daneben (`?art=vorschau`, halbe Rate, `X-Szene`): Studiomodus → OBS-Vorschau, sonst
      `Ablauf.vorschau_szene()` (leer bei Kameras von Hand). `holen()`: 4 s Abbruch, keine gestapelten
      Abfragen, Neuladen erst wenn die Seite selbst wieder kommt (Firefox-Fehlerseite lädt nicht neu).
      Kameras „von Hand“: am Handy keine Szenen-Auswahl. `#platz` (Jetzt nach oben) nie am Handy.
    - Nach dem Laden eines Ablaufs (`_aus_zeilen`): SongBeamer und Mikros automatisch an (Nutzer, 22.12.2026).
    - Handy-App `app.html` (`/app`, Manifest `app.webmanifest`, `test_mischer.py`; Entwurf 22.12.2026): Teile
      Ablauf (iframe `/ablauf?handy=1&app=1`, `appSichtbar()` stoppt das Live-Bild) | Ton | SongBeamer, Wischen.
      Ton (`mischer.py`, `/ton/status`, `ton_*`): 01V96 V2 über die Werks-CC-Tabelle (`pult_tabelle.py`, Formel
      gegen Handbuch 01V96i S. 157–172 geprüft, passt zu CC 3/35, 68/69 aus der Kirche). Fader 10 bit
      (14 bit links ausgerichtet), Gain/ATT 14 bit mit Vorzeichen in 0,1 dB – angenommen, am Pult prüfen.
      Feinregler ändert nur relativ zum gemeldeten Stand. Parameter-Change-Elementnummern stehen nicht im
      Handbuch („consult your dealer“) → Raum-Busse (1–4) werden gelernt, Kanal = letztes Byte des Kopfs.
      SongBeamer (`sbteil.py`, `/sb/status`, `sb_*`, `sbplan.folien_mit_text`). Prüfliste: TODO 6h.
      Stand abfragen: `Mischer._paaren` lernt Parameter-Change-Köpfe aus gleichzeitigen CC+SysEx (2× gesehen,
      eindeutig), `abgleich` fragt alle Kanäle (3n), `bei_bedarf_abfragen` alle 20 s, solange die App schaut.
      Abhören hat eine eigene Hörlautstärke je Gerät (`hoerDb`, 0–30 dB, Standard +12, mit Begrenzer; Nutzer, 25.12.2026:
      zu leise). Nur in der App, nie am Stream-Pegel drehen.
      OBS-Quellen als Kanal (`obs_ton.py`, eigene Verbindung wie Live-Bild, `obs_quellen` in mischer.json).
      Abhören (`abhoeren.py`, `/ton/abhoeren`, PCM 48 kHz roh, WASAPI-Loopback über `soundcard` vom
      OBS-Monitoring-Gerät `[ton] abhoeren_geraet`; leer = Windows-Eingang der OBS-Tonquelle aus `ton.py` per winmm, ohne Glocken/Filter).
      Handy: Kategorien/Laden als Knöpfe im Kopf (`handy-mehr`). QR-Codes gleich groß, Adresse → `/app`.
      Mikro-Gruppen (`Mikros.gruppen`, `mikro_gruppe_neu/_mitglied/_loeschen`, nur Abkürzung beim Eintragen
      im Dock; „+ Mikro“ trägt die Mitglieder einzeln ein). QR-Beschriftung: „Web-App im Browser“ / „Android-App installieren“.
      Automatik-Schalter (Dock + Handy) als Rechteck-Tasten wie am Stream Deck (Name/Zustand, grün = an).
      Datums-Hinweis: vergangener Ablauf nur der rote Hinweis; künftiger „Start von selbst erst an dem Tag“
      (`begonnen()`, Anfangsszene, Stream-Start nur am Tag des Ablaufs).
      SongBeamer-Folien mit Lied-Hintergrund (`#BackgroundImage` relativ zu `HintergrundBaseDir`, sonst
      `[BackgroundImages] DefaultBackground`; `/sb/hintergrund`, 480 px JPEG, `einstellungen.songbeamer_ordner`).
      Kacheln 16:9 per padding (aspect-ratio ließ das Raster überlappen), eine Schriftgröße je Lied (`folienEinpassen`).
      Vorschau-Kachel: nach Einschalten sofort Szene lesen und Bild rechnen; 204 = es gibt keine (Grund am Handy);
      `vorLauf` verhindert doppelte Abfragen. „meldet nichts“: am PC kurz + ⓘ, am Handy „SongBeamer neu starten“.
      Abfrage ohne Reglerbewegung (Nutzer 22.12.2026: „an allen Reglern drehen macht nie jemand“): Fader 0x1C / ON 0x1A
      bekannt (kryops/01v96-remote, `BEKANNT`); Rest sucht `adressen_suchen` einmal selbst (Adresstabelle eines freien
      Kanals mit ON aus, je Parameter per CC verstellen → geänderte Adresse, alter Wert sofort zurück). Köpfe normiert
      (`_norm`: 1n/Modell-Byte 0D|7F egal). Mit echtem Pult ungetestet: TODO 6h.
      EQ/Pan/ATT-Adressen stehen fest in `BEKANNT` (am Pult abgefragt 22.12.2026, 544/544 Antworten); CC-Werte dafür
      sind anders skaliert und lösen nur Nachfragen aus (`NUR_PC`). Pult-Szenen nur laden (`szene_laden`, Program
      Change, am Pult ungetestet), Gruppen = `Mikros.gruppen`, Ansicht der App automatisch (`app_stand`).
      Szenen nie am Pult speichern: nur Ansichten (Layout, `ton_ansicht_*`) und EQ-Vorlagen
      (`ton_eq_merken/_anwenden/_loeschen`, nur vollständig bekannter EQ), beides in mischer.json.
      EQ-Vorlagen global (Nutzer, 23.12.2026): alle Kanäle, Geräte und Rechner über den gemeinsamen Ordner
      (`<Ablauf-Ordner>\Regie-Plugin\eq_vorlagen.json`, `Mischer.gemeinsam = Ablauf.gemeinsam`, alle 5 s abgeglichen,
      vor jeder Änderung neu gelesen; mischer.json bleibt Kopie). Auf der EQ-Seite aufklappbar, standardmäßig zu.
      EQ-Seite beginnt unter dem roten Hinweis (`--hinweis-h`), sonst schaute dessen Ende rechts heraus.
      Ton-App aufgeräumt (Nutzer, 23.12.2026): Fader-Kappe direkt ziehbar (Antippen daneben wählt nur, springt nie;
      0 dB rastet ein), Feinregler 84 px, Standard ≥ 3 nebeneinander, Blättern seitenweise. Menü in aufklappbaren
      Abschnitten (`tonMenueAuf`); Reihenfolge per Ziehen am Griff ⠿, Seiten als farbige Kästen. OBS-Kanäle: 🎧 Abhören
      direkt am Streifen (keine Detailseite mehr). SongBeamer: Spalten 1–3 wählbar (`sbSpalten`, Taste in der Mitte,
      H/B rechts für den Daumen). Demo (`/app?demo=1`): `regieFetch` merkt alle 15 s die letzten Antworten
      (`demo:*` in localStorage, auch für den Ablauf-iframe) und beantwortet im Demo alles selbst; Befehle ändern nur
      die Kopie. Android: `demoMerken` hebt app/ablauf-Seite auf, `shouldInterceptRequest` liefert sie im Demo ohne Netz,
      Startseite „Demo ansehen“.
      Pegel je Kanal (23.12.2026): `/ton/pegel`, Meter-Anfrage `F0 43 30 3E 0D 21 00 00 00 00 20 F7` (aus kryops), Pult
      schickt ~10 s lang, alle 8 s neu angefragt, nur solange die App abholt; Kanal n = Byte 9+2n, 0–32 (`mischpult`:
      fester Schlüssel „pegel“). Balken neben der Fader-Schiene mit Spitze. AM PULT PRÜFEN (Byte-Lage, Skala).
      EQ-Seite (23.12.2026): Kurve 190 px, ein farbiger Punkt je Band zum Ziehen (↔ F, ↕ G in 0,5 dB), zwei Finger = Q.
      Lied hinzufügen (Nutzer, 23.12.2026): im SongBeamer-Plan der App klein „＋ Lied hinzufügen“ → Suche
      (`/ablauf/lieder`, 2×2-Karten mit Textanfang) → Rückfrage → `sb_hinzufuegen` → `Ablauf.lied_datei` (nur Lieder
      der geladenen Bibliothek) → SongBeamer-Befehl `AddItemIfNotExists`. Die Plan-Datei fassen wir nie an. Umsortieren
      gibt es nicht: SongBeamer hat keinen Fernbefehl dafür. AM ECHTEN SONGBEAMER PRÜFEN (am Laptop zugestellt,
      Ergebnis nicht gesehen: Bildschirm war gesperrt, Autosave.col blieb unverändert).
      SongBeamer schreibt Autosave.col erst später: `SbTeil._dazu` hängt hinzugefügte Lieder selbst hinten an (mit
      Folien, „· neu“), bis sie in der Datei stehen (höchstens 6 h).
      Android-Startseite (23.12.2026): Suche (`RegieApp.suchen`, Java) geht durch alle Adressen der eigenen WLAN-Netze
      (nie Mobilfunk/VPN), ohne Treffer auch durch übliche andere Netze und das der letzten Adresse. Treffer kommen einzeln mit
      Rechnername (`suchTreffer`, `rechner` in `/app/apk-version`), dazu `suchFortschritt`/`suchEnde`; genau einer → verbinden,
      mehrere → Auswahl. Gemerkte Adresse antwortet nicht → sofort suchen. „Verbinden“ prüft erst (`pruefen` →
      `pruefErgebnis`: ok/zeit/zu/anderes) und sagt, woran es liegt. Falle: `loadUrl` mit nur anderem `#…` lädt die
      Startseite nicht neu – deshalb `verbinde()` direkt zur App.
      „SongBeamer starten“ (23.12.2026, wie „OBS starten“, auch vom Handy): `SongBeamer.laeuft()` = SongBeamers
      Befehls-Mailslot existiert („verbunden“ heißt nur: unser Mailslot steht); `sb_starten` →
      `songbeamer_starten.jetzt_starten()` (Netzwerk-Knopf vorher an, ohne Warten).
      SongBeamer-Plan per Fernbefehl ersetzen geht NICHT (getestet 23.12.2026): `LoadItem` mit einer .col meldet
      SongBeamer als „geladen … (sonstiges)“, tut aber nichts (kein Dialog, Plan unverändert); `ReloadIfFilename`
      ebenso. Löschen/Umsortieren im Plan daher nicht gebaut. `SongBeamer.exe plan.col` (getestet 23.12.2026):
      bei geschlossenem SongBeamer wird die .col der Plan (ohne Rückfrage); läuft SongBeamer schon, endet der zweite
      Aufruf sofort und die .col landet als EIN Eintrag unten im Plan. Beim Beenden schreibt SongBeamer Autosave.col
      ohne Rückfrage neu.
      Tagesplan (Nutzer, 23.12.2026): `Ablauf.tagesplan()` → gleichnamige .col zum geladenen Ablauf von heute (auch
      neben der .docx im OneDrive), sonst .col mit heutigem Datum im Namen; gesucht wie die Lied-Statistik
      (`_plan_ordner` + `liederindex.plan_dateien`: OneDrive-Ablauf-Ordner mit Unterordnern, SongBeamer-Ordner); hat SongBeamers Plan schon die Mehrheit ihrer Lieder,
      bleibt er. Nichts wird erzeugt. `/ablauf/tagesplan` (nur am Rechner); Autostart (`songbeamer_starten.py`) und
      „SongBeamer starten“ geben die .col als Argument, vorher Sicherung `Autosave.col.vor-tagesplan`
      (`[songbeamer] tagesplan = false` schaltet ab). Löschen per SongBeamer-Neustart will der Nutzer nicht. `test_tagesplan.py`.
      Liedsuche (`Ablauf.lieder_suche`, `test_suche.py`, Nutzer 23.12.2026): ganzes Titelwort > Wortanfang > Teilwort >
      Ordner > nur im Liedtext; Nummern exakt; Lied-Statistik (Anzahl, zuletzt) hebt; gleiche Datei im gleichen Ordner
      nur einmal; ohne Treffer ähnliche Wörter (Tippfehler, `aehnlich`). App zeigt „12× gesungen“.
      Bild/PowerPoint in der App (Nutzer, 23.12.2026): „＋ Bild / PowerPoint“ → `/ablauf/medien` (wie Bildauswahl im
      Dock, Plugin-Ordner ausgenommen), Bilder mit Vorschau `/ablauf/medienbild`; „Jetzt zeigen“ = `LoadItem`,
      „Hinten an den Plan“ = `AddItemIfNotExists` (`sb_medium`, Pfad nur über `Ablauf.medien_datei`).
      Plan-Einträge mit SongBeamers Kurzschreibweisen werden aufgelöst (`sbplan.datei_aufloesen`): `backgrounds://`
      (HintergrundBaseDir), `bgvideos://` (VideoBaseDir), `file://` – vorher galten solche Bilder als fehlend und waren
      in der App nicht antippbar. Mediensuche schließt Video- und Hintergrund-Ordner ein.
      Läuft in SongBeamer ein Bild/PowerPoint/Video (`medium` in `/sb/status`, auch wenn es noch nicht in Autosave.col
      steht – dann über den gemeldeten Pfad, `zustand()["pfad"]`): Bild groß (`/sb/hintergrund`, 1280 px); PowerPoint als
      Folien-Kacheln zum Antippen (`Presenter_SetPage`, wie Lieder; Nutzer 23.12.2026: keine Zurück/Weiter-Knöpfe) aus
      SongBeamers eigenen Vorschaubildern `%LOCALAPPDATA%\SongBeamer\Thumbnails\…\Index.cfg` (`FileName`) +
      `Page BxH n.png` (`sbplan.folien_vorschau`, `/sb/folie?n=`) – gibt es erst, wenn SongBeamer die Datei einmal
      geöffnet hat, bis dahin Zurück/Weiter; Video mit Abspielen/Stopp (`sb_video_start/_stop`, `Presenter_VideoPlay`
      startet das Video auch ohne gestartete Präsentation, getestet 23.12.2026).
      **MP4 spielt SongBeamer am Laptop nicht** (Dauer 0 s: Video über DirectShow, Windows hat dafür keinen MP4-Leser);
      AVI (MJPEG) und WMV gehen. Test-Dateien am Laptop: `Dokumente\SongBeamer\Test-PowerPoint.pptx`,
      `…\Videos\Test-Video.avi` (spielt), `…\Videos\Test-Video.mp4` (spielt nicht) – 23.12.2026.
      Audio (Nutzer, 23.12.2026): `ENDUNGEN["audio"]` (mp3, wav, wma, m4a, ogg, flac, aac; mid/midi nur im SongBeamer-Plan) ist Medium wie Video
      (Suche, `sb_medium`, Abspielen/Stopp in der App). **SongBeamer hat für seinen Audio-Reiter keinen Fernbefehl**
      (24.12.2026: alle `SBAction_*` in SongBeamer.exe durchsucht; `Presenter_VideoPlay` springt auf den Video-Reiter, MP3 bleibt
      bei 0:00). Deshalb spielt das Plugin Audio selbst (`tonspieler.py`, Windows-MCI `type mpegvideo`, eigener Faden, nichts
      zu installieren; Standard-Wiedergabegerät): `sb_video_start/_stop` bei Medium-Typ audio, `sb_ton_stop`; `/sb/status`
      → `ton` (Position/Dauer, `pfad_gleich`). Läuft weiter, wenn SongBeamer wechselt – dann oben im SongBeamer-Teil eine
      kleine Leiste mit ■. Mini-Hinweis in der App: „Spielt über den PC – SongBeamer zeigt dabei nichts an“ (Nutzer ok).
      Ton im Ablauf (Nutzer, 24.12.2026): Audio-Medium am Punkt wird nicht in SongBeamer geöffnet; Weiter spielt es über
      `Ablauf.ton_quelle` (= `SbTeil.tonspieler`, derselbe Spieler wie in der App), nächstes Weiter stoppt (`ton_stop`),
      Punktwechsel stoppt; solange es läuft, Mikros wie beim Video (Kategorie „film“). Ablauf am Handy: „📱 Vom Handy …“
      im Medien-Kasten (statt Windows-Dialog) → `/ablauf/medium_hochladen` → `ablauf_medium_setzen`.
      PowerPoint im Ablauf Folie für Folie (Nutzer, 24.12.2026): SongBeamer meldet bei PowerPoint KEINE Seiten (Weiter ging
      nach Folie 1 auf Schwarz). Jetzt zählt `Ablauf._pp_anzahl` die Folien (SongBeamers Vorschaubilder, sonst `ppt/slides/*.xml`
      in der .pptx ohne `show="0"`), Weiter springt per `Presenter_SetPage n` (Folie 1 beim Zeigen), nach der letzten Schwarz.
      `SongBeamer.senden` merkt `Presenter_SetPage` als aktuelle Seite (auch aus der App). Mit echtem SongBeamer: SetPage 1 aus
      „geladen, noch nicht gezeigt“ ungeprüft.
      Zeit bei Video/Ton (24.12.2026): Ton aus MCI; Video = Zeit seit unserem `video_start` (`SongBeamer.video_seit`, SongBeamer
      meldet keine Position) + Länge per MCI (`Tonspieler.laenge_s`, MP4 am Laptop unlesbar → nur Laufzeit). App: Zeit + Balken
      (`sb.video`, `sb.ton`), Ablauf: `medium.zeit`.
      Vorschau (OBS und Handy, `Ablauf.vorschau_szene`; Nutzer, 25.12.2026) folgt bei Videos dem Weiter-Knopf: vor dem Start
      „Film“, während des Videos die Kamera dieses Punkts (Stopp bleibt am Punkt), danach die des nächsten Punkts.
      Ebenso die gestrichelten Kanäle im Ton-Teil (`naechste_mikros`, auch bei Audio; nur Anzeige).
      Liedpunkt im Ablauf (Nutzer, 24.12.2026): „＋♪“ zeigt nur Lieder (SongBeamer-Plan, Vorschläge mit Statistik
      `/ablauf/liedwahl?i=`, Suche) und Musik – keine Bilder/Videos. Wahl → `ablauf_lied_setzen` (`lied_hand`: geht vor der
      Plan-Zuordnung, Prüfung sucht genau diese Datei im Plan), auf Wunsch `sb_hinzufuegen` (Häkchen, Standard an).
      Bei anderen Punkten: Lieder aus der Suche = neuer Liedpunkt danach (`ablauf_einfuegen`).
      Ton-Teil „Nur Godi“ (Nutzer, 24.12.2026): Schalter oben im Menü ☰ (je Gerät, `tonNurGodi`; 25.12.2026): nur OBS, Gruppen mit
      relevanten Mitgliedern, dann relevante Mikros nach Kanalnummer. Relevant = An-Listen aller Punkte (mit „ohne Headset“,
      Film-Mikros wenn Video/Ton am Punkt; `Ablauf.relevante_mikros`, `/ton/status` → `relevant`, null = kein Ablauf).
      Dazu alles, was von 10 min vor Beginn bis zum letzten Punkt an war, auch ohne Plan (Nutzer, 25.12.2026: `Ablauf.waren_an`,
      im Stand und in der Liste gespeichert; Quelle `Mikros.ist` und `Mischer.kanaele_an`). OBS steht vor „🔊 Speaker“.
      Farbig hinterlegt (`.streifen.jetzt`): was der laufende Punkt an haben will (`jetzt` = `Mikros.soll()`, nach H auch
      die des nächsten Punkts). Gruppe „Kanäle ›“ (24.12.2026): zeigt Gruppe + ihre Kanäle (`gruppeOffen`), „‹ Alle“ zurück; bearbeiten über ☰. Gestrichelt (`.streifen.naechste`, `naechste` = `Mikros.naechste_an()` ohne `jetzt`): kommt als Nächstes.
      „Nach dem Punkt anlassen“ je Mikro (`bleibt` in mischpult.json, Vorgabe nur für Namen mit „Headset“; Nutzer, 25.12.2026):
      geht nach dem Punkt nicht aus; ein Punkt/Video mit dem Mikro in der Aus-Liste schaltet es trotzdem aus, von Hand aus
      bleibt aus. Einstellen: Reiter Mikros → Details, App auf der EQ-Seite des Mikros.
      Summen-Fader (Nutzer, 25.12.2026): Streifen „🔊 Speaker“ (Nutzer: nicht „Raum“, das ist die Mikro-Gruppe) = Bus 1–4 zusammen (gleicher Betrag, Abstand bleibt), immer auch bei
      „Nur Godi“, ohne ON-Taste (Nutzer: „On/Off sollte gar nicht existieren“). „Bus/Aux ›“ zeigt Bus 1–8 und Aux 1–8 einzeln.
      `Mischer.summen` / `summe_setzen` / `summen_abfragen` (alle 20 s, nur wenn die App schaut), `/ton/status` → `summen`,
      Befehl `ton_summe`. Adressen aus kryops/01v96-remote (Bus-Fader 0x2B, Aux-Fader 0x39) – AM PULT PRÜFEN.
      Fehlendes Lied (Nutzer, 25.12.2026): unter „fehlt im SongBeamer-Ablaufplan“ die freien Lieder des offenen Plans zum
      Antippen (`pruefung.frei`), nur wenn der Plan zum Gottesdienst gehört (andere Lieder passen oder Ablauf von heute,
      nie bei vergangenem Ablauf/anderem Plan). Programmfenster „Vorbereiten“: unter dem Laden die Kategorien ohne Stichworte, mit Szene (auch bei Kameras von Hand), 🔍 Nahaufnahme, Mikros
      (`/ablauf?teil=laden&mit=kategorien`), darunter die Mikro-Gruppen (`gruppenBereich`).
      Namen für einen Gottesdienst (Nutzer, 25.12.2026): `Ablauf.kanal_namen` (Mikro → Name, z. B. Kanal1 → „Carla Gesang“), mit
      der Liste des Ablaufs gespeichert, neuer Ablauf = leer; Befehl `ablauf_kanal_name`, `/ton/status` → `namen`. Nur Anzeige
      (Ton-Streifen mit festem Namen klein darunter, Mikro-Chips über `mikroKurz`); geschaltet wird über den festen Namen.
      Setzen: Ton-App Kanalnamen antippen, Dock Reiter Mikros Spalte „Alias für heute“. Seit 25.12.2026
      (Nutzer: neben dem Namen) auch am Mikro-Chip ✎ in Ablauf und Kategorien (`mk_alias`), im Ton-Menü ☰ („Alias für heute“) und im Titel der EQ-Seite. Feste Namen am Pult selbst: TODO.
      Mikros bei H (Nutzer, 24.12.2026): Lied mit H beendet → `Mikros.punkt(vorab=True)`: An-Mikros des nächsten Punkts schon an.
      Nächste Folie laut Ablauf (Nutzer, 24.12.2026): `Ablauf.naechste_sb_seite()` → `/sb/status` `naechste` → Kachel mit
      gestricheltem, blassem Rand (`.folie.naechste`), z. B. der Refrain, der im Lied nur einmal steht.
      Medien vom Handy (Nutzer, 23.12.2026): „📱 Vom Handy hinzufügen …“ in der Mediensuche → POST
      `/ablauf/medium_hochladen?name=` (stückweise auf die Platte, bis 4 GB, `.teil` → umbenennen, nie überschreiben)
      → `<Ablauf-Ordner>\Medien vom Handy\` (Kirche: OneDrive) → wie aus der Suche zeigen/anhängen. Android-Hülle:
      `onShowFileChooser`/`onActivityResult` (sonst tut `<input type=file>` in der WebView nichts). Handy-Videos sind
      meist MP4 – siehe oben, SongBeamer am Laptop spielt MP4 nicht.
      Mikros in der App (Nutzer, 23.12.2026): an Punkt und „Jetzt“ die Mikro-Chips (`handyMikros`), nur wenn die
      Mikro-Steuerung auf automatisch steht.
      Ablauf am Handy kompakter (Nutzer, 24.12.2026): Mikro-Chips flach, „Kanal3“ → „3“ (`mikroKurz`, eigene Namen bleiben),
      ganze Gruppe = ein Chip 👥 (× entfernt alle), „＋🎤“ statt „+ Mikro“, „＋🖼“ statt „+ Bild/PP/V“. Lied-Name in der
      SongBeamer-Zeile nur, wenn er nicht schon im Titel steht; Präfix „SongBeamer:“ weg, „(eigene Folge)“ bleibt.
      Symbol unten rechts (`symbolleiste.py`, ctypes, Nutzer 23.12.2026): Zustand, Regie im Browser, Protokoll,
      Beenden mit Rückfrage. Eigener Prozessname: `regie_exe.py` kopiert den venv-Starter nach
      `.venv\Scripts\Regie-Plugin.exe` (Versionsangaben + `regie.ico` aus `symbol_bauen.py`); Autostart und OBS-Skript
      nehmen ihn, wenn vorhanden. Von Claude gestartete Plugins hängen im Job des Befehlsfensters und sterben mit ihm
      (23.12.2026 passiert) → über `Invoke-CimMethod Win32_Process Create` starten.
      Spaltenbreiten (Tablet/Browser, geteilt): Griff an der linken Kante jedes Teils, Gewichte `appGewichte`
      (localStorage + Stand), Doppeltippen = gleich breit.
      Ablauf-Kopf (23.12.2026): alle drei Schalter „automatisch/von Hand“; was fehlt, steht einheitlich darunter
      („OBS/SongBeamer/Pult nicht verbunden“, `verbindungZeile`). Ton: Knopf „EQ ›“ statt „EQ · Details ›“.
      Raum und PC (Nutzer, 23.12.2026): „Raum(alle)“ gibt es nicht mehr, dafür Raum 1–3 (Kanal 27, 28, 29) einzeln und
      die Gruppe „Raum“. Vorher schaltete die Automatik nur Kanal 27; 29 steht am Pult für sich. „PC“ (25-26) ist ein
      festes Stereopaar: `Mischer._nr` bedient so ein Paar (ungerade + nächster) über den ersten Kanal. Beide stehen in der
      App standardmäßig vorne (`VORNE`). Fenster ab 1000 px: mehr Kanäle nebeneinander (`tonBreiteBreit`, Auto = alle, die
      passen). EQ-Seite: 🔊 legt den großen Dreher auf den Fader, nochmal = zurück zum EQ.
      Instrumentalstücke (Text „instrumental“ oder Kategorie Instrumental) bekommen nie ein Lied (`_ohne_lied`, `_titel_von`,
      `_sb_von`; Nutzer, 23.12.2026), außer von Hand gewählt. Weiter-Knopf: „zu Ende“ (`_lied_fertig`) und H
      (`_abgeblendet`) gelten nicht mehr, sobald wieder eine frühere bzw. irgendeine Folie kommt; steht das Lied vom Proben auf
      der letzten Folie, beginnt es von vorne (`lied_vorne`). Bedienfeld lauscht auch auf ::1 (OBS-Dock nutzt „localhost“).
      Protokoll: „BEDIENUNG (PC|Handy): …“.
      **Programmfenster „Regie“** (Nutzer, 23.12.2026): `programm.py` (pywebview 6/WebView2, `.venv\Scripts\Regie.exe`, Desktop
      `Regie.lnk`) zeigt `/programm` (`programm.html`, nur am Rechner). Eigener Prozess: Schließen beendet nur das Fenster; läuft das
      Plugin nicht, startet das Fenster es; nur ein Fenster (Mutex). Bereiche Live (`/app`), Vorbereiten (`/ablauf?teil=ablauf|laden`,
      `/assistent`), Einstellungen (`/ablauf?teil=kategorien|mikros|handy`, `/`, eigene Formulare). `programm.html` legt den
      eingebetteten Seiten nur Farben darüber; Funktionen dort ändern, nicht doppelt bauen. `einstellungen_schreiben.py` (`FELDER`)
      ändert einzelne Werte in `einstellungen.lokal.toml` und sofort im Plugin (`prog_setzen`). Beim eigenständigen Start geht das
      Fenster mit auf (`[programm] mit_start`). Fensterlage/Protokoll: `programm_daten/`. Test: `test_programm.py`.
      Zweiter Rechner (Nutzer, 23.12.2026): Ein eigenes Plugin startet das Fenster nur am Regie-Rechner (Autostart
      `Regie-Plugin.lnk` da) oder beim allerersten Start, wenn im Netz keins antwortet. Sonst sucht es (`programm.suchen`, alle
      Adressen der eigenen /24-Netze auf 8766 → `/app/apk-version`, ca. 4 s) und zeigt `<adresse>/app` (PIN wie am Handy;
      Handy-Bedienung am Regie-Rechner muss an sein). Gemerkt als `plugin` in `programm_daten/fenster.json`; antwortet es
      nicht mehr: „Erneut suchen“ oder leise „Stattdessen hier ein eigenes Plugin starten“, nie von selbst.
      Pegel der OBS-Regler: `ObsTon.pegel` über `InputVolumeMeters` (eigene Verbindung, nur solange `/ton/pegel` abgefragt
      wird), nach Lautstärke und stumm, Skala −60…0 dB wie der Regler.
      Autostart am Kirchenrechner eingerichtet (23.12.2026); `--mit-obs` gilt nicht, wenn er da ist (`autostart_eingerichtet`).
      Android-App `android/` (WebView-Hülle ohne AndroidX, `RegieApp`-Brücke: version/adresse/verbinde/pruefen/suchen/
      adresseAendern), gebaut von GitHub Actions nach `apk/Regie.apk` + `apk/version.json` (Commit vom Bot →
      vor dem nächsten Push `git pull`). Schlüssel nur als GitHub-Secrets (`ANDROID_SCHLUESSEL`
      base64, `ANDROID_PASSWORT`), Sicherung am Laptop `Dokumente/SongBeamer/Regie-Android-Schluessel` – nie ins
      Repo, nie wechseln (sonst installiert sich kein Update). Plugin: `/app.apk`, `/app/apk-version` ohne Anmeldung.
    - Fragen im Dock als Pop-up nur beim ersten Laden eines Ablaufs auf diesem Rechner (`schon_geladen`
      im Stand) und vor dem Gottesdienst. Kamera-Fragen (`ort: "kirche"`, nicht im Assistenten):
      Kameramann ja → Automatik aus; nein → Totale/Nah/Nah-Kategorien → `standard_kameras`
      (`kamera_aufteilung`). Programmtexte duzen (Nutzer, 22.12.2026).
    - Starter für den Pfarrer (`starter.py`, `starter_bauen.py` → `dist\Starter.exe`, `test_starter.py`):
      eigene Ablauf-Instanz ohne OBS (Port 8770+), findet den Ablauf-Ordner über `Regie-Plugin` im
      eigenen Pfad, öffnet `/assistent?starter=1`. Am Ende Übersicht mit „＋“ (Liedsuche `/ablauf/lieder`,
      Medien), `.col` neben die Ablauf-Datei (`col_text`, Überschrift-Zeilen ohne Datei – in SongBeamer
      noch ungeprüft, `KIRCHENRECHNER_TODO.md` 6e), „Ordner öffnen“. SongBeamer öffnet der Pfarrer selbst.
  - **Eigenständiger Betrieb (Nutzer, 23.12.2026):** `autostart_einrichten.ps1` legt `Regie-Plugin.lnk` in den
    Autostart (pythonw liedfilter.py ohne `--mit-obs`) und „Regie im Browser“ (`http://127.0.0.1:8765/app`) auf den
    Desktop. Das Plugin wartet still, solange OBS nicht läuft (`obs_laeuft`), verbindet sich dann, trägt nach dem Ende
    von OBS die Docks ein und läuft weiter. Das OBS-Skript darf bleiben: zweites Plugin endet sofort (Port belegt), sein
    „beenden“ trägt `"von": "obs"` und wird im eigenständigen Betrieb ignoriert. „OBS starten“ (`obs_starten`, auch
    vom Handy) im Hinweis „OBS läuft nicht“. Autostart nur am Kirchenrechner einrichten (über `run_in_terminal`).
  - **Aufgeräumt (Nutzer, 25.12.2026), Verhalten unverändert:** je eine Stelle für den .sng-Zeichensatz
    (`sng._dekodieren`), die Dateiarten (`sbplan.ENDUNGEN`; `songbeamer`, `ablauf.MEDIEN_ENDUNGEN` ohne MIDI,
    `sbteil.BILD_ENDUNGEN` ohne TIFF/HEIC leiten sich davon ab), SongBeamer.ini (`sbplan.ini_wert`/`ini_ordner`;
    `einstellungen.songbeamer_*` und `einrichten.py` rufen sie auf), Vorschau-JPEG und losgelöstes Starten
    (`hilfen.py`). Einmal-Werkzeuge für die Liedbibliothek (Marker, Rechtschreibung, Duplikate, Bäume, Schrift,
    Umbruch, Überschriften, MIDI lauschen) samt Tests in `werkzeuge\`; sie lesen und schreiben weiter im
    Plugin-Ordner (`HIER` = eine Ebene höher). Neue gemeinsame Hilfen dorthin, nicht kopieren.
  - **Fehlersuche wie ein Techniker (25.12.2026, `test_techniker.py`), behoben:** Neuladen mitten im Gottesdienst
    zeigt nie mehr die Anfangsszene (`_anfang_fuer` wird bei jedem Punktwechsel gesetzt und im Stand gespeichert;
    Video-/Lied-Zustand wird beim Neuladen vergessen). Pult getrennt → `Mischpult.schliessen` leert `letzte` (unbekannt
    = Automatik schaltet sicher). Medium an den laufenden Punkt: nur vorbereiten, wenn dort noch kein Lied begonnen hat
    (`_medium_nachtraeglich`). Löschen/Verschieben/Einfügen rechnet alles Index-Bezogene um (`_indizes_umrechnen`:
    aktuell, `_begonnen_bei`, `_soll_fuer`, `_aufnahme`). Dock schickt zu jedem `index` den `punkt_text` mit; passt er
    nicht mehr (Handy mit alter Liste), lehnt das Plugin ab. Über Mitternacht gilt der Tag des Ablaufs noch
    `GOTTESDIENST_DAUER_H` (6 h) nach der Startzeit als heute (`_heute`). `mischer.json` über `.tmp` geschrieben,
    unlesbare Datei → `.kaputt-<Zeit>`. Entscheidungen des Nutzers: Schluss-Szene und Stream-Ende auch bei Kameras von
    Hand (Kameramann); Headset mit „anlassen“ geht nach dem letzten Punkt aus (`Mikros.punkt(ende=True)`);
    SongBeamer beendet → `SongBeamer.zustand` vergisst Datei/Seite (Weiter lädt das Lied neu statt zu blättern).
  - Fehlt ein Lied im SongBeamer-Plan, öffnet der Ablauf nichts (kein Raten über den Titel).
    Raten nur, wenn es gar keinen SongBeamer-Plan gibt.
- **Rückkopplung beim Video** (Nutzer, 25.12.2026): Ursache war „Direct Monitor“ an der Focusrite. Dann läuft der Ton
  Pult → Focusrite → Kanal PC → Pult im Kreis, hörbar nur, wenn PC offen ist. Direct Monitor muss aus sein. Die
  Raum-Mikros gehen nur in den Stream.
- `test_offline.py` erwartet `..\Hintergrund`. Hier liegt der Ordner unter
  `Dokumente\SongBeamer\Hintergrund`. Ergebnis mit 20 Liedern: 0 fälschlich ein, 6 von 194
  fälschlich aus, davon 5 auf `Hintergrund_Songbeamer2024.jpg`.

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

## Bekannte Baustellen
- Teilweise kaputte `.sng`-Dateien (UTF-16-Salat):
  - Auf dem Laptop waren das PJ-564, PJ-569 und PJ-648, dazu `Ewigkeit-Streaming_PC.sng` (binär).
  - Auf dem Kirchenrechner können andere dazukommen.
- `KIRCHENRECHNER_TODO.md` enthält außerdem:
  - **OneDrive „Evangelische K…“** synchronisiert nicht mehr; Schritte stehen in Abschnitt 2.
    `einrichten.py` schaut in Schritt 9 nur nach.
  - **Ablaufplan-Dock** (Abschnitt 3): den Nutzer daran erinnern, aber nicht ungefragt bauen.
