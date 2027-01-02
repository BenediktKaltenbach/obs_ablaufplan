"""Nahaufnahmen der Kamera nachfuehren (Nutzer, 02.01.2027).

Beim Einstellen einer Nahaufnahme (🔍) merkt sich das Plugin ein Standbild der Kamera-Quelle als Vorlage. Spaeter
vergleicht es das aktuelle Bild mit der Vorlage (markante Punkte, ORB + RANSAC, keine KI): Wurde die Kamera
geschwenkt oder gezoomt, ergibt das eine Aehnlichkeitsabbildung (Verschiebung, Zoom, kleine Drehung). Damit wird
der Rahmen der Nahaufnahme so verschoben und skaliert, dass wieder dieselbe Stelle zu sehen ist.

Alles hier ist reine Rechnerei ohne OBS: Bilder kommen als JPEG/PNG-Bytes, Rahmen in normierten Koordinaten der
Kamera-Quelle (0..1). OpenCV fehlt -> VERFUEGBAR = False, das Plugin faellt auf das alte Verhalten zurueck.
"""

from __future__ import annotations

import math

try:
    import cv2
    import numpy as np
    VERFUEGBAR = True
except ImportError:  # pragma: no cover - ohne OpenCV kein Nachfuehren
    cv2 = np = None
    VERFUEGBAR = False

BREITE = 960          # so breit holt das Plugin die Standbilder
MERKMALE = 2000       # ORB-Punkte je Bild
SICHER_PUNKTE = 40    # so viele passende Punkte (nach RANSAC) = sicher
SICHER_ANTEIL = 0.30  # ... und mindestens dieser Anteil der Zuordnungen passt
UNSICHER_PUNKTE = 15  # darunter: gar keine Aussage
MAX_DREHUNG = 3.0     # Grad; mehr dreht eine Kamera auf dem Stativ nicht -> eher Fehlzuordnung
ZOOM_SPANNE = (0.5, 2.0)
GLEICH_VERSCHIEBUNG = 0.01  # unter 1 % der Bildbreite gilt als unverschoben
GLEICH_ZOOM = 0.02
MAX_NAH_ZOOM = 2.0    # wie beim Einstellen: mehr wird unscharf


def bild(daten: bytes):
    """JPEG/PNG -> Graustufenbild (numpy) in BREITE, None wenn unlesbar oder fast einfarbig (Kamera aus/schwarz)."""
    if not VERFUEGBAR or not daten:
        return None
    b = cv2.imdecode(np.frombuffer(daten, np.uint8), cv2.IMREAD_GRAYSCALE)
    if b is None or b.size == 0:
        return None
    if b.shape[1] != BREITE:
        b = cv2.resize(b, (BREITE, round(b.shape[0] * BREITE / b.shape[1])), interpolation=cv2.INTER_AREA)
    if float(b.std()) < 6.0:
        return None
    return b


def vergleichen(vorlage, aktuell) -> dict:
    """Wie hat sich die Kamera von vorlage nach aktuell bewegt?
    -> {"sicher": bool, "aussage": bool, "punkte": n, "anteil": f, "m": 2x3-Liste (Vorlage->aktuell, Pixel),
        "zoom": f, "dx": f, "dy": f (Anteil der Bildbreite/-hoehe), "drehung": Grad, "gleich": bool}"""
    leer = {"sicher": False, "aussage": False, "punkte": 0, "anteil": 0.0, "m": None, "zoom": 1.0, "dx": 0.0,
            "dy": 0.0, "drehung": 0.0, "gleich": False}
    if vorlage is None or aktuell is None:
        return leer
    orb = cv2.ORB_create(MERKMALE)
    k1, d1 = orb.detectAndCompute(vorlage, None)
    k2, d2 = orb.detectAndCompute(aktuell, None)
    if d1 is None or d2 is None or len(k1) < UNSICHER_PUNKTE or len(k2) < UNSICHER_PUNKTE:
        return leer
    paare = cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(d1, d2, k=2)
    gut = [p[0] for p in paare if len(p) == 2 and p[0].distance < 0.75 * p[1].distance]
    if len(gut) < UNSICHER_PUNKTE:
        return {**leer, "punkte": len(gut)}
    a = np.float32([k1[m.queryIdx].pt for m in gut])
    b = np.float32([k2[m.trainIdx].pt for m in gut])
    m, maske = cv2.estimateAffinePartial2D(a, b, method=cv2.RANSAC, ransacReprojThreshold=4.0,
                                           maxIters=4000, confidence=0.995)
    if m is None:
        return {**leer, "punkte": len(gut)}
    passend = int(maske.sum()) if maske is not None else 0
    anteil = passend / len(gut)
    zoom = math.hypot(m[0, 0], m[1, 0])
    drehung = math.degrees(math.atan2(m[1, 0], m[0, 0]))
    h, w = vorlage.shape[:2]
    # Verschiebung der Bildmitte
    mx, my = m @ np.array([w / 2, h / 2, 1.0])
    dx, dy = (mx - w / 2) / w, (my - h / 2) / h
    plausibel = abs(drehung) <= MAX_DREHUNG and ZOOM_SPANNE[0] <= zoom <= ZOOM_SPANNE[1]
    aussage = plausibel and passend >= UNSICHER_PUNKTE
    return {"sicher": aussage and passend >= SICHER_PUNKTE and anteil >= SICHER_ANTEIL, "aussage": aussage,
            "punkte": passend, "anteil": round(anteil, 3), "m": m.tolist(), "zoom": float(zoom),
            "dx": float(dx), "dy": float(dy), "drehung": float(drehung),
            "gleich": abs(dx) < GLEICH_VERSCHIEBUNG and abs(dy) < GLEICH_VERSCHIEBUNG and abs(zoom - 1) < GLEICH_ZOOM}


