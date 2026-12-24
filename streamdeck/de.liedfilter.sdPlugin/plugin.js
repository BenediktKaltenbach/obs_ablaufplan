// Liedfilter-Plugin fuer das Stream Deck (Node.js 24 der Stream-Deck-Software, ohne Zusatzpakete).
//
// Spricht nur mit dem Liedfilter auf diesem Rechner (http://127.0.0.1:8765) - wie das Ablauf-Dock.
// Die Weiter-Taste zeigt laufend, was der naechste Druck tut ("Folie ▶ 3", "Text weg (H)",
// "Schwarz + weiter", naechster Punkt ...). Laeuft der Liedfilter nicht, steht "Regie aus".
// Die Schalter-Tasten (Automatik SongBeamer / Kameras / Mikros) zeigen an oder aus (gruen/grau)
// und schalten beim Druck um - wie die Schalter oben im Ablauf-Dock.
//
// Selbsttest ohne Stream Deck:  node plugin.js --selbsttest

const ADRESSE = "http://127.0.0.1:8765";
const BEFEHLE = {
  "de.liedfilter.weiter": "ablauf_cue",      // Folie / Liedende / naechster Punkt, je nach Lage
  "de.liedfilter.zurueck": "ablauf_zurueck",
  "de.liedfilter.punkt": "ablauf_weiter",    // Punkt sofort beenden
  // SongBeamer direkt (Mailslot-Fernbefehl ueber das Plugin): kein Fensterfokus noetig - anders als
  // Tastendruecke per AutoHotkey, die SongBeamer erst nach vorne holen muessen (Nutzer, 24.12.2026)
  "de.liedfilter.sb.zurueck": "sb_zurueck",
  "de.liedfilter.sb.weiter": "sb_weiter",
  "de.liedfilter.sb.naechstes": "sb_naechstes_lied",
  "de.liedfilter.sb.h": "sb_h",
  "de.liedfilter.sb.b": "sb_b",
};
// SongBeamer-Tasten mit Anzeige (gruen = gerade aktiv), aus /ablauf/status
const SB_AN = {
  "de.liedfilter.sb.h": s => !!(s.songbeamer && s.songbeamer.hintergrund),
  "de.liedfilter.sb.b": s => !!(s.songbeamer && s.songbeamer.schwarz && !s.songbeamer.hintergrund),
};
const SB_TITEL = {
  "de.liedfilter.sb.zurueck": "◀\nFolie",
  "de.liedfilter.sb.weiter": "Folie\n▶",
  "de.liedfilter.sb.naechstes": "nächstes\nLied ⏭",
  "de.liedfilter.sb.h": "H",
  "de.liedfilter.sb.b": "B",
};
// Schalter: Name auf der Taste, Befehl, aktueller Wert aus /ablauf/status (null = gibt es nicht)
const SCHALTER = {
  "de.liedfilter.schalter.songbeamer": { name: "SongBeamer", befehl: "ablauf_automatik", an: "an", aus: "aus",
    wert: s => s.automatik },
  "de.liedfilter.schalter.kameras": { name: "Kameras", befehl: "ablauf_kameras_auto", an: "auto", aus: "von Hand",
    wert: s => s.kameras_auto },
  "de.liedfilter.schalter.mikros": { name: "Mikros", befehl: "mikro_auto", an: "auto", aus: "von Hand",
    wert: s => (s.mikros ? s.mikros.automatisch : null), zusatz: s => (s.mikros && !s.mikros.verbunden ? "\nPult?" : "") },
};

let stand = null;               // letzter /ablauf/status
const kontexte = new Map();     // Taste (context) -> Aktion
const gesetzt = new Map();      // Taste -> zuletzt gesetzter Titel
const zustaende = new Map();    // Taste -> zuletzt gesetzter Zustand (0 aus, 1 an)
let ws = null;

function argumente(argv) {
  const a = {};
  for (let i = 2; i < argv.length - 1; i++) if (argv[i].startsWith("-")) a[argv[i].replace(/^-+/, "")] = argv[i + 1];
  return a;
}

function senden(nachricht) {
  if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(nachricht));
}

