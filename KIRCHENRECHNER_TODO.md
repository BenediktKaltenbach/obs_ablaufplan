# Offene Punkte für den Kirchenrechner

Stand: 19.12.2026. Diese Liste reist mit dem Liedfilter-Paket mit.

## 1. Liedfilter einrichten und prüfen
- Paket auspacken, am besten nach `Dokumente\SongBeamer\` (neben `Songs`). Nicht in einen OneDrive-Ordner.
- `einrichten.cmd` doppelklicken. Der Assistent prüft der Reihe nach:
  Python und Pakete, Liedordner, deutsche OCR, Whitelist, OBS-WebSocket und Liedtext-Quelle,
  Erkennungstest, OBS-Skript, Probebetrieb, OneDrive.
- Ergebnis: `einrichtung_bericht.txt`.
- Mit Claude: Im Ordner `liedfilter` eine Claude-Code-Sitzung öffnen. `CLAUDE.md` enthält dort den ganzen Kontext.

## 2. OneDrive „Evangelische K…“ (Konto der Kirche, nicht das private mit 65 GB)
**Stand 21.12.2026: funktioniert laut Nutzer wieder.** Nur noch kurz prüfen, ob die Abläufe
(`Abläufe als doxc`) und der SongBeamer-Ordner aktuell sind. Die Schritte unten nur, falls es
wieder hakt.

Früher berichtet: Es synchronisierte nicht mehr, und unten rechts in der Taskleiste war kein OneDrive-Symbol zu sehen.

Nicht gleich alles neu machen, sondern der Reihe nach:
1. **Prüfen, ob OneDrive überhaupt läuft.** Fehlt das Wolken-Symbol, auch unter dem Pfeil „^“, ist OneDrive meist nur beendet. Dann im Startmenü „OneDrive“ starten. Danach Symbol → Zahnrad → Konto: ist das Kirchenkonto noch verbunden?
2. **Vor jedem Zurücksetzen sichern.** Vorher den Ordner `C:\Users\<Name>\OneDrive - Evangelische …` kopieren. Dateien, die nur lokal geändert und nie hochgeladen wurden, gehen sonst verloren.
3. **Zurücksetzen**, wenn es weiter hängt: Win+R → `%localappdata%\Microsoft\OneDrive\onedrive.exe /reset` und danach OneDrive wieder starten. Dabei bleiben die Dateien erhalten, nur die Synchronisation beginnt neu.
4. **Erst als letzter Schritt neu verbinden:** Konto trennen („Verknüpfung dieses PCs aufheben“), mit dem Kirchenkonto neu anmelden und denselben Ordner wählen. Möglicherweise braucht man dafür das Passwort oder die Freigabe vom Admin der Kirchen-Microsoft-365.
5. **Danach:** Den Ordner für den Gottesdienst-Ablauf (siehe 3) auf „Immer auf diesem Gerät behalten“ stellen, damit er auch ohne Internet da ist.

## 3. Ablauf-Dock (gebaut am 19.12.2026, noch nicht im Gottesdienst erprobt)
Gebaut: `ablauf.py`, `ablauf.html`, Hotkeys „Ablauf: Weiter/Zurück“ in `liedfilter_obs.lua`,
Test `test_ablauf.py`, Beispiel in `ablaeufe\`. Bedienung steht in `ANLEITUNG.md`.
- Ein Punkt pro Zeile, die erste Zeile ist die Überschrift mit Datum und Uhrzeit.
- Kategorie je Punkt nach Stichworten, Kamera je Punkt (geht sofort live), Standardkamera je Kategorie.
- Weiter/Zurück im Dock und als systemweiter OBS-Hotkey (Stream Deck). Abhaken schaltet nur beim
  laufenden Punkt weiter.
- Automatik: Ein erkanntes Lied aus dem Ablauf schaltet dorthin, aber nur am Tag des Ablaufs
  und ab der Startzeit.
- Die Startzeit geht in den Text der Szene „Anfang“.

Noch offen (Wünsche des Nutzers vom 19.12.2026):
- **Echter Ablauf:** Bisher gibt es nur ein Mockup. Mit der ersten echten docx prüfen, ob
  Überschrift, Zeilen und Stichworte passen. Ein „lokales KI“-Modell ist erst nötig, wenn die
  Stichworte nicht reichen.
- ~~Ordner im Dock wählen~~: gebaut. „📁 Ordner wählen …“ öffnet einen Windows-Dialog (tkinter),
  der Ordner wird in `ablauf_stand.json` gespeichert und geht vor `[ablauf] ordner`.
- **Anhänge nach dem eigentlichen Ablauf,** z. B. angehängte Fürbitten-Texte: Sie sollen nicht
  als Ablaufpunkte erscheinen. Mögliche Wege, mit der echten Datei entscheiden:
  - ab einer Trennzeile oder zweiten Überschrift abschneiden
  - Absätze ab einer bestimmten Länge als Text des vorherigen Punkts behandeln
  - die angehängten Zeilen im Dock einklappen
- **Liste der offenen Punkte** auch ins Dock bringen. Gemeint ist laut Nutzer „später können
  wir auch auf die Liste der offenen Punkte noch machen“, Genaueres klären.

## 3b. Nutzer daran erinnern (Wunsch vom 19.12.2026)
- **Bilder/PowerPoint als Unterschritt eines Ablaufpunkts:** Ein Bild kommt oft nicht am Anfang
  eines Punkts, sondern erst nach einer Anmoderation. Das soll im Ablauf als Unterschritt
  sichtbar sein, so dass klar ist: der nächste Cue-Druck zeigt das Bild.
- **Nach Liedende gleich das nächste Lied in SongBeamer vorbereiten**, damit man dort schon
  sieht, was kommt. Getestet: `Presenter_NextSong` lädt das nächste Element des
  SongBeamer-Ablaufplans und meldet Folie 1. Offen ist, ob der Beamer dabei schwarz bleibt.
  Wenn nicht, ist es so nicht brauchbar.
- **Stream-Deck-Beschriftung:** Der Liedfilter schreibt `cue_taste.txt` (kurz, höchstens
  3 Zeilen) und `cue.txt` (lang). Darin steht, was der nächste Cue-Druck tut. Noch offen: ein
  Stream-Deck-Plugin, das den Text einer Datei auf eine Taste legt, aussuchen und einrichten.
- **Ollama (19.12.2026):** `ki.py` ist mit llama3.1:8b getestet: 75 s für 25 Zeilen, Kategorien
  plausibel, angehängte Fürbitten richtig als Anhang erkannt. Noch nicht ans Laden eines Ablaufs
  angeschlossen.
- **Nutzer erinnern: Qwen3 8B löschen?** Am 19.12.2026 heruntergeladen (5,2 GB) und im Test
  schlechter als llama3.1:8b. Es ist langsamer und hat „Tochter Zion“ als Anhang markiert.
  Löschen geht mit `ollama rm qwen3:8b`, aber nur nach seinem Ja.
- Nächste Folie auch in OBS anzeigen? Der Nutzer meint, eher nicht: Dafür lieber SongBeamers
  eigene Vorschau groß daneben.

## 4. SongBeamer direkt ansteuern
**Gebaut (19.12.2026):** `songbeamer.py`. Der Liedfilter liest die Meldungen über den
Mailslot `SongBeamer\RemoteSender` mit und schickt Befehle an den Mailslot
`SongBeamer\Messages`. Es braucht dafür keine Einstellung in SongBeamer und kein Netzwerk.
Getestet mit 5.09e: Ankommen LoadItem (mit Dateipfad), SetPage, Black.
Ausprobiert: NextPage, Black und NextSong.
Damit gebaut:
- Bilder und Präsentationen werden gezeigt, solange die Texterkennung darin kein geschütztes
  Lied findet: `[songbeamer] kein_lied_zeigen`.
- Cue-Knopf und Hotkey „Ablauf: Cue“.

Ältere Notizen dazu:
Recherche 19.12.2026, nur Forum, nicht selbst geprüft:
- Quellen:
  - https://forum.songbeamer.de/viewtopic.php?t=4132
  - https://forum.songbeamer.de/viewtopic.php?t=2854
  - Das Wiki „Fernsteuerung“ war wegen eines Zertifikatfehlers nicht lesbar.
- `SongBeamer.ini` hier hat `[Remote] Port=19150`. Auf 19150 lauscht zurzeit nichts.
- „SongBeamer Remote“ wird laut Forum über das Netzwerk-Symbol eingeschaltet. Man soll es unter
  Extras → Anpassen → Befehle → Beta in die Werkzeugleiste holen können.
- SongBeamer sendet dann XML an Port 19150/19151:
  - `SBAction_LoadItem` (Param1 = Dateiname des geladenen Eintrags)
  - `SBAction_Presenter_SetPage` (Param1 = Folie)
  - `SBAction_Presenter_Black`
- Ein Befehl „nächste Folie“ ist nicht belegt, nur SetPage mit Nummer. Neuere Versionen sollen
  laut Entwickler (2022) OSC können.
- Tastatur, laut Hilfe 5.09: ↑/↓ Folie, ←/→ Ablaufplan-Eintrag, 1–9 Foliennummer. Das wirkt nur,
  wenn SongBeamer im Vordergrund ist.
- Nächster Schritt: Netzwerk-Symbol einschalten und auf 19150 mitlesen, was beim Klicken ankommt.
- **Folien weiterschalten aus OBS / Stream Deck:** Welche Fernsteuerung bietet SongBeamer 5.09e?
  Zum Beispiel Netzwerk-Fernbedienung, Kommandozeile oder Plugin für das Stream Deck. Dann
  könnte „Weiter“ auch die Liedfolie schalten.
- **Bilder und PowerPoint vom Liedfilter ausnehmen** (niedrige Priorität): Ein Bild aus
  SongBeamer wird zurzeit ausgeblendet, weil es kein bekanntes Lied ist. Allein per
  Texterkennung ist das schwer zu unterscheiden. Mit direktem Zugriff auf SongBeamer
  (aktuelle Folie oder Dateityp) wäre es sauber lösbar.

## 5. Mikrofone über MIDI vom 01V96 (gebaut: Mikros je Kategorie 20.12., Tasten/Szene/Fader 21.12.2026)
- Idee: Das Mischpult (Yamaha 01V96) meldet per MIDI, welche Kanäle an sind / wo die Fader stehen.
  - Python: `mido` + `python-rtmidi` (oder ohne Installation über winmm per ctypes, siehe Test unten).
  - Mikro an → Quelle in einer Szene/Gruppe einblenden; aus → erst nach ca. 3 s ausblenden
    (kurzes Wegziehen soll nicht flackern).
- Vor allem als **Warnungen** im Dock, z. B.:
  - Kanzel-/Pult-Mikro ist an, aber die passende Kamera (Pult) ist nicht live → Hinweis.
  - Punkt „Predigt“ läuft, aber das Predigt-Mikro ist zu.
  - Weitere denkbar: Lied läuft, Chor-/Band-Mikros zu; Stream läuft, Summe stumm.
- Stand 20.12.2026 (nur gelesen):
  - Windows kennt das Pult: „Yamaha USB-MIDI Driver (WDM)“, 8 Eingänge „Yamaha 01V96-1 … -8“,
    alle ließen sich öffnen.
  - Erst kam nichts. Am Pult umgestellt (20.12.2026): DIO/SETUP → MIDI/HOST: Rx/Tx Port
    **USB 1**; MIDI → SETUP: Tx Control Change / Parameter Change an. **Danach läuft es.**
  - Empfangen auf „Yamaha 01V96-1“, Kanal 1: Fader als Control Change in Paaren
    (z. B. CC 3/35, 4/36 = grob/fein, 14 bit), Schalter z. B. CC 68/69 = 127.
    Welcher CC welcher Kanal/ON-Taste ist, steht in der CTL-ASGN-Tabelle des Pults.
  - Treiber: Yamaha USB-MIDI 3.1.4 (2015). Aktuell wäre 3.1.5 (Windows 11). Läuft auch so;
    Windows' neuer MIDI-Dienst (midisrv) ist aktiv – bei Aussetzern zuerst Treiber aktualisieren.
  - Test-Skript: `werkzeuge\midi_lauschen.py` (hört 60 s auf allen MIDI-Eingängen mit, ändert nichts).

### 5b. Pult als Fernbedienung, Szene, Fader, Verbindung (gebaut am 21.12.2026 auf dem Laptop)
Gebaut und mit `test_mikros.py` geprüft, **mit dem echten 01V96 noch nicht**. Code:
`mischpult.py` (MIDI, Diagnose), `mikros.py` (Logik), `ablauf.py` (`Ablauf.taste`),
`ablauf.html` (Bereich „Mikrofone (Pult)“). Erst OBS neu starten, damit der neue Code läuft.

In der Kirche fertig machen (der Reihe nach):
1. **Verbindung / Fehlertexte** (zurückgestellt 21.12.2026, Nutzer: „brauchen wir erstmal nicht“): Im Dock unter „Mikrofone (Pult)“ muss „Pult verbunden“ stehen.
   - USB-Kabel ziehen → nach ca. 2 s roter Hinweis oben „Verbindung … verloren – USB-Kabel …“.
     Ungeprüft: ob Windows den Eingang beim Ziehen wirklich aus der Liste nimmt
     (`Mischpult.noch_da`). Falls nicht: Hinweis kommt nicht → im Protokoll nachsehen, ob noch
     Meldungen kommen, und ggf. auf „seit X s nichts empfangen“ umbauen.
   - Wieder einstecken → nach ca. 5 s „Mischpult wieder verbunden“.
   - Pult aus, Kabel drin: welcher Text kommt? (Treiber-Prüfung über `Get-PnpDevice`.)
2. ~~User-Tasten 7/8 = Zurück/Weiter~~ – ausgebaut (Nutzer, 25.12.2026: brauchen wir nicht).
3. **Szene 02:** MIDI → SETUP → **Program Change Tx** an. Dann am Pult Szene 02 aufrufen →
   im Dock „Pult-Szene 02“ (grün). Eine andere Szene aufrufen → gelber Hinweis oben.
   Ungeprüft: die Zuordnung Szene ↔ Program-Change-Nummer (Werkseinstellung angenommen:
   Szene 1–99 = Programm 1–99, Datenbyte = Programm − 1; `mischpult.szene_aus_programm`).
   Zeigt das Dock z. B. 03 statt 02, dort korrigieren (oder MIDI → PGM ASGN am Pult ansehen).
   Beim Start ist die Szene unbekannt, bis einmal eine Szene aufgerufen wurde.
4. **Fader:** Je Mikro „Fader lernen“, den Fader des Kanals bewegen und **auf dem üblichen
   Stand stehen lassen** – der gilt dann als „normal“ (später mit „normal“ neu merken).
   Gelernt wird die kleinste CC-Nummer < 32 (grob, 0–127); per Parameter Change (SysEx) 0–1023.
   Warnung, wenn ein Mikro, das jetzt oder beim nächsten Punkt an sein soll, nahe −∞ steht
   (unter 12 % des Wegs, `FADER_UNTEN` in `mikros.py`); leiserer Hinweis, wenn er 30 % des Wegs
   unter „normal“ steht. Die Zahl im Dock ist der Faderweg in Prozent (0 % = ganz unten/−∞,
   100 % = ganz oben), keine dB. Prüfen, ob sie zur Faderstellung passt; welche Prozentzahl
   0 dB ist, steht noch aus (vermutlich um 80 %) – dann ggf. dB anzeigen.
5. Treiber auf Yamaha USB-MIDI **3.1.5** aktualisieren (3.1.4 ist von 2015).
6. **Mikros je Punkt** (gebaut 21.12.2026 abends): unter „Standard je Kategorie“ je Kategorie
   🎤 An-Mikros (für den Punkt an, danach wieder aus) und 🔇 Aus-Mikros (für den Punkt aus, z. B.
   Raum-/Musikmikros bei der Predigt, danach wieder an) eintragen; am einzelnen Punkt mit × / +
   abweichend, ↺ = wieder Standard. Erst „von Hand“ (nur Warnungen) einen Gottesdienst laufen
   lassen, dann auf „automatisch“.
7. Danach `mischpult.json` committen (Kanäle, Tasten, Soll-Szene, Kategorien gelten fürs Pult der Kirche).

### 5c. Stream-Ton (gebaut 21.12.2026 auf dem Laptop, `ton.py`, Test `test_ton.py`)
- Ursache für „im Raum gut, online scheppert“ (Nutzer, 21.12.2026): die **Rauschunterdrückung
  in OBS** – dort ausschalten. Idee für später: nur bei Sprache (Predigt, Lesung) an, bei
  Liedern aus – je Kategorie wie die Mikros.
- Live-Warnung bei Übersteuerung: hört das Gerät der OBS-Audioquelle mit (winmm, kein Paket)
  und erkennt abgeschnittene Spitzen pegelunabhängig. Erkennt nur Abschneiden am PC-Wandler
  (oder digital), nicht Verzerrung schon im Pult-Vorverstärker.
- In der Kirche prüfen: Steht im Dock unten „Stream-Ton: hört mit auf …“ mit dem richtigen
  Gerät? Sonst `[ton] quelle` (OBS-Quelle) oder `[ton] geraet` in `einstellungen.lokal.toml`.
  Testweise den Eingangspegel der Soundkarte hochdrehen, bis es verzerrt → roter Hinweis?

## 6. Nach dem nächsten `git pull` (Stand Laptop 21.12.2026)
Kirchenrechner 21.12.2026: Pull, Pakete (segno) und Plugin 1.1 erledigt, alle Tests grün.
- ~~**Pakete:**~~ erledigt. `einrichten.cmd` nochmal ausführen (neu: `segno` für die QR-Codes). Ohne das zeigt
  der Reiter „Handy“ nur die Adresse als Text.
- **Stream Deck:** ~~Plugin 1.1 neu bauen und installieren~~ (installiert 21.12.2026; 1.2 mit Namen „Regie-Plugin“ ebenfalls) (Doppelklick auf das Paket):
  `.venv\Scripts\python.exe streamdeck\paket_bauen.py`, dann
  `streamdeck\de.liedfilter.streamDeckPlugin` öffnen. Neu: Schalter-Tasten „Automatik:
  SongBeamer / Kameras / Mikros“ (grün an, grau aus). Am echten Stream Deck prüfen: Zustand
  wechselt beim Druck und auch, wenn man im Dock umschaltet. Auf dem Laptop gab es kein Stream Deck.
- **OBS einmal schließen (ganz weg, ca. 45 s) und neu starten:** Dann trägt sich das freiwillige
  Dock „Ablauf-Einstellungen“ ein. Prüfen: Rückt der Jetzt-Punkt nach oben, solange es zu sehen
  ist – und nicht mehr, wenn es geschlossen ist? (Ob OBS ein geschlossenes Dock als unsichtbar
  meldet, ist ungeprüft.)
- **Handy-Bedienung:** im Ablauf-Dock Reiter „Handy“ einschalten. Windows fragt nach der
  Firewall → „Zugriff zulassen“ für **private** Netzwerke (der Mensch klickt). Ist das Netz der
  Kirche als „Öffentlich“ eingestuft, geht es nicht – dann in Windows auf „Privat“ stellen.
  WLAN-Passwort einmal im Dock eintragen (für den WLAN-QR-Code). Mit iPhone und Android testen:
  QR scannen, PIN, Weiter drücken. Ist der Rechner per Kabel im Netz und das Handy im
  Gäste-WLAN, geht es oft nicht (Geräte-Isolation).

## 6b. Video (am Kirchenrechner gebaut, Commit 5339592; Laptop-Ergänzungen 21.12.2026)
- Ergänzt vom Laptop: Befehle umstellbar (`[songbeamer] video_start`/`video_stop`, falls
  `Presenter_VideoPlay` nicht wirkt: `"Video_Play"`/`"Video_Stop"` probieren), der Liedfilter gibt
  `video` frei (`kein_lied_zeigen`; steht in `einstellungen.lokal.toml` ein eigenes ohne `video`,
  ergänzen), Protokollzeilen „SongBeamer meldet: …Video…“.
- **Mikros beim Film:** im Reiter Kategorien Karte „🎬 Film (Video läuft)“ einstellen (PC-Ton an …).

## 6c. Strophen, Lernen, Scan (gebaut 21.12.2026 auf dem Laptop; `test_strophen.py`, `test_lernen.py`, `test_scan.py`)
- **Strophen springen** mit `Presenter_SetPage` (Seite x). Ungeprüft mit echtem SongBeamer:
  1. Nimmt SongBeamer `SetPage` als Befehl an?
  2. Zählen die Seiten so, wie `sbplan.folien_folge` annimmt (Strophenfolge aus dem Plan,
     erste Liedfolie = Seite 1)? Prüfen mit einem Lied wie „EG 1, 1 und 3“ im Ablauf.
- **Aufnehmen (⏺):** braucht SongBeamers Seitenmeldungen (Knopf „Netzwerk“ an).
- **Lernen:** zählt erst ab jetzt sicher (`kategorie_hand` in den Listen); ältere Listen zählen,
  wo die Kategorie von der Stichwort-Erkennung abweicht. Reiter Kategorien → „Gelernt“ ansehen.
- **Scan:** am Handy mit einem echten gedruckten Ablauf ausprobieren (iPhone: HEIC wird im
  Browser zu JPEG). Mit synthetischem Testbild: 7 von 7 Zeilen richtig.

## 6d. Plan im OneDrive, Lied-Statistik, Fragen (gebaut 21.12.2026 auf dem Laptop, `test_plan.py`)
- **Gemeinsamer Ordner:** Nach dem Pull legt das Dock im Ablauf-Ordner (`OneDrive …\Abläufe als doxc`)
  den Ordner `Regie-Plugin` an und kopiert die bisherigen `ablauf_listen\*.json` und
  `kategorien.json` hinein. Prüfen: Ordner da, synchronisiert OneDrive ihn? (Kann der Pfarrer ihn
  sehen, ist das gewollt.)
- **Lied-Statistik:** baut sich beim Start von selbst (Reiter Laden: „Lied-Statistik: N alte
  SongBeamer-Pläne, M mit Ablauf“). Prüfen: Wie viele Pläne findet sie? Wo liegen die alten
  `.col` wirklich (SongBeamer-Ordner, Unterordner)? Heißen sie mit Datum (z. B. `261220.col`), damit
  sie zu den docx passen? Falls nicht: Namen/Orte notieren, dann `liederindex.datum_aus_name`
  bzw. die Suchorte anpassen.
- **Fragen nach dem Laden:** einen echten Ablauf laden und die Fragen durchgehen. Werden zu viele
  oder unsinnige Fragen gestellt (z. B. Strophen bei jedem Lied)? Dann Schwellen anpassen.
- **Headset:** Wie heißen die Mikros im Dock genau? Standard: Name enthält „Headset“ wird
  ersetzt durch das Mikro mit „Kanzel“ im Namen. Sonst in `einstellungen.lokal.toml` unter
  `[ablauf]` `headset_mikro` / `ersatz_mikro` eintragen.
- **Mikros je Kategorie (Nutzer):** Predigt = Headset (ohne Headset: Kanzel), **Liturgie meist
  Altarmikro**, „Gedankenimpuls“/„Impuls“ = Predigt (Stichwort „impuls“ ist da). Im Reiter
  Kategorien so einstellen.
- **Abendmahl:** Die Stichworte Abendmahl/Einsetzungsworte/Sanctus/Agnus Dei/Brotbrechen/
  Friedensgruß/Präfation wandern einmalig von „Abendmahl“ zu „Liturgie“ (Protokoll: „Abendmahl-
  Stichworte zur Liturgie verschoben“). Nur die Austeilung bleibt Abendmahl.
- **Psalmen aufräumen (am Kirchenrechner, Nutzer 21.12.2026):** Das Dock nimmt bei „Psalm N“ immer
  die Datei im Wechsel-Format (`##2` Pfarrer / `##1` Gemeinde), wenn es eine gibt. Laptop-Stand: 57
  Psalmen haben eine Wechsel-Datei, 93 nur andere (Liedpsalmen, Fließtext). Am Kirchenrechner:
  1. Liste machen, welche Psalmen (v. a. die im EG-Psalmteil) noch keine Wechsel-Datei haben.
  2. Fehlende ergänzen (Text aus dem EG abtippen bzw. vorhandenen Fließtext in `##2`/`##1`
     aufteilen – nicht aus dem Internet ziehen, Bibeltexte sind urheberrechtlich geschützt).
  3. Erst danach die alten Psalm-Dateien löschen – **nur mit ausdrücklichem Ja des Nutzers**,
     vorher Liste zeigen und eine Sicherung anlegen. Liedpsalmen („Psalm 23 – Der Herr ist mein
     Hirte“ als Lied) nicht löschen.

