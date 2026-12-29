@echo off
title WiseBuyerPicks 4-Channel Studio
cd /d "%~dp0"

echo Checking FastAPI & Uvicorn...
python -c "import fastapi, uvicorn" >nul 2>&1
if errorlevel 1 (
    echo Installing fastapi and uvicorn...
    python -m pip install fastapi uvicorn
)

echo Opening WiseBuyerPicks Studio at http://127.0.0.1:8765 ...
start "" http://127.0.0.1:8765
python -m uvicorn dashboard.app:app --host 127.0.0.1 --port 8765
pause
