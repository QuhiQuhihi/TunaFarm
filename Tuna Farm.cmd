@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH=src"
set "PYTHONUTF8=1"
python integrations\finos\local.py
if errorlevel 1 (
    pause
    exit /b 1
)
python -m tuna_farm finos --demo --open
if errorlevel 1 pause