## 6e. Starter für den Pfarrer (gebaut 21.12.2026 auf dem Laptop, `test_starter.py`)
- **Bauen und ablegen:** `.venv\Scripts\python.exe -m pip install pyinstaller`, dann
  `.venv\Scripts\python.exe starter_bauen.py --ziel "<Ablauf-Ordner>\Regie-Plugin\Starter"`
  (Ablauf-Ordner = `OneDrive …\Abläufe als doxc`). Der Starter findet den Ablauf-Ordner über seinen
  eigenen Speicherort; die exe liegt nicht im Git-Repo.
- **Einmal selbst durchspielen:** Starter.exe doppelklicken → Browser öffnet den Assistenten →
  Ablauf wählen → Fragen → „＋“ an einem Punkt (Lied/Bild suchen) → „Ablaufplan erstellen“ →
  „Ordner öffnen“ → die .col per Doppelklick in SongBeamer öffnen.
- **Prüfen in SongBeamer (unsicher, nur am Laptop getestet):**
  - Öffnet SongBeamer die .col ohne Fehlermeldung? Besonders die **Zeilen ohne Datei** (je Punkt eine
    Überschrift, `Color = clBlack`). Wenn nicht: `[ablauf] col_ueberschriften = false` und mir melden,
    wie SongBeamer selbst so eine Zeile speichert (z. B. eine Textzeile im Ablaufplan anlegen,
    speichern, die .col im Editor ansehen).
  - Werden die Lieder gefunden (Pfade relativ zum Liedordner, Bilder als `..\Hintergrund\…`)?
  - Gilt die Strophenfolge (`VerseOrder = 'Vers 1,Vers 3,STOP'`)?
