"""Built-in module contract registry (ADR-005 / ADR-008).

Each module describes itself in ``backend/modules/<id>/manifest.py``: UI/API
capabilities, workspace storage, archive/restore handlers, Agent tools, and
pending work. Framework code only goes through this registry and never imports
or names a business module.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Literal

from backend.core import installed_modules

if TYPE_CHECKING:
    import sqlite3

    from fastapi import APIRouter

    from .db import HeronDB
    from .import_sources import ImportSources
    from .mcp import McpModule
    from .materials import MappingTarget, MaterialSource


# Frameworks a module can build on, by the name it lists in ``ModuleManifest.uses``,
# with the file that provides the backend part. ``directory`` has none: a module uses
# it by setting ``supports_directory_sidebar``. Add a line for each new framework;
# ``tests/test_module_contract.py`` compares the declarations with the code.
FRAMEWORKS: dict[str, str | None] = {
    "jobs": "backend.core.jobs",
    "ocr": "backend.core.ocr_providers",
    "publish": "backend.core.vault_publisher",
    "directory": None,
    "map": None,
    "review": "backend.core.review",
    "text_check": "backend.core.text_check",
    "materials": "backend.core.materials",
    "mapping_review": "backend.core.mapping_review",
    "import_sources": "backend.core.import_sources",
}


def conflict_item(item: dict[str, Any]) -> dict[str, Any]:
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


RiskLevel = Literal["normal", "cross_workspace", "destructive", "locked_override"]
ToolAccess = Literal["read", "write"]
ToolPolicyMode = Literal["auto", "ask"]
ToolGroup = Literal["module", "shared_file", "shared_material"]


@dataclass(frozen=True)
class AgentToolSpec:
    """Declarative metadata and default policy for a workspace Agent tool."""

    name: str
    group: ToolGroup = "module"
    access: ToolAccess = "read"
    destructive: bool = False
    default_enabled: bool = True
    default_policy: ToolPolicyMode = "auto"
    min_policy: ToolPolicyMode = "auto"
    label_zh: str = ""
    label_en: str = ""
    description_zh: str = ""
    description_en: str = ""


@dataclass
class ToolApprovalSpec:
    """Structured approval card payload returned by ``prepare_tool_call``."""

    title: str
    summary: str
    risk_level: RiskLevel = "normal"
    warnings: list[str] = field(default_factory=list)
    operations: list[dict[str, Any]] = field(default_factory=list)
    diffs: list[dict[str, Any]] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class ToolCallPlan:
    """Outcome of dry-run validation before executing a tool call."""

    action: Literal["run", "approve", "error"]
    error: str = ""
    approval: ToolApprovalSpec | None = None
    prepared_args: dict[str, Any] | None = None
    basis: dict[str, Any] | None = None


@dataclass
class AgentToolContext:
    """What a module's Agent tool may use while it runs."""

    db: "HeronDB"
    workspace_id: str
    ws_root: Path
    session_id: str | None
    truncate: Callable[[str], str]
    ui_context: dict[str, Any] = field(default_factory=dict)
    turn_state: dict[str, Any] = field(default_factory=dict)
    basis: dict[str, Any] | None = None


@dataclass
class ModuleAgentCapability:
    """What a module offers to the workspace Agent, on top of the generic file tools."""

    # Module fields for ``get_workspace_summary``; the framework adds id and paths.
    build_summary: Callable[["HeronDB", str], dict[str, Any]] | None = None
    preset_goals: list[dict[str, Any]] = field(default_factory=list)
    list_tools: Callable[[], list[dict[str, Any]]] | None = None
    # Returns ``None`` when the tool name does not belong to the module.
    execute_tool: (
        Callable[[AgentToolContext, str, dict[str, Any]], str | None] | None
    ) = None
    tool_specs: Callable[[], list[AgentToolSpec]] | None = None
    default_shared_tool_overrides: dict[str, dict[str, Any]] = field(default_factory=dict)
    prepare_tool_call: (
        Callable[[AgentToolContext, str, dict[str, Any], str], ToolCallPlan | None] | None
    ) = None
    format_ui_context: Callable[[AgentToolContext, dict[str, Any]], str] | None = None
    supported_engines: tuple[str, ...] | None = None


@dataclass
class ModuleAttention:
    """Pending work shown as a navigation badge and, if ``remind``, a reminder bar."""

    count: int = 0
    remind: bool = False
    # ``count`` split by the module each thing comes from, so that the page can
    # leave out modules that are switched off.
    parts: dict[str, int] = field(default_factory=dict)


