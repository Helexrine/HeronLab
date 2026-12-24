"""Question bank tables: papers, questions, parts, and the keyword index."""
from __future__ import annotations

import json
import re
import threading
from datetime import datetime, timezone
from typing import Any, Callable

from backend.core import text_check
from backend.core.db import HeronDB

SIDES = ("markdown", "ms_markdown")
"""The two texts of a question: the question itself and its mark scheme."""

lock = threading.RLock()
"""Guards every read-change-write of a question's texts."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def paper_id(spec: str, series: str, paper_code: str) -> str:
    return f"{spec}-{series}-p{paper_code}"


def save_paper(db: HeronDB, paper: dict[str, Any]) -> None:
    now = _now()
    with db.connect() as conn:
        conn.execute(
            """INSERT INTO question_papers
               (id, spec, series, paper_code, dir, qp_url, ms_url, total_marks, warnings_json, created_at, updated_at)
               VALUES (:id, :spec, :series, :paper_code, :dir, :qp_url, :ms_url, :total_marks, :warnings_json, :now, :now)
               ON CONFLICT(id) DO UPDATE SET
                 dir = excluded.dir, qp_url = excluded.qp_url, ms_url = excluded.ms_url,
                 total_marks = excluded.total_marks, warnings_json = excluded.warnings_json,
                 updated_at = excluded.updated_at""",
            {**paper, "warnings_json": json.dumps(paper.get("warnings") or [], ensure_ascii=False), "now": now},
        )


def _index(conn: Any, group_id: str) -> None:
    group = conn.execute("SELECT stem, markdown, ms_text, ms_markdown FROM question_groups WHERE id = ?", (group_id,)).fetchone()
    conn.execute("DELETE FROM question_search WHERE group_id = ?", (group_id,))
    for part in conn.execute("SELECT id, text FROM question_parts WHERE group_id = ?", (group_id,)).fetchall():
        conn.execute(
            "INSERT INTO question_search (part_id, group_id, content) VALUES (?, ?, ?)",
            (part["id"], group_id, "\n".join(
                (group["stem"], part["text"], group["markdown"], group["ms_text"], group["ms_markdown"]))),
        )


def replace_questions(db: HeronDB, pid: str, questions: list[dict[str, Any]]) -> None:
    """Store a fresh split. Ids are stable per paper and question, so links to them survive."""
    with db.connect() as conn:
        for row in conn.execute("SELECT id FROM question_groups WHERE paper_id = ?", (pid,)).fetchall():
            conn.execute("DELETE FROM question_parts WHERE group_id = ?", (row["id"],))
            conn.execute("DELETE FROM question_search WHERE group_id = ?", (row["id"],))
        conn.execute("DELETE FROM question_groups WHERE paper_id = ?", (pid,))
        for q in questions:
            gid = f"{pid}-q{q['number']}"
            conn.execute(
                """INSERT OR REPLACE INTO question_groups
                   (id, paper_id, number, marks, stem, markdown, ms_text, image, ms_images_json,
                    warnings_json, reviewed)
                   VALUES (?, ?, ?, ?, ?, '', ?, ?, ?, ?, 0)""",
                (gid, pid, q["number"], q["marks"], q["stem"], q.get("ms_text", ""), q["image"],
                 json.dumps(q.get("ms_images") or []), json.dumps(q["warnings"], ensure_ascii=False)),
            )
            for order, part in enumerate(q["parts"], start=1):
                conn.execute(
                    """INSERT OR REPLACE INTO question_parts (id, group_id, ord, label, text, marks, top, bottom)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (f"{gid}-{order}", gid, order, part["label"], part["text"], part["marks"],
                     part["top"], part["bottom"]),
                )
            _index(conn, gid)


def set_transcript(db: HeronDB, group_id: str, column: str, text: str) -> None:
    """Store recognised text; ``column`` is ``markdown`` (the question) or ``ms_markdown``.

    The doubts about the text that is replaced, and the decisions on them, go with it.
    """
    if column not in SIDES:
        raise ValueError(column)
    with lock, db.connect() as conn:
        row = conn.execute("SELECT text_check_json FROM question_groups WHERE id = ?", (group_id,)).fetchone()
        checks = _checks(row["text_check_json"]) if row else {}
        checks.pop(column, None)
        conn.execute(
            f"UPDATE question_groups SET {column} = ?, ocr_{column} = ?, text_check_json = ? WHERE id = ?",
            (text, text, json.dumps(checks, ensure_ascii=False), group_id),
        )
        _index(conn, group_id)


