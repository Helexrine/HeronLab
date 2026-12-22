"""Built-in module contract registry (ADR-005 / ADR-008).

Each module declares its UI/API capabilities and optional workspace, archive,
and restore handlers. Handlers are lazily dispatched so module code can evolve
independently without introducing import cycles or hard-coded branches in
``module_manager.py``.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Literal

if TYPE_CHECKING:
    from .db import HeronDB


def _slugify(raw: str, fallback: str = "workspace") -> str:
    s = re.sub(r"[^a-zA-Z0-9_-]+", "-", (raw or "").strip().lower()).strip("-")
    return s or fallback


def _safe_folder_name(title: str, fallback: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", (title or "").strip())
    cleaned = cleaned.strip(" .")
    return cleaned or fallback or "syllabus"


def _conflict_item(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(item.get("id") or ""),
        "title": str(item.get("title") or ""),
        "slug": str(item.get("slug") or ""),
    }


@dataclass
class ModuleRestoreHandler:
    """Pluggable conflict-check, archive, and restore adapter for a workspace module."""

    uses_slug: bool
    id_prefix: str
    default_slug_fallback: str
    resolve_target_dir: Callable[["HeronDB", str, str, str], Path]
    check_conflicts: Callable[
        ["HeronDB", list[dict[str, Any]], str, str, str],
        tuple[str | None, dict[str, Any] | None],
    ]
    find_overwrite_conflicts: Callable[
        ["HeronDB", list[dict[str, Any]], str, str, str],
        list[dict[str, Any]],
    ]
    build_displaced_metadata: Callable[[dict[str, Any], Path | None], dict[str, Any]]
    snapshot_item_state: Callable[["HeronDB", str], Any]
    delete_active_item: Callable[["HeronDB", str], None]
    restore_displaced_item: Callable[["HeronDB", dict[str, Any], Any], None]
    finalize_restored_item: Callable[
        [
            "HeronDB",
            Path,
            str,
            str,
            str,
            dict[str, Any],
            dict[Path, bytes | None],
        ],
        dict[str, Any],
    ]
    archive_active_item: Callable[["HeronDB", str], dict[str, Any]] | None = None
    # When True, ``snapshot_item_state`` (a JSON-safe dict) is saved with the archive
    # and handed back to ``finalize_restored_item`` as ``meta["state"]``.
    persist_state_in_archive: bool = False


@dataclass
class ModuleManifest:
    id: str
    name: str
    description: str
    role: Literal["framework", "source", "target", "tool"]
    api_prefix: str
    status: str = "active"
    supports_workspaces: bool = True
    supports_agent_dock: bool = True
    supports_directory_sidebar: bool = True
    has_module_settings: bool = False
    togglable: bool = True
    list_workspaces: Callable[["HeronDB"], list[dict[str, Any]]] | None = None
    resolve_workspace_dir: Callable[["HeronDB", str, bool], Path | None] | None = None
    get_archive_root: Callable[["HeronDB"], Path] | None = None
    restore_handler: ModuleRestoreHandler | None = None

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "role": self.role,
            "api_prefix": self.api_prefix,
            "status": self.status,
            "supports_workspaces": self.supports_workspaces,
            "supports_agent_dock": self.supports_agent_dock,
            "supports_directory_sidebar": self.supports_directory_sidebar,
            "has_module_settings": self.has_module_settings,
            "togglable": self.togglable,
        }


_MODULES: dict[str, ModuleManifest] = {}


def register_module(manifest: ModuleManifest) -> ModuleManifest:
    _MODULES[manifest.id] = manifest
    return manifest


def get_module(module_id: str) -> ModuleManifest | None:
    return _MODULES.get(module_id)


def list_modules() -> list[ModuleManifest]:
    return list(_MODULES.values())


def list_public_modules() -> list[dict[str, Any]]:
    return [m.to_public_dict() for m in _MODULES.values()]


def list_workspace_modules() -> list[ModuleManifest]:
    return [m for m in _MODULES.values() if m.supports_workspaces]


def resolve_module_workspace_dir(
    db: "HeronDB", module_type: str, workspace_id: str, create: bool = False
) -> Path | None:
    manifest = _MODULES.get(module_type)
    if manifest is None or manifest.resolve_workspace_dir is None:
        return None
    return manifest.resolve_workspace_dir(db, workspace_id, create)


# ---- Generic slug-based conflict helpers (shared by textbook & quiz) ----
def _make_slug_target_dir_resolver(module_id: str) -> Callable[["HeronDB", str, str, str], Path]:
    def _resolve(db: "HeronDB", _title: str, slug: str, _original_id: str) -> Path:
        return db.get_data_root() / "workspaces" / module_id / slug

    return _resolve


def _make_slug_conflict_checker(
    module_id: str,
) -> Callable[
    ["HeronDB", list[dict[str, Any]], str, str, str],
    tuple[str | None, dict[str, Any] | None],
]:
    def _check(
        db: "HeronDB",
        active: list[dict[str, Any]],
        title: str,
        slug: str,
        original_id: str,
    ) -> tuple[str | None, dict[str, Any] | None]:
        title_key = (title or "").strip().casefold()
        slug_key = (slug or "").strip()
        if slug_key:
            by_slug = next(
                (w for w in active if str(w.get("slug") or "") == slug_key), None
            )
            if by_slug is not None:
                return "slug_exists", _conflict_item(by_slug)
        if title_key:
            by_title = next(
                (
                    w
                    for w in active
                    if str(w.get("title") or "").strip().casefold() == title_key
                ),
                None,
            )
            if by_title is not None:
                return "title_exists", _conflict_item(by_title)
        if original_id:
            by_id = next(
                (
                    w
                    for w in active
                    if str(w.get("id") or "") == original_id
                    and (
                        str(w.get("slug") or "") != slug_key
                        or str(w.get("title") or "").strip().casefold() != title_key
                    )
                ),
                None,
            )
            if by_id is not None:
                return "id_exists", _conflict_item(by_id)
        if slug_key:
            target_dir = db.get_data_root() / "workspaces" / module_id / slug_key
            if target_dir.exists():
                return "dir_exists", None
        return None, None

    return _check


def _slug_find_overwrite_conflicts(
    _db: "HeronDB",
    active: list[dict[str, Any]],
    title: str,
    slug: str,
    original_id: str,
) -> list[dict[str, Any]]:
    title_key = (title or "").strip().casefold()
    slug_key = (slug or "").strip()
    out: list[dict[str, Any]] = []
    for item in active:
        if (
            (slug_key and str(item.get("slug") or "") == slug_key)
            or (
                title_key
                and str(item.get("title") or "").strip().casefold() == title_key
            )
            or (original_id and str(item.get("id") or "") == original_id)
        ):
            out.append(item)
    return out


# ---- Textbook module resolvers & restore handler ----
_TEXTBOOK_CHILD_TABLES = (
    "syllabus_points",
    "knowledge_points",
    "syllabus_kp_links",
    "vault_documents",
)


def _textbook_list_workspaces(db: "HeronDB") -> list[dict[str, Any]]:
    return db.list_workspaces(module_type="textbook")


def _textbook_resolve_workspace_dir(
    db: "HeronDB", workspace_id: str, create: bool = False
) -> Path | None:
    ws = db.get_workspace(workspace_id)
    if not ws:
        return None
    root = Path(ws["workspace_path"])
    if create:
        os.makedirs(root, exist_ok=True)
        return root
    return root if root.is_dir() else None


def _textbook_archive_root(db: "HeronDB") -> Path:
    return db.get_data_root() / "workspaces" / "textbook" / "ARCHIVED"


def _textbook_displaced_metadata(
    item: dict[str, Any], _item_dir: Path | None
) -> dict[str, Any]:
    return {
        "module_type": "textbook",
        "original_id": item.get("id", ""),
        "title": item.get("title", ""),
        "slug": item.get("slug", ""),
        "subject": item.get("subject", ""),
        "meta": item.get("meta") or {},
        "status": item.get("status", ""),
    }


def _textbook_snapshot_children(
    db: "HeronDB", workspace_id: str
) -> dict[str, list[dict[str, Any]]]:
    snapshot: dict[str, list[dict[str, Any]]] = {}
    with db.connect() as conn:
        for table in _TEXTBOOK_CHILD_TABLES:
            rows = conn.execute(
                f"SELECT * FROM {table} WHERE workspace_id = ?", (workspace_id,)
            ).fetchall()
            snapshot[table] = [dict(r) for r in rows]
    return snapshot


def _textbook_delete_active(db: "HeronDB", item_id: str) -> None:
    db.delete_workspace(item_id)


def _textbook_restore_displaced(
    db: "HeronDB", row: dict[str, Any], children: Any
) -> None:
    with db.connect() as conn:
        conn.execute(
            """
            INSERT INTO workspaces
                (id, module_type, slug, title, subject, workspace_path, output_path,
                 status, meta_json, folder_id, sort_order, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(row.get("id") or ""),
                str(row.get("module_type") or "textbook"),
                str(row.get("slug") or ""),
                str(row.get("title") or ""),
                str(row.get("subject") or ""),
                str(row.get("workspace_path") or ""),
                str(row.get("output_path") or ""),
                str(row.get("status") or "created"),
                json.dumps(row.get("meta") or {}, ensure_ascii=False),
                str(row.get("folder_id") or ""),
                int(row.get("sort_order") or 0),
                str(row.get("created_at") or ""),
                str(row.get("updated_at") or ""),
            ),
        )
        if isinstance(children, dict):
            for table, rows in children.items():
                if not rows or table not in _TEXTBOOK_CHILD_TABLES:
                    continue
                cols = list(rows[0].keys())
                col_sql = ", ".join(cols)
                placeholders = ", ".join("?" for _ in cols)
                for child_row in rows:
                    conn.execute(
                        f"INSERT OR IGNORE INTO {table} ({col_sql}) VALUES ({placeholders})",
                        tuple(child_row[c] for c in cols),
                    )


