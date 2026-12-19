@echo off
REM Double-click this file to start StaySync.
cd /d "%~dp0"
if not exist venv\Scripts\activate.bat (
    echo Creating virtual environment...
    python -m venv venv
    call venv\Scripts\activate.bat
    pip install -r requirements.txt
) else (
    call venv\Scripts\activate.bat
)
REM First run on this computer: create the demo accounts and data
if not exist data\users.json python seed_demo.py
start "" http://127.0.0.1:5000
python app.py
pause
