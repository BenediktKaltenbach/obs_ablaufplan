# Regie-Plugin – Anleitung

Das Regie-Plugin besteht aus dem **Liedfilter** (Liedtexte im Stream nur für erlaubte Lieder),
dem **Ablauf-Dock** und den Stream-Deck-Tasten. Ordner und Dateien heißen weiter `liedfilter`.

## Liedfilter

Liest mit, was SongBeamer gerade projiziert (Texterkennung auf der OBS-Quelle),
vergleicht es mit der Liedbibliothek und blendet die Liedtext-Quelle in OBS nur
ein, wenn das Lied auf der Whitelist steht. Alles läuft lokal auf der CPU.

## Einrichtung (einmalig)

**Am einfachsten:** `einrichten.cmd` doppelklicken. Ein Assistent erledigt die Schritte unten
und schreibt einen Bericht (`einrichtung_bericht.txt`). Von Hand geht es so:

1. Python 3.11 oder neuer installieren, dann in diesem Ordner:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```
2. **OBS:** Werkzeuge → WebSocket-Servereinstellungen → „WebSocket-Server aktivieren“.
   Port und Passwort liest der Liedfilter selbst aus der OBS-Konfiguration.
3. **Quelle:** Die Liedtext-Quelle (NDI von SongBeamer) in OBS `Liedtexte` nennen
   oder den Namen in `einstellungen.lokal.toml` bei `[obs] quelle` eintragen
   (rechnerspezifisch, nicht im Git-Repo; `einstellungen.toml` enthält nur Vorgaben).
   Beim ersten Start legt der Liedfilter in jeder betroffenen Szene eine
   **Lesekopie** derselben Quelle an: weit außerhalb des Bildes, gesperrt,
   im Stream unsichtbar. Sie ist nötig, weil OBS eine ausgeblendete Quelle nicht
   mehr rendert – ohne sie sähe der Filter nach dem Ausblenden nur ein Standbild
   und könnte nie wieder einschalten. Nicht löschen.
4. **Bibliothek:** Standard ist `ordner = "auto"`: Der Liedordner kommt aus SongBeamer
   (`FolienBaseDir`). Nur wenn das nicht passt, in `einstellungen.lokal.toml` unter
   `[bibliothek] ordner` einen festen Pfad eintragen.
5. **Whitelist anlegen:**
   ```powershell
   .\.venv\Scripts\python.exe bibliothek.py
   ```
   Das erzeugt `whitelist.csv` (öffnet in Excel) mit einem **Vorschlag** pro Lied
   (`ja` / `nein` / `pruefen`) und Begründung. Grundlage: Angaben in der .sng-Datei
   (Copyright-Jahr, Autor, Lebensdaten) und Wikidata (Lied über Titel/erste Zeile,
   Sterbejahr der Textdichter). Gemeinfrei = Textdichter vor 71+ Jahren gestorben.
   Kirchenlieder und ihre Textdichter holt das Werkzeug zuerst mit wenigen
   Sammelabfragen in ein lokales Verzeichnis (`wikidata_lieder.json`, wird nach
   30 Tagen erneuert). Einzeln abgefragt werden nur noch Autorennamen, die dort
   fehlen – jeder Name nur einmal (`wikidata_cache.json`).
   Ohne Internet: `--ohne-internet`. Lieder, die nicht im Verzeichnis stehen,
   zusätzlich einzeln suchen (langsam, findet selten mehr): `--gruendlich`.

   Gleiche Lieder in mehreren Liederbuch-Ordnern (z. B. EG und „Feiern & Loben“)
   gelten beim Erkennen als ein Lied: Es reicht, eine der Dateien freizugeben.

   In der Spalte `erlaubt` bei jedem erlaubten Lied `ja` eintragen (in Excel:
   nach `vorschlag = ja` filtern, prüfen, ausfüllen). Das Programm trägt dort
   nie selbst etwas ein. Erneut ausführen, wenn neue Lieder dazukommen –
   Einträge in `erlaubt` und `notiz` bleiben erhalten.

## Betrieb: mit OBS starten (einmal einrichten)

1. **Liedfilter mit OBS starten:** In OBS **Werkzeuge → Skripte → „+“** und die
   Datei `liedfilter_obs.lua` aus diesem Ordner wählen. Ab dann startet der
   Liedfilter mit OBS (unsichtbar im Hintergrund) und endet mit OBS. Er blendet
   die Liedtexte beim Beenden aus.
2. **Bedienfeld:** richtet sich selbst ein. Beim ersten Beenden von OBS trägt
   der Liedfilter das Dock „Liedfilter“ in die OBS-Einstellungen ein. Die Adresse
   ergibt sich aus dem Ordner, in dem der Liedfilter liegt, auf jedem Rechner von
   selbst. Ab dem nächsten Start von OBS ist es da (sonst: **Ansicht → Docks →
   Liedfilter**). Ein von Hand angelegtes Dock mit `http://localhost:8765` wird
   übernommen. Die alte OBS-Einstellung wird einmalig als `user.ini.vor-liedfilter`
   gesichert. Das Dock wartet, bis der Liedfilter läuft, und schaltet dann selbst
   auf das Bedienfeld um.
3. **SongBeamer „Netzwerk“ einschalten:** SongBeamer schickt seine Meldungen (welches Lied,
   welches Bild, welche Folie) nur, wenn in der Werkzeugleiste „Allgemein“ ganz rechts der
   Umschaltknopf **„Netzwerk“** eingedrückt ist. Die Einstellung bleibt gespeichert. Ist er
   aus, steht im Ablauf-Dock „meldet nichts – in SongBeamer „Netzwerk“ einschalten“, und
   Bilder werden ausgeblendet.
   - Der Starter (Punkt 4) schaltet ihn vor jedem Start von selbst ein. Ausgeschaltet bleibt
     er also nur bis zum nächsten SongBeamer-Start.
   - Vor der ersten Änderung sichert der Starter die Einstellungen einmal als
     `%APPDATA%\SongBeamer\SBConfig.sfs4.vor-liedfilter`.
   - Abschalten lässt sich das mit `netzwerk_einschalten = false` unter `[songbeamer]`.