def _textbook_finalize_restored(
    db: "HeronDB",
    target_dir: Path,
    final_id: str,
    target_title: str,
    target_slug: str,
    meta: dict[str, Any],
    file_snapshots: dict[Path, bytes | None],
) -> dict[str, Any]:
    extra = meta.get("extra") if isinstance(meta.get("extra"), dict) else {}
    state_path = target_dir / "state.json"
    state_data: dict[str, Any] | None = None
    if state_path.is_file():
        file_snapshots[state_path] = state_path.read_bytes()
        try:
            parsed = json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            parsed = None
        if isinstance(parsed, dict):
            state_data = parsed
    subject = str(
        meta.get("subject") or (state_data or {}).get("subject") or "General"
    )
    status = str(extra.get("status") or "created") or "created"
    if state_data is not None:
        state_data["title"] = target_title
        state_data["slug"] = target_slug
        state_data["subject"] = subject
        state_data["workspace_id"] = final_id
        state_data["workspace_path"] = str(target_dir)
        state_data["output_path"] = str(target_dir / "output")
        from backend.modules.textbook.state import save_state

        save_state(target_dir, state_data)
    db_meta = extra.get("meta") if isinstance(extra.get("meta"), dict) else {}
    db.create_workspace(
        module_type="textbook",
        slug=target_slug,
        title=target_title,
        subject=subject,
        workspace_path=target_dir,
        output_path=target_dir / "output",
        meta=db_meta,
        workspace_id=final_id,
        status=status,
    )
    return {
        "id": final_id,
        "title": target_title,
        "slug": target_slug,
        "subject": subject,
        "status": status,
    }


