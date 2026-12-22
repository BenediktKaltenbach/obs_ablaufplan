"""Nahaufnahme je Kategorie: ein gezoomter Ausschnitt einer Kamera-Szene als eigene OBS-Szene.

Im Dock (Reiter Kategorien, „🔍“) waehlt man die Ausgangs-Szene (z. B. „Kamera 1“), die Zoomstufe
(1,5-fach ...) und schiebt den Rahmen im Kamerabild an die richtige Stelle. Daraus entsteht die
Szene „Nah <Kategorie>“:

- die Kamera-Quelle der Ausgangs-Szene, zugeschnitten (Crop in Quell-Pixeln) und auf die ganze
  Leinwand gestreckt (Bounds „Stretch“ = gleiches Seitenverhaeltnis, weil der Ausschnitt 16:9 ist),
- alle anderen Elemente der Ausgangs-Szene (Liedtexte, Einblendungen, Lesekopie) unveraendert
  darueber - sie werden NICHT mitgezoomt.

Die normalen Kamera-Szenen bleiben, wie sie sind. Die Kategorie zeigt danach auf die neue Szene;
„aus“ stellt sie zurueck. Nur aus dem Hauptfaden aufrufen (OBS-Verbindung).
"""

from __future__ import annotations

KAMERA_ARTEN = ("dshow_input", "av_capture_input", "v4l2_input", "decklink-input", "ndi_source", "droidcam",
                "mediasource", "ffmpeg_source", "vlc_source", "browser_source")
ZOOM_STUFEN = (1.2, 1.4, 1.6, 1.8, 2.0)
UNSCHARF_AB = 2.0  # so viel Hochskalierung (Leinwand / Quell-Pixel) sieht man deutlich
SZENEN_PRAEFIX = "Nah "

# Felder von GetSceneItemTransform, die man nicht setzen darf (werden berechnet)
NUR_LESEN = ("width", "height", "sourceWidth", "sourceHeight")


def _bits(alignment: int) -> tuple[float, float]:
    """OBS-Ausrichtung -> Anteil (0 links/oben, 0.5 Mitte, 1 rechts/unten) des Ankerpunkts."""
    a = int(alignment)
    fx = 0.0 if a & 1 else 1.0 if a & 2 else 0.5
    fy = 0.0 if a & 4 else 1.0 if a & 8 else 0.5
    return fx, fy


def anzeige(t: dict) -> tuple[float, float, float, float]:
    """Wo das Element auf der Leinwand zu sehen ist: (x, y, Breite, Hoehe) - fuer die
    sichtbaren (zugeschnittenen) Quell-Pixel. ValueError bei Drehung oder ohne Groesse."""
    if abs(float(t.get("rotation", 0) or 0)) > 0.01:
        raise ValueError("Die Kamera ist in OBS gedreht – das wird nicht unterstützt")
    cw = float(t["sourceWidth"]) - float(t.get("cropLeft", 0)) - float(t.get("cropRight", 0))
    ch = float(t["sourceHeight"]) - float(t.get("cropTop", 0)) - float(t.get("cropBottom", 0))
    if cw <= 0 or ch <= 0:
        raise ValueError("Die Kamera liefert gerade kein Bild (Größe 0)")
    art = str(t.get("boundsType", "OBS_BOUNDS_NONE"))
    px, py = float(t.get("positionX", 0)), float(t.get("positionY", 0))
    if art == "OBS_BOUNDS_NONE":
        dw, dh = cw * abs(float(t.get("scaleX", 1))), ch * abs(float(t.get("scaleY", 1)))
        fx, fy = _bits(t.get("alignment", 5))
        return px - fx * dw, py - fy * dh, dw, dh
    bw, bh = float(t.get("boundsWidth", 0)), float(t.get("boundsHeight", 0))
    if art == "OBS_BOUNDS_STRETCH":
        dw, dh = bw, bh
    else:
        s = {"OBS_BOUNDS_SCALE_INNER": min(bw / cw, bh / ch), "OBS_BOUNDS_SCALE_OUTER": max(bw / cw, bh / ch),
             "OBS_BOUNDS_SCALE_TO_WIDTH": bw / cw, "OBS_BOUNDS_SCALE_TO_HEIGHT": bh / ch,
             "OBS_BOUNDS_MAX_ONLY": min(1.0, bw / cw, bh / ch)}.get(art)
        if s is None:
            raise ValueError(f"Unbekannte Begrenzung {art}")
        dw, dh = cw * s, ch * s
    fx, fy = _bits(t.get("alignment", 5))            # Box am Ankerpunkt
    bx, by = px - fx * bw, py - fy * bh
    gx, gy = _bits(t.get("boundsAlignment", 0))      # Inhalt in der Box
    return bx + gx * (bw - dw), by + gy * (bh - dh), dw, dh


def ausschnitt(zoom: float, mx: float, my: float, breite: float, hoehe: float,
               rahmen: tuple[float, float, float, float] | None = None) -> tuple[float, float, float, float]:
    """Rechteck (x, y, b, h) auf der Leinwand: 1/zoom der Leinwand, Mitte bei (mx, my) (0..1),
    so verschoben, dass es ganz auf der Leinwand und - wenn angegeben - im Kamerabild liegt."""
    zoom = max(1.0, float(zoom))
    b, h = breite / zoom, hoehe / zoom
    x0, y0, x1, y1 = 0.0, 0.0, float(breite), float(hoehe)
    if rahmen:
        rx, ry, rw, rh = rahmen
        x0, y0, x1, y1 = max(x0, rx), max(y0, ry), min(x1, rx + rw), min(y1, ry + rh)
    if x1 - x0 < b or y1 - y0 < h:  # Kamerabild kleiner als der Ausschnitt: so gross wie moeglich
        f = min((x1 - x0) / b, (y1 - y0) / h)
        b, h = b * f, h * f
    x = min(max(mx * breite - b / 2, x0), x1 - b)
    y = min(max(my * hoehe - h / 2, y0), y1 - h)
    return x, y, b, h


