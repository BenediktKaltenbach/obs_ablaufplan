-- Liedfilter mit OBS starten und beenden.
--
-- Einrichten (einmal): OBS -> Werkzeuge -> Skripte -> "+" -> diese Datei waehlen.
-- Danach startet der Liedfilter jedes Mal mit OBS und endet mit OBS.
-- Das Bedienfeld "Liedfilter" traegt sich beim Beenden von OBS selbst als Dock
-- ein und erscheint ab dem naechsten Start (siehe ANLEITUNG.md).
--
-- Hotkeys fuer das Ablauf-Dock: OBS -> Einstellungen -> Hotkeys -> "Ablauf: Weiter" /
-- "Ablauf: Zurueck". OBS-Hotkeys wirken systemweit, also auch, wenn SongBeamer vorne
-- ist - und das Stream Deck kann die Taste senden. Ein Tastendruck haengt nur eine
-- Zeile an ablauf_befehl.txt an; der Liedfilter liest sie. (Kein Programmstart: ein
-- aufblitzendes Fenster koennte SongBeamer den Tastatur-Fokus nehmen.)

obs = obslua

local HOTKEYS = {
    { name = "liedfilter_ablauf_weiter",  text = "Ablauf: Weiter (nächste Folie oder nächster Punkt)", befehl = "weiter" },
    { name = "liedfilter_ablauf_zurueck", text = "Ablauf: Zurück",  befehl = "zurueck" },
    { name = "liedfilter_ablauf_punkt",   text = "Ablauf: Punkt überspringen (auch mitten im Lied)", befehl = "punkt" },
}

local function ordner()
    return (script_path():gsub("/", "\\"))
end

function script_description()
    return "<b>Regie-Plugin</b><br>Startet Liedfilter, Ablauf und Mikro-Steuerung mit OBS und beendet sie mit OBS.<br>" ..
           "Die Docks <b>Liedfilter</b>, <b>Ablauf</b> und <b>Ablauf-Einstellungen</b> richten sich beim Beenden von OBS " ..
           "selbst als Docks ein und erscheinen ab dem n&auml;chsten Start (Ansicht &rarr; Docks).<br>" ..
           "Hotkeys: Einstellungen &rarr; Hotkeys &rarr; <b>Ablauf: Weiter</b> / <b>Ablauf: Zur&uuml;ck</b> / " ..
           "<b>Ablauf: Punkt &uuml;berspringen</b>."
end

local function beenden()
    -- Bittet einen laufenden Liedfilter, die Liedtexte auszublenden und sich zu beenden.
    -- Wurde das Regie-Plugin eigenstaendig gestartet (Autostart), laeuft es weiter ("von": "obs").
    os.execute('curl.exe -s -m 3 -X POST -H "X-Liedfilter: 1" -H "Content-Type: application/json" ' ..
               '-d "{\\"aktion\\":\\"beenden\\",\\"von\\":\\"obs\\"}" http://127.0.0.1:8765/befehl >NUL 2>&1')
end

local function ablauf_befehl(befehl)
    local f = io.open(ordner() .. "ablauf_befehl.txt", "a")
    if f ~= nil then
        f:write(befehl .. " " .. os.time() .. "\n")
        f:close()
    end
end

function script_load(settings)
    for _, h in ipairs(HOTKEYS) do
        h.id = obs.obs_hotkey_register_frontend(h.name, h.text, function(gedrueckt)
            if gedrueckt then ablauf_befehl(h.befehl) end
        end)
        local belegung = obs.obs_data_get_array(settings, h.name)
        obs.obs_hotkey_load(h.id, belegung)
        obs.obs_data_array_release(belegung)
    end

    local o = ordner()
    local python = o .. ".venv\\Scripts\\pythonw.exe"
    local f = io.open(python, "r")
    if f == nil then
        obs.script_log(obs.LOG_WARNING, "Regie-Plugin: " .. python .. " nicht gefunden - siehe ANLEITUNG.md")
        return
    end
    f:close()
    -- Eigener Name im Task-Manager, wenn das Plugin seine Kopie schon angelegt hat (regie_exe.py)
    local regie = o .. ".venv\\Scripts\\Regie-Plugin.exe"
    local g = io.open(regie, "r")
    if g ~= nil then g:close(); python = regie end
    -- Laeuft schon einer (Skript neu geladen oder eigenstaendig per Autostart), beendet sich der neue sofort.
    -- start "" /B: im Hintergrund, OBS wartet nicht darauf
    os.execute('start "" /B "' .. python .. '" "' .. o .. 'liedfilter.py" --mit-obs')
    obs.script_log(obs.LOG_INFO, "Regie-Plugin gestartet (Protokoll: " .. o .. "liedfilter.log)")
end

function script_save(settings)
    for _, h in ipairs(HOTKEYS) do
        if h.id ~= nil then
            local belegung = obs.obs_hotkey_save(h.id)
            obs.obs_data_set_array(settings, h.name, belegung)
            obs.obs_data_array_release(belegung)
        end
    end
end

function script_unload()
    beenden()
end
