"""Regie als eigenes Programmfenster (Nutzer, 23.12.2026) - statt nur im Browser.

Nur die Oberflaeche: Das Regie-Plugin (liedfilter.py) laeuft als eigener Prozess weiter, auch wenn dieses
Fenster zu ist oder abstuerzt. Gezeigt wird /programm (programm.html) in WebView2 (Teil von Windows 11) ueber
pywebview. Es gibt immer nur ein Fenster: Ein zweiter Start holt das vorhandene nach vorne.

Zweiter Rechner (Nutzer, 23.12.2026): Laeuft hier kein Plugin, startet das Fenster nur dann eines, wenn dies der
Regie-Rechner ist (Autostart eingerichtet) oder im Netz keines zu finden ist. Sonst verbindet es sich mit dem
Plugin im Netz (Handy-Zugang, Port 8766, mit PIN) und zeigt dessen App. Das gefundene merkt es sich; antwortet es
spaeter nicht, wird gesucht und nie von selbst ein eigenes Plugin gestartet.
"""
from __future__ import annotations

import concurrent.futures
import ctypes
import ipaddress
import json
import logging
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

HIER = Path(__file__).resolve().parent
DATEN = HIER / "programm_daten"          # Fenstergroesse und Ansichten (nicht im Repo)
FENSTER = DATEN / "fenster.json"
TITEL = "Regie"
MUTEX = "RegieProgrammFenster"
log = logging.getLogger("programm")

WARTEN = """<!DOCTYPE html><html lang="de"><meta charset="utf-8"><body style="margin:0;height:100vh;display:flex;
align-items:center;justify-content:center;background:#12161d;color:#e9edf3;font:16px 'Segoe UI',sans-serif">
<div style="text-align:center"><div style="font-size:26px;font-weight:600">Regie</div>
<p id="t" style="color:#8c97a8">Das Regie-Plugin startet …</p><div id="k"></div></div>
<style>#k button{display:block;margin:8px auto;min-width:260px;padding:10px 16px;border:1px solid #3a4558;border-radius:8px;
background:#1d2430;color:#e9edf3;font:15px 'Segoe UI',sans-serif;cursor:pointer}#k button:hover{background:#273042}
#k .leise{border-color:transparent;background:none;color:#8c97a8}</style></body></html>"""
FERN_PORT = 8766  # Handy-Zugang des Plugins (fernbedienung.PORT)


def adresse() -> str:
    try:
        from einstellungen import lade_einstellungen
        return f"http://127.0.0.1:{lade_einstellungen().panel_port or 8765}"
    except Exception:
        return "http://127.0.0.1:8765"


def erreichbar(basis: str, pfad: str = "/programm") -> int:
    """HTTP-Status der Seite; 0 = es antwortet niemand."""
    try:
        with urllib.request.urlopen(basis + pfad, timeout=2) as a:
            return a.status
    except urllib.error.HTTPError as fehler:
        return fehler.code
    except OSError:
        return 0


def hauptrechner() -> bool:
    """Regie-Rechner = Autostart des Plugins eingerichtet (wie liedfilter.autostart_eingerichtet)."""
    a = os.environ.get("APPDATA", "")
    return bool(a) and (Path(a) / "Microsoft/Windows/Start Menu/Programs/Startup/Regie-Plugin.lnk").is_file()


def fern_name(adresse: str, zeit: float = 2.0) -> str | None:
    """Rechnername des Plugins unter http://ip:8766, None = dort antwortet keins."""
    try:
        with urllib.request.urlopen(adresse + "/app/apk-version", timeout=zeit) as a:
            return str(json.loads(a.read().decode("utf-8")).get("rechner") or adresse.split("//")[-1])
    except (OSError, ValueError, AttributeError):
        return None


def eigene_netze() -> list[str]:
    """Private IPv4-Netze dieses Rechners als "192.168.1." (je /24), ohne Loopback und Link-Local."""
    netze: list[str] = []
    try:
        adressen = {i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)}
    except OSError:
        adressen = set()
    for a in sorted(adressen):
        ip = ipaddress.ip_address(a)
        if ip.is_private and not ip.is_loopback and not ip.is_link_local:
            n = a.rsplit(".", 1)[0] + "."
            if n not in netze:
                netze.append(n)
    return netze


def suchen(netze: list[str] | None = None, pruefen=fern_name) -> list[tuple[str, str]]:
    """Alle Adressen der eigenen Netze nach einem Regie-Plugin absuchen -> [(adresse, rechnername)]."""
    ziele = [f"http://{n}{i}:{FERN_PORT}" for n in (eigene_netze() if netze is None else netze) for i in range(1, 255)]
    with concurrent.futures.ThreadPoolExecutor(64) as pool:
        namen = list(pool.map(lambda z: pruefen(z, 0.8), ziele))
    return [(z, n) for z, n in zip(ziele, namen) if n]


def _starter(name: str) -> Path:
    scripts = HIER / ".venv" / "Scripts"
    exe = scripts / name
    return exe if exe.is_file() else scripts / "pythonw.exe"


def _los(exe: Path, skript: str) -> None:
    subprocess.Popen([str(exe), str(HIER / skript)], cwd=HIER, close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)