- **Windows-Warnung:** Eine selbst gebaute exe ist nicht signiert. SmartScreen/Defender kann beim
  ersten Start warnen („Weitere Informationen“ → „Trotzdem ausführen“). Falls Defender sie löscht:
  mir melden – dann gibt es stattdessen eine .cmd-Variante.
- Auf dem Rechner des Pfarrers muss SongBeamer installiert sein (Liedordner aus SongBeamer.ini).

## 6f. Psalmen vollständig im Wechsel-Format (Stand 21.12.2026)
- Ziel: zu **jeder EG-Nummer 7xx der badischen Ausgabe** genau eine .sng im Wechsel-Format
  (`##2` Pfarrer / `##1` Gemeinde) – nicht „150 Psalmen“ (das EG hat eine Auswahl, oft nur Verse).
- Laptop: 54 Psalmen im Wechsel-Format, 29 EG-7xx-Nummern im Dateinamen; die 221 Dateien in
  `Ev.Gesangsbuch\` sind vollständige Psalmen als Fließtext (kein EG-Textteil).
- **Pfarrer fragen:** Zugang zum digitalen Gesangbuch (gesangbuch.de / Landeskirche Baden)? Lassen sich
  Psalmen als Text/Word/PowerPoint exportieren? Dürfen sie im Stream gezeigt werden?
  - Ja → Export an Claude geben: Umwandler nach .sng (Einrückung → `##2`/`##1`) und Abgleich mit der
    Nummernliste.
  - Nein → Inhaltsverzeichnis und Psalmseiten des gedruckten EG fotografieren (Scan erkennt die Einrückung).
