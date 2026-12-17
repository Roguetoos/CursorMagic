@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  python -m venv .venv
  .venv\Scripts\python.exe -m pip install -r requirements.txt
)

.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --windowed --name CursorMagic --icon "%~dp0assets\app.ico" main.py
if errorlevel 1 exit /b 1
echo.
echo Built dist\CursorMagic.exe