def plugin_starten() -> None:
    _los(_starter("Regie-Plugin.exe"), "liedfilter.py")


def oeffnen() -> None:
    """Das Fenster von aussen oeffnen (Symbol unten rechts, Start des Plugins)."""
    _los(_starter("Regie.exe"), "programm.py")


def sichtbare_lage(lage: dict, schirme: list[tuple[int, int, int, int]]) -> dict:
    """Gemerkte Fensterlage nur nehmen, wenn die Titelleiste auf einem angeschlossenen Bildschirm liegt."""
    aus = {"width": max(900, int(lage.get("width", 1400))), "height": max(600, int(lage.get("height", 860)))}
    x, y = lage.get("x"), lage.get("y")
    if isinstance(x, int) and isinstance(y, int):
        for sx, sy, b, h in schirme:
            if sx - 20 <= x + 100 < sx + b - 100 and sy - 20 <= y < sy + h - 60:
                return {**aus, "x": x, "y": y}
    return aus


def _lage_lesen() -> dict:
    try:
        return json.loads(FENSTER.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def gemerkt() -> str:
    """Adresse des Plugins auf einem anderen Rechner, mit dem dieses Fenster zuletzt verbunden war ("" = keins)."""
    return str(_lage_lesen().get("plugin") or "")


def merken(adresse: str) -> None:
    try:
        DATEN.mkdir(exist_ok=True)
        lage = _lage_lesen()
        if (lage.get("plugin") or "") != adresse:
            FENSTER.write_text(json.dumps(dict(lage, plugin=adresse)), encoding="utf-8")
    except OSError as fehler:
        log.info("Plugin-Adresse nicht gemerkt: %s", fehler)


class Bruecke:
    """Was die Seite nur im Programmfenster kann (window.pywebview.api)."""

    def __init__(self, basis: str):
        self._basis = basis
        self.wunsch: list[str] = []      # Antwort der Warteseite: "suchen", "hier" oder eine Adresse
        self.antwort = threading.Event()

    def waehlen(self, was: str) -> None:
        self.wunsch.append(str(was))
        self.antwort.set()

    def neustart(self) -> str:
        """Das Plugin beenden, warten bis der Port frei ist, neu starten."""
        try:
            urllib.request.urlopen(urllib.request.Request(
                self._basis + "/befehl", data=b'{"aktion":"beenden"}',
                headers={"X-Liedfilter": "1", "Content-Type": "application/json"}), timeout=5).close()
        except OSError:
            pass  # lief nicht mehr
        ende = time.monotonic() + 25
        while erreichbar(self._basis) and time.monotonic() < ende:
            time.sleep(0.5)
        if erreichbar(self._basis):
            return "Das Regie-Plugin hat sich nicht beendet."
        time.sleep(1.5)
        plugin_starten()
        ende = time.monotonic() + 40
        while time.monotonic() < ende:
            if erreichbar(self._basis) == 200:
                return ""
            time.sleep(0.5)
        return "Das Regie-Plugin antwortet nach dem Neustart nicht. Schau ins Protokoll."


def _zeigen(fenster, text: str, knoepfe: list[tuple[str, str]] = (), leise: str = "") -> bool:
    """Text und Knoepfe auf der Warteseite; False = Fenster schon zu."""
    html = "".join(f'<button onclick="pywebview.api.waehlen({json.dumps(w)})">{t}</button>' for w, t in knoepfe)
    if leise:
        html += f'<button class="leise" onclick="pywebview.api.waehlen(\'hier\')">{leise}</button>'
    try:
        fenster.evaluate_js(f"document.getElementById('t').textContent = {json.dumps(text)};"
                            f"document.getElementById('k').innerHTML = {json.dumps(html)}")
        return True
    except Exception:
        return False


def _fern_oeffnen(fenster, adresse: str) -> None:
    merken(adresse)
    log.info("Verbunden mit dem Plugin auf %s", adresse)
    fenster.load_url(adresse + "/app")


def _verbinden(fenster, basis: str, bruecke: Bruecke) -> None:
    """Warten, bis das Plugin antwortet, dann die Seite zeigen. Ein eigenes Plugin startet nur der Regie-Rechner
    oder ein Rechner, der nie mit einem anderen verbunden war und im Netz keins findet."""
    gestartet, beginn, hier = False, time.monotonic(), hauptrechner()
    while True:
        z = erreichbar(basis)
        if z == 200:
            fenster.load_url(basis + "/programm")
            return
        text = ""
        if z:
            text = "Es läuft noch eine ältere Version des Regie-Plugins. Bitte einmal beenden (Symbol unten rechts)."
        elif hier and not gestartet:
            gestartet, beginn = True, time.monotonic()
            plugin_starten()
        elif hier and time.monotonic() - beginn > 40:
            text = "Das Regie-Plugin startet nicht. Näheres steht in liedfilter.log."
        elif not hier:
            alt = gemerkt()
            if alt and fern_name(alt):
                _fern_oeffnen(fenster, alt)
                return
            if not _zeigen(fenster, "Suche das Regie-Plugin im Netz …"):
                return
            treffer = suchen()
            if len(treffer) == 1:
                _fern_oeffnen(fenster, treffer[0][0])
                return
            if not treffer and not alt:  # erster Start, nirgends ein Plugin: dies ist der Regie-Rechner
                hier = True
                continue
            if treffer:
                ok = _zeigen(fenster, "Mehrere Regie-Plugins gefunden. Mit welchem verbinden?",
                             [(a, f"{n}  ({a.split('//')[1].split(':')[0]})") for a, n in treffer])
            else:
                ok = _zeigen(fenster, f"Das Regie-Plugin auf {alt.split('//')[-1].split(':')[0]} antwortet nicht. Läuft der "
                             "Regie-Rechner, und ist dort die Handy-Bedienung eingeschaltet?", [("suchen", "Erneut suchen")],
                             leise="Stattdessen hier ein eigenes Plugin starten")
            if not ok:
                return
            bruecke.antwort.clear()
            while not bruecke.antwort.wait(1):
                if erreichbar(basis) == 200:  # inzwischen hier gestartet (Symbol, Autostart)
                    break
            w = bruecke.wunsch.pop() if bruecke.wunsch else "suchen"
            if w == "hier":
                hier = True
            elif w.startswith("http"):
                _fern_oeffnen(fenster, w)
                return
            continue
        if text and not _zeigen(fenster, text):
            return
        time.sleep(0.7)


def _fenster_einrichten() -> None:
    u = ctypes.windll.user32
    u.FindWindowW.restype = ctypes.c_void_p
    h, an = u.FindWindowW(None, TITEL), ctypes.c_int(1)
    if h:  # DWMWA_USE_IMMERSIVE_DARK_MODE, DWMWA_CAPTION_COLOR (Windows 11): Farbe der Kopfzeile
        ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(h), 20, ctypes.byref(an), 4)
        farbe = ctypes.c_int(0x30241D)  # 0x00BBGGRR von #1d2430
        ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(h), 35, ctypes.byref(farbe), 4)
        try:
            import taskleiste
            taskleiste.fenster(h, _starter("Regie.exe"))
        except Exception as fehler:  # nur Symbol/Anheften betroffen
            log.info("Taskleiste: %s", fehler)


