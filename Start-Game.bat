@echo off
setlocal
rem One click to play alone on this computer: starts the server in its own
rem window, then the client here; the species lab opens in your browser.
rem Close both windows (or press Ctrl+C in them) to stop.
rem Settings: server.properties and client.properties next to this file.

set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"
set "PY=%ROOT%\venv\Scripts\python.exe"

where python >nul 2>&1
if errorlevel 1 (
    echo [start] python not found on PATH. Install Python 3.10+ ^(tick "Add Python to PATH"^), then run again.
    pause
    exit /b 1
)
if not exist "%PY%" (
    echo [start] first run: creating venv at %ROOT%\venv ...
    python -m venv "%ROOT%\venv"
    if errorlevel 1 (
        echo [start] venv creation failed.
        pause
        exit /b 1
    )
)
"%PY%" -c "import numpy, websockets" >nul 2>&1
if errorlevel 1 (
    echo [start] first run: installing dependencies, this can take a few minutes ...
    "%PY%" -m pip install -r "%ROOT%\requirements.txt"
    if errorlevel 1 (
        echo [start] pip install failed.
        pause
        exit /b 1
    )
)

echo [start] starting the server in a new window ...
start "Cell Tide server" "%ROOT%\server\start.bat"
echo [start] starting the client; the species lab will open in your browser.
call "%ROOT%\client\start.bat"
