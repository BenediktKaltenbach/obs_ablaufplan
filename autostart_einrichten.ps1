# Regie-Plugin eigenstaendig starten (Nutzer, 23.12.2026): beim Anmelden, unabhaengig von OBS.
# Das Plugin verbindet sich mit OBS, sobald OBS laeuft, und laeuft weiter, wenn OBS endet oder abstuerzt.
# Das OBS-Skript (liedfilter_obs.lua) darf bleiben: Laeuft das Plugin schon, beendet sich das zweite sofort,
# und beim Schliessen von OBS laeuft das eigenstaendige weiter.
#
# Legt an:
#   - Autostart:     Regie-Plugin.lnk  -> .venv\Scripts\pythonw.exe liedfilter.py
#   - Desktop:       Regie.lnk  -> Programmfenster (programm.py); startet das Plugin mit, wenn es nicht laeuft
#   - Desktop:       Regie im Browser.url -> http://127.0.0.1:8765/app  (alles gross auf dem zweiten Bildschirm)
# Rueckgaengig:  powershell -ExecutionPolicy Bypass -File autostart_einrichten.ps1 -Zurueck
param([switch]$Zurueck)

$hier = $PSScriptRoot
$autostart = Join-Path ([Environment]::GetFolderPath('Startup')) 'Regie-Plugin.lnk'
$desktop = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Regie im Browser.url'
$fenster = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Regie.lnk'

if ($Zurueck) {
    foreach ($d in @($autostart, $desktop, $fenster)) {
        if (Test-Path $d) { Remove-Item $d; Write-Host "Entfernt: $d" }
    }
    Write-Host "Das Regie-Plugin startet wieder nur mit OBS."
    return
}

$python = Join-Path $hier '.venv\Scripts\pythonw.exe'
if (-not (Test-Path $python)) { Write-Error "$python fehlt - erst einrichten.cmd ausfuehren."; return }
# Eigener Name im Task-Manager: Kopie des Starters als Regie-Plugin.exe (regie_exe.py)
& (Join-Path $hier '.venv\Scripts\python.exe') (Join-Path $hier 'regie_exe.py') | Out-Null
$regie = Join-Path $hier '.venv\Scripts\Regie-Plugin.exe'
if (Test-Path $regie) { $python = $regie }

$shell = New-Object -ComObject WScript.Shell
$l = $shell.CreateShortcut($autostart)
$l.TargetPath = $python
$l.Arguments = '"' + (Join-Path $hier 'liedfilter.py') + '"'
$l.WorkingDirectory = $hier
$l.Description = 'Regie-Plugin (Ablauf, Ton, SongBeamer, Liedfilter) - unabhaengig von OBS'
$l.Save()
Write-Host "Autostart: $autostart"

$python = Join-Path $hier '.venv\Scripts\Regie.exe'
if (-not (Test-Path $python)) { $python = Join-Path $hier '.venv\Scripts\pythonw.exe' }
$l = $shell.CreateShortcut($fenster)
$l.TargetPath = $python
$l.Arguments = '"' + (Join-Path $hier 'programm.py') + '"'
$l.WorkingDirectory = $hier
$l.IconLocation = (Join-Path $hier 'regie.ico')
$l.Description = 'Regie: Ablauf, Ton, SongBeamer, Vorbereitung und Einstellungen'
$l.Save()
& (Join-Path $hier '.venv\Scripts\python.exe') (Join-Path $hier 'taskleiste.py') $fenster | Out-Null  # gleiche Kennung wie das Fenster
Write-Host "Desktop:   $fenster"

Set-Content -Path $desktop -Encoding ASCII -Value "[InternetShortcut]`r`nURL=http://127.0.0.1:8765/app`r`n"
Write-Host "Desktop:   $desktop"
Write-Host "Ab der naechsten Anmeldung laeuft das Regie-Plugin von selbst. Jetzt sofort starten: Doppelklick auf $autostart"
