@echo off
cd /d "%~dp0"

:: Run daily billing task
:: To use a custom source dir, uncomment and edit:
:: set SOURCE_DIR=D:\photos\daily_orders

echo [%date% %time%] Auto Billing System - Daily Task >> logs\scheduler.log

if defined SOURCE_DIR (
    python main.py daily --source "%SOURCE_DIR%" >> logs\scheduler.log 2>&1
) else (
    python main.py daily >> logs\scheduler.log 2>&1
)

echo [%date% %time%] Done >> logs\scheduler.log