- Keine Psalmtexte aus dem Internet holen. Alte Dateien löschen nur nach Liste, Sicherung und Ja.

## 6g. Nahaufnahme je Kategorie (gebaut 22.12.2026 auf dem Laptop, `test_nahaufnahme.py`, mit echtem OBS ungetestet)
- Reiter Kategorien → „🔍“ bei z. B. Liturgie: Kommt das Standbild der Kamera? Rahmen auf den Altar,
  „Übernehmen“ → gibt es in OBS die Szene „Nah Liturgie“, und sieht sie richtig aus (Ausschnitt,
  Liedtexte/Einblendungen an der normalen Stelle und nicht gezoomt)?
- Welche Quelle hat das Plugin als Kamera genommen (Meldung im Dock)? Falls die falsche: mir die
  Quellen der Kamera-Szene nennen (Art: Videoaufnahmegerät, NDI, …).
- **Liedtexte in der Nah-Szene:** Schaltet der Liedfilter sie dort mit (Lied, das nicht erlaubt ist →
  bleibt aus)? Das Plugin liest die Szenen nach dem Anlegen neu ein; bitte einmal prüfen.
- Bildschärfe bei 1,5× / 1,8× im Stream ansehen; ab 2× warnt das Dock.

## 6h. Handy-App „Regie“: Ablauf | Ton | SongBeamer (erster Entwurf 22.12.2026 auf dem Laptop, `test_mischer.py`)
Am Handy `http://<Rechner>:8766/app` öffnen (PIN wie bisher). Wischen oder oben tippen: Ablauf, Ton, SongBeamer.
**Ton – am echten Pult prüfen (Pult MIDI → CTL ASGN muss die Werkstabelle sein, Modus TABLE):**
- Fader eines Kanals am Pult bewegen: Steht er in der App an der richtigen Stelle? Zeigt die App bei
  0 dB am Pult „≈ 0,0 dB“? (Umrechnung 10 bit, 823 = 0 dB ist angenommen.)
