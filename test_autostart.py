"""Eigenstaendiger Betrieb: Regie-Plugin.lnk im Autostart gilt auch, wenn OBS das Plugin startet."""
import os
import sys
import tempfile
from pathlib import Path

import liedfilter

tmp = Path(tempfile.mkdtemp())
os.environ["APPDATA"] = str(tmp)
ordner = tmp / "Microsoft/Windows/Start Menu/Programs/Startup"
ordner.mkdir(parents=True)
gesehen = []
liedfilter._lauf = lambda e, mit_obs: gesehen.append(mit_obs)
for argumente, lnk in ((["--mit-obs"], False), (["--mit-obs"], True), ([], True)):
    if lnk:
        (ordner / "Regie-Plugin.lnk").write_bytes(b"x")
    sys.argv = ["liedfilter.py", *argumente]
    liedfilter.main()
ok = gesehen == [True, False, False]
print("Alles in Ordnung" if ok else f"FEHLER: {gesehen}")
sys.exit(0 if ok else 1)
