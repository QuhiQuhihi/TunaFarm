@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0" || exit /b 1
set "PYTHONPATH=src"
set "PYTHONUTF8=1"

rem Preserve the active Python environment. Explorer may inherit a shorter PATH.
for %%P in (python.exe) do set "TF_PYTHON=%%~$PATH:P"
if /i "%TF_PYTHON%"=="%LOCALAPPDATA%\Microsoft\WindowsApps\python.exe" set "TF_PYTHON="
for %%P in (
    "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
    "%ProgramFiles%\Python312\python.exe"
    "%LOCALAPPDATA%\Microsoft\WindowsApps\python3.12.exe"
    "%LOCALAPPDATA%\Microsoft\WindowsApps\PythonSoftwareFoundation.Python.3.12_qbz5n2kfra8p0\python.exe"
) do if not defined TF_PYTHON if exist "%%~P" set "TF_PYTHON=%%~P"

set "TF_VERSION="
if not defined TF_PYTHON (
    for %%P in (py.exe) do set "TF_PYTHON=%%~$PATH:P"
    set "TF_VERSION=-3.12"
)
if not defined TF_PYTHON (
    echo Python 3.12 was not found. Install Python 3.12 or add its folder to PATH.
    pause
    exit /b 1
)
"%TF_PYTHON%" %TF_VERSION% -B -m tuna_farm.explorer --open %*
if errorlevel 1 (
    pause
    exit /b 1
)
