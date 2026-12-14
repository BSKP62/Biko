@echo off
REM Lance USB Share Radmin (demande les droits administrateur si besoin)
cd /d "%~dp0"
where pythonw >nul 2>nul
if errorlevel 1 (
  echo Python n'est pas installe. Telechargez-le sur https://www.python.org/downloads/
  echo ^(cochez "Add python.exe to PATH" pendant l'installation^)
  pause
  exit /b 1
)
start "" pythonw -m usbshare