- In der App Fader antippen, rechts am Feinregler langsam ziehen: Fährt der Motorfader mit, in kleinen Schritten?
  **Erst mit einem Kanal probieren, der gerade nicht live ist.**
- ON aus der App: schaltet der richtige Kanal? Kanal 25–32 (MIDI-Kanal 2) einmal mit prüfen.
- EQ: am Pult an einem Kanal Gain/Frequenz/Q drehen. Stimmen die Werte in der App (Gain in dB mit
  Vorzeichen, Frequenz, Q)? Dann in der App Gain um 1 dB ändern. Bei Abweichung: Werte notieren (Pult-Anzeige
  und App) und mir geben – die Umrechnung ist aus dem Handbuch geraten.
- **Raum-Busse:** ☰ → „Raum-Busse lernen“, dann am Pult an EINEM Kanal die Zuweisung Bus 1–4 aus- und
  einschalten. Meldet die App 4 Schalter? Dann in der Detailseite „nur Stream“ an einem Probekanal: Ist er im Raum
  weg und im Stream noch da? Kommt der Stream über Stereo oder über einen anderen Bus? (Mir sagen, wie das
  Pult geroutet ist.) Sendet das Pult bei Bus-Zuweisung kein Parameter Change, klappt das Lernen nicht – dann
  MIDI → SETUP „Parameter Change Tx“ prüfen.
- „Raum-Stand abfragen“: Antwortet das Pult auf die Anfrage (Raum-Anzeige wechselt von „?“)?
- **Stand abfragen (gebaut 22.12.2026):** Das Plugin lernt die Abfrage-Adresse selbst, sobald am Pult
  ein Regler bewegt wird (CC und Parameter Change kommen gleichzeitig). Prüfen: einen Fader zweimal bewegen →
  ☰ zeigt „Schon bekannt: Fader“? App neu öffnen → stehen die Fader aller Kanäle ohne Bewegen richtig? Dasselbe
  für eine ON-Taste und je EQ-Regler (G/F/Q je Band) einmal. Voraussetzung: MIDI → SETUP Tx **Parameter Change**
  an (stand am 20.12.2026 schon an). Kommt nichts: `liedfilter.log` nach „Mischer: Abfrage … gelernt“ durchsuchen.
**OBS-Audioquellen als Kanal:** Das Audio-Interface **Focusrite** in OBS als Audioquelle anlegen
(Quelle „Audioeingabe-Aufnahme“, Gerät Focusrite), falls noch nicht da. Dann in der App ☰ → „OBS-Audioquellen“
anhaken. Prüfen: Lautstärke/stumm in der App = OBS-Audiomixer?
**Abhören am Handy (Stream-Ton live):** Geht seit 22.12.2026 ohne Einrichtung: Die App hört den Eingang der
OBS-Tonquelle mit (Focusrite = Pult-Ton), ohne Glocken, Videos und OBS-Filter. Prüfen: Verzögerung, Aussetzer.
Nur für die komplette OBS-Mischung wäre das Folgende nötig. **Achtung Kirchenrechner:** Das Monitoring-Gerät ist
schon belegt („Lautsprecher (2- USB Audio CODEC)“, Glocken stehen auf „Monitor und Ausgabe“) – nicht umstellen.
1. Ein Ausgabegerät, das niemand im Raum hört: am besten das kostenlose virtuelle Kabel „VB-CABLE“ (VB-Audio,
   Installation nur nach deinem OK) oder ein unbenutzter Ausgang. **Nie die Lautsprecher/das Pult im Raum!**
2. OBS → Einstellungen → Audio → **Monitoring-Gerät** = dieses Gerät.
3. In OBS bei jeder Quelle, die in den Stream geht: Erweiterte Audioeigenschaften → **„Monitor und Ausgabe“**.
4. `einstellungen.lokal.toml`: `[ton] abhoeren_geraet = "CABLE Input"` (Teil des Gerätenamens).
5. Paket `soundcard` in die `.venv` (fehlt noch; Installation mit OK).
Dann in der App bei einer OBS-Quelle „Details“ → 🎧. Prüfen: Verzögerung (soll < 0,5 s), Klang = Stream?
**Ideen für später (Nutzer, 22.12.2026):** Tablet: Ablauf und Ton/SongBeamer nebeneinander (Splitscreen).
Android-APK (WebView-Hülle), zum Herunterladen per QR-Code direkt vom Regie-Plugin (`/app.apk`), Update-QR dazu.

**SongBeamer:** Folien des laufenden Lieds (2 nebeneinander, Rahmen um die aktuelle), Antippen = diese Folie,
H/B unten, ☰ Plan → anderes Lied laden (mit Rückfrage). Prüfen: stimmt die markierte Folie mit SongBeamer
überein (auch bei Refrain-Wiederholung)? Lädt „Plan“ das richtige Lied?
**Installieren:** Android Chrome „Zum Startbildschirm“ geht schon über http (nur Verknüpfung). Für eine echte
App (Vollbild, iOS) braucht es HTTPS → Tailscale mit `*.ts.net`-Zertifikat einrichten (noch nicht gebaut).

- **Adressen suchen (neu):** Beim ersten Öffnen des Ton-Teils sucht das Plugin EQ-/Pan-/ATT-Adressen selbst. Vorher
  einen unbenutzten Kanal am Pult auf ON aus stellen. Prüfen: Ton-Menü → „Stand abfragen“ zeigt „Alle Adressen bekannt“,
  EQ-Werte in der App stimmen mit dem Pult überein, der Probe-Kanal ist danach unverändert. `liedfilter.log`: „Adresse für … gefunden“.

- [ ] Ton-App (23.12.2026): Fader an der Kappe ziehen (am Handy mit dem Finger), Reihenfolge im Menü per Ziehen,
      Demo in der Android-App ohne WLAN (nach Update der APK erst ein paar Minuten verbunden lassen).
