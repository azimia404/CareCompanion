@echo off
rem Chat with the assistant in this window. /debug shows search queries and fragments, /exit quits.
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Run setup.bat first.
  pause
  exit /b 1
)
.venv\Scripts\python.exe chat_cli.py
pause