@dataclass
class ReviewItem:
    """How one thing under spaced repetition is listed; the module's page shows the rest."""

    title: str
    group_id: str
    group_title: str
    detail: str = ""
    # The module can also show it as one compact row of a list.
    listable: bool = False
    # It has a picture, so a list puts it in the image grid of its group.
    tile: bool = False


@dataclass
class ReviewSource:
    """What a module offers for spaced repetition (``backend.core.review``)."""

    # "recall": look, then judge yourself; "answer": answer first.
    mode: Literal["recall", "answer"]
    # Ids that are unknown are left out; they are skipped and keep their schedule.
    describe: Callable[["HeronDB", list[str]], dict[str, ReviewItem]]


@dataclass(frozen=True)
class ModuleTables:
    """The database tables a module owns (ADR-018). Only the module itself names them."""

    # ``CREATE ... IF NOT EXISTS`` statements; they run each time the database is opened.
    create: str
    # Brings tables of an older database up to date; runs after ``create`` and may run again.
    upgrade: Callable[["sqlite3.Connection"], None] | None = None
    # The table with the module's sidebar items (``folder_id``, ``sort_order``), if
    # they are not rows of ``workspaces``.
    folder_items: str = ""
    # Tables whose rows belong to a row of ``workspaces`` (column ``workspace_id``),
    # whichever module's it is. They are deleted and put back with it.
    per_workspace: tuple[str, ...] = ()


@dataclass
class ModuleManifest:
    id: str
    name: str
    description: str
    role: Literal["framework", "source", "target", "tool"]
    api_prefix: str
    status: str = "active"
    # Names from ``FRAMEWORKS``.
    uses: tuple[str, ...] = ()
    supports_workspaces: bool = True
    supports_agent_dock: bool = True
    supports_directory_sidebar: bool = True
    has_module_settings: bool = False
    togglable: bool = True
    list_workspaces: Callable[["HeronDB"], list[dict[str, Any]]] | None = None
    resolve_workspace_dir: Callable[["HeronDB", str, bool], Path | None] | None = None
    get_archive_root: Callable[["HeronDB"], Path] | None = None
    restore_handler: ModuleRestoreHandler | None = None
    # Rewrites absolute paths kept in the module's own tables when the data root
    # moves: (connection to the new DB, rewrite function, timestamp).
    rewrite_stored_paths: (
        Callable[["sqlite3.Connection", Callable[[str], str], str], None] | None
    ) = None
    get_attention: Callable[["HeronDB"], ModuleAttention] | None = None
    review: ReviewSource | None = None
    agent: ModuleAgentCapability = field(default_factory=ModuleAgentCapability)
    # The kinds of material the module offers for mapping, and what it maps material onto.
    materials: tuple["MaterialSource", ...] = ()
    mapping_target: "MappingTarget | None" = None
    # The ways content comes in, which the user can switch off one by one.
    import_sources: "ImportSources | None" = None
    # Lets AI tools outside the app hand content in (``backend.core.mcp``).
    mcp: "Callable[[], McpModule] | None" = None
    tables: ModuleTables | None = None
    # Raised when older versions of the module cannot use the data any more. The database is
    # backed up before a higher one runs for the first time (``HeronDB._open_module``).
    data_version: int = 1
    # HTTP routes mounted by ``create_app``.
    get_routers: Callable[[], list["APIRouter"]] | None = None
    # Idempotent setup of the module's files (presets, legacy layouts); runs at
    # startup and again after the data root moves.
    prepare_data: Callable[["HeronDB"], None] | None = None

    def supports_ai_agent(self) -> bool:
        return bool(
            self.supports_workspaces
            or self.supports_agent_dock
            or self.agent.list_tools is not None
            or self.agent.tool_specs is not None
        )

    def supports_chat_engine(self, engine_id: str) -> bool:
        allowed = self.agent.supported_engines
        return allowed is None or engine_id in allowed

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "role": self.role,
            "api_prefix": self.api_prefix,
            "status": self.status,
            "uses": list(self.uses),
            "supports_workspaces": self.supports_workspaces,
            "supports_agent_dock": self.supports_agent_dock,
            "supports_directory_sidebar": self.supports_directory_sidebar,
            "has_module_settings": self.has_module_settings,
            "togglable": self.togglable,
            "has_mcp": self.mcp is not None,
            "has_ai_tools": self.supports_ai_agent() or (self.mcp is not None),
            "supported_engines": (
                list(self.agent.supported_engines)
                if self.agent.supported_engines is not None
                else None
            ),
            "materials": [source.kind for source in self.materials],
            "mapping_target": (
                {
                    "target_type": self.mapping_target.target_type,
                    "accepts": list(self.mapping_target.accepts),
                }
                if self.mapping_target
                else None
            ),
        }