def rahmen_abbilden(rahmen: tuple[float, float, float, float], m: list, breite: int, hoehe: int):
    """Rahmen (u0, v0, u1, v1, normiert in der Quelle) mit m (Pixel eines Bilds breite x hoehe) abbilden.
    Seitenverhaeltnis bleibt, Drehung wird ignoriert (Mitte + Groesse). -> neuer Rahmen (normiert)."""
    u0, v0, u1, v1 = rahmen
    mm = np.array(m, dtype=float)
    z = math.hypot(mm[0, 0], mm[1, 0])
    cx, cy = mm @ np.array([(u0 + u1) / 2 * breite, (v0 + v1) / 2 * hoehe, 1.0])
    bw, bh = (u1 - u0) * z / 2, (v1 - v0) * z / 2
    return (cx / breite - bw, cy / hoehe - bh, cx / breite + bw, cy / hoehe + bh)


# --- Umrechnung Leinwand <-> Quelle (Kamera-Element der Ausgangs-Szene, Transform wie von OBS) -------------------

def quell_rahmen(t: dict, sel: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    """Ausschnitt sel (x, y, b, h auf der Leinwand) -> (u0, v0, u1, v1) normiert in der ganzen Quelle."""
    import nahaufnahme
    dx, dy, dw, dh = nahaufnahme.anzeige(t)
    sw, sh = float(t["sourceWidth"]), float(t["sourceHeight"])
    cl, ct = float(t.get("cropLeft", 0)), float(t.get("cropTop", 0))
    cw, ch = sw - cl - float(t.get("cropRight", 0)), sh - ct - float(t.get("cropBottom", 0))
    x, y, b, h = sel
    fx, fy = cw / dw, ch / dh
    return ((cl + (x - dx) * fx) / sw, (ct + (y - dy) * fy) / sh,
            (cl + (x + b - dx) * fx) / sw, (ct + (y + h - dy) * fy) / sh)


def leinwand_rahmen(t: dict, q: tuple[float, float, float, float], breite: float, hoehe: float):
    """Umkehrung: (u0, v0, u1, v1) in der Quelle -> (mx, my, zoom) fuer nahaufnahme.szene_bauen, dazu ob der
    Rahmen ganz im sichtbaren Kamerabild liegt. -> (mx, my, zoom, passt)."""
    import nahaufnahme
    dx, dy, dw, dh = nahaufnahme.anzeige(t)
    sw, sh = float(t["sourceWidth"]), float(t["sourceHeight"])
    cl, ct = float(t.get("cropLeft", 0)), float(t.get("cropTop", 0))
    cw, ch = sw - cl - float(t.get("cropRight", 0)), sh - ct - float(t.get("cropBottom", 0))
    u0, v0, u1, v1 = q
    x0, y0 = dx + (u0 * sw - cl) * dw / cw, dy + (v0 * sh - ct) * dh / ch
    x1, y1 = dx + (u1 * sw - cl) * dw / cw, dy + (v1 * sh - ct) * dh / ch
    zoom = breite / max(1e-6, x1 - x0)
    rand = 0.5  # Pixel Toleranz
    passt = (x0 >= max(0.0, dx) - rand and y0 >= max(0.0, dy) - rand and x1 <= min(breite, dx + dw) + rand
             and y1 <= min(hoehe, dy + dh) + rand)
    return (x0 + x1) / 2 / breite, (y0 + y1) / 2 / hoehe, zoom, passt


def nachfuehren(t: dict, breite: float, hoehe: float, ur: dict, vergleich: dict, bild_b: int, bild_h: int) -> dict:
    """Neuer Rahmen fuer eine Nahaufnahme. ur = {"mx","my","zoom"} beim Merken der Vorlage.
    -> {"ok": bool, "mx", "my", "zoom", "grund": Klartext wenn nicht ok}"""
    import nahaufnahme
    if not vergleich.get("aussage") or not vergleich.get("m"):
        return {"ok": False, "grund": "Kamerabild nicht wiedererkannt"}
    b, h = breite / ur["zoom"], hoehe / ur["zoom"]  # nicht ins Bild geschoben: ein Vergleichsbild darf die Stelle
    sel = (ur["mx"] * breite - b / 2, ur["my"] * hoehe - h / 2, b, h)  # auch ausserhalb haben
    q = rahmen_abbilden(quell_rahmen(t, sel), vergleich["m"], bild_b, bild_h)
    mx, my, zoom, passt = leinwand_rahmen(t, q, breite, hoehe)
    roh = {"mx": mx, "my": my, "zoom": zoom}  # ungeprueft (zum Umrechnen zwischen Vergleichsbildern)
    if zoom < 1.0:
        return {"ok": False, "roh": roh, "grund": "Kamera ist so weit hineingezoomt, dass der Ausschnitt nicht mehr passt"}
    if zoom > MAX_NAH_ZOOM + 1e-6:
        return {"ok": False, "roh": roh, "mx": mx, "my": my, "zoom": MAX_NAH_ZOOM,
                "grund": f"Kamera ist weiter herausgezoomt – der Ausschnitt bräuchte {zoom:.1f}-fach (unscharf)"}
    if not passt:
        return {"ok": False, "roh": roh, "mx": min(1, max(0, mx)), "my": min(1, max(0, my)), "zoom": zoom,
                "grund": "Die Stelle liegt jetzt am Rand oder außerhalb des Kamerabilds"}
    return {"ok": True, "roh": roh, "mx": mx, "my": my, "zoom": zoom}
