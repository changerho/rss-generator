@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  py -3 -m venv .venv
  if errorlevel 1 python -m venv .venv
)
if not exist ".venv\Scripts\python.exe" goto error
".venv\Scripts\python.exe" -c "import requests,lxml,cssselect,truststore" >nul 2>&1
if errorlevel 1 (
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
  if errorlevel 1 goto error
)
".venv\Scripts\python.exe" manager.py
if errorlevel 1 goto error
exit /b 0
:error
echo Could not start RSS Manager. Check Python 3, Tkinter and network.
pause
exit /b 1