_MODULES: dict[str, ModuleManifest] = {}
_builtins_loaded = False


def _modules() -> dict[str, ModuleManifest]:
    """Registry contents; built-in manifests load on first use to avoid import cycles."""
    global _builtins_loaded
    if not _builtins_loaded:
        from backend.modules.builtin import BUILTIN_MODULE_IDS, load_builtin_manifests

        for manifest in (*load_builtin_manifests(), *_FRAMEWORK_PAGES):
            _check_declarations(manifest)
            _MODULES[manifest.id] = manifest
        _builtins_loaded = True
        for manifest in installed_modules.load_installed_manifests(set(_MODULES)):
            try:
                _check_declarations(manifest)
                _MODULES[manifest.id] = manifest
            except ValueError as exc:
                installed_modules.leave_out(manifest.id, exc)
        # The same order whether a module came with this build or was installed; pages come last.
        order = (*BUILTIN_MODULE_IDS, "", *(page.id for page in _FRAMEWORK_PAGES))
        for module_id in sorted(_MODULES, key=lambda i: order.index(i if i in order else "")):
            _MODULES[module_id] = _MODULES.pop(module_id)
    return _MODULES


def drop_failed_module(manifest: ModuleManifest, exc: Exception) -> None:
    """Goes on without an installed module that failed while starting; a built-in one raises."""
    if not installed_modules.leave_out(manifest.id, exc):
        raise exc
    _MODULES.pop(manifest.id, None)


def _check_declarations(manifest: ModuleManifest) -> None:
    unknown = [name for name in manifest.uses if name not in FRAMEWORKS]
    if unknown:
        raise ValueError(f"Module '{manifest.id}' uses unknown frameworks: {', '.join(unknown)}")
    kinds = [source.kind for source in manifest.materials]
    if len(set(kinds)) < len(kinds):
        raise ValueError(f"Module '{manifest.id}' declares a kind of material twice")
    target = manifest.mapping_target
    for other in _MODULES.values():
        if (
            target and other.mapping_target and other.id != manifest.id
            and other.mapping_target.target_type == target.target_type
        ):
            raise ValueError(f"Modules '{other.id}' and '{manifest.id}' both own '{target.target_type}'")


def register_module(manifest: ModuleManifest) -> ModuleManifest:
    modules = _modules()
    _check_declarations(manifest)
    modules[manifest.id] = manifest
    return manifest


def get_module(module_id: str) -> ModuleManifest | None:
    return _modules().get(module_id)


def list_modules() -> list[ModuleManifest]:
    return list(_modules().values())


def module_tables() -> list[ModuleTables]:
    return [m.tables for m in _modules().values() if m.tables is not None]


def list_public_modules() -> list[dict[str, Any]]:
    return [m.to_public_dict() for m in _modules().values()]


def list_workspace_modules() -> list[ModuleManifest]:
    return [m for m in _modules().values() if m.supports_workspaces]


def resolve_module_workspace_dir(
    db: "HeronDB", module_type: str, workspace_id: str, create: bool = False
) -> Path | None:
    manifest = _modules().get(module_type)
    if manifest is None or manifest.resolve_workspace_dir is None:
        return None
    return manifest.resolve_workspace_dir(db, workspace_id, create)


# ---- Generic slug-based conflict helpers (for modules whose directory is a slug) ----
def make_slug_target_dir_resolver(module_id: str) -> Callable[["HeronDB", str, str, str], Path]:
    def _resolve(db: "HeronDB", _title: str, slug: str, _original_id: str) -> Path:
        return db.get_data_root() / "workspaces" / module_id / slug

    return _resolve


def make_slug_conflict_checker(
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
                return "slug_exists", conflict_item(by_slug)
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
                return "title_exists", conflict_item(by_title)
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
                return "id_exists", conflict_item(by_id)
        if slug_key:
            target_dir = db.get_data_root() / "workspaces" / module_id / slug_key
            if target_dir.exists():
                return "dir_exists", None
        return None, None

    return _check


def slug_find_overwrite_conflicts(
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


_FRAMEWORK_PAGES = [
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
    ),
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
    ),
]
