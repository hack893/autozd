@echo off
cd /d "%~dp0"

:: Quick confirm bills for a given date

set /p input="Enter date (YYYY-MM-DD, Enter=today): "
if "%input%"=="" set input=today
python main.py confirm %input%
echo.
pause