4. **SongBeamer nach OBS starten:** Zur Sicherheit startet im Autostart-Ordner nicht mehr
   SongBeamer selbst, sondern `songbeamer_starten.py` (Verknüpfung „SongBeamer“ mit
   SongBeamer-Symbol).
   - Das Skript wartet, bis OBS und der Liedfilter laufen, und startet dann SongBeamer.
     Kommt OBS nicht innerhalb von 3 Minuten, startet SongBeamer trotzdem.
   - Läuft SongBeamer schon, tut es nichts.
   - Was passiert ist, steht in `songbeamer_starten.log`.
   - Ein Neustart von OBS bei laufendem SongBeamer schadet nicht, die Meldungen kommen
     weiter.
   - Umgestellt mit `autostart_umstellen.ps1`, der alte Eintrag liegt in
     `autostart_sicherung\`. Zurück zum alten Eintrag:
     `powershell -ExecutionPolicy Bypass -File autostart_umstellen.ps1 -Zurueck`.

**SongBeamer nicht minimieren lassen:** Wird SongBeamer minimiert, ist auch das Bild auf dem Beamer
weg. Das Plugin holt SongBeamer dann sofort zurück, und zwar hinter das Programm, zu dem gewechselt
wurde. Der Beamer ist höchstens einen Augenblick schwarz. Abschalten lässt sich das im Programmfenster
unter Einstellungen → SongBeamer („Beamer-Bild beim Minimieren behalten“). Vorher kommt eine Warnung,
denn zum Wechseln in ein anderes Programm muss man nichts abschalten.

Es läuft immer nur ein Liedfilter. Ein zweiter Start bricht ab.
Von Hand starten geht weiterhin (`.\.venv\Scripts\python.exe liedfilter.py`, Ende mit Strg+C).
Für den ersten Gottesdienst `nur_protokollieren = true` setzen: Dann wird nichts
geschaltet, aber in `liedfilter.log` steht, was passiert wäre.

## Bedienfeld

- **Oben:** ob der Liedtext gerade im Stream ist (grün) und wer das gerade
  bestimmt (automatisch, von Hand, „Nie zeigen“, „Filter aus“).
- **Aktuelle Folie:** erkanntes Lied, Folie x/y, Einstufung (erlaubt, nicht
  erlaubt, unsicher, unbekannt) und der Vorschlag aus der Whitelist samt Begründung.
- **Dieses Lied – Zeigen / Ausblenden:**
  - **1. Klick** wirkt sofort und **nur für das laufende Lied**. Das endet von
    selbst bei der nächsten Leerfolie oder wenn ein anderes Lied erkannt wird.
    Wird während einer Leerfolie geklickt, gilt es für das nächste Lied.
  - **2. Klick** macht es dauerhaft: *Zeigen* setzt das Lied auf die Whitelist
    (`erlaubt = ja`), *Ausblenden* nimmt es herunter (`erlaubt = nein`). Das gilt
    für alle Dateien mit gleichem Titel und Text. In der Spalte `notiz` steht dann
    das Datum. Ist `whitelist.csv` gerade in Excel offen, kommt eine Fehlermeldung,
    und nichts wird geändert.
- **Grundeinstellung:** gilt, bis man sie wieder ändert.
  - *Automatisch*: die Whitelist entscheidet (Normalbetrieb).
  - *Nie zeigen*: alle Liedtexte bleiben aus, etwa wenn die Erkennung spinnt.
    Das ist der sichere Notschalter.
  - *Filter aus*: alle Liedtexte sind im Stream, auch nicht freigegebene
    (zweiter Klick zur Bestätigung).
  Die Reihenfolge: zuerst der Normalfall, dann die sichere Notlösung, zuletzt
  die riskante.
- **Lieder im Ablauf** (nur, wenn im Ablauf-Dock ein Ablauf geladen ist):
  - Jedes Lied des Ablaufs steht hier mit dem Text des Punkts und dem Lied aus der
    Bibliothek. Maßgeblich ist die Datei, die der Ablauf in SongBeamer öffnet.
  - Grün: steht auf der Whitelist. Rot: wird im Stream ausgeblendet.
  - Oben steht, wie viele Lieder ausgeblendet werden. So sieht man es schon vor
    dem Gottesdienst.
  - ▶ = Punkt ist gerade dran, ✓ = erledigt, blauer Rahmen = gerade erkannt.
  - „passt auch“: Weitere Lieder passen zum Text. Dann im Ablauf-Dock prüfen,
    ob das richtige Lied geöffnet wird.
  - Knopf **Freigeben** bzw. **Sperren**: setzt das Lied auf die Whitelist oder
    nimmt es herunter. Erst der **2. Klick** wirkt. Es gilt dasselbe wie beim
    2. Klick auf Zeigen/Ausblenden (alle Dateien mit gleichem Titel und Text,
    Datum in `notiz`).
- **Verlauf heute:** jedes erkannte Lied einmal, mit Einstufung und wie viele
  seiner Folien gesehen wurden. Wer vor dem Gottesdienst einmal durch die
  Ablaufliste klickt, sieht hier vorab, welche Lieder gezeigt würden und welche nicht.
  Der Verlauf wird pro Tag im Ordner `verlauf` gespeichert und übersteht einen Neustart.
  - Mit geladenem Ablauf heißt er **Sonst heute erkannt**. Er zeigt dann nur Lieder,
    die nicht im Ablauf stehen, und ist zugeklappt (Knopf „Aufklappen“).

Alle Eingriffe von Hand stehen mit `MANUELL` im Protokoll. Das Bedienfeld ist
nur auf diesem Rechner erreichbar.
## Wie entschieden wird

- **Aus** ist der Normalzustand. Eine neue Folie wird gesucht: erst Liedanfänge,
  dann Folienanfänge, dann Volltext (nur wenn nötig). Ein sicherer Treffer auf ein
  erlaubtes Lied, das kein nicht erlaubtes Lied genauso gut trifft → **ein**.
- Während ein erlaubtes Lied läuft, bleibt die Quelle sichtbar. Bei jedem
  Folienwechsel wird nur die nächste Folie dieses Lieds verglichen (unter 1 ms),
  bei Bedarf die übrigen Folien des Lieds – nicht die ganze Bibliothek. Gehört
  die Folie nicht mehr dazu → **aus**. Zur Sicherheit wird die Folie außerdem
  alle 2 s neu gelesen, auch wenn kein Wechsel bemerkt wurde.
- Eine Leerfolie (oder ein schwarzes Bild) blendet aus und beendet das Lied –
  das nächste Lied startet im Zustand „aus“. Mit Leerfolie zwischen den Liedern
  ist also nie etwas Fremdes zu sehen.
- Ohne Leerfolie, direkt von einem erlaubten zu einem nicht erlaubten Lied, ist
  dessen erste Folie für die Dauer der Prüfung samt Überblendung zu sehen (live
  gemessen: ca. 1 s).
- Schrift weiß oder schwarz wird zuverlässig gelesen; der Titel spielt keine Rolle.

## Ablauf-Dock

Ein zweites Dock **„Ablauf“** zeigt den Gottesdienst-Ablauf. Oben steht der Punkt, der
gerade dran ist, darunter die nächsten.

- **Was ein Punkt wird:** Eine Zeile der Ablauf-Datei ist ein Punkt, auch wenn sie lang oder mit Tab
  eingerückt ist. Im Zweifel steht lieber ein Punkt zu viel da als einer zu wenig. In einer Tabelle ist eine
  Tabellenzeile ein Punkt, der Name kommt in Klammern dazu: „Gebet (N. N.)“. Nur das wird einklappbarer
  **„Text (n Zeilen)“** am Punkt davor:
  - eine Word-Aufzählung, die unter einem Punkt eingerückt ist (z. B. Stichworte unter „Ansagen:“), und sehr
    weit Eingerücktes (ab zwei Tabs) – außer unter Abendmahl und außer Zeilen wie „Lied …“ oder „Segen“,
  - ausformulierter Text: eine sehr lange Zeile oder mindestens drei ganze Sätze hintereinander,
  - ein Anhang: Nach Segen und **Nachspiel** (`[ablauf] ende_stichworte`) wiederholt die nächste Zeile einen
    früheren Punkt, z. B. „Eingangsgebet“. Die Texte danach kommen zu diesen Punkten.
  - alles nach dem letzten **Nachspiel** (mit Segen davor): Dort ist der Gottesdienst zu Ende, der Rest sind Notizen
    und hängt als Text am Nachspiel. Nur Liedzeilen („Lied 44,1-3“) bleiben auch dort Punkte.
  **→ Punkt** neben einer Textzeile macht sie doch zu einem eigenen Punkt.
  Ein Ablauf, der gerade in Word offen ist, lässt sich trotzdem laden.
- **Ablauf-Datei in Word geändert:** Das Plugin merkt es nach dem Speichern in wenigen Sekunden (über OneDrive,
  sobald die Datei hier angekommen ist) und übernimmt es von selbst: neue, geänderte, verschobene und entfernte
  Zeilen. Kameras, Mikros, Lieder, Medien, eigene Punkte und gelöschte Punkte bleiben, wie sie im Dock stehen. Nennt
  eine geänderte Zeile ein anderes Lied, wird es neu zugeordnet. Läuft der Gottesdienst schon, zeigt das Dock die
  Änderungen nur an, mit **Übernehmen** und **Nicht übernehmen**.
- **KI-Nachprüfung:** Die Liste ist sofort da. Für Punkte, zu denen keine Regel eine Kategorie
  fand, fragt das Regie-Plugin danach im Hintergrund die lokale KI (Ollama, `[ablauf] ki_modell`,
  nur auf diesem Rechner; „⏳ KI prüft offene Punkte …“, etwa 30 s). Sie kennt die Kategorien
  samt Stichworten aus dem Reiter Kategorien. Ihre Vorschläge tragen ein kleines **KI** neben
  der Kategorie. Sie versteckt nie etwas: Hält sie eine Zeile für keinen eigenen Schritt, steht oben ein
  Hinweis mit **Alle entfernen** und **Alle behalten**. Umgekehrt prüft sie auch den Text unter den Punkten
  und macht daraus einen Punkt, wenn es doch einer ist (nur, solange der Gottesdienst noch nicht läuft). Was von Hand eingestellt ist, ändert sie nie. Die
  Antworten werden gemerkt (`ki_cache.json`), beim nächsten Laden sind sie sofort da.
  Findet das Plugin zu einem Lied nichts im SongBeamer-Plan (z. B. weil der Titel übersetzt ist), fragt es ebenfalls
  die KI und dann dich: „Ist vielleicht dieses Lied gemeint?“ Sie liegt öfter daneben, also bitte prüfen.
- **Kopf und Reiter:** Ganz oben bleiben immer Überschrift, Beginn und die Schalter
  (SongBeamer, Kameras, Mikros). Darunter die Reiter **Ablauf · Kategorien · Mikros · Laden**.
- **Dock „Ablauf-Einstellungen“** (freiwillig): zeigt Laden, Standard je Kategorie und Mikros
  untereinander, alles gleichzeitig. Es wird einmal von selbst in OBS eingetragen; wer es nicht
  will, schließt es (Docks-Menü) oder entfernt es – dann kommt es nicht wieder. Wieder anlegen:
  Docks → Benutzerdefinierte Browser-Docks, Name „Ablauf-Einstellungen“, Adresse
  `file:///C:/Liedfilter/dock.html?seite=einstellungen` (wartet, bis der Liedfilter läuft).
