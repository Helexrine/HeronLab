"""Syllabus library, parts, points, and routes mixin for HeronDB."""
from __future__ import annotations

import json
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from .schema import utc_now

class SyllabusMixin:
    @staticmethod
    def _parse_json(raw: Any, default_type: type) -> Any:
        if raw is None or raw == "":
            return default_type()
        if not isinstance(raw, str):
            return raw if isinstance(raw, default_type) else default_type()
        try:
            parsed = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return default_type()
        return parsed if isinstance(parsed, default_type) else default_type()

    @classmethod
    def _syllabus_row(cls, row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["route_rules"] = cls._parse_json(item.get("route_rules_json"), dict)
        return item

    @classmethod
    def _syllabus_part_row(cls, row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["paper_codes"] = cls._parse_json(item.pop("paper_codes_json", "[]"), list)
        item["requires_part_ids"] = cls._parse_json(item.pop("requires_part_ids_json", "[]"), list)
        item["page_ranges"] = cls._parse_json(item.pop("page_ranges_json", "[]"), list)
        item["extract_warnings"] = cls._parse_json(item.pop("extract_warnings_json", "[]"), list)
        return item

    @classmethod
    def _syllabus_library_point_row(cls, row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["pdf_pages"] = cls._parse_json(item.pop("pdf_pages_json", "[]"), list)
        return item

    @classmethod
    def _syllabus_route_row(cls, row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["part_ids"] = cls._parse_json(item.pop("part_ids_json", "[]"), list)
        item["is_active"] = bool(item.get("is_active", 0))
        return item

    def create_syllabus(
        self,
        title: str,
        subject: str,
        source_file: str = "",
        status: str = "pending",
        syllabus_id: str | None = None,
        point_count: int = 0,
    ) -> dict[str, Any]:
        sid = (syllabus_id or "").strip() or f"syl-{uuid.uuid4().hex[:8]}"
        now = utc_now()
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO syllabi (id, title, subject, source_file, status, point_count, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (sid, title.strip(), subject.strip(), source_file, status, int(point_count), now, now),
            )
        return self.get_syllabus(sid) or {}

    def get_syllabus(self, syllabus_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM syllabi WHERE id = ?", (syllabus_id,)).fetchone()
        return self._syllabus_row(row) if row else None

    def list_syllabi(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM syllabi ORDER BY sort_order ASC, updated_at DESC"
            ).fetchall()
        return [self._syllabus_row(r) for r in rows]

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

    def update_syllabus_meta(
        self,
        syllabus_id: str,
        *,
        exam_board: str | None = None,
        spec_code: str | None = None,
        spec_version: str | None = None,
        route_rules: dict[str, Any] | None = None,
        schema_version: int | None = None,
    ) -> dict[str, Any] | None:
        sets: dict[str, Any] = {}
        if exam_board is not None:
            sets["exam_board"] = str(exam_board)
        if spec_code is not None:
            sets["spec_code"] = str(spec_code)
        if spec_version is not None:
            sets["spec_version"] = str(spec_version)
        if route_rules is not None:
            sets["route_rules_json"] = json.dumps(route_rules, ensure_ascii=False)
        if schema_version is not None:
            sets["schema_version"] = int(schema_version)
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
            conn.execute("DELETE FROM syllabus_library_points WHERE syllabus_id = ?", (syllabus_id,))
            conn.execute("DELETE FROM syllabus_parts WHERE syllabus_id = ?", (syllabus_id,))
            conn.execute("DELETE FROM syllabus_routes WHERE syllabus_id = ?", (syllabus_id,))
            cur = conn.execute("DELETE FROM syllabi WHERE id = ?", (syllabus_id,))
            return cur.rowcount > 0

    # ---- Syllabus Parts (v2) ----
    def list_syllabus_parts(self, syllabus_id: str) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM syllabus_parts WHERE syllabus_id = ? ORDER BY sort_order ASC, part_code ASC",
                (syllabus_id,),
            ).fetchall()
        return [self._syllabus_part_row(r) for r in rows]

    def get_syllabus_part(self, part_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM syllabus_parts WHERE id = ?", (part_id,)
            ).fetchone()
        return self._syllabus_part_row(row) if row else None

    def replace_syllabus_parts(
        self, syllabus_id: str, parts: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        now = utc_now()
        with self.connect() as conn:
            existing_rows = conn.execute(
                "SELECT * FROM syllabus_parts WHERE syllabus_id = ?", (syllabus_id,)
            ).fetchall()
            existing_by_id = {str(r["id"]): dict(r) for r in existing_rows}

            other_ids = {
                str(r["id"])
                for r in conn.execute(
                    "SELECT id FROM syllabus_parts WHERE syllabus_id != ?", (syllabus_id,)
                ).fetchall()
            }

            resolved: list[tuple[Any, ...]] = []
            keep_ids: list[str] = []
            used_ids: set[str] = set()
            for idx, part in enumerate(parts):
                incoming_id = str(part.get("id") or "").strip()
                existing = existing_by_id.get(incoming_id) if incoming_id else None
                if existing is not None and incoming_id not in used_ids:
                    pid = incoming_id
                elif incoming_id and incoming_id not in other_ids and incoming_id not in used_ids:
                    pid = incoming_id
                else:
                    pid = f"sp-{uuid.uuid4().hex[:8]}"
                    while pid in other_ids or pid in used_ids:
                        pid = f"sp-{uuid.uuid4().hex[:8]}"
                used_ids.add(pid)
                keep_ids.append(pid)

                created_at = existing["created_at"] if existing else now
                if "extract_status" in part and part["extract_status"] is not None:
                    extract_status = str(part["extract_status"])
                elif existing is not None:
                    extract_status = str(existing["extract_status"])
                else:
                    extract_status = "pending"

                if "extract_warnings" in part and part["extract_warnings"] is not None:
                    warnings_json = json.dumps(list(part["extract_warnings"]), ensure_ascii=False)
                elif existing is not None:
                    warnings_json = str(existing["extract_warnings_json"] or "[]")
                else:
                    warnings_json = "[]"

                sort_val = part.get("sort_order")
                sort_order = int(sort_val) if sort_val is not None else idx

                resolved.append(
                    (
                        pid,
                        syllabus_id,
                        str(part.get("part_code") or "").strip(),
                        str(part.get("title") or "").strip(),
                        json.dumps(list(part.get("paper_codes") or []), ensure_ascii=False),
                        str(part.get("requirement") or "compulsory"),
                        str(part.get("option_group") or ""),
                        json.dumps(list(part.get("requires_part_ids") or []), ensure_ascii=False),
                        json.dumps(list(part.get("page_ranges") or []), ensure_ascii=False),
                        extract_status,
                        warnings_json,
                        sort_order,
                        created_at,
                        now,
                    )
                )

            conn.execute("DELETE FROM syllabus_parts WHERE syllabus_id = ?", (syllabus_id,))
            if keep_ids:
                placeholders = ", ".join("?" for _ in keep_ids)
                del_pts = conn.execute(
                    f"DELETE FROM syllabus_library_points WHERE syllabus_id = ? AND part_id NOT IN ({placeholders})",
                    (syllabus_id, *keep_ids),
                )
            else:
                del_pts = conn.execute(
                    "DELETE FROM syllabus_library_points WHERE syllabus_id = ?",
                    (syllabus_id,),
                )
            if resolved:
                conn.executemany(
                    """
                    INSERT INTO syllabus_parts (
                        id, syllabus_id, part_code, title, paper_codes_json, requirement,
                        option_group, requires_part_ids_json, page_ranges_json,
                        extract_status, extract_warnings_json, sort_order, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    resolved,
                )
            if del_pts.rowcount > 0:
                cnt = conn.execute(
                    "SELECT COUNT(*) FROM syllabus_library_points WHERE syllabus_id = ?",
                    (syllabus_id,),
                ).fetchone()[0]
                conn.execute(
                    "UPDATE syllabi SET point_count = ?, updated_at = ? WHERE id = ?",
                    (int(cnt), now, syllabus_id),
                )
            # Prune removed part_ids from existing syllabus routes to avoid stale unknown_part warnings.
            keep_set = set(keep_ids)
            route_rows = conn.execute(
                "SELECT id, part_ids_json FROM syllabus_routes WHERE syllabus_id = ?",
                (syllabus_id,),
            ).fetchall()
            for rrow in route_rows:
                try:
                    raw_parsed = json.loads(rrow["part_ids_json"] or "[]")
                    raw_ids = raw_parsed if isinstance(raw_parsed, list) else []
                except Exception:
                    raw_ids = []
                cleaned_ids = [
                    str(pid)
                    for pid in raw_ids
                    if str(pid or "").strip() and str(pid) in keep_set
                ]
                if cleaned_ids != [str(pid) for pid in raw_ids]:
                    conn.execute(
                        "UPDATE syllabus_routes SET part_ids_json = ?, updated_at = ? WHERE id = ?",
                        (json.dumps(cleaned_ids, ensure_ascii=False), now, str(rrow["id"])),
                    )
        return self.list_syllabus_parts(syllabus_id)

    def update_syllabus_part_status(
        self,
        part_id: str,
        extract_status: str,
        extract_warnings: list[str] | None = None,
    ) -> dict[str, Any] | None:
        existing = self.get_syllabus_part(part_id)
        if not existing:
            return None
        warnings = (
            list(extract_warnings)
            if extract_warnings is not None
            else list(existing.get("extract_warnings") or [])
        )
        with self.connect() as conn:
            conn.execute(
                "UPDATE syllabus_parts SET extract_status=?, extract_warnings_json=?, updated_at=? WHERE id=?",
                (
                    str(extract_status),
                    json.dumps(warnings, ensure_ascii=False),
                    utc_now(),
                    part_id,
                ),
            )
        return self.get_syllabus_part(part_id)

    # ---- Syllabus Library Points (v2) ----
    def list_syllabus_library_points(
        self,
        syllabus_id: str,
        part_id: str | None = None,
        part_ids: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        if part_id is None and part_ids is not None and len(part_ids) == 0:
            return []
        clauses = ["p.syllabus_id = ?"]
        params: list[Any] = [syllabus_id]
        if part_id is not None:
            clauses.append("p.part_id = ?")
            params.append(part_id)
        elif part_ids is not None:
            placeholders = ", ".join("?" for _ in part_ids)
            clauses.append(f"p.part_id IN ({placeholders})")
            params.extend(part_ids)
        where = " AND ".join(clauses)
        with self.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT p.*
                FROM syllabus_library_points p
                LEFT JOIN syllabus_parts sp ON sp.id = p.part_id
                WHERE {where}
                ORDER BY COALESCE(sp.sort_order, 999999) ASC, p.part_id ASC, p.sort_order ASC, p.code ASC
                """,
                tuple(params),
            ).fetchall()
        return [self._syllabus_library_point_row(r) for r in rows]

    def replace_part_library_points(
        self, syllabus_id: str, part_id: str, points: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        now = utc_now()
        with self.connect() as conn:
            existing_rows = conn.execute(
                "SELECT point_id, code, created_at FROM syllabus_library_points WHERE syllabus_id = ? AND part_id = ?",
                (syllabus_id, part_id),
            ).fetchall()
            existing_by_code = {str(r["code"]): (str(r["point_id"]), str(r["created_at"])) for r in existing_rows}
            existing_by_id = {str(r["point_id"]): str(r["created_at"]) for r in existing_rows}
            other_ids = {
                str(r["point_id"])
                for r in conn.execute(
                    "SELECT point_id FROM syllabus_library_points WHERE NOT (syllabus_id = ? AND part_id = ?)",
                    (syllabus_id, part_id),
                ).fetchall()
            }

            used_ids: set[str] = set()
            resolved: list[tuple[Any, ...]] = []
            for idx, pt in enumerate(points):
                code = str(pt.get("code") or "").strip()
                incoming_pid = str(pt.get("point_id") or "").strip()
                if code in existing_by_code and existing_by_code[code][0] not in used_ids:
                    pid, created_at = existing_by_code[code]
                elif incoming_pid in existing_by_id and incoming_pid not in used_ids:
                    pid, created_at = incoming_pid, existing_by_id[incoming_pid]
                else:
                    pid = f"spt-{uuid.uuid4().hex[:8]}"
                    while pid in other_ids or pid in used_ids:
                        pid = f"spt-{uuid.uuid4().hex[:8]}"
                    created_at = now
                used_ids.add(pid)

                sort_val = pt.get("sort_order")
                sort_order = int(sort_val) if sort_val is not None else idx
                resolved.append(
                    (
                        pid,
                        syllabus_id,
                        part_id,
                        str(pt.get("topic_code") or ""),
                        str(pt.get("topic_title") or ""),
                        code,
                        str(pt.get("parent_code") or ""),
                        str(pt.get("title") or ""),
                        str(pt.get("description") or ""),
                        str(pt.get("guidance") or ""),
                        json.dumps(list(pt.get("pdf_pages") or []), ensure_ascii=False),
                        sort_order,
                        created_at,
                        now,
                    )
                )

            conn.execute(
                "DELETE FROM syllabus_library_points WHERE syllabus_id = ? AND part_id = ?",
                (syllabus_id, part_id),
            )
            if resolved:
                conn.executemany(
                    """
                    INSERT INTO syllabus_library_points (
                        point_id, syllabus_id, part_id, topic_code, topic_title, code,
                        parent_code, title, description, guidance, pdf_pages_json,
                        sort_order, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    resolved,
                )
            cnt = conn.execute(
                "SELECT COUNT(*) FROM syllabus_library_points WHERE syllabus_id = ?",
                (syllabus_id,),
            ).fetchone()[0]
            conn.execute(
                "UPDATE syllabi SET point_count = ?, updated_at = ? WHERE id = ?",
                (int(cnt), now, syllabus_id),
            )
        return self.list_syllabus_library_points(syllabus_id, part_id=part_id)

    def replace_syllabus_library_points(
        self, syllabus_id: str, points: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        now = utc_now()
        with self.connect() as conn:
            existing_rows = conn.execute(
                "SELECT point_id, part_id, code, created_at FROM syllabus_library_points WHERE syllabus_id = ?",
                (syllabus_id,),
            ).fetchall()
            existing_by_key = {
                (str(r["part_id"]), str(r["code"])): (str(r["point_id"]), str(r["created_at"]))
                for r in existing_rows
            }
            existing_by_id = {str(r["point_id"]): str(r["created_at"]) for r in existing_rows}
            other_ids = {
                str(r["point_id"])
                for r in conn.execute(
                    "SELECT point_id FROM syllabus_library_points WHERE syllabus_id != ?",
                    (syllabus_id,),
                ).fetchall()
            }

            used_ids: set[str] = set()
            resolved: list[tuple[Any, ...]] = []
            for idx, pt in enumerate(points):
                part_id = str(pt.get("part_id") or "").strip()
                code = str(pt.get("code") or "").strip()
                incoming_pid = str(pt.get("point_id") or "").strip()
                key = (part_id, code)
                if key in existing_by_key and existing_by_key[key][0] not in used_ids:
                    pid, created_at = existing_by_key[key]
                elif incoming_pid in existing_by_id and incoming_pid not in used_ids:
                    pid, created_at = incoming_pid, existing_by_id[incoming_pid]
                else:
                    pid = f"spt-{uuid.uuid4().hex[:8]}"
                    while pid in other_ids or pid in used_ids:
                        pid = f"spt-{uuid.uuid4().hex[:8]}"
                    created_at = now
                used_ids.add(pid)

                sort_val = pt.get("sort_order")
                sort_order = int(sort_val) if sort_val is not None else idx
                resolved.append(
                    (
                        pid,
                        syllabus_id,
                        part_id,
                        str(pt.get("topic_code") or ""),
                        str(pt.get("topic_title") or ""),
                        code,
                        str(pt.get("parent_code") or ""),
                        str(pt.get("title") or ""),
                        str(pt.get("description") or ""),
                        str(pt.get("guidance") or ""),
                        json.dumps(list(pt.get("pdf_pages") or []), ensure_ascii=False),
                        sort_order,
                        created_at,
                        now,
                    )
                )

            conn.execute(
                "DELETE FROM syllabus_library_points WHERE syllabus_id = ?", (syllabus_id,)
            )
            if resolved:
                conn.executemany(
                    """
                    INSERT INTO syllabus_library_points (
                        point_id, syllabus_id, part_id, topic_code, topic_title, code,
                        parent_code, title, description, guidance, pdf_pages_json,
                        sort_order, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    resolved,
                )
            conn.execute(
                "UPDATE syllabi SET point_count = ?, updated_at = ? WHERE id = ?",
                (len(resolved), now, syllabus_id),
            )
        return self.list_syllabus_library_points(syllabus_id)

    # ---- Syllabus Routes (v2) ----
    def list_syllabus_routes(self, syllabus_id: str) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM syllabus_routes WHERE syllabus_id = ? ORDER BY is_active DESC, created_at ASC, id ASC",
                (syllabus_id,),
            ).fetchall()
        return [self._syllabus_route_row(r) for r in rows]

    def get_syllabus_route(self, route_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM syllabus_routes WHERE id = ?", (route_id,)
            ).fetchone()
        return self._syllabus_route_row(row) if row else None

    def get_active_syllabus_route(self, syllabus_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM syllabus_routes WHERE syllabus_id = ? AND is_active = 1 ORDER BY updated_at DESC, id ASC LIMIT 1",
                (syllabus_id,),
            ).fetchone()
        return self._syllabus_route_row(row) if row else None

    def upsert_syllabus_route(
        self,
        syllabus_id: str,
        *,
        name: str,
        part_ids: list[str],
        route_id: str | None = None,
        is_active: bool = False,
    ) -> dict[str, Any]:
        now = utc_now()
        rid = (route_id or "").strip()
        active_int = 1 if is_active else 0
        part_ids_json = json.dumps(list(part_ids or []), ensure_ascii=False)
        with self.connect() as conn:
            if is_active:
                conn.execute(
                    "UPDATE syllabus_routes SET is_active = 0 WHERE syllabus_id = ?",
                    (syllabus_id,),
                )
            existing = (
                conn.execute(
                    "SELECT id, syllabus_id FROM syllabus_routes WHERE id = ?", (rid,)
                ).fetchone()
                if rid
                else None
            )
            if existing and str(existing["syllabus_id"]) == syllabus_id:
                conn.execute(
                    """
                    UPDATE syllabus_routes
                    SET name=?, part_ids_json=?, is_active=?, updated_at=?
                    WHERE id=? AND syllabus_id=?
                    """,
                    (str(name).strip(), part_ids_json, active_int, now, rid, syllabus_id),
                )
            else:
                if not rid or (existing and str(existing["syllabus_id"]) != syllabus_id):
                    rid = f"srt-{uuid.uuid4().hex[:8]}"
                conn.execute(
                    """
                    INSERT INTO syllabus_routes (id, syllabus_id, name, part_ids_json, is_active, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (rid, syllabus_id, str(name).strip(), part_ids_json, active_int, now, now),
                )
        return self.get_syllabus_route(rid) or {}

    def set_active_syllabus_route(
        self, syllabus_id: str, route_id: str
    ) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT id FROM syllabus_routes WHERE id = ? AND syllabus_id = ?",
                (route_id, syllabus_id),
            ).fetchone()
            if not row:
                return None
            conn.execute(
                "UPDATE syllabus_routes SET is_active = 0 WHERE syllabus_id = ?",
                (syllabus_id,),
            )
            conn.execute(
                "UPDATE syllabus_routes SET is_active = 1, updated_at = ? WHERE id = ? AND syllabus_id = ?",
                (utc_now(), route_id, syllabus_id),
            )
        return self.get_syllabus_route(route_id)

    def delete_syllabus_route(self, syllabus_id: str, route_id: str) -> bool:
        with self.connect() as conn:
            cur = conn.execute(
                "DELETE FROM syllabus_routes WHERE id = ? AND syllabus_id = ?",
                (route_id, syllabus_id),
            )
            return cur.rowcount > 0