def crop_fuer(t: dict, sel: tuple[float, float, float, float]) -> tuple[dict, float]:
    """Crop (Quell-Pixel) fuer das Kamera-Element, damit genau sel (Leinwand) zu sehen ist,
    und die Hochskalierung (Leinwand-Pixel je Quell-Pixel, wenn es die ganze Leinwand fuellt)."""
    dx, dy, dw, dh = anzeige(t)
    cl, ct = float(t.get("cropLeft", 0)), float(t.get("cropTop", 0))
    cw = float(t["sourceWidth"]) - cl - float(t.get("cropRight", 0))
    ch = float(t["sourceHeight"]) - ct - float(t.get("cropBottom", 0))
    fx, fy = cw / dw, ch / dh  # Quell-Pixel je Leinwand-Pixel
    x, y, b, h = sel
    sx0, sy0 = cl + (x - dx) * fx, ct + (y - dy) * fy
    sx1, sy1 = sx0 + b * fx, sy0 + h * fy
    sw, sh = float(t["sourceWidth"]), float(t["sourceHeight"])
    crop = {"cropLeft": max(0, round(sx0)), "cropTop": max(0, round(sy0)),
            "cropRight": max(0, round(sw - sx1)), "cropBottom": max(0, round(sh - sy1))}
    return crop, 1.0 / fx  # wird spaeter mit dem Zoom multipliziert


def kamera_element(elemente: list[dict]) -> dict | None:
    """Das Kamera-Element einer Szene: eine Kamera-/NDI-/Medienquelle (die groesste), sonst das
    groesste Element, das keine Szene/Gruppe/Text ist. Lesekopien (weit ausserhalb) zaehlen nicht."""
    def flaeche(e: dict) -> float:
        try:
            _, _, w, h = anzeige(e["sceneItemTransform"])
            return w * h
        except (ValueError, KeyError, ZeroDivisionError):
            return 0.0
    def sichtbar(e: dict) -> bool:
        return e.get("sceneItemTransform", {}).get("positionX", 0) > -10000 and e.get("sceneItemEnabled", True)
    kandidaten = [e for e in elemente if sichtbar(e) and not e.get("isGroup") and e.get("inputKind")]
    kameras = [e for e in kandidaten if str(e.get("inputKind")).startswith(KAMERA_ARTEN)]
    rest = [e for e in kandidaten if not str(e.get("inputKind")).startswith(("text_", "image_source", "color_source"))]
    for liste in (kameras, rest):
        liste = [e for e in liste if flaeche(e) > 0]
        if liste:
            return max(liste, key=flaeche)
    return None


def szene_bauen(anfrage, basis: str, ziel: str, zoom: float, mx: float, my: float) -> dict:
    """Szene ziel aus basis bauen (anlegen oder neu fuellen). anfrage(typ, daten) -> dict.
    Rueckgabe: {"kamera": Quellname, "hochskalierung": float, "ausschnitt": (x, y, b, h)}.
    ValueError mit Klartext, wenn es nicht geht."""
    if not ziel or ziel == basis:
        raise ValueError("Ungültiger Szenenname")
    video = anfrage("GetVideoSettings", None)
    breite, hoehe = float(video["baseWidth"]), float(video["baseHeight"])
    elemente = anfrage("GetSceneItemList", {"sceneName": basis})["sceneItems"]
    kam = kamera_element(elemente)
    if kam is None:
        raise ValueError(f"In „{basis}“ keine Kamera-Quelle gefunden")
    t = kam["sceneItemTransform"]
    sel = ausschnitt(zoom, mx, my, breite, hoehe, anzeige(t))
    crop, je_pixel = crop_fuer(t, sel)
    hochskalierung = je_pixel * (breite / sel[2])
    szenen = {s["sceneName"] for s in anfrage("GetSceneList", None)["scenes"]}
    if ziel in szenen:
        for e in anfrage("GetSceneItemList", {"sceneName": ziel})["sceneItems"]:
            anfrage("RemoveSceneItem", {"sceneName": ziel, "sceneItemId": e["sceneItemId"]})
    else:
        anfrage("CreateScene", {"sceneName": ziel})
    # OBS liefert die Elemente von unten nach oben; CreateSceneItem legt oben drauf
    for e in sorted(elemente, key=lambda e: e.get("sceneItemIndex", 0)):
        neu = anfrage("CreateSceneItem", {"sceneName": ziel, "sourceName": e["sourceName"],
                                          "sceneItemEnabled": bool(e.get("sceneItemEnabled", True))})["sceneItemId"]
        if e is kam:
            tr = {"positionX": 0.0, "positionY": 0.0, "rotation": 0.0, "scaleX": 1.0, "scaleY": 1.0,
                  "alignment": 5, "boundsType": "OBS_BOUNDS_STRETCH", "boundsAlignment": 0,
                  "boundsWidth": breite, "boundsHeight": hoehe, **crop}
        else:
            tr = {k: v for k, v in e["sceneItemTransform"].items() if k not in NUR_LESEN}
            if tr.get("boundsType") == "OBS_BOUNDS_NONE":  # OBS lehnt Bounds 0 x 0 ab
                tr.pop("boundsWidth", None)
                tr.pop("boundsHeight", None)
        anfrage("SetSceneItemTransform", {"sceneName": ziel, "sceneItemId": neu, "sceneItemTransform": tr})
    return {"kamera": kam["sourceName"], "hochskalierung": hochskalierung, "ausschnitt": sel}
