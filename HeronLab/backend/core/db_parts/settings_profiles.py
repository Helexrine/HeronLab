"""Global settings, tool settings, LLM profiles, and OCR profiles mixin for HeronDB."""
from __future__ import annotations

import json
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from ..config import ensure_data_root_layout
from .schema import utc_now

class SettingsProfilesMixin:
    # ---- Global Settings ----
    def get_global_settings(self) -> dict[str, str]:
        with self.connect() as conn:
            rows = conn.execute("SELECT key, value FROM global_settings").fetchall()
            return {r["key"]: r["value"] for r in rows}

    def set_global_setting(self, key: str, value: str) -> None:
        now = utc_now()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO global_settings (key, value, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at
                """,
                (key, value, now),
            )
        if key == "data_root" and value.strip():
            ensure_data_root_layout(Path(value.strip()))

    def get_data_root(self) -> Path:
        raw = self.get_global_settings().get("data_root", "").strip()
        root = Path(raw) if raw else self._data_root
        ensure_data_root_layout(root)
        return root

    # ---- Tool Settings ----
    def get_tool_settings(self, module_id: str, defaults: dict[str, Any]) -> dict[str, Any]:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT settings_json FROM tool_settings WHERE module_id = ?", (module_id,)
            ).fetchone()
        merged = dict(defaults)
        if row:
            try:
                saved = json.loads(row["settings_json"])
                if isinstance(saved, dict):
                    merged.update(saved)
            except json.JSONDecodeError:
                pass
        return merged

    def save_tool_settings(self, module_id: str, settings: dict[str, Any]) -> dict[str, Any]:
        now = utc_now()
        payload = json.dumps(settings, ensure_ascii=False)
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO tool_settings (module_id, settings_json, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(module_id) DO UPDATE SET settings_json=excluded.settings_json, updated_at=excluded.updated_at
                """,
                (module_id, payload, now),
            )
        return settings

    # ---- LLM Profiles ----
    def list_llm_profiles(self, mask_keys: bool = False) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM llm_profiles ORDER BY created_at ASC").fetchall()
        result: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            item["supports_vision"] = bool(item["supports_vision"])
            if mask_keys and item["api_key"]:
                key = item["api_key"]
                item["api_key_masked"] = (
                    key[:4] + "…" + key[-4:] if len(key) > 10 else "****"
                )
            result.append(item)
        return result

    def get_llm_profile(self, profile_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM llm_profiles WHERE id = ?", (profile_id,)
            ).fetchone()
        if not row:
            return None
        item = dict(row)
        item["supports_vision"] = bool(item["supports_vision"])
        return item

    def create_llm_profile(self, data: dict[str, Any]) -> dict[str, Any]:
        pid = data.get("id") or f"llm-{uuid.uuid4().hex[:8]}"
        now = utc_now()
        raw_steps = data.get("agent_max_steps")
        agent_max_steps = (
            max(0, min(1000, int(raw_steps)))
            if raw_steps is not None and raw_steps != ""
            else None
        )
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO llm_profiles (id, name, base_url, api_key, model, max_concurrency, agent_max_steps, reasoning_effort, supports_vision, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pid,
                    data["name"].strip(),
                    data["base_url"].strip().rstrip("/"),
                    data["api_key"].strip(),
                    data["model"].strip(),
                    int(data.get("max_concurrency", 4)),
                    agent_max_steps,
                    data.get("reasoning_effort") or "",
                    1 if data.get("supports_vision") else 0,
                    now,
                    now,
                ),
            )
        return self.get_llm_profile(pid) or {}

    def update_llm_profile(self, profile_id: str, data: dict[str, Any]) -> dict[str, Any] | None:
        existing = self.get_llm_profile(profile_id)
        if not existing:
            return None
        now = utc_now()
        api_key = data.get("api_key")
        if api_key is None or api_key == "":
            api_key = existing["api_key"]
        if "agent_max_steps" in data:
            raw_steps = data["agent_max_steps"]
            agent_max_steps = (
                max(0, min(1000, int(raw_steps)))
                if raw_steps is not None and raw_steps != ""
                else None
            )
        else:
            agent_max_steps = existing.get("agent_max_steps")
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE llm_profiles
                SET name=?, base_url=?, api_key=?, model=?, max_concurrency=?, agent_max_steps=?, reasoning_effort=?, supports_vision=?, updated_at=?
                WHERE id=?
                """,
                (
                    (data.get("name") or existing["name"]).strip(),
                    (data.get("base_url") or existing["base_url"]).strip().rstrip("/"),
                    api_key.strip(),
                    (data.get("model") or existing["model"]).strip(),
                    int(
                        data["max_concurrency"]
                        if data.get("max_concurrency") is not None
                        else existing["max_concurrency"]
                    ),
                    agent_max_steps,
                    data["reasoning_effort"]
                    if data.get("reasoning_effort") is not None
                    else existing["reasoning_effort"],
                    1
                    if (
                        data["supports_vision"]
                        if data.get("supports_vision") is not None
                        else existing["supports_vision"]
                    )
                    else 0,
                    now,
                    profile_id,
                ),
            )
        return self.get_llm_profile(profile_id)

    def delete_llm_profile(self, profile_id: str) -> bool:
        with self.connect() as conn:
            cur = conn.execute("DELETE FROM llm_profiles WHERE id = ?", (profile_id,))
            return cur.rowcount > 0

    # ---- OCR Profiles ----
    @staticmethod
    def _ocr_row(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        try:
            item["config"] = json.loads(item.pop("config_json") or "{}")
        except json.JSONDecodeError:
            item["config"] = {}
        item["is_default"] = bool(item["is_default"])
        return item

    def ensure_default_ocr_profile(self) -> None:
        """Seed a default Local MinerU profile (migrating legacy textbook tool settings) when the pool is empty."""
        with self.connect() as conn:
            count = conn.execute("SELECT COUNT(*) FROM ocr_profiles").fetchone()[0]
            if count:
                return
            legacy: dict[str, Any] = {}
            row = conn.execute(
                "SELECT settings_json FROM tool_settings WHERE module_id = 'textbook'"
            ).fetchone()
            if row:
                try:
                    legacy = json.loads(row["settings_json"]) or {}
                except json.JSONDecodeError:
                    legacy = {}
            cfg = {
                "exe": legacy.get("mineru_exe") or "D:/mineru/venv/Scripts/mineru-kit.exe",
                "host": legacy.get("mineru_host") or "127.0.0.1",
                "port": int(legacy.get("mineru_port") or 8765),
                "tier": legacy.get("mineru_tier") or "standard",
                "ocr_mode": legacy.get("mineru_ocr_mode") or "auto",
            }
            now = utc_now()
            conn.execute(
                "INSERT INTO ocr_profiles (id, name, provider_type, config_json, is_default, created_at, updated_at) "
                "VALUES (?, ?, 'mineru_local', ?, 1, ?, ?)",
                ("ocr-mineru-local", "Local MinerU", json.dumps(cfg, ensure_ascii=False), now, now),
            )

    def list_ocr_profiles(self, mask_keys: bool = False) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM ocr_profiles ORDER BY created_at ASC").fetchall()
        items = [self._ocr_row(r) for r in rows]
        if mask_keys:
            for it in items:
                key = str(it["config"].get("api_key") or "")
                if key:
                    it["config"] = {**it["config"], "api_key": ""}
                    it["api_key_masked"] = key[:4] + "…" + key[-4:] if len(key) > 10 else "****"
        return items

    def get_ocr_profile(self, profile_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM ocr_profiles WHERE id = ?", (profile_id,)).fetchone()
        return self._ocr_row(row) if row else None

    def get_default_ocr_profile(self) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM ocr_profiles ORDER BY is_default DESC, created_at ASC LIMIT 1"
            ).fetchone()
        return self._ocr_row(row) if row else None

    def create_ocr_profile(self, data: dict[str, Any]) -> dict[str, Any]:
        pid = data.get("id") or f"ocr-{uuid.uuid4().hex[:8]}"
        now = utc_now()
        with self.connect() as conn:
            if data.get("is_default"):
                conn.execute("UPDATE ocr_profiles SET is_default = 0")
            conn.execute(
                "INSERT INTO ocr_profiles (id, name, provider_type, config_json, is_default, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    pid,
                    str(data["name"]).strip(),
                    str(data["provider_type"]).strip(),
                    json.dumps(data.get("config") or {}, ensure_ascii=False),
                    1 if data.get("is_default") else 0,
                    now,
                    now,
                ),
            )
        return self.get_ocr_profile(pid) or {}

    def update_ocr_profile(self, profile_id: str, data: dict[str, Any]) -> dict[str, Any] | None:
        existing = self.get_ocr_profile(profile_id)
        if not existing:
            return None
        config = dict(existing["config"])
        incoming = dict(data.get("config") or {})
        if not incoming.get("api_key"):
            incoming.pop("api_key", None)  # keep stored secret when left blank
        config.update(incoming)
        with self.connect() as conn:
            if data.get("is_default"):
                conn.execute("UPDATE ocr_profiles SET is_default = 0")
            conn.execute(
                "UPDATE ocr_profiles SET name=?, provider_type=?, config_json=?, is_default=?, updated_at=? WHERE id=?",
                (
                    str(data.get("name") or existing["name"]).strip(),
                    str(data.get("provider_type") or existing["provider_type"]).strip(),
                    json.dumps(config, ensure_ascii=False),
                    1 if data.get("is_default", existing["is_default"]) else 0,
                    utc_now(),
                    profile_id,
                ),
            )
        return self.get_ocr_profile(profile_id)

    def delete_ocr_profile(self, profile_id: str) -> bool:
        with self.connect() as conn:
            cur = conn.execute("DELETE FROM ocr_profiles WHERE id = ?", (profile_id,))
            deleted = cur.rowcount > 0
            has_default = conn.execute("SELECT COUNT(*) FROM ocr_profiles WHERE is_default = 1").fetchone()[0]
            if deleted and not has_default:
                conn.execute(
                    "UPDATE ocr_profiles SET is_default = 1 WHERE id = (SELECT id FROM ocr_profiles ORDER BY created_at ASC LIMIT 1)"
                )
            return deleted

    # ---- Syllabus Library ----
