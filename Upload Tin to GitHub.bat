@echo off
title Upload Tin to GitHub (private)
cd /d "%~dp0"
echo.
echo  Uploading Tin to your PRIVATE GitHub repo:
echo  https://github.com/seifelnagary54-afk/Tin
echo  (Your API keys are NOT included - they live in AppData, not in this folder.)
echo.

where git >nul 2>nul
if errorlevel 1 (
  echo  Git isn't installed - installing it now with winget...
  winget install --id Git.Git -e --source winget --accept-package-agreements --accept-source-agreements
  set "PATH=%PATH%;C:\Program Files\Git\cmd"
)
where git >nul 2>nul
if errorlevel 1 (
  echo  Couldn't install Git. Get it from https://git-scm.com/download/win then run this again.
  pause & exit /b 1
)

if not exist ".git" (
  git init -b main
  git remote add origin https://github.com/seifelnagary54-afk/Tin.git
)
git config user.name "seifelnagary54-afk"
git config user.email "seifelnagary54-afk@users.noreply.github.com"

git add -A

rem --- safety: never upload keys, settings or logs ---
git diff --cached --name-only | findstr /I /R "settings\.json \.log$ \.env _enc" >nul
if not errorlevel 1 (
  echo  STOPPED: a settings/log/key file was about to be uploaded. Nothing was sent.
  git reset -q
  pause & exit /b 1
)

git commit -q -m "Update Tin %date% %time:~0,5%" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" -m "Claude-Session: https://claude.ai/code/session_01N1fu6MCFxZSzYw7HYrCQs8"
echo.
echo  Sending... (the first time, a GitHub sign-in window opens - click "Authorize")
git push -u origin main
if errorlevel 1 (
  echo.
  echo  Upload failed - see the message above.
) else (
  echo.
  echo  Done! Tin is on GitHub (private). Run this file again any time to upload your latest changes.
)
echo.
pause
