@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [Heron] Python virtual environment not found at .venv\Scripts\python.exe
    echo [Heron] Please create .venv and run: .venv\Scripts\pip install -e ".[dev]"
    pause
    exit /b 1
)

echo [Heron] Starting backend API & UI server on http://127.0.0.1:8787 ...
start "" "http://127.0.0.1:8787"
".venv\Scripts\python.exe" -m uvicorn backend.main:app --host 127.0.0.1 --port 8787
