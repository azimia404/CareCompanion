@echo off
rem One-time setup: creates the .venv environment, installs exact library versions, builds the knowledge base.
cd /d "%~dp0"

where py >nul 2>&1
if errorlevel 1 (
  echo The "py" launcher was not found. Install Python 3.14 from https://www.python.org/downloads/ and run setup.bat again.
  pause
  exit /b 1
)

set PYVER=
for %%v in (3.14 3.13 3.12) do (
  if not defined PYVER (
    py -%%v --version >nul 2>&1 && set PYVER=%%v
  )
)
if not defined PYVER (
  echo Python 3.12, 3.13 or 3.14 was not found. Install Python 3.14 from https://www.python.org/downloads/ and run setup.bat again.
  pause
  exit /b 1
)
echo Using Python %PYVER%

if exist .venv (
  echo Removing the old .venv...
  rmdir /s /q .venv
)
echo Creating .venv...
py -%PYVER% -m venv .venv || goto :error

echo Installing libraries. The first time this takes a few minutes...
.venv\Scripts\python.exe -m pip install --upgrade pip || goto :error
.venv\Scripts\python.exe -m pip install -r requirements.lock || goto :error

echo Building the knowledge base from the knowledge folder...
.venv\Scripts\python.exe ingest.py || goto :error

echo.
echo Done. Start the bot by double-clicking start.bat
pause
exit /b 0

:error
echo.
echo Something failed. Copy the text above and send it to whoever is helping you.
pause
exit /b 1
