# Autostart: SongBeamer erst nach OBS/Liedfilter starten (songbeamer_starten.py).
# Sichert den bisherigen Eintrag nach C:\Liedfilter\autostart_sicherung\SongBeamer.lnk.
# Rueckgaengig:  powershell -ExecutionPolicy Bypass -File C:\Liedfilter\autostart_umstellen.ps1 -Zurueck
param([switch]$Zurueck)

$ordner = [Environment]::GetFolderPath('Startup')
$lnk = Join-Path $ordner 'SongBeamer.lnk'
$sicherung = 'C:\Liedfilter\autostart_sicherung'
$shell = New-Object -ComObject WScript.Shell

if ($Zurueck) {
    Copy-Item (Join-Path $sicherung 'SongBeamer.lnk') $lnk -Force
    Write-Host "Alter Autostart-Eintrag wiederhergestellt: $lnk"
    return
}

if (Test-Path $lnk) {
    $alt = $shell.CreateShortcut($lnk)
    if ($alt.TargetPath -like '*SongBeamer.exe') {
        New-Item -ItemType Directory -Force $sicherung | Out-Null
        Copy-Item $lnk $sicherung -Force
        Write-Host "Gesichert: $sicherung\SongBeamer.lnk (Ziel war $($alt.TargetPath))"
    }
}

$l = $shell.CreateShortcut($lnk)
$l.TargetPath = 'C:\Liedfilter\.venv\Scripts\pythonw.exe'
$l.Arguments = '"C:\Liedfilter\songbeamer_starten.py"'
$l.WorkingDirectory = 'C:\Liedfilter'
$l.IconLocation = 'C:\Program Files (x86)\SongBeamer\SongBeamer.exe,0'
$l.Description = 'SongBeamer erst starten, wenn OBS und das Regie-Plugin laufen'
$l.Save()

$neu = $shell.CreateShortcut($lnk)
Write-Host "Autostart jetzt: $($neu.TargetPath) $($neu.Arguments)"