def _checks(value: str | None) -> dict[str, Any]:
    return json.loads(value or "{}")


def _write_checks(conn: Any, group_id: str, checks: dict[str, Any]) -> None:
    """Save the checks; the texts shown follow from them."""
    for side, state in checks.items():
        if side not in SIDES:
            raise ValueError(side)
        text, _ = text_check.shown(side, state["base"], state["doubts"])
        conn.execute(f"UPDATE question_groups SET {side} = ? WHERE id = ?", (text, group_id))
    conn.execute(
        "UPDATE question_groups SET text_check_json = ? WHERE id = ?",
        (json.dumps(checks, ensure_ascii=False), group_id),
    )


def change_text(db: HeronDB, group_id: str, change: Callable[[dict[str, Any], dict[str, Any]], Any]) -> Any:
    """``change(question, checks)`` edits the checks; texts and search index are updated to match."""
    with lock:
        question = get_question(db, group_id)
        if not question:
            raise LookupError("没有这道题")
        checks = question["checks"]
        result = change(question, checks)
        with db.connect() as conn:
            _write_checks(conn, group_id, checks)
            _index(conn, group_id)
    return result


def open_doubts(checks: dict[str, Any], side: str = "") -> int:
    """Doubts that wait for the user: unsure and undecided. Certain ones already show the suggestion."""
    return sum(
        text_check.pending(state["doubts"])["unsure"]
        for name, state in checks.items() if not side or name == side
    )


# A question still needs recognising while either side has a page but no text.
_UNRECOGNISED = "(markdown = '' OR (ms_markdown = '' AND ms_images_json != '[]'))"


def question_ids(db: HeronDB, pid: str) -> list[str]:
    with db.connect() as conn:
        rows = conn.execute("SELECT id FROM question_groups WHERE paper_id = ? ORDER BY number", (pid,)).fetchall()
    return [row["id"] for row in rows]


def list_papers(db: HeronDB) -> list[dict[str, Any]]:
    with db.connect() as conn:
        rows = conn.execute(
            f"""SELECT p.*, COUNT(g.id) AS question_count,
                      COALESCE(SUM(g.reviewed = 0 AND g.warnings_json != '[]'), 0) AS flagged_count,
                      COALESCE(SUM(g.id IS NOT NULL AND {_UNRECOGNISED}), 0) AS unrecognised_count
               FROM question_papers p LEFT JOIN question_groups g ON g.paper_id = p.id
               GROUP BY p.id ORDER BY p.series DESC, p.paper_code"""
        ).fetchall()
        texts = conn.execute(
            "SELECT paper_id, markdown != '' AS q, ms_markdown != '' AS ms, text_check_json FROM question_groups"
        ).fetchall()
    papers = [_paper(row) for row in rows]
    for paper in papers:
        own = [(row, _checks(row["text_check_json"])) for row in texts if row["paper_id"] == paper["id"]]
        unchecked = [
            sum(bool(row[key]) and side not in checks for key, side in zip(("q", "ms"), SIDES))
            for row, checks in own
        ]
        paper["doubtful_count"] = sum(open_doubts(checks) > 0 for _, checks in own)
        paper["unchecked_count"] = sum(count > 0 for count in unchecked)
        paper["check_calls"] = sum(unchecked)
    return papers


def get_paper(db: HeronDB, pid: str) -> dict[str, Any] | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM question_papers WHERE id = ?", (pid,)).fetchone()
    return _paper(row) if row else None


def _paper(row: Any) -> dict[str, Any]:
    data = dict(row)
    data["warnings"] = json.loads(data.pop("warnings_json") or "[]")
    return data


def _match_query(text: str) -> str:
    """Every word must appear; the last letters may be missing (``integr`` finds integrate)."""
    words = re.findall(r"\w+", text, re.UNICODE)
    return " ".join(f'"{word}"*' for word in words)


