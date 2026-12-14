"""Obsidian Vault Publisher: strictly reads child workspace output/manifest.json and projects to Vault."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import urllib.parse
from pathlib import Path
from typing import Any

from .db import HeronDB, get_db

MODULE_VAULT_FOLDERS = {
    "syllabus_map": "00_Syllabus_Maps",
    "textbook": "10_Textbooks",
    "video_notes": "20_Media_Notes",
    "past_papers": "30_Question_Bank",
    "external": "20_Media_Notes",
}


def sha256_text(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def build_obsidian_uri(vault_path: Path, rel_file_path: str) -> str:
    vault_name = vault_path.name
    norm_rel = rel_file_path.replace("\\", "/")
    return (
        f"obsidian://open?vault={urllib.parse.quote(vault_name)}"
        f"&file={urllib.parse.quote(norm_rel)}"
    )


def _is_safe_to_overwrite(dest_file: Path) -> bool:
    """Never overwrite a file in Obsidian unless it is explicitly marked heron_managed: true."""
    if not dest_file.exists():
        return True
    head = dest_file.read_text(encoding="utf-8", errors="ignore")[:600]
    return "heron_managed: true" in head


def ensure_vault_subject_skeleton(vault_path: Path, subject: str) -> None:
    for folder in ("00_Syllabus_Maps", "10_Textbooks", "20_Media_Notes", "30_Question_Bank"):
        os.makedirs(vault_path / subject / folder, exist_ok=True)
    os.makedirs(vault_path / "99_Inbox", exist_ok=True)


def publish_workspace_output(
    workspace_output_dir: Path,
    db: HeronDB | None = None,
) -> dict[str, Any]:
    """Read ONLY output/manifest.json and sync managed documents & images to Obsidian Vault."""
    database = db or get_db()
    vault_raw = database.get_global_settings().get("obsidian_vault_path", "").strip()
    if not vault_raw:
        return {
            "published": False,
            "reason": "obsidian_vault_path is not configured in Global Settings",
            "files": [],
        }

    vault_path = Path(vault_raw)
    manifest_path = workspace_output_dir / "manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"Workspace output manifest not found: {manifest_path}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    workspace_id = str(manifest.get("workspace_id", ""))
    module_type = str(manifest.get("module_type", "textbook"))
    subject = str(manifest.get("subject", "General")).strip() or "General"

    ensure_vault_subject_skeleton(vault_path, subject)

    synced: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []

    for doc in manifest.get("documents", []):
        src_rel = doc["source_rel_path"]
        vault_rel = doc["vault_rel_path"]
        doc_id = doc["doc_id"]
        src_file = workspace_output_dir / src_rel
        if not src_file.exists():
            continue

        dest_file = vault_path / vault_rel
        os.makedirs(dest_file.parent, exist_ok=True)

        if not _is_safe_to_overwrite(dest_file):
            skipped.append(
                {
                    "doc_id": doc_id,
                    "vault_rel_path": vault_rel,
                    "reason": "Destination exists and is not marked heron_managed: true",
                }
            )
            continue

        content = src_file.read_text(encoding="utf-8")
        dest_file.write_text(content, encoding="utf-8")

        # Copy sibling assets (images/) if declared
        assets_rel = doc.get("assets_rel_dir")
        if assets_rel:
            src_assets = workspace_output_dir / assets_rel
            if src_assets.is_dir():
                dest_assets = dest_file.parent / src_assets.name
                shutil.copytree(src_assets, dest_assets, dirs_exist_ok=True)

        content_hash = sha256_text(content)
        database.upsert_vault_document(
            doc_id=doc_id,
            workspace_id=workspace_id,
            module_type=module_type,
            subject=subject,
            vault_rel_path=vault_rel.replace("\\", "/"),
            content_hash=content_hash,
            linked_syllabus_ids=doc.get("syllabus_refs", []),
        )
        synced.append(
            {
                "doc_id": doc_id,
                "vault_rel_path": vault_rel.replace("\\", "/"),
                "obsidian_uri": build_obsidian_uri(vault_path, vault_rel),
            }
        )

    return {
        "published": True,
        "vault_path": str(vault_path),
        "synced_count": len(synced),
        "skipped_count": len(skipped),
        "files": synced,
        "skipped": skipped,
    }
