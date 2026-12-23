@echo off
rem Little-Chess (Swiss chess tournament manager) - double-click to start.
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
    echo Python was not found. Install Python 3.10+ from python.org
    echo ^(tick "Add python.exe to PATH" during installation^).
    pause
    exit /b 1
)
python app.py
pause
