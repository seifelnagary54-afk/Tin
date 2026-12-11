@echo off
rem Makes THIS folder the Tin you use: closes any running Tin (old copies too), points the Desktop /
rem Start menu shortcuts and the "start with Windows" entry here, then starts this Tin.
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
    echo This copy of Tin isn't installed yet. Double-click "Install Tin.bat" first.
    pause
    exit /b 1
)

echo Closing any running Tin...
powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter \"name like 'python%%'\" | Where-Object { $_.CommandLine -match 'main\.py' -and $_.CommandLine -match 'Nix|Tin' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
timeout /t 1 /nobreak >nul

echo Pointing the Tin shortcuts to this folder...
".venv\Scripts\python.exe" make_shortcuts.py >nul 2>&1
echo Updating the pinned taskbar icon...
powershell -NoProfile -Command "$ws = New-Object -ComObject WScript.Shell; $dir = Join-Path $env:APPDATA 'Microsoft\Internet Explorer\Quick Launch\User Pinned\TaskBar'; Get-ChildItem $dir -Filter *.lnk -EA 0 | Where-Object { $l0 = $ws.CreateShortcut($_.FullName); $_.Name -match 'Tin|Nix' -or $l0.Arguments -match 'main\.py' } | ForEach-Object { $l = $ws.CreateShortcut($_.FullName); $l.TargetPath = '%~dp0.venv\Scripts\pythonw.exe'; $l.Arguments = '\"%~dp0main.py\"'; $l.WorkingDirectory = '%~dp0.'; $l.IconLocation = '%~dp0assets\tin_dark.ico'; $l.Save() }"
ie4uinit.exe -show >nul 2>&1
ie4uinit.exe -ClearIconCache >nul 2>&1
powershell -NoProfile -Command "Get-ChildItem (Join-Path $env:LOCALAPPDATA 'Microsoft\Windows\Explorer') -Filter 'iconcache_*.db' -EA 0 | Remove-Item -Force -EA 0" >nul 2>&1
".venv\Scripts\python.exe" -c "import os,sys; sys.path.insert(0, r'%~dp0.'); import winutil; p = winutil.startup_script_path(); os.path.exists(p) and winutil.set_start_with_windows(True)" >nul 2>&1

echo Starting Tin...
start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0main.py"
echo Done. You can close this window.
timeout /t 3 >nul
