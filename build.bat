@echo off
rem Builds output\EmoteDisabler.exe
cd /d "%~dp0"
set PY=.venv\Scripts\python.exe
%PY% -m pip install -q -r requirements.txt -r requirements-dev.txt || exit /b 1
%PY% -m PyInstaller --noconfirm --clean --onefile --windowed --name EmoteDisabler --icon "%~dp0icon.ico" --distpath output --workpath output\build --specpath output\build ui.py || exit /b 1
echo Done: output\EmoteDisabler.exe
