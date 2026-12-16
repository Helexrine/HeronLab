"""SQLite registry for Heron global settings, LLM profiles, workspaces, and cross-module knowledge entities."""
from __future__ import annotations

import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from .config import ensure_data_root_layout, get_bootstrap_data_root


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS global_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS llm_profiles (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    base_url TEXT NOT NULL,
    api_key TEXT NOT NULL,
    model TEXT NOT NULL,
    max_concurrency INTEGER NOT NULL DEFAULT 4,
    supports_vision INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ocr_profiles (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    provider_type TEXT NOT NULL,
    config_json TEXT NOT NULL DEFAULT '{}',
    is_default INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS syllabi (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    subject TEXT NOT NULL,
    source_file TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    point_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tool_settings (
    module_id TEXT PRIMARY KEY,
    settings_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS workspaces (
    id TEXT PRIMARY KEY,
    module_type TEXT NOT NULL,
    slug TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    subject TEXT NOT NULL,
    workspace_path TEXT NOT NULL,
    output_path TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'created',
    meta_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS syllabus_points (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL,
    syllabus_id TEXT NOT NULL,
    subject TEXT NOT NULL,
    code TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    parent_code TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS knowledge_points (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL,
    chapter_no TEXT NOT NULL,
    title TEXT NOT NULL,
    pages_json TEXT NOT NULL DEFAULT '[]',
    block_ids_json TEXT NOT NULL DEFAULT '[]',
    obsidian_link TEXT NOT NULL DEFAULT '',
    is_beyond_syllabus INTEGER NOT NULL DEFAULT 0,
    summary_en TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS syllabus_kp_links (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL,
    syllabus_point_id TEXT NOT NULL,
    kp_id TEXT NOT NULL DEFAULT '',
    chapter_no TEXT NOT NULL DEFAULT '',
    match_level TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT ''
);

-- Reserved for Round 2: Past Paper Question Bank module
CREATE TABLE IF NOT EXISTS question_items (
    id TEXT PRIMARY KEY,
    subject TEXT NOT NULL,
    source_paper TEXT NOT NULL,
    year TEXT NOT NULL DEFAULT '',
    md_path TEXT NOT NULL,
    mark_scheme_md TEXT NOT NULL DEFAULT '',
    syllabus_point_ids_json TEXT NOT NULL DEFAULT '[]',
    kp_ids_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);

-- Reserved & active tracking for Obsidian Vault Publisher + Round 2 Knowledge Hub & Inbox
CREATE TABLE IF NOT EXISTS vault_documents (
    doc_id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL DEFAULT '',
    module_type TEXT NOT NULL,
    subject TEXT NOT NULL DEFAULT '',
    vault_rel_path TEXT NOT NULL UNIQUE,
    managed_by_heron INTEGER NOT NULL DEFAULT 1,
    content_hash TEXT NOT NULL DEFAULT '',
    linked_syllabus_ids_json TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT NOT NULL
);
"""


class HeronDB:
    """Thread-safe SQLite wrapper using short-lived connections."""

    def __init__(self, db_path: Path | None = None) -> None:
        self._data_root = get_bootstrap_data_root()
        self.db_path = db_path or (self._data_root / "heron.db")
        os.makedirs(self.db_path.parent, exist_ok=True)
        self._init_schema()

    def _init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(SCHEMA_SQL)
            now = utc_now()
            defaults = {
                "data_root": str(self._data_root),
                "obsidian_vault_path": "",
            }
            for k, v in defaults.items():
                conn.execute(
                    "INSERT OR IGNORE INTO global_settings (key, value, updated_at) VALUES (?, ?, ?)",
                    (k, v, now),
                )
        self.ensure_default_ocr_profile()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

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
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO llm_profiles (id, name, base_url, api_key, model, max_concurrency, supports_vision, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pid,
                    data["name"].strip(),
                    data["base_url"].strip().rstrip("/"),
                    data["api_key"].strip(),
                    data["model"].strip(),
                    int(data.get("max_concurrency", 4)),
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
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE llm_profiles
                SET name=?, base_url=?, api_key=?, model=?, max_concurrency=?, supports_vision=?, updated_at=?
                WHERE id=?
                """,
                (
                    data.get("name", existing["name"]).strip(),
                    data.get("base_url", existing["base_url"]).strip().rstrip("/"),
                    api_key.strip(),
                    data.get("model", existing["model"]).strip(),
                    int(data.get("max_concurrency", existing["max_concurrency"])),
                    1 if data.get("supports_vision", existing["supports_vision"]) else 0,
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
    def create_syllabus(self, title: str, subject: str, source_file: str = "", status: str = "pending") -> dict[str, Any]:
        sid = f"syl-{uuid.uuid4().hex[:8]}"
        now = utc_now()
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO syllabi (id, title, subject, source_file, status, point_count, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, 0, ?, ?)",
                (sid, title.strip(), subject.strip(), source_file, status, now, now),
            )
        return self.get_syllabus(sid) or {}

    def get_syllabus(self, syllabus_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM syllabi WHERE id = ?", (syllabus_id,)).fetchone()
        return dict(row) if row else None

    def list_syllabi(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM syllabi ORDER BY updated_at DESC").fetchall()
        return [dict(r) for r in rows]

    def update_syllabus(self, syllabus_id: str, **fields: Any) -> dict[str, Any] | None:
        allowed = {"title", "subject", "source_file", "status", "point_count"}
        sets = {k: v for k, v in fields.items() if k in allowed and v is not None}
        if not sets:
            return self.get_syllabus(syllabus_id)
        cols = ", ".join(f"{k}=?" for k in sets)
        with self.connect() as conn:
            conn.execute(
                f"UPDATE syllabi SET {cols}, updated_at=? WHERE id=?",
                (*sets.values(), utc_now(), syllabus_id),
            )
        return self.get_syllabus(syllabus_id)

    def delete_syllabus(self, syllabus_id: str) -> bool:
        with self.connect() as conn:
            cur = conn.execute("DELETE FROM syllabi WHERE id = ?", (syllabus_id,))
            return cur.rowcount > 0

    def list_workspaces_by_syllabus(self, syllabus_id: str) -> list[dict[str, Any]]:
        return [
            w
            for w in self.list_workspaces(module_type="textbook")
            if (w.get("meta") or {}).get("syllabus_id") == syllabus_id
        ]

    # ---- Workspaces ----
    def create_workspace(
        self,
        module_type: str,
        slug: str,
        title: str,
        subject: str,
        workspace_path: Path,
        output_path: Path,
        meta: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        wid = f"ws-{uuid.uuid4().hex[:8]}"
        now = utc_now()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO workspaces (id, module_type, slug, title, subject, workspace_path, output_path, status, meta_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'created', ?, ?, ?)
                """,
                (
                    wid,
                    module_type,
                    slug,
                    title,
                    subject,
                    str(workspace_path),
                    str(output_path),
                    json.dumps(meta or {}, ensure_ascii=False),
                    now,
                    now,
                ),
            )
        return self.get_workspace(wid) or {}

    def list_workspaces(self, module_type: str | None = None) -> list[dict[str, Any]]:
        with self.connect() as conn:
            if module_type:
                rows = conn.execute(
                    "SELECT * FROM workspaces WHERE module_type = ? ORDER BY updated_at DESC",
                    (module_type,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM workspaces ORDER BY updated_at DESC"
                ).fetchall()
        out = []
        for r in rows:
            item = dict(r)
            item["meta"] = json.loads(item.pop("meta_json") or "{}")
            out.append(item)
        return out

    def get_workspace(self, workspace_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM workspaces WHERE id = ? OR slug = ?",
                (workspace_id, workspace_id),
            ).fetchone()
        if not row:
            return None
        item = dict(row)
        item["meta"] = json.loads(item.pop("meta_json") or "{}")
        return item

    def update_workspace_status(
        self, workspace_id: str, status: str, meta_patch: dict[str, Any] | None = None
    ) -> None:
        existing = self.get_workspace(workspace_id)
        if not existing:
            return
        meta = dict(existing.get("meta") or {})
        if meta_patch:
            meta.update(meta_patch)
        with self.connect() as conn:
            conn.execute(
                "UPDATE workspaces SET status=?, meta_json=?, updated_at=? WHERE id=?",
                (status, json.dumps(meta, ensure_ascii=False), utc_now(), existing["id"]),
            )

    def delete_workspace(self, workspace_id: str) -> bool:
        with self.connect() as conn:
            conn.execute("DELETE FROM syllabus_points WHERE workspace_id = ?", (workspace_id,))
            conn.execute("DELETE FROM knowledge_points WHERE workspace_id = ?", (workspace_id,))
            conn.execute("DELETE FROM syllabus_kp_links WHERE workspace_id = ?", (workspace_id,))
            conn.execute("DELETE FROM vault_documents WHERE workspace_id = ?", (workspace_id,))
            cur = conn.execute("DELETE FROM workspaces WHERE id = ?", (workspace_id,))
            return cur.rowcount > 0

    # ---- Cross-module Knowledge Registry ----
    def replace_syllabus_points(
        self, workspace_id: str, syllabus_id: str, subject: str, points: list[dict[str, Any]]
    ) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM syllabus_points WHERE workspace_id = ?", (workspace_id,))
            for idx, pt in enumerate(points):
                pid = pt.get("id") or f"sp-{workspace_id}-{pt['code']}"
                conn.execute(
                    """
                    INSERT INTO syllabus_points (id, workspace_id, syllabus_id, subject, code, title, description, parent_code, sort_order)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        pid,
                        workspace_id,
                        syllabus_id,
                        subject,
                        str(pt["code"]),
                        str(pt["title"]),
                        str(pt.get("description", "")),
                        str(pt.get("parent_code", "")),
                        idx,
                    ),
                )

    def replace_chapter_kps(
        self, workspace_id: str, chapter_no: str, kps: list[dict[str, Any]]
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                "DELETE FROM knowledge_points WHERE workspace_id = ? AND chapter_no = ?",
                (workspace_id, str(chapter_no)),
            )
            for kp in kps:
                conn.execute(
                    """
                    INSERT INTO knowledge_points (id, workspace_id, chapter_no, title, pages_json, block_ids_json, obsidian_link, is_beyond_syllabus, summary_en)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        kp["id"],
                        workspace_id,
                        str(chapter_no),
                        kp["title"],
                        json.dumps(kp.get("pages", []), ensure_ascii=False),
                        json.dumps(kp.get("block_ids", []), ensure_ascii=False),
                        kp.get("obsidian_link", ""),
                        1 if kp.get("is_beyond_syllabus") else 0,
                        kp.get("summary_en", ""),
                    ),
                )

    def replace_syllabus_links(self, workspace_id: str, links: list[dict[str, Any]]) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM syllabus_kp_links WHERE workspace_id = ?", (workspace_id,))
            for lk in links:
                conn.execute(
                    """
                    INSERT INTO syllabus_kp_links (id, workspace_id, syllabus_point_id, kp_id, chapter_no, match_level, note)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        f"lnk-{uuid.uuid4().hex[:10]}",
                        workspace_id,
                        lk["syllabus_point_id"],
                        lk.get("kp_id", ""),
                        str(lk.get("chapter_no", "")),
                        lk["match_level"],
                        lk.get("note", ""),
                    ),
                )

    def upsert_vault_document(
        self,
        doc_id: str,
        workspace_id: str,
        module_type: str,
        subject: str,
        vault_rel_path: str,
        content_hash: str,
        linked_syllabus_ids: list[str] | None = None,
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO vault_documents (doc_id, workspace_id, module_type, subject, vault_rel_path, managed_by_heron, content_hash, linked_syllabus_ids_json, updated_at)
                VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?)
                ON CONFLICT(doc_id) DO UPDATE SET
                    vault_rel_path=excluded.vault_rel_path,
                    content_hash=excluded.content_hash,
                    linked_syllabus_ids_json=excluded.linked_syllabus_ids_json,
                    updated_at=excluded.updated_at
                """,
                (
                    doc_id,
                    workspace_id,
                    module_type,
                    subject,
                    vault_rel_path,
                    content_hash,
                    json.dumps(linked_syllabus_ids or [], ensure_ascii=False),
                    utc_now(),
                ),
            )


_db_singleton: HeronDB | None = None


def get_db() -> HeronDB:
    global _db_singleton
    if _db_singleton is None:
        _db_singleton = HeronDB()
    return _db_singleton


def reset_db_singleton(db: HeronDB | None = None) -> None:
    """Test helper to swap or clear singleton."""
    global _db_singleton
    _db_singleton = db
