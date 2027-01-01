@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH=src"
set "PYTHONUTF8=1"
set "NOTION_TOKEN="
python -B integrations\finos\local.py
if errorlevel 1 (
    pause
    exit /b 1
)
set "TAB=inbox"
if "%~1"=="brief" set "TAB=brief"
python -B -m tuna_farm research --local --workflow --open --tab %TAB%
if errorlevel 1 pause
