# Heron — Modular Learning Toolbox

Heron is a modular local web toolbox combining deterministic Python pipelines, workspace-level LLM harnesses, and an Obsidian-linked knowledge hub.

## Quick Start (Windows)

```powershell
# 1. Start Heron (serves both FastAPI backend & built React UI on http://127.0.0.1:8787)
.\start-heron.cmd
```

For frontend hot-reload development:

```powershell
# Terminal 1 (Backend)
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8787 --reload

# Terminal 2 (Frontend)
cd frontend
npm run dev
```

## Architecture Highlights

- **Global Settings vs. Tool Settings**:
  - **Global Settings**: Shared OpenAI-compatible LLM API profile pool + Mother Data Root (`heron_data/`) + Obsidian Vault path.
  - **Textbook Tool Settings**: OCR provider (`mineru_local`, `vlm_api`, or `manual_import`), per-role LLM bindings (TOC/Syllabus, Chapter Sub-agent, Syllabus Mapping), and live-editable English extraction presets (`pure_math_derivation`, `applied_science_glossary`).
- **Mother / Child `output/` Contract**:
  - Every module workspace (`heron_data/workspaces/<module>/<slug>/`) isolates raw/intermediate artifacts (`raw/`, `ocr/`, `parsed/`, `state.json`) and exposes only `output/manifest.json` + final Markdown/images to the Obsidian Vault Publisher.
  - Files synced to Obsidian carry `heron_managed: true` in YAML frontmatter; handwritten Obsidian notes are never overwritten.
- **Pluggable Modules**:
  - Backend: add a router under `backend/modules/<module_id>/` and register in `backend/main.py`.
  - Frontend: add a Tab component under `frontend/src/modules/<module_id>/` and register in `frontend/src/moduleRegistry.ts`.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```
