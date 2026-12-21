"""Starter.exe bauen (PyInstaller, eine Datei, ohne Konsolenfenster).

    .venv\\Scripts\\python.exe -m pip install pyinstaller
    .venv\\Scripts\\python.exe starter_bauen.py [--ziel "<Ablauf-Ordner>\\Regie-Plugin\\Starter"]

Ergebnis: dist\\Starter.exe. Mit --ziel wird sie dorthin kopiert (z. B. in den gemeinsamen Ordner
im OneDrive; der Starter findet den Ablauf-Ordner ueber seinen eigenen Speicherort).
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

HIER = Path(__file__).resolve().parent
DATEN = ["assistent.html", "panel.html", "ablauf.html", "einstellungen.toml"]
OHNE = ["winrt", "obsws_python", "segno", "mido", "rtmidi", "tkinter"]  # braucht der Starter nicht


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ziel", help="Ordner, in den Starter.exe kopiert wird")
    args = ap.parse_args()
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--windowed",
           "--name", "Starter", "--distpath", str(HIER / "dist"), "--workpath", str(HIER / "build"),
           "--specpath", str(HIER / "build")]
    for d in DATEN:
        cmd += ["--add-data", f"{HIER / d};."]
    for m in OHNE:
        cmd += ["--exclude-module", m]
    cmd.append(str(HIER / "starter.py"))
    erg = subprocess.run(cmd, cwd=HIER)
    if erg.returncode:
        return erg.returncode
    exe = HIER / "dist" / "Starter.exe"
    print(f"fertig: {exe} ({exe.stat().st_size // 1024} KB)")
    if args.ziel:
        ziel = Path(args.ziel)
        ziel.mkdir(parents=True, exist_ok=True)
        shutil.copy2(exe, ziel / exe.name)
        print(f"kopiert nach {ziel}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
