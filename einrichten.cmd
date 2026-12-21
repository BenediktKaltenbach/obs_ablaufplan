@echo off
rem Liedfilter einrichten: Python-Umgebung anlegen, Pakete installieren, Assistent starten.
rem Einfach doppelklicken. Kann beliebig oft wiederholt werden.
setlocal
chcp 65001 >nul
cd /d "%~dp0"
title Regie-Plugin einrichten

set "PY="
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1 && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1 && set "PY=python"
if not defined PY (
    echo Python 3.11 oder neuer wurde nicht gefunden.
    echo.
    choice /C JN /M "Python 3.14 jetzt mit winget installieren (nur fuer diesen Benutzer)"
    if errorlevel 2 goto ohne_python
    winget install -e --id Python.Python.3.14 --scope user
    echo.
    echo Python ist installiert. Bitte dieses Fenster schliessen und einrichten.cmd NEU starten,
    echo damit Windows das neue Python findet.
    pause
    exit /b 0
)

if not exist ".venv\Scripts\python.exe" (
    echo Lege die Python-Umgebung .venv an ...
    %PY% -m venv .venv || goto fehler
)

echo Installiere die Pakete ...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements-fest.txt
if errorlevel 1 (
    echo Feste Versionen passen nicht zu diesem Python - nehme die aktuellen ...
    ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt || goto fehler
)

".venv\Scripts\python.exe" einrichten.py %*
echo.
pause
exit /b 0

:ohne_python
echo Ohne Python geht es nicht: https://www.python.org/downloads/ (Haken bei "Add to PATH"),
echo danach einrichten.cmd erneut starten.
pause
exit /b 1

:fehler
echo.
echo Einrichtung abgebrochen - siehe Meldung oben. Internetverbindung pruefen und erneut starten.
pause
exit /b 1
