"""Textbook tool-specific settings (OCR engine, LLM role routing) and editable English prompt presets."""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

import yaml

from backend.core.db import HeronDB, get_db

MODULE_ID = "textbook"

DEFAULT_TEXTBOOK_SETTINGS: dict[str, Any] = {
    "ocr_provider": "mineru_local",  # mineru_local | vlm_api | manual_import
    "mineru_exe": "D:/mineru/venv/Scripts/mineru-kit.exe",
    "mineru_host": "127.0.0.1",
    "mineru_port": 8765,
    "mineru_tier": "standard",  # flash | basic | standard | advanced
    "mineru_ocr_mode": "auto",  # auto | ocr | txt
    "vlm_profile_id": "",
    "vlm_dpi": 180,
    "default_ocr_profile_id": "",
    "toc_profile_id": "",
    "chapter_profile_id": "",
    "chapter_concurrency": 3,
    "mapping_profile_id": "",
    "item_profile_id": "",
    "item_prompt": "",  # empty: the built-in text, so that later improvements still arrive
    "default_preset_id": "pure_math_derivation",
}

BUILTIN_PRESETS: dict[str, dict[str, Any]] = {
    "pure_math_derivation": {
        "id": "pure_math_derivation",
        "name": "Pure Math / Theory Derivation (English)",
        "description": (
            "High-density English study notes for algebra, calculus, and pure theory: "
            "explicit step-by-step derivations/proofs, every formula paired with a textbook worked example, "
            "pitfalls, and original textbook page anchors."
        ),
        "require_glossary": False,
        "require_derivation": True,
        "require_formula_examples": True,
        "system_prompt": (
            "You are an expert mathematics educator creating high-density, exam-grade English study notes "
            "from a textbook chapter. Never give shallow 1-sentence summaries. For every theorem, algebraic "
            "identity, or calculus rule: (1) include the rigorous derivation or proof chain showing key steps "
            "and validity conditions; (2) pair EVERY core formula with a concise, self-contained worked example "
            "drawn from or closely faithful to the textbook chapter; (3) record exact textbook page numbers and "
            "block IDs (`<!-- blk bXXXX-Y -->`) verbatim so the learner can jump back to the original page."
        ),
        "extra_instructions": (
            "- Output language: English exclusively, with LaTeX math ($...$ and $$...$$).\n"
            "- Organize knowledge points logically by mathematical theme rather than fragmented paragraphs.\n"
            "- Include a compact terminology/notation table if the chapter introduces new formal definitions."
        ),
    },
    "applied_science_glossary": {
        "id": "applied_science_glossary",
        "name": "Applied Math / Statistics / Mechanics / Science (English)",
        "description": (
            "High-density English study notes for applied mathematics and sciences: "
            "centralized chapter terminology & notation glossary at the top, modelling assumptions & workflows, "
            "every formula paired with a worked example, and original textbook page anchors."
        ),
        "require_glossary": True,
        "require_derivation": False,
        "require_formula_examples": True,
        "system_prompt": (
            "You are an expert applied mathematics and science educator creating high-density English study notes "
            "from a textbook chapter. Your notes must be dense, structured, and immediately actionable for rapid "
            "mastery: (1) ALWAYS build a comprehensive, centralized Terminology & Notation Glossary covering all "
            "key terms, random variables, physical quantities, units, and modelling assumptions in the chapter; "
            "(2) for every method or model, explain assumptions, step-by-step procedure, and boundary conditions; "
            "(3) pair EVERY core formula with a concrete worked example from the chapter showing substitutions and "
            "units/interpretation; (4) cite exact textbook page numbers and block IDs verbatim."
        ),
        "extra_instructions": (
            "- Output language: English exclusively, with LaTeX math ($...$ and $$...$$).\n"
            "- Glossary entries must be crisp, precise, and distinguish easily confused terms.\n"
            "- Include derivations where a formula is derived from first principles in the chapter."
        ),
    },
}


def get_textbook_settings(db: HeronDB | None = None) -> dict[str, Any]:
    database = db or get_db()
    return database.get_tool_settings(MODULE_ID, DEFAULT_TEXTBOOK_SETTINGS)


def save_textbook_settings(patch: dict[str, Any], db: HeronDB | None = None) -> dict[str, Any]:
    database = db or get_db()
    current = get_textbook_settings(database)
    current.update({k: v for k, v in patch.items() if k in DEFAULT_TEXTBOOK_SETTINGS})
    return database.save_tool_settings(MODULE_ID, current)


def _presets_dir(db: HeronDB | None = None) -> Path:
    database = db or get_db()
    pdir = database.get_data_root() / "presets" / "textbook"
    os.makedirs(pdir, exist_ok=True)
    return pdir


def ensure_builtin_presets(db: HeronDB | None = None) -> None:
    pdir = _presets_dir(db)
    for pid, data in BUILTIN_PRESETS.items():
        path = pdir / f"{pid}.yaml"
        if not path.exists():
            path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def list_presets(db: HeronDB | None = None) -> list[dict[str, Any]]:
    ensure_builtin_presets(db)
    pdir = _presets_dir(db)
    items: list[dict[str, Any]] = []
    for path in sorted(pdir.glob("*.yaml")):
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("id"):
                items.append(data)
        except Exception:
            continue
    return items


def get_preset(preset_id: str, db: HeronDB | None = None) -> dict[str, Any] | None:
    ensure_builtin_presets(db)
    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", preset_id)
    path = _presets_dir(db) / f"{safe_id}.yaml"
    if not path.exists():
        return None
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else None


def save_preset(preset: dict[str, Any], db: HeronDB | None = None) -> dict[str, Any]:
    ensure_builtin_presets(db)
    raw_id = str(preset.get("id") or "").strip()
    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "_", raw_id).strip("_")
    if not safe_id:
        raise ValueError("Preset id must contain letters or digits")
    record = {
        "id": safe_id,
        "name": str(preset.get("name") or safe_id).strip(),
        "description": str(preset.get("description") or "").strip(),
        "require_glossary": bool(preset.get("require_glossary", False)),
        "require_derivation": bool(preset.get("require_derivation", False)),
        "require_formula_examples": bool(preset.get("require_formula_examples", True)),
        "system_prompt": str(preset.get("system_prompt") or "").strip(),
        "extra_instructions": str(preset.get("extra_instructions") or "").strip(),
    }
    path = _presets_dir(db) / f"{safe_id}.yaml"
    path.write_text(yaml.safe_dump(record, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return record
