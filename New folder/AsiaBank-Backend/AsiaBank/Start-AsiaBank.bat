@echo off
setlocal
cd /d "%~dp0"
if not exist "Frontend\AsiaBank-Frontend.html" (
    echo Copy AsiaBank-Frontend.html into the Frontend folder and try again.
    pause
    exit /b 1
)
cd /d "%~dp0Backend"
if exist ".venv\Scripts\python.exe" goto deps
where py >nul 2>&1
if errorlevel 1 goto python
py -3 -m venv .venv
if errorlevel 1 goto fail
goto deps
:python
python -m venv .venv
if errorlevel 1 goto fail
:deps
if exist ".venv\installed.txt" goto run
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto fail
echo Installed > ".venv\installed.txt"
:run
".venv\Scripts\python.exe" launch.py
if errorlevel 1 goto fail
exit /b 0
:fail
echo Check the message above and START-HERE.txt. Use Python 3.12 or 3.13 and Tesseract with English data.
pause
exit /b 1
