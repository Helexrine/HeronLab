"""Safe storage migration for Heron data_root and Obsidian Vault."""
from __future__ import annotations

import os
import shutil
import sqlite3
from pathlib import Path
from typing import Any

from .config import ensure_data_root_layout, is_disk_root, write_pointer_data_root
from .db import HeronDB, utc_now


_MIGRATED_SUBDIRS = ("workspaces", "syllabi", "presets", "folders", "assets")


def validate_migration_target(old_path: Path | None, target_path: Path) -> None:
    """Validate that target_path is a safe, non-root, non-overlapping directory."""
    raw = str(target_path).strip()
    if not raw or raw in (".", ".."):
        raise ValueError("Target path cannot be empty.")

    if is_disk_root(target_path):
        raise ValueError(f"Refusing to use filesystem root as storage directory: {target_path}")

    target_resolved = target_path.resolve(strict=False)
    if is_disk_root(target_resolved):
        raise ValueError(f"Refusing to use filesystem root as storage directory: {target_resolved}")

    if old_path is not None and str(old_path).strip():
        old_resolved = old_path.resolve(strict=False)
        if target_resolved == old_resolved:
            raise ValueError("Target path is the same as the current storage directory.")
        if target_resolved.is_relative_to(old_resolved):
            raise ValueError(
                f"Target path ({target_resolved}) cannot be inside the current directory ({old_resolved})."
            )


def _rewrite_prefix(value: str, old_roots: list[Path], new_root: Path) -> str:
    """Rewrite a stored path if it resides under any old_root."""
    raw = (value or "").strip()
    if not raw:
        return value
    p = Path(raw)
    try:
        p_res = p.resolve(strict=False)
    except Exception:
        p_res = p
    for old in old_roots:
        try:
            old_res = old.resolve(strict=False)
        except Exception:
            old_res = old
        if p_res == old_res:
            return str(new_root)
        if p_res.is_relative_to(old_res):
            rel = p_res.relative_to(old_res)
            return str(new_root / rel)
        # Fallback string prefix check for non-resolved paths
        old_str = str(old).rstrip("\\/")
        if raw.lower().startswith(old_str.lower() + os.sep) or raw.lower().startswith(old_str.lower() + "/"):
            tail = raw[len(old_str) + 1 :]
            return str(new_root / tail)
    return value


def _storage_payload(db: HeronDB) -> dict[str, Any]:
    settings = db.get_global_settings()
    vault_path = settings.get("obsidian_vault_path", "").strip()
    return {
        "data_root": settings.get("data_root", ""),
        "obsidian_vault_path": vault_path,
        "obsidian_vault_exists": bool(vault_path and Path(vault_path).is_dir()),
    }


def _safe_rmtree(path: Path, warnings: list[str]) -> None:
    if not path.exists():
        return
    try:
        shutil.rmtree(path)
    except Exception as exc:
        warnings.append(f"Could not remove old directory {path}: {exc}")


