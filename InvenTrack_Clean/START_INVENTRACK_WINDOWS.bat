@echo off
setlocal
cd /d "%~dp0"
echo ============================================
echo      InvenTrack Advanced - Local Setup
echo ============================================
if not exist ".venv\Scripts\python.exe" (
    echo Creating a Python virtual environment...
    py -3 -m venv .venv
    if errorlevel 1 (
        echo ERROR: Python could not create the virtual environment.
        echo Please install Python 3.10 or newer and try again.
        pause
        exit /b 1
    )
)
echo Installing or updating dependencies...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r backend\requirements.txt
if errorlevel 1 (
    echo ERROR: Package installation failed. Check your internet connection.
    pause
    exit /b 1
)
echo.
echo Starting InvenTrack server...
echo Open your browser at http://127.0.0.1:8000
cd backend
"..\.venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
pause