def search_questions(
    db: HeronDB, query: str = "", series: str = "", paper_code: str = "", flagged: bool = False,
    doubtful: bool = False, limit: int = 200
) -> list[dict[str, Any]]:
    where, args = [], []
    matched: dict[str, list[str]] = {}
    with db.connect() as conn:
        if query.strip():
            match = _match_query(query)
            if not match:
                return []
            for row in conn.execute(
                """SELECT s.group_id, q.label FROM question_search s JOIN question_parts q ON q.id = s.part_id
                   WHERE question_search MATCH ? ORDER BY s.rank""",
                (match,),
            ).fetchall():
                labels = matched.setdefault(row["group_id"], [])
                if row["label"]:
                    labels.append(row["label"])
            if not matched:
                return []
            where.append(f"g.id IN ({','.join('?' * len(matched))})")
            args.extend(matched)
        if series:
            where.append("p.series = ?")
            args.append(series)
        if paper_code:
            where.append("p.paper_code = ?")
            args.append(paper_code)
        if flagged:
            where.append("g.reviewed = 0 AND g.warnings_json != '[]'")
        rows = conn.execute(
            f"""SELECT g.id, g.paper_id, g.number, g.marks, g.stem, g.warnings_json, g.reviewed, g.markdown,
                       NOT {_UNRECOGNISED} AS recognised, g.text_check_json,
                       p.series, p.paper_code,
                       (SELECT text FROM question_parts WHERE group_id = g.id ORDER BY ord LIMIT 1) AS first_text
                FROM question_groups g JOIN question_papers p ON p.id = g.paper_id
                {'WHERE ' + ' AND '.join(where) if where else ''}
                ORDER BY p.series DESC, p.paper_code, g.number LIMIT ?""",
            (*args, -1 if doubtful else limit),  # doubts are counted below, so none may be cut off first
        ).fetchall()
    results = []
    for row in rows:
        data = dict(row)
        data["warnings"] = json.loads(data.pop("warnings_json") or "[]")
        data["reviewed"] = bool(data["reviewed"])
        preview = " ".join(f"{data.pop('stem')} {data.pop('first_text') or ''}".split())
        data["preview"] = preview[:160]
        data["recognised"] = bool(data["recognised"])
        data["markdown"] = data["markdown"][:240]
        data["matched_parts"] = matched.get(data["id"], [])
        data["open_doubts"] = open_doubts(_checks(data.pop("text_check_json")))
        if not doubtful or data["open_doubts"]:
            results.append(data)
    return results[:limit]


def get_question(db: HeronDB, group_id: str) -> dict[str, Any] | None:
    with db.connect() as conn:
        row = conn.execute(
            """SELECT g.*, p.series, p.paper_code, p.dir FROM question_groups g
               JOIN question_papers p ON p.id = g.paper_id WHERE g.id = ?""",
            (group_id,),
        ).fetchone()
        if not row:
            return None
        parts = conn.execute("SELECT * FROM question_parts WHERE group_id = ? ORDER BY ord", (group_id,)).fetchall()
    data = dict(row)
    data["warnings"] = json.loads(data.pop("warnings_json") or "[]")
    data["ms_images"] = json.loads(data.pop("ms_images_json") or "[]")
    data["checks"] = _checks(data.pop("text_check_json"))
    data["reviewed"] = bool(data["reviewed"])
    data["parts"] = [dict(part) for part in parts]
    return data


def update_question(
    db: HeronDB, group_id: str, *, stem: str, markdown: str, ms_markdown: str, reviewed: bool,
    parts: list[dict[str, Any]], warnings: list[str], checks: dict[str, Any],
) -> None:
    with lock, db.connect() as conn:
        conn.execute(
            # An empty text is a form opened before transcribing finished, not a wish to delete it.
            """UPDATE question_groups SET stem = ?, markdown = COALESCE(NULLIF(?, ''), markdown),
               ms_markdown = COALESCE(NULLIF(?, ''), ms_markdown), reviewed = ?, warnings_json = ?
               WHERE id = ?""",
            (stem, markdown, ms_markdown, int(reviewed), json.dumps(warnings, ensure_ascii=False), group_id),
        )
        for part in parts:
            conn.execute(
                "UPDATE question_parts SET label = ?, text = ?, marks = ? WHERE id = ? AND group_id = ?",
                (part["label"], part["text"], part["marks"], part["id"], group_id),
            )
        _write_checks(conn, group_id, checks)
        _index(conn, group_id)
