@echo off
setlocal
cd /d "%~dp0..\.."
set "PYTHONUTF8=1"
python -B research\market_atlas\serve.py --port 52483 --open
if errorlevel 1 pause
