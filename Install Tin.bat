@echo off
setlocal
title Installing Tin
cd /d "%~dp0"

echo.
echo   ==========================================
echo      Installing Tin - your AI mouse buddy
echo   ==========================================
echo.

rem ---- 1. Find Python ----
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (
    where python >nul 2>nul && set "PY=python"
)
if not defined PY goto :nopython
%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3,9) else 1)" >nul 2>nul
if errorlevel 1 goto :nopython

rem ---- 2. Private Python environment for Tin ----
echo [1/3] Setting up Tin's own Python environment...
if not exist ".venv\Scripts\python.exe" (
    %PY% -m venv .venv
    if errorlevel 1 goto :fail
)

echo [2/3] Downloading the parts Tin needs (takes 1-3 minutes)...
".venv\Scripts\python.exe" -m pip install --upgrade pip --quiet
".venv\Scripts\python.exe" -m pip install -r requirements.txt --quiet
if errorlevel 1 goto :fail

rem ---- 3. Shortcuts on the Desktop and in the Start menu ----
echo [3/3] Creating shortcuts...
".venv\Scripts\python.exe" make_shortcuts.py
if errorlevel 1 echo   (Couldn't make shortcuts - you can start Tin with "Start Tin.bat" instead.)

echo.
echo   Done! Tin is starting now.
echo   Next time, open it from the "Tin" icon on your Desktop.
echo.
start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0main.py"
timeout /t 6 >nul
exit /b 0

:nopython
echo   Python is not installed (Tin needs it to run).
echo.
echo   1. The Python download page will open now.
echo   2. Download and run the installer.
echo   3. IMPORTANT: tick "Add python.exe to PATH" on the first screen.
echo   4. Then double-click "Install Tin.bat" again.
echo.
start "" "https://www.python.org/downloads/windows/"
pause
exit /b 1

:fail
echo.
echo   Something went wrong while installing. Check your internet connection
echo   and run "Install Tin.bat" again. If it keeps failing, send the text above
echo   to Claude and ask for help.
pause
exit /b 1
