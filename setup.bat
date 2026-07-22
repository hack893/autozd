@echo off
cd /d "%~dp0"
setlocal enabledelayedexpansion

:: ============================================
:: Auto Billing System - One-Click Setup
:: ============================================

echo.
echo === Auto Billing System - Setup ===
echo.

:: Step 1: Check / Install Python
echo [1/4] Checking Python...

set PY_CMD=
where python >nul 2>&1 && set PY_CMD=python
if "%PY_CMD%"=="" (
    where py >nul 2>&1 && set PY_CMD=py
)

if not "%PY_CMD%"=="" goto PYTHON_OK

echo Python not found. Attempting auto-install...

:: Method 1: winget
where winget >nul 2>&1
if %ERRORLEVEL% EQU 0 (
    echo  - Trying winget...
    winget install --id Python.Python.3.12 -e --silent --accept-source-agreements >nul 2>&1
)

:: Method 2: PowerShell download
if "%PY_CMD%"=="" (
    echo  - Downloading Python 3.12.3...
    powershell -Command "$url='https://www.python.org/ftp/python/3.12.3/python-3.12.3-amd64.exe'; $out='python-installer.exe'; [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; try { Invoke-WebRequest -Uri $url -OutFile $out -UseBasicParsing; Write-Host 'Installing...'; Start-Process $out -ArgumentList '/quiet InstallAllUsers=0 PrependPath=1' -Wait; Remove-Item $out } catch { exit 1 }"
    :: Try direct path after install
    for %%d in ("%LOCALAPPDATA%\Programs\Python\Python312\python.exe") do (
        if exist "%%~d" set PY_CMD="%%~d"
    )
    if "%PY_CMD%"=="" (
        where python >nul 2>&1 && set PY_CMD=python
    )
    if "%PY_CMD%"=="" (
        where py >nul 2>&1 && set PY_CMD=py
    )
)

:: Check again
if "%PY_CMD%"=="" (
    echo.
    echo [ERROR] Could not install Python automatically.
    echo Install from: https://www.python.org/downloads/
    echo Check "Add Python to PATH" during install.
    pause
    exit /b 1
)

:PYTHON_OK
echo [OK] Python ready
%PY_CMD% --version

:: Step 2: Install dependencies
echo.
echo [2/4] Installing dependencies...
%PY_CMD% -m pip install -r requirements.txt -q
if %ERRORLEVEL% NEQ 0 (
    %PY_CMD% -m pip install -r requirements.txt -q
)
echo [OK] Dependencies ready

:: Step 3: Init database
echo.
echo [3/4] Initializing database...
if not exist data mkdir data
%PY_CMD% main.py init-db >nul 2>&1
echo [OK] Database ready

:: Step 4: Create output dirs
echo.
echo [4/4] Creating output directories...
mkdir output\drafts output\confirmed output\monthly output\quotes logs >nul 2>&1
echo [OK] Directories ready

:: Done
echo.
echo +-------------------------------------------+
echo ^|  Auto Billing System - Setup Complete!    ^|
echo +-------------------------------------------+
echo.
echo   To start:  double-click  start.bat
echo.
pause
