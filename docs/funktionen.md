# Funktionen im Überblick

Alle Bilder zeigen erfundene Beispieldaten. Die Lieder darin sind gemeinfrei.

## Ablauf-Dock

![Ablauf-Dock in OBS](bilder/dock-ablauf.jpg)

Das Dock „Ablauf“ sitzt in OBS (oder im Programmfenster „Regie“) und zeigt den Gottesdienst
Punkt für Punkt.

- **Kopf:** Titel und Beginn des Gottesdienstes, dazu drei Schalter, jeweils „automatisch“ oder
  „von Hand“:
  - **SongBeamer:** öffnet zu jedem Punkt das richtige Lied oder Medium.
  - **Kameras:** schaltet die Szene des Punkts live und legt die nächste in die Vorschau.
  - **Mikros:** schaltet am Pult die Mikros des Punkts.
- **Jetzt:** Der laufende Punkt, gelb umrandet. Darin die Strophenfolge (z. B. 1 2 3 4), die
  Szene, die Mikros und der große **Weiter**-Knopf. Unter „Weiter“ steht, was als Nächstes passiert.
- **Als Nächstes:** Die übrigen Punkte. Der nächste ist gelb gestrichelt umrandet. Liegt seine
  Kamera schon in der OBS-Vorschau, steht dort „Vorschau: …“.
- Jeder Punkt hat eine Kategorie (farbiger Rand links). Die Kategorie bestimmt Szene und Mikros.
  Am Punkt kann man beides ändern, Punkte verschieben (⠿), entfernen (×) oder sofort starten (▶).
- **+ Lied/Medium:** Lied, Bild, PowerPoint, Video oder Ton an einen Punkt hängen.
- Weitere Reiter: **Kategorien** (Stichworte, Standard-Szene, Standard-Mikros, Nahaufnahmen),
  **Mikros** (Kanäle per Tastendruck am Pult anlernen, Gruppen, Namen für diesen Gottesdienst), **Laden** (Ablauf-Datei
  wählen) und **Handy** (Fernbedienung einschalten, PIN, QR-Codes).

Prüfungen laufen im Hintergrund: Fehlt ein Lied im SongBeamer-Ablaufplan oder stimmt eine
Strophe nicht, erscheint eine Warnung. Weiter funktioniert trotzdem.

## Liedfilter

![Bedienfeld des Liedfilters](bilder/liedfilter-panel.png)

Das Dock „Liedfilter“ zeigt, welches Lied gerade erkannt ist und ob sein Text in den Stream darf.

- **Dieses Lied:** Der erste Klick auf „Zeigen“ oder „Ausblenden“ gilt nur für das laufende Lied.
  Der zweite Klick setzt es dauerhaft auf die Whitelist bzw. nimmt es herunter.
- **Grundeinstellung:** „Automatisch“ (die Whitelist entscheidet), „Nie zeigen“ oder „Filter aus“.
- **Lieder im Ablauf:** Schon vor dem Gottesdienst sieht man, welche Lieder ausgeblendet würden,
  und kann sie freigeben.

## App für Handy und Tablet

Dieselbe Oberfläche gibt es als Web-App im Browser (`/app`) und als Android-App. Auf dem Tablet
stehen die drei Teile nebeneinander, am Handy wischt man zwischen ihnen.

![App auf dem Tablet](bilder/app-tablet.jpg)

<table>
<tr>
<td><img src="bilder/handy-ablauf.jpg" width="250" alt="Ablauf am Handy"></td>
<td><img src="bilder/handy-ton.jpg" width="250" alt="Ton am Handy"></td>
<td><img src="bilder/handy-songbeamer.jpg" width="250" alt="SongBeamer am Handy"></td>
</tr>
<tr><td>Ablauf</td><td>Ton</td><td>SongBeamer</td></tr>
</table>

- **Ablauf:** wie im Dock, kompakter. Unten ein kleines Live-Bild aus OBS und daneben die
  Vorschau. Die Bildrate passt sich dem WLAN an, und der Stream hat immer Vorrang.
- **Ton:** Fader, ON-Tasten und Pegel des Mischpults. „Nur Godi“ zeigt nur die Kanäle, die im
  heutigen Ablauf vorkommen. Farbig hinterlegt ist, was der laufende Punkt an haben will,
  gestrichelt, was als Nächstes kommt. Gruppen (z. B. „Raum“) bewegen mehrere Kanäle zusammen.
  Dazu EQ je Kanal, EQ-Vorlagen und Abhören über das Handy.
- **SongBeamer:** Die Folien des laufenden Lieds als Kacheln zum Antippen. Die aktuelle Folie ist
  gelb umrandet, die nächste laut Ablauf gestrichelt. Unten der Ablaufplan von SongBeamer, H
  (Text aus, Hintergrund bleibt) und B (Bild aus). Bilder, PowerPoint, Videos und Ton lassen sich
  zeigen bzw. abspielen, auch direkt vom Handy hochgeladen.

Die App braucht eine PIN. Sie läuft nur im eigenen WLAN, nicht über das Internet.

**Monitor-Mix für die Band:** eine eigene kleine Seite, mit der Musiker ihren Monitor-Weg (Aux)
selbst abmischen: nur Fader und An/Aus je Mikro, zuerst die Mikros, die schon auf dem Monitor
liegen oder im Gottesdienst vorkommen. Sie hat einen eigenen QR-Code ohne PIN, der nur diese Seite
öffnet. Stream, Raum und Ablauf bleiben unberührt.

## Weitere Teile

- **Programmfenster „Regie“:** ein eigenes Fenster mit den Bereichen Live, Vorbereiten und
  Einstellungen. Es startet das Plugin mit, falls es noch nicht läuft. An einem zweiten Rechner
  findet es das Plugin im Netz.
- **Assistent:** stellt die offenen Fragen zu einem neuen Ablauf einzeln, eine pro Seite (welches
  Lied ist gemeint, welche Strophen, Headset ja oder nein).
- **Starter für die Vorbereitung:** eine kleine `Starter.exe`, mit der man den Ablauf ohne OBS
  vorbereiten und einen passenden SongBeamer-Ablaufplan (`.col`) erzeugen kann.
- **Stream Deck:** Tasten für Weiter, Zurück, Punkt überspringen, die Automatik-Schalter und
  SongBeamer (Folie vor/zurück, nächstes Lied, H, B), jeweils mit Zustand.
- **Nahaufnahmen:** je Kategorie ein Ausschnitt aus dem Kamerabild, als eigene OBS-Szene angelegt.
- **Übersteuerung im Stream:** `ton.py` warnt, wenn der Ton im Stream übersteuert.