def _textbook_archive_active(_db: "HeronDB", item_id: str) -> dict[str, Any]:
    from backend.modules.textbook.router import api_delete_workspace

    return api_delete_workspace(item_id)


# ---- Syllabus module resolvers & restore handler ----
def _syllabus_list_workspaces(db: "HeronDB") -> list[dict[str, Any]]:
    return db.list_syllabi()


def _syllabus_resolve_workspace_dir(
    db: "HeronDB", syllabus_id: str, create: bool = False
) -> Path | None:
    if not db.get_syllabus(syllabus_id):
        return None
    from backend.modules.syllabus.library import find_syllabus_dir, syllabus_dir

    if create:
        return syllabus_dir(syllabus_id, db)
    return find_syllabus_dir(syllabus_id, db)


def _syllabus_archive_root(db: "HeronDB") -> Path:
    return db.get_data_root() / "workspaces" / "syllabus" / "ARCHIVED"


def _syllabus_target_dir(
    db: "HeronDB", title: str, slug: str = "", original_id: str = ""
) -> Path:
    fallback = original_id or slug or "syllabus"
    folder_name = _safe_folder_name(title, fallback)
    return db.get_data_root() / "workspaces" / "syllabus" / folder_name


def _syllabus_check_conflicts(
    db: "HeronDB",
    active: list[dict[str, Any]],
    title: str,
    slug: str,
    original_id: str,
) -> tuple[str | None, dict[str, Any] | None]:
    from backend.modules.syllabus.library import (
        find_syllabus_title_conflict,
        normalize_syllabus_title,
    )

    title_key = (title or "").strip().casefold()
    existing_title = find_syllabus_title_conflict(title, db=db)
    if existing_title is not None:
        return "title_exists", _conflict_item(existing_title)
    if original_id:
        by_id = next(
            (
                s
                for s in active
                if str(s.get("id") or "") == original_id
                and normalize_syllabus_title(str(s.get("title") or "")) != title_key
            ),
            None,
        )
        if by_id is not None:
            return "id_exists", _conflict_item(by_id)
    target_dir = _syllabus_target_dir(db, title, slug, original_id)
    if target_dir.exists():
        return "dir_exists", None
    return None, None


