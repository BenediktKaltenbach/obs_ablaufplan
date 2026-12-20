"""Nur lesen: MIDI-Eingaenge auflisten und 60 s mithoeren (winmm per ctypes, nichts installiert)."""
import ctypes, sys, time
from ctypes import wintypes

winmm = ctypes.WinDLL("winmm")
DAUER = float(sys.argv[1]) if len(sys.argv) > 1 else 60


class MIDIINCAPSW(ctypes.Structure):
    _fields_ = [("wMid", wintypes.WORD), ("wPid", wintypes.WORD), ("vDriverVersion", wintypes.UINT),
                ("szPname", wintypes.WCHAR * 32), ("dwSupport", wintypes.DWORD)]


n = winmm.midiInGetNumDevs()
namen = []
for i in range(n):
    caps = MIDIINCAPSW()
    winmm.midiInGetDevCapsW(i, ctypes.byref(caps), ctypes.sizeof(caps))
    namen.append(caps.szPname)
print(f"{n} MIDI-Eingaenge:", namen, flush=True)

meldungen = []
CB = ctypes.WINFUNCTYPE(None, wintypes.HANDLE, wintypes.UINT, ctypes.c_size_t, ctypes.c_size_t, ctypes.c_size_t)
MIM_DATA, MIM_LONGDATA = 0x3C3, 0x3C4


def rueckruf(h, msg, inst, p1, p2):
    if msg == MIM_DATA:
        status = p1 & 0xFF
        if status in (0xF8, 0xFE):  # Clock / Active Sensing
            return
        meldungen.append((time.time(), inst, status, (p1 >> 8) & 0xFF, (p1 >> 16) & 0xFF))
    elif msg == MIM_LONGDATA:
        meldungen.append((time.time(), inst, "SysEx", 0, 0))


cb = CB(rueckruf)
offen = []
for i, name in enumerate(namen):
    h = wintypes.HANDLE()
    r = winmm.midiInOpen(ctypes.byref(h), i, ctypes.cast(cb, ctypes.c_void_p), i, 0x30000)  # CALLBACK_FUNCTION
    if r == 0:
        winmm.midiInStart(h)
        offen.append(h)
    else:
        print(f"  {name}: nicht zu oeffnen (Fehler {r} - evtl. von anderem Programm belegt)", flush=True)
print(f"{len(offen)} geoeffnet, hoere {DAUER:.0f} s mit ...", flush=True)
ende = time.time() + DAUER
gezeigt = 0
while time.time() < ende:
    time.sleep(0.5)
    while gezeigt < len(meldungen) and gezeigt < 400:
        t, inst, st, d1, d2 = meldungen[gezeigt]
        art = st if isinstance(st, str) else {0x80: "NoteOff", 0x90: "NoteOn", 0xB0: "CC", 0xC0: "ProgChange",
                                               0xE0: "PitchBend"}.get(st & 0xF0, hex(st))
        kanal = "" if isinstance(st, str) or st >= 0xF0 else f" Kanal {(st & 0x0F) + 1}"
        print(f"  {time.strftime('%H:%M:%S', time.localtime(t))} {namen[inst]}: {art}{kanal} {d1} {d2}", flush=True)
        gezeigt += 1
for h in offen:
    winmm.midiInStop(h)
    winmm.midiInClose(h)
print(f"Fertig: {len(meldungen)} Meldungen", flush=True)
