@echo off
REM Cree dist\USBShareRadmin.exe (un seul fichier, demande les droits admin au lancement)
cd /d "%~dp0"
python -m pip install --upgrade pyinstaller || goto :err
python -m PyInstaller --noconfirm --onefile --windowed --uac-admin ^
  --name USBShareRadmin run.py || goto :err
echo.
echo OK : dist\USBShareRadmin.exe
pause
exit /b 0
:err
echo Echec de la compilation.
pause
exit /b 1
