@echo off
cd /d "%~dp0"
echo Running Tin with a visible console, so any error messages show up here.
echo Close this window to quit Tin.
echo.
".venv\Scripts\python.exe" main.py
pause
