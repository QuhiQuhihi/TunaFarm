@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "FEED_PY=%LOCALAPPDATA%\Tuna Farm\Research\workspace\feeds\us_peers\.venv\Scripts\python.exe"
if exist "%FEED_PY%" (
    "%FEED_PY%" -I -B -X utf8 integrations\filings\search.py
) else (
    py -3.12 -I -B -X utf8 integrations\filings\search.py
)
if errorlevel 1 (
    pause
    exit /b 1
)