def migrate_data_root(db: HeronDB, target_path: Path) -> dict[str, Any]:
    """Migrate Heron data_root (workspaces, syllabi, presets, folders, assets, heron.db) to target_path."""
    old_root = db.get_data_root()
    validate_migration_target(old_root, target_path)
    target_resolved = target_path.resolve(strict=False)
    ensure_data_root_layout(target_resolved)

    warnings: list[str] = []
    old_resolved = old_root.resolve(strict=False)
    old_roots = [old_root, old_resolved]

    # 1. Copy subdirectories (merging/preserving)
    for sub in _MIGRATED_SUBDIRS:
        src_dir = old_root / sub
        dst_dir = target_resolved / sub
        if src_dir.is_dir():
            shutil.copytree(src_dir, dst_dir, dirs_exist_ok=True)

    # 2. Safely backup SQLite DB to target
    target_db_path = target_resolved / "heron.db"
    src_conn = sqlite3.connect(str(db.db_path), timeout=30.0)
    try:
        dst_conn = sqlite3.connect(str(target_db_path), timeout=30.0)
        try:
            src_conn.backup(dst_conn)
            dst_conn.commit()
        finally:
            dst_conn.close()
    finally:
        src_conn.close()

    # 3. Rewrite path references in the new DB
    now = utc_now()
    with sqlite3.connect(str(target_db_path), timeout=30.0) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute(
            """
            INSERT INTO global_settings (key, value, updated_at) VALUES ('data_root', ?, ?)
            ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at
            """,
            (str(target_resolved), now),
        )
        ws_rows = conn.execute("SELECT id, workspace_path, output_path FROM workspaces").fetchall()
        for r in ws_rows:
            new_ws = _rewrite_prefix(r["workspace_path"], old_roots, target_resolved)
            new_out = _rewrite_prefix(r["output_path"], old_roots, target_resolved)
            if new_ws != r["workspace_path"] or new_out != r["output_path"]:
                conn.execute(
                    "UPDATE workspaces SET workspace_path=?, output_path=?, updated_at=? WHERE id=?",
                    (new_ws, new_out, now, r["id"]),
                )
        deck_rows = conn.execute("SELECT id, workspace_path FROM quiz_decks").fetchall()
        for r in deck_rows:
            new_ws = _rewrite_prefix(r["workspace_path"], old_roots, target_resolved)
            if new_ws != r["workspace_path"]:
                # Keep updated_at: it drives the visible deck order.
                conn.execute(
                    "UPDATE quiz_decks SET workspace_path=? WHERE id=?",
                    (new_ws, r["id"]),
                )
        syl_rows = conn.execute("SELECT id, source_file FROM syllabi").fetchall()
        for r in syl_rows:
            new_src = _rewrite_prefix(r["source_file"], old_roots, target_resolved)
            if new_src != r["source_file"]:
                conn.execute(
                    "UPDATE syllabi SET source_file=?, updated_at=? WHERE id=?",
                    (new_src, now, r["id"]),
                )
        conn.commit()

    # 4. Persist pointer and rebind active DB instance
    write_pointer_data_root(target_resolved)
    db.rebind_data_root(target_resolved)

    # 4b. Unify any legacy <target>/syllabi/ contents and paths into workspaces/syllabus/
    from backend.modules.syllabus.library import migrate_legacy_syllabi_dir

    migrate_legacy_syllabi_dir(db)

    # 5. Best-effort cleanup of old subdirs (leave old heron.db if locked)
    for sub in _MIGRATED_SUBDIRS:
        _safe_rmtree(old_root / sub, warnings)

    return {
        "migrated": True,
        "old_path": str(old_root),
        "new_path": str(target_resolved),
        "warnings": warnings,
        "storage": _storage_payload(db),
    }


def migrate_obsidian_vault(db: HeronDB, target_path: Path) -> dict[str, Any]:
    """Migrate Obsidian Vault contents to target_path and update global_settings."""
    old_str = db.get_global_settings().get("obsidian_vault_path", "").strip()
    old_path = Path(old_str) if old_str else None
    validate_migration_target(old_path, target_path)
    target_resolved = target_path.resolve(strict=False)
    os.makedirs(target_resolved, exist_ok=True)

    warnings: list[str] = []
    if old_path is not None and old_path.is_dir():
        shutil.copytree(old_path, target_resolved, dirs_exist_ok=True)
        for child in list(old_path.iterdir()):
            try:
                if child.is_dir():
                    shutil.rmtree(child)
                else:
                    child.unlink()
            except Exception as exc:
                warnings.append(f"Could not remove old vault item {child}: {exc}")

    os.makedirs(target_resolved / "99_Inbox", exist_ok=True)
    db.set_global_setting("obsidian_vault_path", str(target_resolved))

    return {
        "migrated": True,
        "old_path": old_str,
        "new_path": str(target_resolved),
        "warnings": warnings,
        "storage": _storage_payload(db),
    }
