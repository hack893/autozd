@echo off
cd /d "%~dp0"

:: Start Auto Billing Web UI

python -c "import flask" 2>nul
if errorlevel 1 (
    pip install flask -q
)
if not exist logs mkdir logs

start /MIN python main.py ui
timeout /t 3 /nobreak >nul
start http://localhost:8080

cls
echo +-------------------------------------------+
echo ^|  Auto Billing System - Running            ^|
echo +-------------------------------------------+
echo.
echo   Web UI: http://localhost:8080
echo.
echo   Close this window to stop.
echo.
pause
taskkill /f /im python.exe >nul 2>nul