def _nach_vorne() -> None:
    u = ctypes.windll.user32
    u.FindWindowW.restype = ctypes.c_void_p
    h = u.FindWindowW(None, TITEL)
    if h:
        h = ctypes.c_void_p(h)
        if u.IsIconic(h):
            u.ShowWindow(h, 9)  # SW_RESTORE
        u.SetForegroundWindow(h)


def main() -> int:
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = ctypes.c_void_p
    halter = k32.CreateMutexW(None, False, MUTEX)  # bis zum Ende des Prozesses
    if halter and ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        _nach_vorne()
        return 0
    DATEN.mkdir(exist_ok=True)
    logging.basicConfig(filename=DATEN / "programm.log", filemode="w", level=logging.INFO, encoding="utf-8",
                        format="%(asctime)s  %(message)s")
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("de.regie.programm")  # = taskleiste.KENNUNG
        import webview
        lage = _lage_lesen()
        schirme = [(s.x, s.y, s.width, s.height) for s in webview.screens]
        basis = adresse()
        gross = {"maximiert": bool(lage.get("maximiert", True))}
        bruecke = Bruecke(basis)
        f = webview.create_window(TITEL, html=WARTEN, js_api=bruecke, maximized=gross["maximiert"],
                                  min_size=(900, 600), background_color="#12161d", text_select=True, zoomable=True,
                                  **sichtbare_lage(lage, schirme))

        def merke(wert: bool):
            def setzen(*_):
                gross["maximiert"] = wert
            return setzen

        def merken(*_):
            try:
                neu = dict(_lage_lesen() or lage, maximiert=gross["maximiert"])  # neu lesen: "plugin"
                if not gross["maximiert"] and f.width > 300 and f.x > -30000:  # minimiert: alte Lage behalten
                    neu.update(x=int(f.x), y=int(f.y), width=int(f.width), height=int(f.height))
                FENSTER.write_text(json.dumps(neu), encoding="utf-8")
            except Exception as fehler:  # nie das Schliessen verhindern
                log.info("Fensterlage nicht gemerkt: %s", fehler)
        f.events.maximized += merke(True)
        f.events.restored += merke(False)
        f.events.closing += merken
        threading.Thread(target=lambda: (f.events.shown.wait(30), _fenster_einrichten(), _verbinden(f, basis, bruecke)), daemon=True).start()
        webview.start(private_mode=False, storage_path=str(DATEN / "webview"), icon=str(HIER / "regie.ico"))
        return 0
    except Exception:
        log.exception("Programmfenster abgestuerzt")
        ctypes.windll.user32.MessageBoxW(None, "Das Programmfenster konnte nicht geöffnet werden.\n\nIm Browser geht die Regie "
                                         f"weiter: {adresse()}/programm\n\nNäheres: {DATEN / 'programm.log'}", TITEL, 0x10)
        return 1


if __name__ == "__main__":
    sys.exit(main())
