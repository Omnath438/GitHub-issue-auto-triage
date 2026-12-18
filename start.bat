@echo off
rem One command for Windows: sets up Python, installs, starts.
cd /d "%~dp0"
if not exist .venv python -m venv .venv
call .venv\Scripts\activate
pip install -q -r requirements.txt
python run.py