- Pegel-Anfrage am echten Pult geprüft (23.12.2026): Das Pult antwortet (134 Meldungen in 8 s, 74 Bytes wie erwartet),
  Ausschlag bei den Raum-Kanälen 27–29. Offen ist nur noch der Vergleich der Höhe mit der Anzeige am Pult:
- [ ] Pegelanzeige (23.12.2026): Zeigen die Balken neben den Fadern Bewegung, wenn jemand spricht? Passt die Höhe
      ungefähr zur Pegelanzeige am Pult? (Sonst Byte-Lage `PEGEL_ERSTES_BYTE` in mischer.py prüfen, `werkzeuge\midi_lauschen.py`.)
- [ ] EQ-Punkte ziehen und mit zwei Fingern die Breite ändern – kommt es am Pult richtig an?
- [ ] Eigenständig starten: `powershell -ExecutionPolicy Bypass -File C:\Liedfilter\autostart_einrichten.ps1`, abmelden/
      anmelden, OBS schließen → Handy-App läuft weiter, „OBS starten“ im Ablauf startet OBS wieder.
- [ ] Gain (23.12.2026): Die 16 GAIN-Regler am 01V96 sind analog und schicken nichts über MIDI – abfragen geht nicht.
      Ersatz über die Pegel: Am Pult unter METER nachsehen, wo gemessen wird (PRE EQ / PRE FADER / POST ON). Steht
      es auf PRE EQ, zeigt der Pegel direkt, ob der Gain zu hoch ist (Balken oft ganz oben/OVER) oder zu niedrig
      (beim Sprechen kaum Ausschlag). Dann kann die App davor warnen.
- [ ] Lied hinzufügen (23.12.2026): In der App unter SongBeamer → ☰ Plan → „＋ Lied hinzufügen“ ein Lied wählen.
      Taucht es in SongBeamer hinten im Ablaufplan auf? Und nach ein paar Sekunden auch in der App-Liste?
- [x] (Nutzer, 25.12.2026: erledigt) Android-App (Version 6): beim ersten Start bzw. nach „Adresse ändern“ → „Im WLAN suchen“ findet das Plugin
      im Kirchen-WLAN von selbst? (Gäste-WLAN mit „Geräte isolieren“ verhindert das – dann Adresse von Hand.)

## 7. Kategorien verfeinern (Wunsch vom 21.12.2026)
- **Austeilung → Szene „Abendmahl“, immer.** Nicht das ganze Abendmahl (Einsetzungsworte usw.),
  nur die Austeilung. Heute schon so: Steht „Austeilung“ im Punkt, geht er auf die Szene
  „Abendmahl“, auch wenn er die Kategorie Lied hat (`[ablauf] stichwort_kameras`, Standard
  `{austeilung = "Abendmahl"}`). In echten Abläufen prüfen, wie die Austeilung heißt
  („Austeilung“, „Musik zur Austeilung“, „Kommunion“ …) – sonst Stichwort ergänzen.
- Überlegen: eigene Kategorie **„Austeilung“** (Szene Abendmahl, eigene Mikros, z. B.
  Musik-Mikros an, Kanzel aus) statt Stichwort.
- Allgemein: die Kategorien mit ein paar echten Abläufen durchgehen – passen Lied/Instrumental,
  Liturgie, Pult, Predigt, Abendmahl, Sonstiges? Wo wird falsch eingeordnet, was fehlt?
  Dafür die Abläufe der letzten Wochen laden und die Zuordnung im Dock ansehen.
- Liedfilter: Die Liedtexte stecken auch in der Szene „Abendmahl“. Weil dort während der
  Austeilung gesungen wird, muss der Liedfilter sie dort mitschalten – das tut er ohne
  `[obs] szenen` von selbst (alle Szenen mit der Quelle). Damit ist die alte offene Frage
  „Abendmahl mitschalten?“ beantwortet: ja.

## 8. OBS fragt beim Start nach dem abgesicherten Modus (gefunden 21.12.2026)
- Ursache: OBS hängt beim Beenden. Im Protokoll nach „Shutting down“: `[adv-ss] stopped` und
  sofort wieder `[adv-ss] started` (Advanced Scene Switcher 1.25.3 startet sich beim Leeren der
  Szenensammlung neu), danach alle 300 ms „Tried to call obs_frontend_get_current_scene with no
  callbacks!“. OBS wird nie fertig, wird abgeschossen → beim nächsten Start „Unclean shutdown“.
  Zweite Ursache: OBS neu gestartet, bevor das alte ganz weg war (21:49 am 20.12.).
- Betrifft nicht den Liedfilter (sein Skript ist zu dem Zeitpunkt schon entladen).
- Der Szenen-Umschalter wird genutzt (Sammlung „Sonntag“, Makros Start, startstream,
  aufnahmestarten, aufnahmestoppen; VideoEnde pausiert).
- **Entschieden 21.12.2026: Makros in den Liedfilter übernommen** (`ablauf.py`): Stream startet
  spätestens 20 min vor Beginn, Aufnahme folgt dem Stream (an/aus), Probeaufnahme startet keinen
  Stream. Getestet mit `test_ablauf.py`, mit echtem OBS noch nicht.
- **Noch zu tun (Nutzer, mit Adminrechten, OBS geschlossen):** Advanced Scene Switcher aus
  `C:\Program Files\obs-studio` nach `C:\OBS-Plugin-Sicherung` verschieben (Befehl in der
  Sitzung vom 21.12.2026; Zurücklegen = zurückverschieben). Danach prüfen: OBS beendet sich
  ohne Hängen, nächster Start ohne Frage nach dem abgesicherten Modus.
- **Erledigt 21.12.2026 15:5x:** Advanced Scene Switcher nach `C:\OBS-Plugin-Sicherung` verschoben
  (4 Dateien, `adv-ss-plugins` 19 Dateien, `data\…\advanced-scene-switcher` 38 Dateien). OBS lädt ihn
  nicht mehr (kein „adv-ss“ im Protokoll).
- **Danach noch:** OBS brauchte trotzdem 80 s zum Beenden: der WebSocket-Server 15–120 s (alle
  Läufe mit Liedfilter-Verbindung), dazu obs-ndi bis 30 s. In jedem dieser Läufe hatte sich der
  Liedfilter 5 s nach Beginn des Herunterfahrens neu verbunden. Seit 21.12.2026 wartet er nach
  Code 207 15 s. Prüfen: OBS schließen, im neuesten Protokoll unter `%APPDATA%\obs-studio\logs`
  „[obs_module_unload] Shutting down“ → „IO thread exited“ – jetzt nur noch Sekunden? Und
  weiter: OBS erst wieder starten, wenn `obs64` im Task-Manager weg ist.
- Beim ersten Gottesdienst prüfen: Startet der Stream 20 min vorher, startet die Aufnahme mit,
  und kommt kein YouTube-Dialog „Übertragung verwalten“ dazwischen?

