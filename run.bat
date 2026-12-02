@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Creating the Oak's Lab Python environment...
    where py >nul 2>&1
    if not errorlevel 1 (
        py -3.12 -m venv .venv
    ) else (
        where python >nul 2>&1
        if errorlevel 1 goto no_python
        python -m venv .venv
    )
    if errorlevel 1 goto setup_failed

    echo Installing required packages...
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 goto install_failed
)

".venv\Scripts\python.exe" -m app.main
if errorlevel 1 goto app_failed
exit /b 0

:no_python
echo Python 3.12 was not found. Install Python 3.12 and enable the Python Launcher, then run this file again.
pause
exit /b 1

:setup_failed
echo Could not create the Python environment. Check that Python 3.12 is installed.
pause
exit /b 1

:install_failed
echo Package installation failed. Check your internet connection and try again.
pause
exit /b 1

:app_failed
echo Oak's Lab closed with an error. Read the error above or check data\logs\bot.log.
pause
exit /b 1
