@echo off
setlocal
if /i not "%~1"=="--demo" (
    call "%~dp0Tuna Farm Research.cmd"
    exit /b
)
cd /d "%~dp0"
set "PYTHONPATH=src"
set "PYTHONUTF8=1"
python -B integrations\finos\local.py
if errorlevel 1 (
    pause
    exit /b 1
)
python -B -m tuna_farm finos --demo --open
if errorlevel 1 pause
