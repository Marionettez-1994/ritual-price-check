@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" python -m venv .venv || goto :fail
".venv\Scripts\python.exe" -m pip install --timeout 60 --retries 10 -r requirements.txt || goto :fail
echo Done. Start the program with run.bat
pause
exit /b 0
:fail
echo Installation failed. Python 3.12 or newer is needed: https://www.python.org/downloads/
pause
exit /b 1
