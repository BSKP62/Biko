@echo off
REM Cree dist\USBShareRadmin.exe (un seul fichier, demande les droits admin au lancement)
cd /d "%~dp0"
python prepare_bundled.py || goto :err
python -m pip install pyinstaller==6.17.0 -r requirements.txt || goto :err
python -m unittest discover -s tests -q || goto :err
python -m PyInstaller --noconfirm --onefile --windowed --uac-admin ^
  --add-data "bundled;bundled" --hidden-import pystray._win32 --name USBShareRadmin run.py || goto :err
echo.
echo OK : dist\USBShareRadmin.exe
pause
exit /b 0
:err
echo Echec de la compilation.
pause
exit /b 1
