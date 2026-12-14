"""Tests for SQLite registry, Global Settings, LLM profile pool, and Textbook Tool Settings."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from backend.core.db import HeronDB
from backend.modules.textbook.settings import (
    get_preset,
    get_textbook_settings,
    list_presets,
    save_preset,
    save_textbook_settings,
)


def _fresh_dir(name: str) -> Path:
    root = Path(__file__).resolve().parent / ".test_tmp" / name
    if root.exists():
        shutil.rmtree(root)
    os.makedirs(root, exist_ok=True)
    return root


def test_global_llm_profiles_and_storage() -> None:
    tmp = _fresh_dir("db_settings")
    db = HeronDB(db_path=tmp / "heron.db")
    db.set_global_setting("data_root", str(tmp / "data"))
    db.set_global_setting("obsidian_vault_path", str(tmp / "vault"))

    cfg = db.get_global_settings()
    assert cfg["data_root"] == str(tmp / "data")
    assert cfg["obsidian_vault_path"] == str(tmp / "vault")

    created = db.create_llm_profile(
        {
            "name": "DeepSeek-Main",
            "base_url": "https://api.deepseek.com/v1/",
            "api_key": "sk-1234567890abcdef",
            "model": "deepseek-chat",
            "max_concurrency": 6,
            "supports_vision": False,
        }
    )
    assert created["base_url"] == "https://api.deepseek.com/v1"
    listed = db.list_llm_profiles(mask_keys=True)
    assert len(listed) == 1
    assert listed[0]["api_key_masked"].startswith("sk-1")
    assert db.delete_llm_profile(created["id"]) is True
    assert db.list_llm_profiles() == []


def test_textbook_tool_settings_and_presets() -> None:
    tmp = _fresh_dir("tb_settings")
    db = HeronDB(db_path=tmp / "heron.db")
    db.set_global_setting("data_root", str(tmp / "data"))

    defaults = get_textbook_settings(db)
    assert defaults["ocr_provider"] == "mineru_local"
    assert defaults["mineru_port"] == 8765

    updated = save_textbook_settings(
        {"ocr_provider": "vlm_api", "vlm_dpi": 200, "chapter_concurrency": 5}, db=db
    )
    assert updated["ocr_provider"] == "vlm_api"
    assert updated["vlm_dpi"] == 200
    assert updated["chapter_concurrency"] == 5

    presets = list_presets(db)
    ids = {p["id"] for p in presets}
    assert "pure_math_derivation" in ids
    assert "applied_science_glossary" in ids

    saved = save_preset(
        {
            "id": "custom_physics",
            "name": "Physics Mechanics (English)",
            "require_glossary": True,
            "require_derivation": True,
            "require_formula_examples": True,
            "system_prompt": "Extract physics derivations and units.",
        },
        db=db,
    )
    loaded = get_preset("custom_physics", db=db)
    assert loaded is not None
    assert loaded["name"] == saved["name"]
