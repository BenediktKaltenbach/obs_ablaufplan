"""Texterkennung mit der in Windows eingebauten OCR (Windows.Media.Ocr).

Laeuft lokal auf der CPU, braucht kein Modell-Download. Voraussetzung: das
deutsche Sprachpaket mit OCR ist installiert (bei deutschem Windows ueblich;
pruefen: PowerShell -> Get-WindowsCapability -Online -Name "Language.OCR*").

Es gibt vier Lesarten desselben Bildes:
  "weiss":   nur reinweisse Pixel (SongBeamer-Standard: weisse Schrift). Blendet
             farbigen Titel, Wasserzeichen und die meisten Hintergruende aus.
  "schwarz": nur reinschwarze Pixel (schwarze Schrift auf hellem Hintergrund)
  "maske":nur helle Schrift mit dunklem Rand/Schatten bleibt stehen
           (sehr gut auf unruhigen Fotos, z. B. weisse Schrift vor Wolken)
  "grau":  einfaches Graustufenbild (besser auf einfarbigen/hellen Hintergruenden)
Die Steuerung probiert die zweite Lesart nur, wenn die erste nicht passt.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator

import numpy as np
from PIL import Image, ImageOps
from winrt.windows.globalization import Language
from winrt.windows.graphics.imaging import BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap
from winrt.windows.media.ocr import OcrEngine
from winrt.windows.storage.streams import DataWriter

LESARTEN = ("weiss", "schwarz", "maske", "grau")


def _dehnen(maske: np.ndarray, radius: int) -> np.ndarray:
    """Morphologische Dilatation (quadratisch), separierbar mit numpy."""
    aus = maske.copy()
    for achse in (0, 1):
        quelle = aus.copy()
        for d in range(1, radius + 1):
            aus[(slice(d, None),) if achse == 0 else (slice(None), slice(d, None))] |= \
                quelle[(slice(None, -d),) if achse == 0 else (slice(None), slice(None, -d))]
            aus[(slice(None, -d),) if achse == 0 else (slice(None), slice(None, -d))] |= \
                quelle[(slice(d, None),) if achse == 0 else (slice(None), slice(d, None))]
    return aus


def vorbereiten(bild: Image.Image, lesart: str) -> Image.Image:
    if lesart == "grau":
        return ImageOps.grayscale(bild)
    if lesart == "weiss":
        a = np.asarray(bild.convert("RGB"), dtype=np.int16)
        weiss = (a.min(axis=2) > 215) & ((a.max(axis=2) - a.min(axis=2)) < 40)
        return Image.fromarray(np.where(weiss, 0, 255).astype(np.uint8))
    if lesart == "schwarz":
        a = np.asarray(bild.convert("RGB"), dtype=np.int16)
        schwarz = (a.max(axis=2) < 60) & ((a.max(axis=2) - a.min(axis=2)) < 40)
        return Image.fromarray(np.where(schwarz, 0, 255).astype(np.uint8))
    if lesart == "maske":
        a = np.asarray(bild.convert("RGB"), dtype=np.int16)
        hell = a.min(axis=2) > 190
        dunkel = _dehnen(a.max(axis=2) < 90, 3)
        return Image.fromarray(np.where(hell & dunkel, 0, 255).astype(np.uint8))
    raise ValueError(lesart)


class Texterkennung:
    def __init__(self, sprache: str = "de-DE"):
        self.engine = OcrEngine.try_create_from_language(Language(sprache))
        if self.engine is None:
            raise RuntimeError(f"Windows-OCR fuer '{sprache}' ist nicht installiert.")
        self._loop = asyncio.new_event_loop()

    def erkenne(self, bild: Image.Image, lesart: str = "maske") -> str:
        return self.erkenne_roh(vorbereiten(bild, lesart))

    def erkenne_roh(self, bild: Image.Image) -> str:
        """OCR ohne Vorverarbeitung."""
        return "\n".join(zeile.text for zeile in self.erkenne_ergebnis(bild).lines)

    def erkenne_ergebnis(self, bild: Image.Image):
        """OCR ohne Vorverarbeitung, volles Ergebnis (Zeilen mit Woertern und Lage)."""
        rgba = bild.convert("RGBA")
        r, g, b, a = rgba.split()
        schreiber = DataWriter()
        schreiber.write_bytes(Image.merge("RGBA", (b, g, r, a)).tobytes())
        bitmap = SoftwareBitmap.create_copy_from_buffer(
            schreiber.detach_buffer(), BitmapPixelFormat.BGRA8,
            rgba.width, rgba.height, BitmapAlphaMode.PREMULTIPLIED)
        return self._loop.run_until_complete(self._erkenne(bitmap))

    def lesarten(self, bild: Image.Image) -> Iterator[tuple[str, str]]:
        """Liefert (lesart, text) nacheinander - erst rechnen, wenn gebraucht."""
        for lesart in LESARTEN:
            yield lesart, self.erkenne(bild, lesart)

    async def _erkenne(self, bitmap):
        return await self.engine.recognize_async(bitmap)