def _syllabus_find_overwrite_conflicts(
    _db: "HeronDB",
    active: list[dict[str, Any]],
    title: str,
    _slug: str,
    original_id: str,
) -> list[dict[str, Any]]:
    from backend.modules.syllabus.library import normalize_syllabus_title

    title_key = (title or "").strip().casefold()
    out: list[dict[str, Any]] = []
    for item in active:
        if (
            normalize_syllabus_title(str(item.get("title") or "")) == title_key
            or (original_id and str(item.get("id") or "") == original_id)
        ):
            out.append(item)
    return out


def _syllabus_displaced_metadata(
    item: dict[str, Any], item_dir: Path | None
) -> dict[str, Any]:
    return {
        "module_type": "syllabus",
        "original_id": item.get("id", ""),
        "title": item.get("title", ""),
        "slug": item_dir.name if item_dir is not None else "",
        "subject": item.get("subject", ""),
        "source_file": item.get("source_file", ""),
        "status": item.get("status", ""),
        "point_count": item.get("point_count", 0),
    }


def _syllabus_snapshot_state(_db: "HeronDB", _item_id: str) -> Any:
    return None


def _syllabus_delete_active(db: "HeronDB", item_id: str) -> None:
    db.delete_syllabus(item_id)


def _syllabus_restore_displaced(
    db: "HeronDB", row: dict[str, Any], _snapshot: Any
) -> None:
    with db.connect() as conn:
        conn.execute(
            """
            INSERT INTO syllabi
                (id, title, subject, source_file, status, point_count,
                 folder_id, sort_order, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(row.get("id") or ""),
                str(row.get("title") or ""),
                str(row.get("subject") or ""),
                str(row.get("source_file") or ""),
                str(row.get("status") or "pending"),
                int(row.get("point_count") or 0),
                str(row.get("folder_id") or ""),
                int(row.get("sort_order") or 0),
                str(row.get("created_at") or ""),
                str(row.get("updated_at") or ""),
            ),
        )


def _syllabus_finalize_restored(
    db: "HeronDB",
    target_dir: Path,
    final_id: str,
    target_title: str,
    _target_slug: str,
    meta: dict[str, Any],
    file_snapshots: dict[Path, bytes | None],
) -> dict[str, Any]:
    extra = meta.get("extra") if isinstance(meta.get("extra"), dict) else {}
    syl_path = target_dir / "syllabus.json"
    syl_data: dict[str, Any] | None = None
    point_count = int(extra.get("point_count") or 0)
    if syl_path.is_file():
        file_snapshots[syl_path] = syl_path.read_bytes()
        try:
            parsed = json.loads(syl_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            parsed = None
        if isinstance(parsed, dict):
            syl_data = parsed
            points = syl_data.get("points")
            if isinstance(points, list):
                point_count = len(points)
    else:
        file_snapshots[syl_path] = None
    subject = str(
        meta.get("subject") or (syl_data or {}).get("subject") or "General"
    )
    status = str(
        extra.get("status") or ("done" if point_count > 0 else "pending")
    )
    source_file = str(
        extra.get("source_file") or (syl_data or {}).get("source_file") or ""
    )
    if syl_data is None:
        syl_data = {"points": []}
    syl_data["syllabus_id"] = final_id
    syl_data["title"] = target_title
    syl_data["syllabus_title"] = target_title
    syl_data["subject"] = subject
    syl_path.write_text(
        json.dumps(syl_data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    db.create_syllabus(
        title=target_title,
        subject=subject,
        source_file=source_file,
        status=status,
        syllabus_id=final_id,
        point_count=point_count,
    )
    return {
        "id": final_id,
        "title": target_title,
        "slug": "",
        "subject": subject,
        "status": status,
    }


def _syllabus_archive_active(_db: "HeronDB", item_id: str) -> dict[str, Any]:
    from backend.modules.syllabus.router import api_delete_syllabus

    return api_delete_syllabus(item_id)


# ---- Memory Quiz module resolvers & restore handler ----
def _quiz_list_workspaces(db: "HeronDB") -> list[dict[str, Any]]:
    from backend.modules.quiz.repository import list_decks

    return list_decks(db)


def _quiz_resolve_workspace_dir(
    db: "HeronDB", deck_id: str, create: bool = False
) -> Path | None:
    from backend.modules.quiz.storage import resolve_deck_dir

    return resolve_deck_dir(db, deck_id, create=create)


def _quiz_archive_root(db: "HeronDB") -> Path:
    from backend.modules.quiz.storage import quiz_archive_root

    return quiz_archive_root(db)


def _quiz_displaced_metadata(
    item: dict[str, Any], _item_dir: Path | None
) -> dict[str, Any]:
    from backend.modules.quiz.repository import build_deck_archive_metadata

    return build_deck_archive_metadata(item)


def _quiz_snapshot_state(db: "HeronDB", item_id: str) -> Any:
    from backend.modules.quiz.repository import snapshot_deck_children

    return snapshot_deck_children(db, item_id)


def _quiz_delete_active(db: "HeronDB", item_id: str) -> None:
    from backend.modules.quiz.repository import delete_deck_row

    delete_deck_row(db, item_id)


def _quiz_restore_displaced(
    db: "HeronDB", row: dict[str, Any], snapshot: Any
) -> None:
    from backend.modules.quiz.repository import restore_deck_row_and_children

    restore_deck_row_and_children(
        db, row, snapshot if isinstance(snapshot, dict) else None
    )


def _quiz_finalize_restored(
    db: "HeronDB",
    target_dir: Path,
    final_id: str,
    target_title: str,
    target_slug: str,
    meta: dict[str, Any],
    file_snapshots: dict[Path, bytes | None],
) -> dict[str, Any]:
    from backend.modules.quiz.repository import (
        create_deck,
        delete_deck_row,
        restore_deck_children,
    )
    from backend.modules.quiz.storage import (
        DECK_META_FILENAME,
        read_deck_manifest,
        write_deck_manifest,
    )

    extra = meta.get("extra") if isinstance(meta.get("extra"), dict) else {}
    manifest_path = target_dir / DECK_META_FILENAME
    if manifest_path.is_file():
        file_snapshots[manifest_path] = manifest_path.read_bytes()
    else:
        file_snapshots[manifest_path] = None
    existing_manifest = read_deck_manifest(target_dir) or {}

    description = str(
        extra.get("description")
        or existing_manifest.get("description")
        or ""
    )
    question_type = str(
        extra.get("question_type")
        or existing_manifest.get("question_type")
        or "text_recall"
    )
    source_type = str(
        extra.get("source_type")
        or existing_manifest.get("source_type")
        or "manual"
    )
    source_ref = str(
        extra.get("source_ref")
        or existing_manifest.get("source_ref")
        or ""
    )
    version = int(extra.get("version") or existing_manifest.get("version") or 1)
    raw_tags = (
        extra.get("tags")
        if isinstance(extra.get("tags"), list)
        else existing_manifest.get("tags")
    )
    tags = [str(t) for t in raw_tags] if isinstance(raw_tags, list) else []
    status = str(
        extra.get("status")
        or existing_manifest.get("status")
        or "active"
    )
    db_meta = (
        extra.get("meta")
        if isinstance(extra.get("meta"), dict)
        else (
            existing_manifest.get("meta")
            if isinstance(existing_manifest.get("meta"), dict)
            else {}
        )
    )

    deck = create_deck(
        db,
        title=target_title,
        description=description,
        question_type=question_type,
        source_type=source_type,
        source_ref=source_ref,
        version=version,
        tags=tags,
        status=status,
        meta=db_meta,
        slug=target_slug,
        deck_id=final_id,
        workspace_path=target_dir,
        create_dir=False,
    )
    try:
        state = meta.get("state")
        if isinstance(state, dict):
            restore_deck_children(db, final_id, state)
        write_deck_manifest(target_dir, deck)
    except Exception:
        delete_deck_row(db, final_id)
        raise
    return {
        "id": final_id,
        "title": target_title,
        "slug": target_slug,
        "subject": "",
        "status": status,
    }


def _quiz_archive_active(db: "HeronDB", item_id: str) -> dict[str, Any]:
    from backend.modules.quiz.repository import archive_deck

    return archive_deck(db, item_id)


def _register_builtin_modules() -> None:
    register_module(
        ModuleManifest(
            id="textbook",
            name="Textbook Deconstruction",
            description=(
                "Syllabus & textbook digitization, on-demand chapter sub-agent refinement, "
                "and progressive syllabus mapping."
            ),
            role="source",
            api_prefix="/api/modules/textbook",
            supports_workspaces=True,
            supports_agent_dock=True,
            supports_directory_sidebar=True,
            has_module_settings=True,
            togglable=True,
            list_workspaces=_textbook_list_workspaces,
            resolve_workspace_dir=_textbook_resolve_workspace_dir,
            get_archive_root=_textbook_archive_root,
            restore_handler=ModuleRestoreHandler(
                uses_slug=True,
                id_prefix="ws",
                default_slug_fallback="book-project",
                resolve_target_dir=_make_slug_target_dir_resolver("textbook"),
                check_conflicts=_make_slug_conflict_checker("textbook"),
                find_overwrite_conflicts=_slug_find_overwrite_conflicts,
                build_displaced_metadata=_textbook_displaced_metadata,
                snapshot_item_state=_textbook_snapshot_children,
                delete_active_item=_textbook_delete_active,
                restore_displaced_item=_textbook_restore_displaced,
                finalize_restored_item=_textbook_finalize_restored,
                archive_active_item=_textbook_archive_active,
            ),
        )
    )
    register_module(
        ModuleManifest(
            id="syllabus",
            name="Syllabus Library",
            description=(
                "Global syllabus library with digitization, TOC extraction, and cross-book coverage."
            ),
            role="target",
            api_prefix="/api/modules/syllabus",
            supports_workspaces=True,
            supports_agent_dock=True,
            supports_directory_sidebar=True,
            has_module_settings=True,
            togglable=True,
            list_workspaces=_syllabus_list_workspaces,
            resolve_workspace_dir=_syllabus_resolve_workspace_dir,
            get_archive_root=_syllabus_archive_root,
            restore_handler=ModuleRestoreHandler(
                uses_slug=False,
                id_prefix="syl",
                default_slug_fallback="syllabus",
                resolve_target_dir=_syllabus_target_dir,
                check_conflicts=_syllabus_check_conflicts,
                find_overwrite_conflicts=_syllabus_find_overwrite_conflicts,
                build_displaced_metadata=_syllabus_displaced_metadata,
                snapshot_item_state=_syllabus_snapshot_state,
                delete_active_item=_syllabus_delete_active,
                restore_displaced_item=_syllabus_restore_displaced,
                finalize_restored_item=_syllabus_finalize_restored,
                archive_active_item=_syllabus_archive_active,
            ),
        )
    )
    register_module(
        ModuleManifest(
            id="quiz",
            name="Memory Quiz",
            description=(
                "Standalone memory quiz and spaced-repetition deck workspace."
            ),
            role="tool",
            api_prefix="/api/modules/quiz",
            supports_workspaces=True,
            supports_agent_dock=True,
            supports_directory_sidebar=False,
            has_module_settings=False,
            togglable=True,
            list_workspaces=_quiz_list_workspaces,
            resolve_workspace_dir=_quiz_resolve_workspace_dir,
            get_archive_root=_quiz_archive_root,
            restore_handler=ModuleRestoreHandler(
                uses_slug=True,
                id_prefix="deck",
                default_slug_fallback="quiz-deck",
                resolve_target_dir=_make_slug_target_dir_resolver("quiz"),
                check_conflicts=_make_slug_conflict_checker("quiz"),
                find_overwrite_conflicts=_slug_find_overwrite_conflicts,
                build_displaced_metadata=_quiz_displaced_metadata,
                snapshot_item_state=_quiz_snapshot_state,
                delete_active_item=_quiz_delete_active,
                restore_displaced_item=_quiz_restore_displaced,
                finalize_restored_item=_quiz_finalize_restored,
                archive_active_item=_quiz_archive_active,
                persist_state_in_archive=True,
            ),
        )
    )
    register_module(
        ModuleManifest(
            id="sessions",
            name="Session Manager",
            description="Cross-workspace chat sessions and folder/workspace Agents.md editor.",
            role="framework",
            api_prefix="/api/agent",
            supports_workspaces=False,
            supports_agent_dock=False,
            supports_directory_sidebar=False,
            has_module_settings=False,
            togglable=False,
        )
    )
    register_module(
        ModuleManifest(
            id="modules",
            name="Module Manager",
            description="Built-in module registry, archive restore, and module lifecycle management.",
            role="framework",
            api_prefix="/api/modules-manager",
            supports_workspaces=False,
            supports_agent_dock=False,
            supports_directory_sidebar=False,
            has_module_settings=False,
            togglable=False,
        )
    )


_register_builtin_modules()
