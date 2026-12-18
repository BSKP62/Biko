@echo off
REM Cree dist\USBShareRadmin.exe (un seul fichier, demande les droits admin au lancement)
cd /d "%~dp0"
python -m pip install --upgrade pyinstaller pystray pillow || goto :err
python -m PyInstaller --noconfirm --onefile --windowed --uac-admin ^
  --hidden-import pystray._win32 --name USBShareRadmin run.py || goto :err
echo.
echo OK : dist\USBShareRadmin.exe
pause
exit /b 0
:err
echo Echec de la compilation.
pause
exit /b 1