- **Handy-Bedienung** (Reiter „Handy“): immer an, geschützt durch die PIN. Das Dock zeigt zwei QR-Codes – das
  WLAN (nachdem das WLAN-Passwort einmal gespeichert ist) und die Adresse des Ablaufs – und
  die PIN. Handy ins selbe WLAN, Code mit der Kamera scannen, PIN eingeben. Das Handy bleibt
  angemeldet, bis jemand eine neue PIN vergibt oder „Alle abmelden“ drückt. Nach 5 falschen PINs
  ist das Gerät eine Minute gesperrt, danach jeweils doppelt so lange. Beenden und die
  Handy-Einstellungen gehen nur am Rechner. Ohne gleiches WLAN (z. B. mobile Daten) geht es nicht.
- Ist das Einstellungs-Dock zu sehen und läuft der Ablauf, rückt das Ablauf-Dock bei jedem neuen
  Punkt den Jetzt-Punkt ganz nach oben. Kopf und Reiter erreicht man durch Hochscrollen.

- **Ablauf laden:** im Reiter „Laden“. Angeboten werden:
  - die `.docx`- und `.txt`-Dateien aus dem Ordner bei `[ablauf] ordner` (auf dem Kirchenrechner
    `OneDrive …\Abläufe als doxc`, eingetragen in `einstellungen.lokal.toml`),
  - dazu aus dem SongBeamer-Ordner (dort liegen die `.col`) Dateien wie `261220.docx` oder
    `261220PoCo.docx` (Name beginnt mit JJMMTT). Weitere Ordner: `[ablauf] weitere_ordner`.
  - **Von selbst:** Gibt es für heute genau einen Ablauf (Datum in der ersten Zeile oder JJMMTT im
    Namen) und ist noch keiner von heute geladen, lädt das Plugin ihn beim Start und beim Tageswechsel
    selbst, mit der gespeicherten Liste, und meldet „Heutigen Ablauf geladen“. Bei zwei oder mehr
    bleibt es bei der Auswahl. Hat heute schon jemand selbst einen Ablauf geladen, tauscht es nichts.
  - Ist der geladene Ablauf von einem vergangenen Tag, steht oben ein roter Hinweis, und
    „Ablauf laden“ ist gleich aufgeklappt, mit der neuesten Datei vorgewählt. Das sieht man
    also schon beim Öffnen von OBS.
  - Beim Laden wird die Liedbibliothek frisch gelesen (ca. 2 s). Neue Lieder werden ohne
    OBS-Neustart gefunden. Mit **📁 Ordner wählen …** stellst du im Dock einen anderen Ordner ein,
  z. B. im OneDrive der Kirche. Der gilt dann, bis du einen anderen wählst. Aufbau: Die erste Zeile ist die Überschrift mit Datum und Uhrzeit, danach
  steht ein Punkt pro Zeile. Ein Beispiel liegt in `ablaeufe`.
