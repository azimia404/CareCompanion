@echo off
rem Rebuilds the knowledge base. Run after adding or changing files in the knowledge folder.
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Run setup.bat first.
  pause
  exit /b 1
)
.venv\Scripts\python.exe ingest.py
pause
