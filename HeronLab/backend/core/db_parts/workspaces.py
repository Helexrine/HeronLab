"""Workspaces, legacy syllabus/vault links, and folders mixin for HeronDB."""
from __future__ import annotations

import json
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from .schema import utc_now

class WorkspacesMixin:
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
        workspace_id: str | None = None,
        status: str = "created",
    ) -> dict[str, Any]:
        wid = (workspace_id or "").strip() or f"ws-{uuid.uuid4().hex[:8]}"
        now = utc_now()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO workspaces (id, module_type, slug, title, subject, workspace_path, output_path, status, meta_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    wid,
                    module_type,
                    slug,
                    title,
                    subject,
                    str(workspace_path),
                    str(output_path),
                    (status or "created").strip() or "created",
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
                    "SELECT * FROM workspaces WHERE module_type = ? ORDER BY sort_order ASC, updated_at DESC",
                    (module_type,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM workspaces ORDER BY sort_order ASC, updated_at DESC"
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

    def rename_workspace(
        self,
        workspace_id: str,
        *,
        title: str,
        slug: str,
        subject: str,
        workspace_path: Path | str,
        output_path: Path | str,
    ) -> dict[str, Any] | None:
        existing = self.get_workspace(workspace_id)
        if not existing:
            return None
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE workspaces
                SET title = ?, slug = ?, subject = ?, workspace_path = ?, output_path = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    title,
                    slug,
                    subject,
                    str(workspace_path),
                    str(output_path),
                    utc_now(),
                    existing["id"],
                ),
            )
        return self.get_workspace(existing["id"])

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

    # ---- Virtual Folders ----
    @staticmethod
    def _folder_row(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["collapsed"] = bool(item.get("collapsed", 0))
        return item

    def list_folders(self, module_type: str) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM folders WHERE module_type = ? ORDER BY sort_order ASC, created_at ASC",
                (module_type,),
            ).fetchall()
        return [self._folder_row(r) for r in rows]

    def get_folder(self, folder_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM folders WHERE id = ?", (folder_id,)).fetchone()
        return self._folder_row(row) if row else None

    def create_folder(self, module_type: str, name: str) -> dict[str, Any]:
        fid = f"fld-{uuid.uuid4().hex[:8]}"
        now = utc_now()
        with self.connect() as conn:
            row = conn.execute(
                "SELECT COALESCE(MAX(sort_order), -1) AS max_ord FROM folders WHERE module_type = ?",
                (module_type,),
            ).fetchone()
            next_ord = int(row["max_ord"]) + 1 if row else 0
            conn.execute(
                """
                INSERT INTO folders (id, module_type, name, sort_order, collapsed, created_at, updated_at)
                VALUES (?, ?, ?, ?, 0, ?, ?)
                """,
                (fid, module_type, name.strip(), next_ord, now, now),
            )
        return self.get_folder(fid) or {}

    def update_folder(
        self, folder_id: str, name: str | None = None, collapsed: bool | None = None
    ) -> dict[str, Any] | None:
        existing = self.get_folder(folder_id)
        if not existing:
            return None
        new_name = name.strip() if name is not None else existing["name"]
        new_collapsed = (
            (1 if collapsed else 0)
            if collapsed is not None
            else (1 if existing["collapsed"] else 0)
        )
        with self.connect() as conn:
            conn.execute(
                "UPDATE folders SET name=?, collapsed=?, updated_at=? WHERE id=?",
                (new_name, new_collapsed, utc_now(), folder_id),
            )
        return self.get_folder(folder_id)

    def delete_folder(self, folder_id: str) -> bool:
        with self.connect() as conn:
            conn.execute("UPDATE workspaces SET folder_id = '' WHERE folder_id = ?", (folder_id,))
            conn.execute("UPDATE syllabi SET folder_id = '' WHERE folder_id = ?", (folder_id,))
            conn.execute("UPDATE quiz_decks SET folder_id = '' WHERE folder_id = ?", (folder_id,))
            conn.execute("UPDATE question_collections SET folder_id = '' WHERE folder_id = ?", (folder_id,))
            cur = conn.execute("DELETE FROM folders WHERE id = ?", (folder_id,))
            return cur.rowcount > 0

    def reorder_folders_and_items(
        self,
        module_type: str,
        folder_orders: list[dict[str, Any]],
        item_orders: list[dict[str, Any]],
    ) -> None:
        now = utc_now()
        with self.connect() as conn:
            for fo in folder_orders:
                conn.execute(
                    "UPDATE folders SET sort_order=?, updated_at=? WHERE id=? AND module_type=?",
                    (int(fo.get("sort_order", 0)), now, str(fo["id"]), module_type),
                )
            if module_type == "syllabus":
                table = "syllabi"
            elif module_type == "quiz":
                table = "quiz_decks"
            elif module_type == "past_papers":
                table = "question_collections"
            else:
                table = "workspaces"
            for io in item_orders:
                conn.execute(
                    f"UPDATE {table} SET folder_id=?, sort_order=?, updated_at=? WHERE id=?",
                    (
                        str(io.get("folder_id", "") or ""),
                        int(io.get("sort_order", 0)),
                        now,
                        str(io["id"]),
                    ),
                )

    # ---- Chat Sessions & Messages ----
