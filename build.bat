@echo off
rem Builds output\EmoteDisabler.exe
cd /d "%~dp0"
set PY=.venv\Scripts\python.exe
%PY% -m pip install -q -r requirements.txt -r requirements-dev.txt || exit /b 1
%PY% -m PyInstaller --noconfirm --clean --distpath output --workpath output\build EmoteDisabler.spec || exit /b 1
echo Done: output\EmoteDisabler.exe