function titelFuer(aktion) {
  if (!stand) return "Regie\naus";
  if (SB_TITEL[aktion]) return stand.songbeamer && stand.songbeamer.laeuft === false ? SB_TITEL[aktion] + "\nSB zu" : SB_TITEL[aktion];
  if (stand.laedt) return "lädt …";
  if (aktion === "de.liedfilter.weiter") return stand.cue_taste || "Weiter";
  if (aktion === "de.liedfilter.zurueck") return "◀\nZurück";
  if (aktion === "de.liedfilter.punkt") return "⏭ Punkt\nüber-\nspringen";
  const sch = SCHALTER[aktion];
  if (sch) {
    const w = sch.wert(stand);
    if (w === null || w === undefined) return sch.name + "\n–";
    return sch.name + "\n" + (w ? sch.an : sch.aus) + (sch.zusatz ? sch.zusatz(stand) : "");
  }
  return "";
}

function zustandFuer(aktion) {
  if (SB_AN[aktion]) return stand && !stand.laedt && SB_AN[aktion](stand) ? 1 : 0;
  const sch = SCHALTER[aktion];
  return sch && stand && !stand.laedt && sch.wert(stand) ? 1 : 0;
}

function titelSetzen() {
  for (const [kontext, aktion] of kontexte) {
    const titel = titelFuer(aktion);
    if (gesetzt.get(kontext) !== titel) {
      senden({ event: "setTitle", context: kontext, payload: { title: titel, target: 0 } });
      gesetzt.set(kontext, titel);
    }
    if (SCHALTER[aktion] || SB_AN[aktion]) {
      const z = zustandFuer(aktion);
      if (zustaende.get(kontext) !== z) {
        senden({ event: "setState", context: kontext, payload: { state: z } });
        zustaende.set(kontext, z);
      }
    }
  }
}

async function statusHolen() {
  try {
    const r = await fetch(ADRESSE + "/ablauf/status", { cache: "no-store", signal: AbortSignal.timeout(1500) });
    stand = r.ok ? await r.json() : null;
  } catch {
    stand = null;
  }
  titelSetzen();
}

async function druecken(kontext, aktion) {
  const sch = SCHALTER[aktion];
  const befehl = sch ? sch.befehl : BEFEHLE[aktion];
  const wert = sch && stand && !stand.laedt ? sch.wert(stand) : undefined;
  const sbTaste = aktion in SB_TITEL;  // SongBeamer-Tasten gehen auch, waehrend der Ablauf laedt
  if (!befehl || !stand || (stand.laedt && !sbTaste) || (sch && (wert === null || wert === undefined))) {
    senden({ event: "showAlert", context: kontext });
    return;
  }
  try {
    const r = await fetch(ADRESSE + "/befehl", {
      method: "POST",
      headers: { "X-Liedfilter": "1", "Content-Type": "application/json" },
      body: JSON.stringify(sch ? { aktion: befehl, wert: !wert } : { aktion: befehl, nr: stand.nr }),
      signal: AbortSignal.timeout(2000),
    });
    if (!r.ok) throw new Error("HTTP " + r.status);
  } catch {
    senden({ event: "showAlert", context: kontext });
    return;
  }
  setTimeout(statusHolen, 150);  // neuen Text gleich zeigen
}

async function selbsttest() {
  await statusHolen();
  if (!stand) { console.log("Liedfilter nicht erreichbar (" + ADRESSE + ")"); process.exit(1); }
  for (const aktion of [...Object.keys(BEFEHLE), ...Object.keys(SCHALTER)])
    console.log(aktion.padEnd(34), JSON.stringify(titelFuer(aktion)), SCHALTER[aktion] ? "Zustand " + zustandFuer(aktion) : "");
  console.log("Ablauf:", stand.ueberschrift || "(keiner)", "| nächster Druck:", stand.cue);
}

function start() {
  if (process.argv.includes("--selbsttest")) { selbsttest(); return; }
  const a = argumente(process.argv);
  ws = new WebSocket("ws://127.0.0.1:" + a.port);
  ws.onopen = () => senden({ event: a.registerEvent, uuid: a.pluginUUID });
  ws.onmessage = (ev) => {
    let m;
    try { m = JSON.parse(ev.data); } catch { return; }
    if (m.event === "willAppear") {
      kontexte.set(m.context, m.action);
      gesetzt.delete(m.context);
      zustaende.delete(m.context);
      titelSetzen();
    } else if (m.event === "willDisappear") {
      kontexte.delete(m.context);
      gesetzt.delete(m.context);
      zustaende.delete(m.context);
    } else if (m.event === "keyDown") {
      druecken(m.context, m.action);
    }
  };
  ws.onclose = () => process.exit(0);
  // Nur abfragen, solange eine Liedfilter-Taste zu sehen ist
  setInterval(() => { if (kontexte.size) statusHolen(); }, 700);
}

start();