- **Weiter – ein Knopf für alles:** Knopf **Weiter ▶** oder OBS-Hotkey **„Ablauf: Weiter“**.
  - Läuft in SongBeamer gerade das Lied des aktuellen Punkts, zeigt SongBeamer die nächste
    Folie.
  - Nach der letzten Folie geht es in zwei Schritten weiter, wie mit H und B in SongBeamer:
    - Der erste Druck blendet nur den Text aus (H), der Hintergrund bleibt.
    - Der zweite Druck schaltet auf Schwarz (B), und im Ablauf kommt der nächste Punkt.
    - Drückst du H und B direkt in SongBeamer, zieht der Ablauf genauso mit.
  - Vor dem ersten Liedtext eines Punkts prüft Weiter, ob in SongBeamer wirklich sein Lied
    offen ist und nicht schwarz.
    - Ist inzwischen etwas anderes geladen, lädt Weiter das richtige Lied neu und zeigt
      gleich die erste Folie. Auf der Taste steht dann „Lied neu laden ▶“.
    - Mitten im Lied wird nichts mehr neu geladen.
  - Nach Schwarz öffnet SongBeamer gleich das nächste Lied oder Bild aus dem Ablauf, auch wenn
    noch Punkte ohne Folien dazwischen liegen, etwa eine Lesung. Gezeigt wird es erst, wenn sein
    Punkt dran ist und du Weiter drückst.
    - Zeigt SongBeamer gerade etwas anderes, also nicht Schwarz, bleibt es, wie es ist.
    - Bei „Zurück“ wird nichts vorbereitet.
  - Psalmen öffnet der Ablauf auch dann als .sng, wenn der Punkt als Liturgie eingeordnet ist,
    sofern dort „Psalm 24“ oder eine Nummer wie „EG 712“ steht.
  - In allen anderen Fällen kommt der nächste Punkt.
  - Unter dem Knopf steht, was der nächste Druck tut. Vor dem ersten Liedtext steht dort
    „1. Folie“.
  - **Punkt überspringen** (nur Hotkey und Stream Deck; im Dock der ▶ am nächsten Punkt)
    beendet den Punkt sofort, auch mitten im Lied.
  - **◀ Zurück** geht im laufenden Lied (und in einer PowerPoint) eine Folie zurück, nach H zeigt es den
    Text wieder. Erst auf der ersten Folie, bei Schwarz oder ohne Lied geht es einen Punkt zurück. Auch als Hotkey.
  - Hotkeys belegen: OBS → Einstellungen → Hotkeys → „Ablauf: Weiter“ / „Ablauf: Zurück“ /
    „Ablauf: Punkt überspringen“.
  - Sie wirken systemweit, also auch, wenn SongBeamer vorne ist.
  - Nimm eine Tastenkombination, die SongBeamer nicht selbst benutzt, etwa
    Strg+Alt+Umschalt+F9. SongBeamer bekommt den Tastendruck nämlich auch.
  - Nicht Strg+Alt + Zahl/Buchstabe: Das ist auf deutschen Tastaturen Alt Gr, z. B. Alt Gr+8 = „[“.
- **Stream Deck:** Das eigene Plugin „Liedfilter“ (`streamdeck\de.liedfilter.streamDeckPlugin`,
  Doppelklick installiert es) bringt drei Tasten mit: **Weiter**, **Zurück** und
  **Punkt überspringen**. Dazu drei Schalter: **Automatik: SongBeamer**, **Automatik: Kameras**
  und **Automatik: Mikros**. Sie sind grün, wenn an/automatisch, und grau, wenn aus/von Hand,
  und schalten beim Druck um, wie die Schalter oben im Dock. „Pult?“ heißt: Pult nicht verbunden.
  Nach einem Update das Paket neu bauen (`streamdeck\paket_bauen.py`) und per Doppelklick
  installieren.
  - Die Weiter-Taste zeigt laufend, was der nächste Druck tut, z. B. „Folie ▶ 3“,
    „Text weg (H)“, „Schwarz + weiter“ oder den nächsten Punkt.
  - Läuft der Liedfilter nicht, steht „Liedfilter aus“ darauf.
  - Die Tasten brauchen keine Hotkeys und wirken auch, wenn SongBeamer vorne ist.
  - Nach Änderungen am Plugin: `streamdeck\paket_bauen.py` ausführen und das Paket erneut
    doppelklicken.
- **Abendmahl-Szene bei der Austeilung:** Ein Punkt mit „Austeilung“ im Text, z. B.
  „Musik zur Austeilung“, bekommt die Szene „Abendmahl“. Das gilt, obwohl er als Lied
  eingeordnet ist, damit sein Lied weiterhin in SongBeamer aufgeht. Eine am Punkt gewählte
  Kamera geht vor. Einstellbar in `einstellungen.toml` unter `[ablauf.stichwort_kameras]`.
- **Anfangs- und Schluss-Szene** (nur mit „Kameras automatisch“):
  - Jeder Ablauf beginnt mit dem Punkt **„Vor Beginn“**, Kamera „Anfang“. Im Dock steht
    „ab 9:55“ daneben.
  - 5 Minuten vor der Startzeit kommt er von selbst dran, einmal pro Ablauf. Vorher geht es
    jederzeit von Hand mit Weiter.
  - Der nächste Weiter bringt den ersten richtigen Punkt mit seiner Kamera. Ist SongBeamer
    schwarz, ist das erste Lied dann schon geöffnet.
  - Seine Kamera lässt sich am Punkt ändern wie bei jedem anderen.
  - Nach dem letzten Punkt, meist Nachspiel oder Schlusslied, kommt die Szene „Schluss“.
  - **Stream-Start:** Spätestens **20 min vor Beginn** startet der Liedfilter in OBS den Stream,
    wenn er noch nicht läuft (`[ablauf] stream_start_vor_min`, 0 = nie). Nur am Tag des Ablaufs
    und einmal pro Ablauf: Wer den Stream danach von Hand beendet, dem startet er nicht wieder.
    - Im Dock steht vorher „Stream startet automatisch um …“ mit **Heute nicht**.
    - Mit YouTube-Konto muss in OBS unter „Übertragung verwalten“ eine Übertragung vorbereitet
      sein. Läuft der Stream 30 s nach dem Start nicht, kommt ein roter Hinweis.
    - Gezeigt wird, was gerade live ist. Die Szene „Anfang“ kommt erst 5 min vor Beginn
      (`anfang_vorlauf_min`).
  - **Aufnahme folgt dem Stream** (`aufnahme_mit_stream`): Startet der Stream, startet die
    Aufnahme; endet er, endet sie. Eine von Hand gestartete Aufnahme (z. B. Probe) startet keinen
    Stream. Das ersetzt die Makros des Advanced Scene Switchers.
  - **Stream-Ende:** 20 s nach der Schluss-Szene beendet der Liedfilter in OBS den Stream und
    die Aufnahme (`[ablauf] stream_beenden_nach_s`, 0 = nie; `aufnahme_beenden`).
    - Im Dock läuft ein Countdown mit **Abbrechen – weiter senden** und **Jetzt beenden**.
      Wird ein Punkt wieder drangenommen (Zurück, ▶), ist das Stream-Ende abgebrochen.
    - Die **YouTube-Übertragung** endet nur mit, wenn sie in OBS bei „Übertragung verwalten“
      mit **„Automatisches Beenden aktivieren“** angelegt wurde (bei „Für später planen“ ist der
      Haken aus!). Dann beendet YouTube sie etwa 1 Minute nach dem Stream. Einen eigenen Befehl
      dafür hat OBS nicht.
    - Wegen der 20 s Stream-Verzögerung sehen die Zuschauer die Schluss-Szene trotzdem 20 s.
  - Einstellbar in `einstellungen.toml` unter `[ablauf]`: `anfang_szene`, `anfang_vorlauf_min`,
    `schluss_szene`. Leer heißt nicht umschalten.
- **Bild, PowerPoint oder Video an einem Punkt:** Das kleine **＋** an einem Punkt öffnet die
  **Bildauswahl** mit Suchfeld:
  - oben die Bilder, PDFs, Videos aus dem **aktuellen SongBeamer-Ablaufplan**,
  - darunter alles aus dem SongBeamer-Ordner, dem Ablauf-Ordner und `OneDrive …\Bilder`
    (`[ablauf] medien_ordner`), neueste zuerst.
  - Ein Klick hängt die Datei an. **Andere Datei …** öffnet den Windows-Dialog.
  - Die Datei steht dann eingerückt unter dem Punkt (↳).
  - Kommt der Punkt dran, öffnet SongBeamer die Datei sofort, zeigt sie aber noch nicht.
    Während der Anmoderation bleibt der Beamer also, wie er ist.
  - Der nächste Druck auf **Weiter** zeigt sie.
  - Bei PowerPoint blättert Weiter die Seiten (mit echtem SongBeamer noch nicht erprobt).
  - Nach dem letzten Bild bzw. der letzten Seite: Der nächste Druck auf Weiter **blendet das
    Bild aus** (Schwarz, Taste „Bild aus (B)“). Der Punkt läuft weiter, z. B. die Begrüßung,
    und SongBeamer öffnet schon das nächste Lied. Erst der Druck danach bringt den nächsten
    Punkt. B direkt in SongBeamer wirkt genauso.
  - **Video:** siehe unten („Video an einem Punkt“). Videos zeigt der Liedfilter wie Bilder (`kein_lied_zeigen`), außer er erkennt darin ein
    gesperrtes Lied.
  - **Mikros beim Video:** im Reiter Kategorien die Zeile **🎬 Film (Video)**, z. B. PC-Ton an,
    Kanzel aus. Gilt, solange das Video läuft; danach wieder wie vorher. Das gilt **auch, wenn die
    Mikros auf „von Hand“ stehen**. Steht der Fader eines An-Mikros (z. B. PC) bei 5 % oder
    darunter, stellt das Regie-Plugin ihn auf 24 %; sonst bleibt er. Den Fader dafür einmal lernen;
    seine Stellung kennt es erst, wenn er seit dem Start einmal bewegt wurde.
- **Strophen:** Unter jedem Lied steht die Folge als kleine Kästchen, z. B. `1 R 3 R`; der
  laufende Teil ist blau. Die Weiter-Taste (Dock und Stream Deck) nennt den nächsten Teil
  („▶ Vers 2“, „▶ Refrain“).
  - Steht im Ablauf „EG 1, 1–3“, zeigt Weiter genau diese Strophen, mit dem Refrain des Lieds
    dazwischen (wie in der Liedatei), und springt in SongBeamer passend (Hinweis „springt zu Seite …“).
    Ohne Strophenangabe gilt die Folge aus SongBeamer.
  - **✎** ändert die Folge: z. B. `1 R 2 R 4`, `1-3`, `Vers 1, Refrain, Bridge` (R = Refrain,
    B = Bridge). **↺** = wieder automatisch.
  - **⏺** (nur am laufenden Lied) nimmt die Folge auf: drücken, das Lied in SongBeamer
    durchklicken, dann **fertig**. Braucht den Knopf „Netzwerk“ in SongBeamer.
  - Durchgestrichen: Teil steht in SongBeamers Strophenfolge nicht drin und wird übersprungen.
  - Steht im Ablauf „Bild“, „Foto“, „PowerPoint“, „Präsentation“ oder „Video“, sucht der
    Liedfilter im SongBeamer-Ordner und im Ablauf-Ordner nach einer passenden Datei. Den Ordner
    „Hintergrund“ lässt er dabei aus. Einen Fund zeigt er als **Vorschlag** an. Geöffnet wird
    ein Vorschlag erst, wenn du ihn mit ✓ übernimmst. Mit ✕ entfernst du eine Datei.
- **Zwei Schalter oben. Sie sind unabhängig voneinander, je nach Gottesdienst:**
  - **SongBeamer an:** Ablauf und SongBeamer arbeiten zusammen.
    - Kommt ein Liedpunkt dran, öffnet SongBeamer das Lied. Den Text zeigt erst der nächste
      Druck auf Weiter, wie die Pfeiltaste in SongBeamer.
    - Geöffnet wird nur bei Punkten der Kategorie „Lied“ oder ohne Kategorie. Ein „Glaubens­
      bekenntnis“ (Liturgie) öffnet also kein gleichnamiges Lied.
    - Weiter blättert die Folien.
    - Ein erkanntes Lied und das Liedende (letzte Folie, dann Schwarz) schalten den Ablauf.
  - **SongBeamer aus:** SongBeamer bedienst du selbst, der Ablauf geht nur weiter, wenn du klickst.
  - **Kameras automatisch:** Beim Weiterschalten geht die Kamera des Punkts live und die des
    nächsten Punkts in die Vorschau.
  - **Kameras von Hand:** Der Ablauf schaltet keine Kamera.
- **×** ganz rechts an einem Punkt (zweimal klicken) nimmt ihn aus der Liste. Die Ablauf-Datei
  bleibt unverändert. **+ Lied/Medium** hängt Bilder, PowerPoints, Videos oder Ton an. Ein Punkt kann
  mehrere haben, Weiter zeigt sie nacheinander. Ein Lied an einem Punkt wie der Predigt wird ein eigener
  Punkt direkt danach. Ohne Suche stehen oben die Lieder aus SongBeamers Plan. Die Liste liest den Plan
  jedes Mal neu und alle 5 s, solange sie offen ist, auch mit Liedern, die eben erst über die App
  dazukamen.
- **Gelernte Kategorien:** Wurde ein Punkt (z. B. „Musik zur Austeilung“) in mindestens zwei
  Abläufen von Hand gleich eingeordnet, bekommt er diese Kategorie beim Laden von selbst. Im
  Ablauf steht dazu kein Hinweis; die Liste steht im Reiter **Kategorien** unter „Gelernt“, jede
  Regel mit × abschaltbar, dazu der Schalter „anwenden“. Von Hand Gewähltes geht immer vor.
- **Plan fotografieren** (Reiter Laden, auch am Handy): Foto des gedruckten Ablaufs → Windows-
  Texterkennung → Text prüfen und korrigieren → **Als Ablauf laden**. Erste Zeile = Überschrift mit
  Datum und Uhrzeit. Tabellen (Uhrzeit – Punkt – Person) bleiben je Zeile zusammen. Handschrift
  wird kaum erkannt. Der Scan steht danach unter „Gespeicherte Listen“.
- **Fragen als Pop-up:** Wird ein Ablauf auf diesem Rechner zum ersten Mal geladen, kommen die
  offenen Fragen als Fenster über dem ganzen Dock (nicht mehr, sobald der Gottesdienst läuft). ✕ =
  später, dann nur noch über „❓“ oben als Kasten. Was der Pfarrer im Assistenten schon beantwortet
  hat, wird nicht mehr gefragt.
- **Kamera-Fragen** (nur im Dock): „Steht heute jemand an der Kamera?“ Ja → Kamera-Automatik aus.
  Nein → Automatik an, und einmalig: Welche Kamera ist die Totale? Welche die Nah-Kamera? Wofür ist die
  Nah-Kamera da (z. B. Liturgie, Pult)? Der Rest kommt auf die Totale – eingetragen als Standard je
  Kategorie. Nochmal fragen: Reiter Kategorien → „Totale/Nah neu aufteilen …“.
- **Nahaufnahme je Kategorie** (Reiter Kategorien, „🔍“ neben der Szene): Fenster mit dem Standbild
  der Kamera, Zoom 1,2× bis 2×, gelben Rahmen an die richtige Stelle ziehen (Augen etwa auf der
  gestrichelten Linie, Luft über dem Kopf) → „Übernehmen“. Das Plugin legt in OBS die Szene
  „Nah <Kategorie>“ an: die Kamera zugeschnitten und auf die volle Größe gebracht, Liedtexte und
  Einblendungen darüber unverändert. Die Kategorie zeigt dann auf diese Szene; „Nah aus“ stellt
  zurück (die Szene bleibt in OBS). Ab etwa 2-facher Hochrechnung warnt das Dock (unscharf).
  Das Bild im Fenster läuft live mit. Ist die Kamera-Szene weder live noch in der Vorschau, legt das
  Plugin sie für die Dauer des Fensters in die Vorschau (nur im Studiomodus) und danach zurück.
  **Folgt der Kamera:** Beim Übernehmen merkt sich das Plugin das Kamerabild dazu, mit der Zeit bis zu 6 Bilder aus
  verschiedenen Kamerastellungen (nur was du bestätigst, nie selbst Nachgeführtes). Bei jedem Start und danach alle
  20 s vergleicht es das aktuelle Bild mit allen und nimmt den Mittelwert; sind sie sich nicht einig, schlägt es nur vor (markante Punkte wie Altar, Fenster, Kanten; keine KI, Leute im Bild
  stören kaum). Wurde die Kamera geschwenkt oder gezoomt und steht sie wieder still, verschiebt es den Ausschnitt,
  sodass wieder dieselbe Stelle zu sehen ist, und meldet das im Dock (**Rückgängig** möglich). Ist es nicht sicher
  oder läge die Stelle jetzt am Rand, ändert es nichts und schlägt vor: **Vorschlag übernehmen**, **Selbst
  einstellen** oder **Passt so** (das jetzige Bild kommt zu den Vergleichsbildern). Ab 5 min vor Beginn bis
  zum Ende, beim Stream und bei Aufnahme ändert sich nichts von selbst. Nahaufnahmen von vor dieser Funktion haben
  noch kein Vergleichsbild: einmal neu übernehmen.
  **Nach einem Neustart des Rechners** gilt das auch, sogar kurz vor Beginn: Was sicher wiedererkannt wird, wird
  nachgeführt. Was nicht, ist weg: Die Kategorien zeigen wieder die Kamera dahinter, die Nah-Szenen löscht das
  Plugin in OBS. Nie während eines Gottesdienstes, Streams oder einer Aufnahme.
  **Aufräumen:** Wird eine vom Plugin angelegte Nah-Szene nirgends mehr gebraucht (keine Kategorie,
  kein Punkt, kein gespeicherter Ablauf, nicht live/Vorschau), steht sie im Reiter Kategorien unter
  „Nicht mehr benutzt“; „🧹 in OBS löschen“ (zweimal klicken) entfernt sie. Von Hand angelegte
  Szenen fasst das Plugin nie an.
- **Handy-Ansicht** (über die Handy-Bedienung, oder am PC `…/ablauf?handy=1`): Reiter Ablauf,
  Kategorien (Name, Szene, Mikros) und Laden; große Zurück/Weiter-Leiste unten, immer sichtbar (die Seite
  scrollt nur innen, damit die Browserleiste sie nicht überdeckt); darüber das **Live-Bild** (was gerade
  auf Sendung ist; „Bild aus“ klappt es weg; Bildrate wählbar: „Auto“ = so viele, wie das WLAN schafft,
  höchstens 15/s, oder fest 2/5/10/15 pro Sekunde, das Handy merkt sich die Wahl). Der Stream hat
  Vorrang: Meldet OBS, dass er nicht nachkommt (Überlastung, übersprungene Bilder), läuft das Live-Bild
  30 s lang nur mit 1 Bild/s; am Bild steht dann ein gelber Hinweis. Links daneben klein die **Vorschau**
  („Als Nächstes“, grün umrandet; Live ist rot): im Studiomodus die OBS-Vorschau, sonst die Szene des
  nächsten Punkts; bei Kameras „von Hand“ ohne Studiomodus gibt es keine. Ist das Plugin kurz weg
  (OBS startet neu), zeigt das Handy „Keine Verbindung … ich versuche es weiter“ und lädt sich danach
  selbst neu; dazu
  Zurück/Weiter in der Karte des laufenden Punkts; je Punkt ▶, Szene und „+ Bild/PP/V“. Stehen die
  Kameras auf „von Hand“, zeigt das Handy keine Szenen-Auswahl. Was zur Vorbereitung gehört
  (Kategorien, Mikros einrichten, Strophen aufnehmen/ändern, Punkte verschieben/löschen, Fragen,
  Plan-Prüfung), gibt es nur am Rechner.
- **Kameras tauschen** (Reiter Kategorien, unter den Kategorien): zwei Szenen wählen, „tauschen“ –
  sie werden überall getauscht (Standard je Kategorie, Stichwort-Szenen, Punkte des geladenen
  Ablaufs). Nochmal tauschen stellt es wieder her.
- **Starter für den Pfarrer** (`Starter.exe` im OneDrive unter `<Ablauf-Ordner>\Regie-Plugin\Starter`,
  gebaut mit `starter_bauen.py`): Doppelklick öffnet den Assistenten im Browser – ohne OBS, schaltet
  nichts. Ablauf wählen, Fragen beantworten, am Ende „Möchten Sie noch etwas hinzufügen?“ (bei jedem
  Punkt „＋“: Lied, Bild oder Video suchen, mit Vorschau), dann „Ablaufplan erstellen“: die .col liegt
  neben der Ablauf-Datei, „Ordner öffnen“ zeigt sie. SongBeamer öffnet der Pfarrer selbst (Doppelklick
  auf die .col). Alles gilt über den gemeinsamen Ordner auch am Kirchenrechner. Der Starter endet,
  wenn das Browserfenster zu ist (nach einer Minute) oder mit „Beenden“.
- **Assistent für den Pfarrer:** `http://127.0.0.1:8765/assistent` (am Handy über die Handy-Adresse
  + `/assistent`). Klassisch, eine Frage pro Seite: zuerst den Gottesdienst wählen, dann Lied-Dateien
  (mit Vorschau), Strophen, Headset, Kategorien – mit **Zurück**, **Überspringen**, **Weiter**. Am
  Ende eine kurze Übersicht. Alles landet im Plan im gemeinsamen Ordner. (Wird später Teil des
  Starters im OneDrive.)
- **Fragen zum Ablauf** (Kasten oben im Reiter Ablauf, nach dem Laden): eine Frage nach der
  anderen, jede mit **Überspringen**, der ganze Kasten mit ✕ („später“, oben **❓** öffnet ihn wieder).
  - **Welche Datei?** Gibt es ein Lied in mehreren Fassungen, stehen sie nebeneinander mit den
    ersten zwei Strophen und wie oft sie früher benutzt wurden. Klick = diese Datei. Am Punkt steht
    dann „Datei: …“, **↺** fragt neu. Gleicher Text in mehreren Ordnern zählt als eine Fassung.
  - **Welche Strophen?** Bei Liedern mit 4 und mehr Strophen, wenn der Ablauf keine nennt
    (Refrain kommt wie gewohnt dazwischen). **Alle Strophen** = wie in SongBeamer.
  - **Mit Headset?** Nein → statt des Headsets geht das Kanzel-Mikro an (`[ablauf] headset_mikro`,
    `ersatz_mikro`). Die Antwort gilt für diesen Ablauf.
  - **Wer das Headset trägt** (`[ablauf] headset_personen` in `einstellungen.lokal.toml`): Steht so ein Name am
    Punkt in Klammern, z. B. „Begrüßung (Name)“, geht das Headset an. Allein genannt ersetzt es die Sprechplatz-
    Mikros der Kategorie (`sprech_mikros`: Pult, Altar, Kanzel), damit kein Doppel-Mikro offen ist. Stehen noch
    andere dabei („(Name, Lektorin)“, „(Name und …)“), kommt das Headset dazu. Die Kamera bleibt die der Kategorie.
    Am Punkt selbst Eingetragenes geht vor, und bei „ohne Headset“ gilt die Regel nicht.
  - **Was ist das für ein Punkt?** bei Punkten ohne Kategorie.
  - Steht das Lied schon im SongBeamer-Ablaufplan, gilt dessen Datei – dann wird nicht gefragt.
- **Psalmen** nimmt das Dock, wenn es sie gibt, immer im Wechsel-Format (Zeilen `##2` Pfarrer,
  `##1` Gemeinde). Gibt es davon nur eine Datei, wird nicht gefragt.
- **Lied-Statistik** (Reiter Laden, **↻**): wertet die alten SongBeamer-Pläne (.col) und Abläufe
  aus – welche Lieddatei wie oft und wofür benutzt wurde (gleiches Datum im Namen ordnet Ablauf und
  Plan einander zu). Damit ist die Wahl meistens klar und es wird gar nicht gefragt. Baut sich
  einmal pro Woche von selbst neu.
- **Gemeinsamer Ordner** `Regie-Plugin` im Ablauf-Ordner (OneDrive): Dort liegen der Plan je
  Ablauf (Lieder, Strophen, Kategorien, Bilder, Headset – mit Pfaden relativ zum Liedordner, damit
  sie auf jedem Rechner passen), die Kategorien und die Lied-Statistik. So sieht der Kirchenrechner,
  was an einem anderen Rechner eingerichtet wurde. Laufzeit (was erledigt ist) bleibt lokal.
- **Abendmahl:** Nur die **Austeilung** hat die Kategorie Abendmahl. Einsetzungsworte, Sanctus,
  Agnus Dei, Friedensgruß usw. sind Liturgie.
- **Liste speichern:** Gelöschte Punkte, geänderte Kameras/Kategorien und angehängte Bilder
  merkt sich das Dock je Ablauf-Datei (bei jeder Änderung von selbst, oder mit
  **💾 Liste speichern**). Wird dieselbe Datei wieder geladen – auch nach Änderungen an der
  Datei – gilt das wieder. Zuordnung über den Text des Punkts.
- **Abgleich mit dem SongBeamer-Ablaufplan** (bei „SongBeamer an“ alle 20 s, sonst beim Laden):
  - Gelesen wird SongBeamers aktueller Plan (`Autosave.col`, also auch Ungespeichertes).
  - Steht ein Lied dort, öffnet der Ablauf **genau diese Datei** mit ihrer Strophenfolge
    („Vers 1,Vers 2,Vers 6,STOP“), nicht den besten Treffer aus der Bibliothek. Am Punkt steht
    „SongBeamer: …“.
  - Die Folienzahl (für das Liedende) wird jedes Mal frisch aus der Datei gelesen, mit
    Strophenfolge und STOP. Geänderte Lieder zählen also sofort.
  - **Warnungen** (⚠, gelb, oben zusammengefasst) – sie blockieren Weiter nie:
    - Lied fehlt im SongBeamer-Ablaufplan. Dann öffnet der Ablauf **kein** Lied: Fehlt etwas
      dort, hat das meist einen Grund, also wird nichts aus der Bibliothek geraten. Nur wenn es
      gar keinen SongBeamer-Ablaufplan gibt, sucht er das Lied über den Titel.
    - alte Rechtschreibung im Lied (daß, läßt, muß …),
    - Strophen passen nicht: der Ablauf nennt z. B. „EG 16, 1-3“, SongBeamer zeigt andere,
      oder die Strophenfolge nennt eine Strophe, die es nicht gibt,
    - Strophen ohne Marker in der Liedatei,
    - Lieder im SongBeamer-Plan, die im Ablauf fehlen.
  - **⇄ Lieder ↔ SongBeamer** (unter den Warnungen): links der Ablauf, rechts SongBeamers Plan, dazwischen Linien.
    Passt alles, laufen alle Linien gerade (grün). Rot = über Kreuz, die Reihenfolge stimmt nicht, meist ist
    dort etwas falsch zugeordnet. Gelb umrandet = ohne Partner. Steht auf beiden Seiten an derselben Stelle genau
    eins ohne Partner, zeigt eine gestrichelte Linie den Vorschlag, **✓** übernimmt ihn. Zuordnen von Hand: links
    und rechts je einmal antippen. **＋ in Ablauf** legt ein Lied aus SongBeamer als neuen Punkt an die passende
    Stelle, **＋♪** an einem Punkt sucht ein Lied und fügt es danach ein.
  - **Video** an einem Punkt: Weiter zeigt es und startet die Wiedergabe in SongBeamer
    (wie „Präsentation starten“), OBS geht auf die Szene **Film** (`[ablauf] film_szene`).
    Der nächste Druck (**Video Stop ■**) stoppt es, macht Schwarz und schaltet zurück zur Kamera
    des Punkts; der Punkt läuft weiter. Wird das Video in SongBeamer gestoppt, geht OBS ebenfalls
    zurück. Ein Punktwechsel mitten im Video stoppt es auch. Wirken die Befehle nicht, in
    `einstellungen.lokal.toml` unter `[songbeamer]` `video_start = "Video_Play"` und
    `video_stop = "Video_Stop"` probieren.
  - **OK, ausblenden** neben einer Warnung klickt sie weg, z. B. bei einem Instrumentalstück,
    das bewusst nicht in SongBeamer steht. Das wird für diese Ablauf-Datei gemerkt.
    **„… ausgeblendete wieder zeigen“** holt alle zurück.
  - Bestimmte Folien direkt ansteuern ginge auch (SongBeamer-Befehl „SetPage“). Das ist nicht
    nötig, solange die Strophenfolge im SongBeamer-Ablaufplan stimmt.
- **▶** an einem Punkt – oder ein Klick auf eine freie Stelle des Punkts – nimmt genau diesen
  dran, auch wenn sich die Reihenfolge spontan ändert. Alles davor gilt dann als erledigt.
- **⠿ links am Punkt:** anfassen und ziehen, um die Reihenfolge zu ändern. Der laufende Punkt
  bleibt dran.
- **Lied an einem anderen Punkt** (z. B. Predigt oder Begrüßung): Das Dock fragt, ob das Lied zu diesem Punkt gehört
  oder ein neuer Punkt danach wird. Genauso im Assistenten.
- **+ Punkt** (unter der Liste): neuen Punkt unten anhängen, Kategorie wird wie beim Einlesen
  vorgeschlagen. Er ist mit „(neu)“ markiert und lässt sich danach verschieben.
- Verschieben, neue und entfernte Punkte ändern die Ablauf-Datei nicht. Sie werden für diese
  Datei gemerkt und beim nächsten Laden wieder angewandt. Kommt die Datei mit neuen Punkten
  wieder, landen die hinter ihrem Vorgänger aus der Datei.
- **⟲ Auf Anfang** (oben, zweimal klicken) macht alles wieder offen, z. B. nach dem
  Ausprobieren. Dabei wird keine Kamera geschaltet.
- **Kategorie:** Lied/Instrumental, Liturgie, Pult, Predigt, Abendmahl oder Sonstiges. Sie wird nach
  Stichworten vorgeschlagen und lässt sich im Dropdown ändern.
- **Stichwort mit Vorrang:** Ein „!“ davor geht vor allen anderen Kategorien. „!vorspiel“ bei Instrumental macht auch
  „Choralvorspiel“ instrumental. Steht davor „Lied“ („Lied 36 mit Vorspiel“), bleibt es ein Lied.
- **Kategorien bearbeiten** (Reiter „Kategorien“): Name, Farbe und Stichworte ändern (Enter),
  mit „+ Kategorie“ neue anlegen, mit × (zweimal) löschen. Die Punkte einer gelöschten Kategorie
  werden neu eingeordnet. Lied und Sonstiges lassen sich nur umbenennen. Eigene Kategorien werden
  nach Lied und vor den anderen erkannt. Gespeichert in `kategorien.json` (gilt für alle Abläufe).
- **Kamera:** Gemeint ist die OBS-Szene, die **sofort live** geht, wenn der Punkt dran ist.
  Im Studiomodus liegt die Kamera des **nächsten** Punkts schon vorher in der **Vorschau**. Im
  Dock steht dann „Vorschau: …“ an dem Punkt. Live geschaltet wird trotzdem direkt und nicht
  durch Überblenden der Vorschau. Wählst du zwischendurch von Hand eine andere Vorschau, stört
  das also nicht. Abschalten: `[ablauf] vorschau = false`.
  Ohne eigene Wahl gilt die Standardkamera der Kategorie. Die stellst du im Dock unter
  „Standardkamera je Kategorie“ ein.
- **Sprung zum erkannten Lied** (bei „SongBeamer an“): Erkennt der Liedfilter ein Lied, das
  im Ablauf weiter unten steht (♪), springt der Ablauf dorthin.
  - Das passiert nie vor der Startzeit und nie an einem anderen Tag als dem im Ablauf.
    Durchklicken vor dem Gottesdienst schaltet also nichts.
- **Startzeit:** Die Uhrzeit aus der Überschrift steht oben im Dock und lässt sich dort
  ändern. Sie wird in den Text der Szene „Anfang“ übernommen, aus „Um 10:00 geht es los“
  wird also die richtige Uhrzeit.
- Der Probebetrieb des Liedfilters gilt nicht für das Ablauf-Dock: Kameras werden immer
  geschaltet.

### Mikrofone (Pult, Yamaha 01V96 per USB-MIDI)

- **Am Pult einmalig:** DIO/SETUP → MIDI/HOST: Rx/Tx Port **USB 1**. MIDI → SETUP: Control
  Change **Tx und Rx** an (ohne Rx liest der Liedfilter nur mit, schaltet aber nichts). Die ON-Tasten senden dann Control Change (z. B. CC 70 auf
  MIDI-Kanal 1).
- **Kanäle (Aliase)** pflegst du im Dock unter **„Mikrofone (Pult)“**: Name (z. B. „Kanzel“)
  und Kanalnummer (nur zur Erinnerung). Dann **Lernen** klicken und am Pult die ON-Taste dieses
  Kanals drücken. Erst ein gelernter Kanal kann geschaltet und überwacht werden. Mit
  **einschalten/ausschalten** probierst du es aus.
- **Je Kategorie** klickst du an, welcher Kanal an oder aus sein soll (– → an → aus → –).
  Was auf – steht, wird nicht angefasst.
- **Schalter „Mikros“ oben:**
  - **automatisch:** Kommt ein Punkt dran, gehen seine Kanäle sofort an. Ausgeschaltet wird
    erst nach der eingestellten Zeit (Standard 3 s), damit kein Wort abgeschnitten wird. Kommt
    vorher ein Punkt, der den Kanal braucht, bleibt er an.
  - **von Hand:** Es wird nichts geschaltet. Im Kasten „Jetzt“ steht nur eine Warnung, wenn ein
    Kanal anders steht als die Kategorie verlangt.
- Den Zustand kennt der Liedfilter, sobald die ON-Taste einmal gedrückt oder geschaltet wurde.
  Davor steht „?“, und es gibt dafür keine Warnung.
- Gespeichert in `mischpult.lokal.json` (je Rechner, nicht im Repo; `mischpult.json` ist die Vorlage). Abschalten:
  `[mischpult] aktiv = false`.
- Zum Mitlesen ohne OBS: `.\.venv\Scripts\python.exe mischpult.py 60`. Das geht nur, solange der
  Liedfilter das Pult nicht selbst geöffnet hat.

### Handy-App „Regie“ (Entwurf)
Am Handy `http://<Rechner>:8766/app` (PIN aus dem Dock, Reiter „Handy“). Drei Teile, umschalten durch
Wischen nach links/rechts oder oben antippen:
- **Ablauf:** die bekannte Handy-Ansicht. Kategorien und Laden sind am Handy kleine Knöpfe im Kopf statt Reiter. Das Live-Bild lädt nur, solange dieser Teil zu sehen ist.
- **Ton:** die Kanäle aus dem Reiter Mikros (Name + Pult-Kanal 1–32). Je Kanal Fader, ON und „EQ · Details“.
  Fader oder Wert antippen, dann rechts am **Feinregler** langsam ziehen (▲/▼ = ein Schritt, „fein/grob“).
  Fader bewegen sich nur über den Feinregler, nie durch Antippen. Unten: 2 Kanäle weiter/zurück (oder auf der
  Anzeige wischen), ☰ = Auswahl und Reihenfolge (je Gerät), neuer Kanal, Kanäle nebeneinander,
  Raum-Busse lernen. „A“ = die Automatik schaltet diesen Kanal (ON von Hand fragt nach).
  Detailseite: EQ (4 Bänder, G/F/Q) mit Kurve, EQ an/aus, ATT, Pan, Raum + Stream / nur Stream (fragt nach).
  „?“ = Wert noch unbekannt. Das Plugin fragt alle Kanäle beim Öffnen und alle 20 s ab, für alles, dessen
  Abfrage-Adresse es kennt – die lernt es von selbst, sobald am Pult so ein Regler einmal bewegt wird.
  OBS-Audioquellen (z. B. Focusrite) lassen sich im ☰ als Kanal dazunehmen (Lautstärke, stumm); in ihren
  Details hört man mit 🎧 den Stream-Ton live (Einrichtung: `KIRCHENRECHNER_TODO.md` 6h).
  Beim ersten Start bietet die App an, sie auf den Startbildschirm zu legen.
- **Mikro-Gruppen (Dock, Reiter Mikros):** „+ Gruppe“ (z. B. Band), Mikros antippen = Mitglied. Beim
  „+ Mikro“ an Punkten und Kategorien steht dann „👥 Band an/aus“ und trägt alle Mikros der Gruppe ein.
- **Ansicht merken:** ☰ → Name → „Merken“: Reihenfolge, ausgeblendete Kanäle und Breite, im Plugin
  gespeichert, auf jedem Gerät mit „Übernehmen“ abrufbar. Am Pult ändert das nichts.
  Was offen und ausgewählt ist, merkt sich die App von selbst. Auf einem neuen Gerät oder unter einer anderen
  Adresse fängt sie mit der zuletzt benutzten Ansicht an.
- **Gruppen:** ☰ → Gruppen → Name → ＋, dann die Kanäle antippen. Eigener Streifen: ON schaltet alle, der Regler
  schiebt alle Fader gleich weit (Fader ganz unten bleiben unten). Dieselben Gruppen wie im Dock-Reiter Mikros.
- **Pult-Szenen laden:** ☰ → Nummer und Name eintragen → „Laden“. Ändert sofort alle Kanäle. Am Pult muss
  MIDI → SETUP → Program Change **Rx** an sein; die App sagt, wenn sich nichts geändert hat.
- **EQ-Vorlagen:** in den Details eines Kanals „EQ merken“ (z. B. „Sprache“), bei einem anderen Kanal
  „Anwenden“ (nach Rückfrage, setzt nur abweichende EQ-Werte).
- **Android-App:** Dritter QR-Code im Dock (Handy-Bedienung) → Regie.apk herunterladen, installieren
  (einmal „Installieren aus dieser Quelle“ erlauben), Adresse eingeben (steht unter dem QR-Code).
  Vollbild, Bildschirm bleibt an. Die Seiten kommen vom Rechner, sind also immer aktuell. Gibt es eine
  neue APK, meldet die App „Neue Version“ – ein Tipp holt sie. Gebaut wird sie auf GitHub
  (`.github/workflows/android.yml`, bei Änderungen in `android/`) nach `apk/`; per `git pull` kommt
  sie auf den Kirchenrechner. Werte mit ≈ sind aus dem
  Handbuch umgerechnet. Das Pult spricht die App über die Werks-CC-Tabelle an (`pult_tabelle.py`),
  Raum-Busse werden einmal gelernt (`mischer.json`).
- **SongBeamer:** Folien des laufenden Lieds, aktuelle mit Rahmen; antippen = diese Folie. Unten
  ☰ Plan (anderes Lied laden), H (nur Hintergrund), B (schwarz).

#### Monitor-Mix für die Band
Eine eigene kleine Seite (`/monitor`), mit der die Band ihren Monitor selbst abmischt. Ein Monitor
läuft meist über Aux 1 oder Aux 2.
- **Zugang:** Im Dock (Reiter Handy) steht in einer eigenen Reihe der QR-Code „Monitor-Mix für die Band“.
  Er braucht keine PIN, erlaubt aber nur die Aux-Wege: keine ON-Tasten, keinen Stream, keinen Ablauf.
  In der Seite zeigt **QR-Code** denselben Code zum Weiterzeigen. **Neuer Band-Code** im Dock macht alle alten
  Codes ungültig.
- **Bedienung:** Oben den Aux wählen (das Handy merkt ihn sich). Passen nicht alle Mikros nebeneinander, seitlich wischen oder ‹ › tippen. Ganz rechts steht ＋ Mikro. Je Mikro Fader und AN/AUS. AUS stellt
  den Aux-Weg auf −∞ und merkt den Wert, AN holt ihn zurück. Die ON-Taste des Kanals bleibt, wie sie ist.
- **Welche Mikros:** zuerst die, die auf diesem Aux schon offen sind, dann die, die im heutigen Ablauf
  vorkommen. **＋ Mikro** nimmt weitere dazu (nur auf diesem Handy).
- **Aus der Regie-App:** Ton → Speaker „Bus/Aux ›“ → am Aux-Regler „Monitor ›“.
- Die Adressen der Aux-Wege stammen aus einem freien Projekt (kryops/01v96-remote) und sind am Pult noch
  zu prüfen.

Test ohne OBS: `.\.venv\Scripts\python.exe test_ablauf.py`, `test_mischer.py`

## Test ohne OBS

```powershell
.\.venv\Scripts\python.exe test_offline.py
```