## 9. Gebaut am 21.12.2026 nachmittags am Kirchenrechner (Tests grün, live noch nicht)
- **Nutzer 21.12.2026: Video (Film-Mikros/Fader) und Strophen-Sprünge „sehen gut aus“.**
- **Video, Mikros „von Hand“:** Film-Mikros (PC) schalten trotzdem; Fader ≤ 5 % → 24 %.
  Prüfen: Bewegt sich der PC-Fader am Pult per MIDI? (Stellung kennt das Plugin erst, wenn der
  Fader seit dem Start einmal bewegt wurde.)
- **Strophen:** Folien ohne Überschrift = Vers 1; nur ein Refrain → nach jeder Strophe, steht er
  vorn, beginnt das Lied mit ihm. Springt mit `Presenter_SetPage` (siehe 6c, ungetestet).
- **Ablauf ordnen** (`ordnen.py`): Fließtext/Eingerücktes → Text am Punkt, nach
  `%nachspiel%`/`ausgang%` Anhang. Ablauf offen in Word lässt sich laden.
- **KI-Nachprüfung** (`ki_modell = "qwen3:8b"`): nur Punkte ohne Kategorie, ca. 30 s im
  Hintergrund. Beobachten: stört das Laden kurz vor dem Gottesdienst OBS (CPU)?
