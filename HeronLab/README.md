# HeronLab — Modular Learning Toolbox

HeronLab is a local-first desktop learning toolbox built with **Tauri v2 (Rust + WebView2)**, a **React + TypeScript** frontend, and a **Python FastAPI** backend packaged as a PyInstaller sidecar.

## Directory Layout

- `HeronLab/` — Desktop application source (`backend/`, `frontend/`, `src-tauri/`, `scripts/`, `tests/`).
- `UserGuide/` — Modular static HTML user guide (`index.html` + `guide/`).

## Desktop Run & Build (Windows)

### Run Packaged Desktop App
- Installer: `HeronLab/src-tauri/target/release/bundle/nsis/HeronLab_0.6.7_x64-setup.exe`
- Portable binary: `HeronLab/src-tauri/target/release/heronlab.exe` (keep `heron-backend.exe` alongside it)

### Development Mode
```powershell
# Terminal 1 (FastAPI Backend)
cd HeronLab
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8787 --reload

# Terminal 2 (Tauri Desktop Window + Vite HMR)
cd HeronLab
.\frontend\node_modules\.bin\tauri.cmd dev
```

### Full Release Build
```powershell
cd HeronLab

# 1. Build frontend dist
cd frontend; npm run build; cd ..

# 2. Build FastAPI PyInstaller sidecar
.\.venv\Scripts\python.exe .\scripts\build_sidecar.py

# 3. Build Tauri .exe & NSIS installer
.\frontend\node_modules\.bin\tauri.cmd build
```

## Architecture Highlights

- **Tabbed Settings Modal**: General (ZH/EN i18n), Theme (Day/Night blue-yellow palettes + 4-role live-preview local font picker), Storage (Mother Data Root & Obsidian Vault), and Global LLM API Pool.
- **Mother / Child `output/` Contract**: Every module workspace (`heron_data/workspaces/<module>/<slug>/`) isolates raw/intermediate artifacts (`raw/`, `ocr/`, `parsed/`, `state.json`) and exposes only `output/manifest.json` + final Markdown/images to the Obsidian Vault Publisher (`heron_managed: true`).
- **Pluggable Modules**:
  - Backend: add a router under `backend/modules/<module_id>/` and register in `backend/main.py`.
  - Frontend: add a module under `frontend/src/modules/<module_id>/` and register in `frontend/src/moduleRegistry.ts`.

## Tests

```powershell
cd HeronLab
.\.venv\Scripts\python.exe -m pytest -v
```
