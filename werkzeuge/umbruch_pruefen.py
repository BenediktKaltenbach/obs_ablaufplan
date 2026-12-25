"""Zeilenumbrueche pruefen und uebernehmen: kleine Seite im Browser (nur dieser Rechner).

    .venv\\Scripts\\python.exe umbruch_pruefen.py            startet http://127.0.0.1:8771 und oeffnet den Browser

Gezeigt werden die Lieder mit mindestens einer zu kleinen Folie (unter umbruch.MIN_SCHRIFT),
die schlimmsten zuerst. Je Lied:
  * "Übernehmen" schreibt die Vorschlaege in die .sng – vorher kommt das Original nach
    sng_sicherung\\<Datum>_umbruch\\ (gleiche Unterordner, dazu protokoll.log),
  * einzelne Folien lassen sich vorher abwaehlen (Haken weg = Folie bleibt, wie sie ist),
  * "Lassen" merkt sich das Lied als erledigt, ohne etwas zu aendern.
Entscheidungen stehen in umbruch_entscheidungen.json; erledigte Lieder kommen nicht wieder.
Hat sich eine Datei seit dem Vorschlag geaendert, wird nichts geschrieben (Seite neu laden).
Beenden: Fenster schliessen und hier Strg+C.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import html
import json
import shutil
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HIER = Path(__file__).resolve().parent.parent  # Daten (whitelist.csv, sng_sicherung ...) im Plugin-Ordner
sys.path.insert(0, str(HIER))
import sbplan  # noqa: E402
import umbruch as u  # noqa: E402
from marker_setzen import AUSLASSEN, lesen  # noqa: E402

PORT = 8771
ENTSCHEIDUNGEN = HIER / "umbruch_entscheidungen.json"
SICHERUNG_BASIS = HIER / "sng_sicherung"
TRENNER = ("---", "--")


# --- Datei umbauen ------------------------------------------------------------------
def bloecke(text: str) -> tuple[str, list[str], list[str], list[list[str]]]:
    """-> (Zeilenende, Kopfzeilen, Trennzeilen, Folien als rohe Zeilen) – in derselben
    Reihenfolge wie umbruch.folien()."""
    nl = "\r\n" if "\r\n" in text else "\n"
    zeilen = text.split(nl)
    trenner = next((i for i, z in enumerate(zeilen) if z.rstrip() in TRENNER), len(zeilen))
    kopf, trennzeilen, folien, aktuell = zeilen[:trenner], [], [], None
    for z in zeilen[trenner:]:
        if z.rstrip() in TRENNER:
            if aktuell is not None:
                folien.append(aktuell)
            trennzeilen.append(z)
            aktuell = []
        else:
            aktuell.append(z)
    if aktuell is not None:
        folien.append(aktuell)
    return nl, kopf, trennzeilen, folien


def neuer_text(text: str, vorschlag: list[dict], aus: set[int]) -> str:
    """Vorschlaege einsetzen; Folien in ``aus`` (Index) bleiben unveraendert."""
    nl, kopf, trennzeilen, folien = bloecke(text)
    if len(folien) != len(vorschlag):
        raise ValueError("Folien passen nicht zum Vorschlag")
    teile = [nl.join(kopf)]
    for i, (roh, v) in enumerate(zip(folien, vorschlag)):
        t = trennzeilen[i].rstrip() or "---"
        if not v["geaendert"] or i in aus:
            teile.append(nl.join([trennzeilen[i]] + roh))
            continue
        for k, (zeilen, _) in enumerate(v["nachher"]):
            koepfe = [v["marker"]] if k == 0 and v["marker"] else []
            teile.append(nl.join([trennzeilen[i] if k == 0 else t] + koepfe + zeilen))
    # ein Leerzeilen-Rest am Dateiende (letzte Folie endete mit Zeilenumbruch) bleibt erhalten
    neu = nl.join(teile)
    if text.endswith(nl) and not neu.endswith(nl):
        neu += nl
    return neu


def kodieren(text: str, kodierung: str) -> bytes:
    if kodierung == "utf-8-sig":
        return b"\xef\xbb\xbf" + text.encode("utf-8")
    return text.encode("utf-8" if kodierung == "utf-8" else "cp1252")


# --- Kandidaten ---------------------------------------------------------------------
class Sammlung:
    def __init__(self, ordner: Path):
        self.ordner = ordner
        self.lock = threading.Lock()
        self.entscheidungen = self._lesen()
        self.lieder: list[dict] = []
        self.fertig = False

    def _lesen(self) -> dict:
        try:
            return json.loads(ENTSCHEIDUNGEN.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _merken(self, rel: str, aktion: str, aus: list[int]) -> None:
        self.entscheidungen[rel] = {"aktion": aktion, "zeit": datetime.datetime.now().isoformat(timespec="seconds"),
                                    "folien_gelassen": aus}
        tmp = ENTSCHEIDUNGEN.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.entscheidungen, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(ENTSCHEIDUNGEN)

    def sammeln(self) -> None:
        aus = []
        for pfad in sorted(self.ordner.rglob("*.sng")):
            rel = pfad.relative_to(self.ordner)
            if any(t in part.lower() for part in rel.parts[:-1] for t in AUSLASSEN):
                continue
            if str(rel) in self.entscheidungen:
                continue
            try:
                g = lesen(pfad.read_bytes())
            except OSError:
                continue
            if not g or u.lied_pruefen(g[0]):
                continue
            text = g[0]
            schrift = u.lied_schrift(text)
            fs = [z for _, z in u.folien(text)[1] if z]
            if not fs:
                continue
            laengen = sorted(len(z) for f in fs for z in f)
            if laengen[len(laengen) // 2] > 80:  # Fliesstext (Lesung)
                continue
            kleinste = min(u.schriftgroesse(z, schrift) for z in fs)
            if kleinste >= u.MIN_SCHRIFT and max(len(z) for z in fs) <= u.MAX_ZEILEN:
                continue
            vorschlag = u.lied_vorschlag(text)
            if not any(v["geaendert"] for v in vorschlag):
                continue
            aus.append({"rel": str(rel), "name": sbplan.anzeige(pfad.stem), "kleinste": kleinste,
                        "schrift": schrift, "hash": hashlib.sha1(text.encode("utf-8")).hexdigest()[:16],
                        "vorschlag": vorschlag})
        aus.sort(key=lambda x: x["kleinste"])
        with self.lock:
            self.lieder, self.fertig = aus, True

    def entscheiden(self, rel: str, aktion: str, aus: list[int], hash_: str) -> str:
        with self.lock:
            eintrag = next((x for x in self.lieder if x["rel"] == rel), None)
            if eintrag is None:
                return "Lied nicht (mehr) in der Liste"
            pfad = self.ordner / rel
            if aktion == "lassen":
                self._merken(rel, "gelassen", [])
                self.lieder.remove(eintrag)
                return "ok"
            if aktion != "uebernehmen":
                return "unbekannte Aktion"
            roh = pfad.read_bytes()
            g = lesen(roh)
            if not g or (hash_ and hashlib.sha1(g[0].encode("utf-8")).hexdigest()[:16] != hash_):
                return "Datei wurde inzwischen geändert – bitte Seite neu laden"
            text, kodierung = g
            neu = neuer_text(text, eintrag["vorschlag"], set(aus))
            if neu == text:
                self._merken(rel, "gelassen", aus)
                self.lieder.remove(eintrag)
                return "ok"
            sicherung = SICHERUNG_BASIS / f"{datetime.date.today().isoformat()}_umbruch"
            ziel = sicherung / rel
            ziel.parent.mkdir(parents=True, exist_ok=True)
            if not ziel.exists():
                shutil.copy2(pfad, ziel)
            tmp = pfad.with_name(pfad.name + ".neu")
            tmp.write_bytes(kodieren(neu, kodierung))
            tmp.replace(pfad)
            with (sicherung / "protokoll.log").open("a", encoding="utf-8") as p:
                p.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M}  {rel}  (Folien gelassen: {aus or '-'})\n")
            self._merken(rel, "uebernommen", aus)
            self.lieder.remove(eintrag)
            return "ok"


# --- Seite --------------------------------------------------------------------------
def _folie(zeilen: list[str], px: float, schrift: str) -> str:
    farbe = "#c33" if px < u.MIN_SCHRIFT else ("#c90" if px < u.MIN_SCHRIFT + 12 else "#3a3")
    inhalt = "<br>".join(html.escape(z) for z in zeilen)
    return (f'<div class="f"><div class="t" style="font-family:\'{html.escape(schrift)}\',Arial"><span class="i">{inhalt}</span></div>'
            f'<span class="px" style="background:{farbe}">{px:.0f}px · {len(zeilen)} Z.</span></div>')


def lied_html(x: dict) -> str:
    teile = [f'<section data-rel="{html.escape(x["rel"], quote=True)}" data-hash="{x["hash"]}">'
             f'<h2>{html.escape(x["name"])}</h2><p class="pfad">{html.escape(x["rel"])}</p>']
    for i, v in enumerate(x["vorschlag"]):
        if not v["geaendert"]:
            continue
        nach = "".join(_folie(z, px, x["schrift"]) for z, px in v["nachher"])
        teile.append(f'<div class="paar"><label class="m"><input type="checkbox" checked data-i="{i}"> '
                     f'{html.escape(v["marker"] or "übernehmen")}</label>'
                     f'{_folie(v["vorher"], v["vorher_px"], x["schrift"])}<div class="pf">→</div>{nach}</div>')
    teile.append('<div class="knoepfe"><button class="ja">Übernehmen</button> <button class="nein">Lassen</button>'
                 ' <span class="meldung"></span></div></section>')
    return "".join(teile)


SEITE = """<!DOCTYPE html><html lang="de"><meta charset="utf-8"><title>Zeilenumbrüche prüfen</title>
<style>
body{font-family:system-ui,sans-serif;background:#222;color:#eee;margin:16px}
h1{font-size:20px} h2{margin:4px 0 0;font-size:18px} .pfad{color:#888;font-size:12px;margin:2px 0 8px}
section{border-top:1px solid #444;padding:14px 0}
.paar{display:flex;align-items:center;gap:10px;margin:8px 0;flex-wrap:wrap}
.m{width:90px;color:#aaa;font-size:13px;cursor:pointer} .pf{font-size:22px;color:#888}
.f{position:relative;width:384px;height:216px;background:#000;border:1px solid #444;overflow:hidden}
.paar:has(input:not(:checked)) .f:not(:first-of-type){opacity:.25}
.t{position:absolute;left:5%;right:5%;top:7%;bottom:7%;display:flex;flex-direction:column;justify-content:center;
   align-items:center;text-align:center;color:#fff;font-weight:bold;white-space:nowrap;line-height:%ZH%}
.i{display:inline-block}
.px{position:absolute;right:3px;bottom:3px;font-size:11px;padding:1px 4px;border-radius:3px;color:#fff}
button{font-size:15px;padding:6px 14px;border-radius:6px;border:0;cursor:pointer}
.ja{background:#2a7;color:#fff} .nein{background:#555;color:#eee} .meldung{color:#f88;margin-left:8px}
#mehr{margin:20px 0}
</style>
<h1>Zeilenumbrüche prüfen</h1>
<p id="stand">Lade …</p>
<p>Links wie jetzt, rechts der Vorschlag (Schrift wie Autoscale; Zahl = Schriftgröße bei 1080p, rot = unter %MIN%px).
Haken weg = diese Folie bleibt, wie sie ist. „Übernehmen“ schreibt das Lied (Original vorher in die Sicherung),
„Lassen“ ändert nichts. Beides verschwindet danach aus der Liste.</p>
<div id="liste"></div><button id="mehr" style="display:none">Weitere laden</button>
<script>
let von = 0;
function einpassen(wurzel) {
  for (const t of wurzel.querySelectorAll('.t')) {
    let lo = 4, hi = 80; const i = t.firstElementChild;
    while (hi - lo > 0.5) { const m = (lo + hi) / 2; t.style.fontSize = m + 'px';
      (i.offsetWidth > t.clientWidth || i.offsetHeight > t.clientHeight) ? hi = m : lo = m; }
    t.style.fontSize = lo + 'px';
  }
}
async function laden() {
  const r = await fetch('/lieder?von=' + von); const d = await r.json();
  if (!d.fertig) { document.getElementById('stand').textContent = 'Lieder werden gesammelt …'; setTimeout(laden, 1500); return; }
  document.getElementById('stand').textContent = d.offen + ' Lieder offen, ' + d.erledigt + ' schon entschieden.';
  const box = document.createElement('div'); box.innerHTML = d.html; document.getElementById('liste').append(box);
  einpassen(box); von += d.anzahl;
  document.getElementById('mehr').style.display = von < d.offen ? '' : 'none';
}
document.getElementById('mehr').onclick = laden;
document.getElementById('liste').addEventListener('click', async e => {
  const b = e.target.closest('button'); if (!b) return;
  const s = b.closest('section');
  const aus = [...s.querySelectorAll('input[type=checkbox]:not(:checked)')].map(x => +x.dataset.i);
  const r = await fetch('/entscheiden', {method: 'POST', headers: {'X-Umbruch': '1', 'Content-Type': 'application/json'},
    body: JSON.stringify({rel: s.dataset.rel, hash: s.dataset.hash, aktion: b.classList.contains('ja') ? 'uebernehmen' : 'lassen', aus})});
  const d = await r.json();
  if (d.ergebnis === 'ok') { s.remove(); von = Math.max(0, von - 1); } else s.querySelector('.meldung').textContent = d.ergebnis;
});
laden();
</script></html>"""


def server(sammlung: Sammlung, port: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def _json(self, d: dict, code: int = 200) -> None:
            daten = json.dumps(d, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(daten)))
            self.end_headers()
            self.wfile.write(daten)

        def do_GET(self):
            pfad, _, abfrage = self.path.partition("?")
            if pfad == "/":
                daten = SEITE.replace("%ZH%", str(u.ZEILENHOEHE)).replace("%MIN%", str(u.MIN_SCHRIFT)).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(daten)))
                self.end_headers()
                self.wfile.write(daten)
            elif pfad == "/lieder":
                try:
                    von = int(dict(x.split("=", 1) for x in abfrage.split("&") if "=" in x).get("von", 0))
                except ValueError:
                    von = 0
                with sammlung.lock:
                    stueck = sammlung.lieder[von:von + 15]
                    self._json({"fertig": sammlung.fertig, "offen": len(sammlung.lieder),
                                "erledigt": len(sammlung.entscheidungen), "anzahl": len(stueck),
                                "html": "".join(lied_html(x) for x in stueck)})
            else:
                self.send_error(404)

        def do_POST(self):
            if self.path != "/entscheiden" or self.headers.get("X-Umbruch") != "1":
                self.send_error(403)
                return
            try:
                d = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 100_000)))
                erg = sammlung.entscheiden(str(d["rel"]), str(d["aktion"]), [int(i) for i in d.get("aus", [])],
                                           str(d.get("hash", "")))
            except Exception as fehler:  # noqa: BLE001
                erg = f"Fehler: {fehler}"
            print(f"{d.get('aktion', '?') if isinstance(d, dict) else '?'}: {d.get('rel') if isinstance(d, dict) else ''} -> {erg}")
            self._json({"ergebnis": erg})

        def log_message(self, *args):
            pass

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--ordner")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--kein-browser", action="store_true")
    a = ap.parse_args()
    ordner = Path(a.ordner) if a.ordner else Path(sbplan.sb_ordner()["songs"])
    s = Sammlung(ordner)
    threading.Thread(target=s.sammeln, daemon=True).start()
    srv = server(s, a.port)
    url = f"http://127.0.0.1:{a.port}/"
    print(f"Prüfseite: {url}  (Liedordner {ordner}) – beenden mit Strg+C")
    if not a.kein_browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