- **Scan:** Uhrzeit-Spalte weg, OCR-Fehler korrigiert; die letzten 10 Fotos in `scans\`.
  Nochmal einen echten Plan scannen und das Foto ansehen.

## 10. Kirchenrechner 21./22.12.2026: Liedbibliothek aufgeräumt, Starter, Zeilenumbrüche
- **Liedbibliothek** (alles mit Sicherung in `C:\Liedfilter\sng_sicherung\<Datum>_…`, je mit `protokoll.log`):
  - `werkzeuge\marker_setzen.py`: „1. Text“ → „Vers 1“ + Umbruch, „Refrain:“ → „Refrain“ (2.059 Lieder).
  - `werkzeuge\duplikate.py`: 1.503 doppelte Kopien aus dem Liedordner verschoben (Name *und* Text fast gleich;
    die mit alter Rechtschreibung/kaputten Umlauten/`Songs\Songs` gingen). Bergschule-Varianten bleiben immer.
    97 Fälle „ansehen“ im Bericht `duplikate_bericht.txt`. Jetzt 6.320 Lieder.
  - `werkzeuge\rechtschreibung.py`: daß → dass usw. in 573 Liedern. Von Hand: „Grißer Gott“, „goße Pracht“ (Tippfehler).
- **Zeilenumbrüche** (`werkzeuge\umbruch.py`, Prüfseite `werkzeuge\umbruch_pruefen.py` → http://127.0.0.1:8771): rechnet wie
  Autoscale mit der echten Schrift; bricht an Versende/Reim/Satzzeichen, nie nach Artikel; Folien bleiben
  ganz, solange die Schrift ≥ 62 px (1080p) wird. 230 Lieder offen; je Lied „Übernehmen“/„Lassen“.
  Offen: Lieder mit Akkorden (1.363) werden nicht angefasst (Akkorde hängen an Zeilen); qwen3 für
  unklare Stellen noch nicht eingebaut.
- **Starter.exe** gebaut und abgelegt: `OneDrive …\Dokumente\Abläufe als doxc für STREAMING PC\Regie-Plugin\Starter\`
  (kurz gestartet: Assistent antwortet). Den Ordner `Regie-Plugin` (mit `Abläufe\` und `kategorien.json`)
  habe ich angelegt, wie es das Dock nach dem Neustart getan hätte. **Bis zum OBS-Neustart keine
  Kategorien ändern** (das alte Plugin schreibt sie noch nach `C:\Liedfilter\kategorien.json`).
  Noch zu tun: einmal am Rechner des Pfarrers durchspielen (6e).
- **Ablauf-Ordner** in `einstellungen.lokal.toml` auf `…\Dokumente\Abläufe als doxc für STREAMING PC` gesetzt
  (der alte Pfad existierte nicht mehr; das Dock hatte ihn ohnehin gewählt).
- **Lied-Statistik:** fand hier 0 Pläne (die .col liegen direkt im Liedordner, der war ausgenommen) → jetzt
  151 Pläne. Namen wie „291224.col“ (TTMMJJ) werden erkannt. Alte .zip-Pläne werden nicht gelesen.
- **Psalmen:** Liste `psalmen_liste.txt` (nur gelesen): 57 Psalmen mit Wechsel-Datei, 98 nur ohne;
  EG-Nummern mit Wechsel: 32 (fehlt: 775). Ein paar Einträge > 150 sind Liednummern, keine Psalmen.
- **Kategorie:** Text in Klammern zählt erst zuletzt („Abkündigungen (… Orgel …)“ war Instrumental).
- **Handy:** Vorschau abschaltbar („Vorschau aus“); über der kleineren Vorschau sieht man den Ablauf
  (Leiste liegt über dem Inhalt, nur Bilder/Knöpfe decken).
- **Pult-Szene:** laut Nutzer (22.12.2026) ist die aktuelle Szene 2 – passt zur Soll-Szene 02 (5b.3).

## Tagesplan beim SongBeamer-Start (23.12.2026, am Laptop nur mit Test geprüft)
- [ ] Am Gottesdiensttag: Liegt die Plan-Datei (z. B. vom Starter, gleicher Name wie die Ablauf-Datei oder Datum im
      Namen) im SongBeamer-Ordner, startet SongBeamer nach dem Hochfahren gleich mit ihr (`songbeamer_starten.log`:
      „Tagesplan: …“). Der vorige Plan liegt als `%APPDATA%\SongBeamer\Autosave.col.vor-tagesplan`.
- [ ] Hat das Team den Plan direkt in SongBeamer vorbereitet, bleibt er (Log: „SongBeamer hat den Plan schon“).

## Stream-Deck-Plugin 1.3 neu installieren (Nutzer, 24.12.2026)
- [x] (25.12.2026 installiert) Nach `git pull` am Kirchenrechner neu bauen und installieren:
      `.venv\Scripts\python.exe streamdeck\paket_bauen.py`, dann `streamdeck\de.liedfilter.streamDeckPlugin`
      doppelklicken (Stream Deck ersetzt die alte Version).
- [ ] Neue Tasten (Kategorie „Regie-Plugin“) aufs Stream Deck ziehen: SongBeamer Folie zurück / weiter, nächstes Lied,
      H, B. Sie gehen über das Plugin (Mailslot), ohne SongBeamer nach vorne zu holen – das alte AutoHotkey-Skript
      kann dann weg. Prüfen: H/B werden grün, wenn aktiv; „SB zu“, wenn SongBeamer nicht läuft.
- [ ] Ablauf-Taste zeigt jetzt auch „Folie ▶ 2/5“ (PowerPoint) und „Ton start ▶“ / „Ton Stop ■“.

## Lieder und Strophen regelmäßig selbst prüfen (Idee des Nutzers, 25.12.2026)
Gebaut am 25.12.2026 (`sbplan.suche_strophenanfang`, `lieder_pruefen.py`, `test_lieder_pruefen.py`), mit echtem Dock ungeprüft:
Strophenanfang → Frage „Ist dieses Lied gemeint?“, Antwort setzt Lied und Strophe. Täglich mit der Lied-Statistik:
`lieder_pruefung.txt` + eine Zeile im Protokoll. Alte Abläufe: 21 Liedzeilen, 17 gefunden, 1 über den Strophenanfang,
3 stehen im Plan wirklich nicht bzw. ohne Lieddatei. Offen ist nur die lokale KI.
Nutzer: „Strophen-Matching evtl. in der Zukunft regelmäßig überprüfen, entweder mit einem Ähnlichkeitsmatching oder
der lokalen KI.“ Vorschlag:
- [x] **Ähnlichkeit zuerst** (schnell, vorhersagbar): Text der Ablauf-Zeile auch mit den **Strophenanfängen** der Lieder
      im SongBeamer-Plan vergleichen, nicht nur mit dem Titel. Beispiel 25.12.2026: „Lobvers: 37,4 Ich sehe dich mit
      Freuden“ = Strophe 4 von „Ich steh an deiner Krippen hier“ – wurde nicht gefunden, von Hand gesetzt.
      Passt die Nummer (hier 4) zum Strophenanfang, ist es sicher.
- [x] **Lokale KI (`ki.py`, Ollama) nur für den Rest** (25.12.2026): Liedzeilen ohne Treffer, vor allem übersetzte Titel. Läuft
      im Hintergrund nach dem Laden, nie im Gottesdienst, beim Stream oder bei Aufnahme. Nur eine Frage, nie von selbst.
      (Mehrere ähnlich gute Dateien: dafür gibt es schon die Frage „Welche Datei ist gemeint?“.)
- [x] Nur vorschlagen (wie die Fragen nach dem Laden), nichts still umstellen; von Hand Gewähltes gilt immer.
- [x] **Regelmäßiger Test** über alle alten Abläufe mit passender `.col`: Welche Lied-Zeilen finden kein Lied, welche
      Strophen passen nicht? So fallen Lücken wie „Lied 45,1-4 Herbei o ihr.“ (24.12.2026) vor dem Gottesdienst auf.

## Offen nach dem Gottesdienst am 25.12.2026
- [x] **Ton/Bild-Versatz Kamera 1** (gemessen 25.12.2026 mit Klatschen am Pult): Ton kam 110 ms zu spät (Focusrite stand auf
      +30 ms). Jetzt Sync-Versatz „Audiointerface Focusrite“ = **−80 ms** (vom Nutzer eingestellt), Gegenprobe: passt auf
      etwa ±20 ms.
- [ ] **Versatz Kamera 2** messen (hatte am 25.12.2026 „No Signal“): Aufnahme ohne Stream, fünfmal am offenen Pult-Mikro
      klatschen. Nach einem Neustart von OBS auch Kamera 1 kurz gegenprüfen. Bei Videos aus SongBeamer kommt das Bild direkt
      vom PC: extra prüfen, eventuell das Beamer-Bild verzögern. Nie während des Streams verstellen.
- [ ] **„YouTube live“ oben rechts im Programm** (Nutzerwunsch): OBS weiß nur, dass es sendet. Vorschlag: YouTube Data API mit
      eigenem API-Schlüssel, den der Nutzer selbst anlegt und lokal einträgt (nie ins Repo). Geht nur bei öffentlichen
      Übertragungen. Wartet auf seine Entscheidung. Die YouTube-Anmeldung von OBS nicht mitbenutzen.
- [ ] **Ausprobieren:** Vorschau und gestrichelte Kanäle bei einem Video, Hörlautstärke beim Abhören, „Nahaufnahme
      einstellen“ nach einem Kamerawechsel, Headset bleibt nach dem Punkt an.

## Kanalnamen am Pult vergeben (Nutzer, 25.12.2026)
- [x] (Nutzer, 25.12.2026: nicht relevant, entfällt) Am 01V96 die festen Kanäle benennen: Pult, Altar, Kanzel, Headset, Raum 1–3, PC usw. (am Pult je Kanal Kurzname,
      4 Zeichen, und Langname; oder mit Studio Manager). Die Namen gehören zur Pult-Szene: danach die Szene am Pult
      speichern (das Plugin speichert nie Pult-Szenen).
- Wechselnde Namen für einen Gottesdienst (z. B. „Carla Gesang“ für Kanal 1) macht das Plugin selbst: Spalte „Alias für heute“ im
  Reiter Mikros oder in der Ton-App auf den Kanalnamen tippen. Gilt nur für den geladenen Ablauf.
- [ ] Bei der Gelegenheit prüfen: Speaker-Regler (Bus 1–4) und Bus/Aux-Ansicht in der Ton-App bewegen die Summen am Pult
      (Adressen aus kryops/01v96-remote, ungeprüft).
      Stand 25.12.2026: Lesen geht (Regler am Pult bewegt, Werte kamen an). Senden an Bus 1–4 um −20 Schritte: das Pult
      meldete auf Nachfrage genau die neuen Werte. Offen: in der App ziehen, hören, ob der Raum folgt, und Aux.

## Aufzeichnung vom 4. Advent analysieren (Nutzer, 25.12.2026)
**Ergebnis (25.12.2026, Tonspur und Protokoll, neun Einzelbilder):**
- Gepresst waren „Eingang“ (17:00–17:04, −7,7 LUFS, Spitze/Durchschnitt nur 5 dB, Spitze −0,8 dBFS) und „Toccata“
  (17:08–17:13, −13,7 LUFS, 6,5 dB), kurz auch 17:15–17:18. Im Mittel hatten alle anderen Punkte 10–19 dB. Am 25.12. nirgends. Ursache aus der Aufnahme allein
  nicht bestimmbar.
- Sprache war 15–20 dB leiser als die Musik (Lesungen/Gebete −38 bis −44 LUFS, Bläser/Lieder −20 bis −29).
- Warnung „gepresst“ ist eingebaut (`ton.py`, 25.12.2026): 10 s lang Spitze/Durchschnitt unter 7 dB. In zehn Aufnahmen Treffer
  nur am 29.11. (10:28–10:31, 10:46, 11:21), 20.12. und 24.12. (17:12). „Zu heiß“ und Rauschunterdrückung nicht ausgewertet.
- [ ] Im Gottesdienst beobachten, ob die Warnung passt. Kompressor/Limiter am Pult ansehen (Kanäle der Bläser, Stereo-/
      Bus-Ausgang): Gain oder Processing? Das zeigt die Aufnahme nicht.
- Liedtexte: „Wie soll ich dich empfangen“, „Maria“ und Psalm 24 wurden von Hand gezeigt (nicht freigegeben);
  „Es wird nicht immer dunkel sein“ wurde nicht erkannt.
- [ ] Die MP4-Aufzeichnung vom 4. Advent (20.12.2026) suchen (OBS-Aufnahmeordner, Einstellungen → Ausgabe →
      Aufnahme) und auswerten. Vor allem der Ton: Stellen, an denen es im Stream schlecht klang, ohne dass etwas
      übersteuerte (Gain zu hoch). Je Stelle: Lautheit (LUFS), Abstand Spitze/Durchschnitt (gepresst?), Rauschen,
      Wirkung der Rauschunterdrückung. Daraus Schwellen für die geplanten Hinweise „zu heiß“ und „gepresst“ ableiten.
- [ ] Nebenbei: Bild und Ablauf gegen das Protokoll (`liedfilter.log`) legen – Liedtexte richtig ein/aus,
      Szenenwechsel, Mikros zur richtigen Zeit.
