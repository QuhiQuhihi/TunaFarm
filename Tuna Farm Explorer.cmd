@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH=src"
set "PYTHONUTF8=1"
python -B -m tuna_farm.explorer --open %*
if errorlevel 1 (
    pause
    exit /b 1
)
