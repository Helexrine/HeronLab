"""Frozen M3-2 shared schema, normalizers, security validators, and exceptions for Memory Quiz.

This module is the single source of truth for:
- QuizImportPayload v1 (the sole ingestion contract between producers and consumer core)
- Shared alias normalization & relative asset path-traversal guards
- Domain exceptions and structured validation/ingestion/disambiguation DTOs
- QuestionTypePlugin item payload validation seam (extended in M3-3)
"""
from __future__ import annotations

import re
import unicodedata
from pathlib import PurePosixPath
from typing import Any, Callable, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

SCHEMA_VERSION = 1

SUPPORTED_QUESTION_TYPES: tuple[str, ...] = ("text_recall", "svg_map_click")
CONFLICT_POLICIES: tuple[str, ...] = ("create_new", "new_version", "reject")
INGEST_MODES: tuple[str, ...] = ("draft", "commit")
CARD_TYPES: tuple[str, ...] = ("word", "country", "generic")
# Why a flash card can be flagged; all optional.
FLAG_REASONS: tuple[str, ...] = ("name_visible", "mechanism", "bad_crop", "wrong_reaction", "other")
CARD_IMAGE_KINDS: tuple[str, ...] = ("general", "mechanism", "other")
DECK_PLAY_MODES: tuple[str, ...] = (
    "sequential_card",
    "visual_grid_match",
    "visual_grid_recall",
    "list_fill",
    "flash",
)


def is_flash_only(meta: Any) -> bool:
    """``meta.play_modes`` narrows a deck's play modes; unknown names are ignored."""
    modes = meta.get("play_modes") if isinstance(meta, dict) else None
    if not isinstance(modes, list):
        return False
    return {m for m in modes if isinstance(m, str) and m in DECK_PLAY_MODES} == {"flash"}
MCP_WHITELIST_TOOLS: tuple[str, ...] = (
    "quiz_validate_payload",
    "quiz_upsert_deck",
    "quiz_card_upsert",
)
MAX_INLINE_ASSET_BYTES = 10 * 1024 * 1024  # 10 MiB

_EDGE_PUNCT_RE = re.compile(
    r"^[\s\.,;:!?\u3002\uff0c\uff1b\uff1a\uff01\uff1f'\"`\u2018\u2019\u201c\u201d\(\)\[\]\{\}\u3010\u3011]+|"
    r"[\s\.,;:!?\u3002\uff0c\uff1b\uff1a\uff01\uff1f'\"`\u2018\u2019\u201c\u201d\(\)\[\]\{\}\u3010\u3011]+$"
)
_WHITESPACE_RE = re.compile(r"\s+")


# ---------------------------------------------------------------------------
# Normalizers & Security Guards
# ---------------------------------------------------------------------------


def normalize_alias(raw: str) -> str:
    """Normalize an alias or canonical name for deterministic disambiguation lookup."""
    text = unicodedata.normalize("NFKC", str(raw or "")).strip().lower()
    text = _WHITESPACE_RE.sub(" ", text)
    text = _EDGE_PUNCT_RE.sub("", text).strip()
    return text


def validate_relative_asset_ref(ref: str) -> tuple[str, str]:
    """Validate an asset reference and return ``(scope, clean_rel_path)``.

    ``scope`` is either ``"deck"`` (under ``<deck_dir>/assets/``) or
    ``"shared"`` (under ``<HERON_DATA_ROOT>/assets/quiz/``).

    Strictly rejects:
    - empty strings, null bytes, backslashes, URL schemes, Windows drive letters
    - absolute paths (leading ``/``)
    - path traversal segments (``.`` or ``..``)
    """
    raw = str(ref or "").strip()
    if not raw:
        raise ValueError("Asset reference must not be empty")
    if "\x00" in raw:
        raise ValueError("Asset reference contains null byte")

    # Inline chemical structure descriptors rendered client-side via OpenChemLib.
    # Must be checked BEFORE backslash path validation because SMILES uses `\` for E/Z stereochemistry.
    lower = raw.lower()
    for prefix in ("smiles:", "ocl:", "idcode:"):
        if lower.startswith(prefix):
            chem_val = raw[len(prefix) :].strip()
            if not chem_val:
                raise ValueError(f"Chemical asset reference must not be empty: {raw!r}")
            if any(ord(ch) < 32 for ch in chem_val):
                raise ValueError(f"Chemical asset reference contains control characters: {raw!r}")
            return "chem", f"{prefix}{chem_val}"

    if "\\" in raw:
        raise ValueError(f"Asset reference must use forward slashes only: {raw!r}")
    if "://" in raw:
        raise ValueError(f"External URLs are not allowed as local asset refs: {raw!r}")

    scope = "deck"
    rel = raw
    if raw.startswith("shared:"):
        scope = "shared"
        rel = raw[len("shared:") :]
    elif raw.startswith("shared/"):
        scope = "shared"
        rel = raw[len("shared/") :]
    elif raw.startswith("deck:"):
        scope = "deck"
        rel = raw[len("deck:") :]
        if rel.startswith("assets/"):
            rel = rel[len("assets/") :]
    elif raw.startswith("assets/"):
        scope = "deck"
        rel = raw[len("assets/") :]

    if not rel or rel.startswith("/"):
        raise ValueError(f"Asset reference must be a relative path: {raw!r}")

    posix = PurePosixPath(rel)
    parts = posix.parts
    if not parts:
        raise ValueError(f"Asset reference has no path segments: {raw!r}")
    for seg in parts:
        if seg in ("", ".", "..") or ":" in seg:
            raise ValueError(f"Illegal path segment {seg!r} in asset reference: {raw!r}")

    clean_rel = "/".join(parts)
    return scope, clean_rel


def format_asset_ref(scope: str, rel_path: str) -> str:
    """Format a validated ``(scope, rel_path)`` back into canonical ref form."""
    if scope == "chem":
        return rel_path
    if scope == "shared":
        return f"shared:{rel_path}"
    return f"assets/{rel_path}"


# ---------------------------------------------------------------------------
# DTOs & QuizImportPayload v1
# ---------------------------------------------------------------------------


class ValidationIssue(BaseModel):
    level: Literal["error", "warning"] = "error"
    path: str = ""
    code: str = "VALIDATION_ERROR"
    message: str


class ValidationResult(BaseModel):
    valid: bool
    errors: list[ValidationIssue] = Field(default_factory=list)
    warnings: list[ValidationIssue] = Field(default_factory=list)
    summary: dict[str, Any] = Field(default_factory=dict)


class AliasResolutionResult(BaseModel):
    alias_raw: str
    alias_norm: str
    matched_card_id: str | None = None
    ambiguous: bool = False
    candidates: list[dict[str, Any]] = Field(default_factory=list)


class IngestionResult(BaseModel):
    mode: Literal["draft", "commit"]
    status: str
    deck_id: str = ""
    slug: str = ""
    version: int = 1
    draft_id: str = ""
    audit_id: str = ""
    items_imported: int = 0
    cards_upserted: int = 0
    cards_linked: int = 0
    warnings: list[ValidationIssue] = Field(default_factory=list)


class QuizDeckInput(BaseModel):
    title: str
    slug: str | None = None
    description: str = ""
    question_type: str = "text_recall"
    source_type: str = "json_package"
    source_ref: str = ""
    version: int = 1
    tags: list[str] = Field(default_factory=list)
    meta: dict[str, Any] = Field(default_factory=dict)

    @field_validator("title")
    @classmethod
    def _validate_title(cls, value: str) -> str:
        clean = str(value or "").strip()
        if not clean:
            raise ValueError("Deck title is required")
        return clean

    @field_validator("question_type")
    @classmethod
    def _validate_question_type(cls, value: str) -> str:
        clean = str(value or "").strip()
        if clean not in SUPPORTED_QUESTION_TYPES:
            raise ValueError(
                f"Unsupported question_type {clean!r}; expected one of {SUPPORTED_QUESTION_TYPES}"
            )
        return clean

    @field_validator("version")
    @classmethod
    def _validate_version(cls, value: int) -> int:
        if int(value) < 1:
            raise ValueError("Deck version must be >= 1")
        return int(value)


class QuizItemInput(BaseModel):
    id: str | None = None
    section_title: str = ""
    section_order: int = 0
    item_order: int = 0
    prompt: str
    answer_canonical: str
    aliases: list[str] = Field(default_factory=list)
    payload: dict[str, Any] = Field(default_factory=dict)
    asset_ref: str = ""
    card_id: str = ""
    card_ref: str = ""
    card_type: str = ""
    disambiguation_hint: str = ""

    @field_validator("prompt", "answer_canonical")
    @classmethod
    def _require_non_empty(cls, value: str) -> str:
        clean = str(value or "").strip()
        if not clean:
            raise ValueError("Field must not be empty")
        return clean

    @field_validator("asset_ref")
    @classmethod
    def _validate_optional_asset_ref(cls, value: str) -> str:
        clean = str(value or "").strip()
        if not clean:
            return ""
        scope, rel = validate_relative_asset_ref(clean)
        return format_asset_ref(scope, rel)

    @field_validator("card_type")
    @classmethod
    def _validate_optional_card_type(cls, value: str) -> str:
        clean = str(value or "").strip()
        if clean and clean not in CARD_TYPES:
            raise ValueError(f"Unsupported card_type {clean!r}; expected one of {CARD_TYPES}")
        return clean


class QuizCardAliasInput(BaseModel):
    alias: str
    priority: int = 0

    @field_validator("alias")
    @classmethod
    def _validate_alias(cls, value: str) -> str:
        clean = str(value or "").strip()
        if not clean:
            raise ValueError("Alias must not be empty")
        return clean


class QuizCardInput(BaseModel):
    id: str | None = None
    card_type: str = "generic"
    canonical_name: str
    disambiguation_hint: str = ""
    aliases: list[str | QuizCardAliasInput] = Field(default_factory=list)
    structured: dict[str, Any] = Field(default_factory=dict)
    body_md: str = ""

    @field_validator("canonical_name")
    @classmethod
    def _validate_canonical_name(cls, value: str) -> str:
        clean = str(value or "").strip()
        if not clean:
            raise ValueError("Card canonical_name is required")
        return clean

    @field_validator("card_type")
    @classmethod
    def _validate_card_type(cls, value: str) -> str:
        clean = str(value or "").strip() or "generic"
        if clean not in CARD_TYPES:
            raise ValueError(f"Unsupported card_type {clean!r}; expected one of {CARD_TYPES}")
        return clean

    def normalized_aliases(self) -> list[tuple[str, str, int]]:
        """Return deduplicated ``(alias_raw, alias_norm, priority)`` tuples including canonical_name."""
        merged: dict[str, tuple[str, str, int]] = {}
        canon_norm = normalize_alias(self.canonical_name)
        if canon_norm:
            merged[canon_norm] = (self.canonical_name, canon_norm, 100)
        for entry in self.aliases:
            if isinstance(entry, QuizCardAliasInput):
                raw, prio = entry.alias, int(entry.priority)
            else:
                raw, prio = str(entry or "").strip(), 0
            norm = normalize_alias(raw)
            if not norm:
                continue
            existing = merged.get(norm)
            if existing is None or prio > existing[2]:
                merged[norm] = (raw, norm, prio)
        return list(merged.values())


class QuizAssetInput(BaseModel):
    ref: str
    scope: Literal["deck", "shared"] | None = None
    content_base64: str | None = None
    content_text: str | None = None
    mime_type: str = ""

    @model_validator(mode="after")
    def _validate_asset(self) -> "QuizAssetInput":
        inferred_scope, rel = validate_relative_asset_ref(self.ref)
        final_scope = self.scope or inferred_scope
        self.scope = final_scope  # type: ignore[assignment]
        self.ref = format_asset_ref(final_scope, rel)
        if self.content_base64 is not None and self.content_text is not None:
            raise ValueError("Provide at most one of content_base64 or content_text")
        return self


class QuizImportPayload(BaseModel):
    schema_version: Literal[1] = SCHEMA_VERSION
    deck: QuizDeckInput
    items: list[QuizItemInput] = Field(min_length=1)
    cards: list[QuizCardInput] = Field(default_factory=list)
    assets: list[QuizAssetInput] = Field(default_factory=list)
    source_meta: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Domain Exceptions
# ---------------------------------------------------------------------------


class QuizError(Exception):
    """Base domain error for Memory Quiz."""

    def __init__(self, message: str, *, code: str = "QUIZ_ERROR", details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.details = details or {}


class QuizValidationError(QuizError):
    """Raised when a payload or card fails schema/structural validation."""

    def __init__(self, message: str, *, issues: list[ValidationIssue] | None = None) -> None:
        self.issues = list(issues or [])
        super().__init__(
            message,
            code="VALIDATION_ERROR",
            details={"issues": [i.model_dump() for i in self.issues]},
        )


class QuizIntegrityError(QuizError):
    """Raised when asset or card references fail integrity or security checks."""

    def __init__(self, message: str, *, issues: list[ValidationIssue] | None = None) -> None:
        self.issues = list(issues or [])
        super().__init__(
            message,
            code="INTEGRITY_ERROR",
            details={"issues": [i.model_dump() for i in self.issues]},
        )


class QuizConflictError(QuizError):
    """Raised when a deck commit conflicts with an existing deck under policy='reject'."""

    def __init__(
        self,
        message: str,
        *,
        existing_deck_id: str = "",
        slug: str = "",
        conflict_policy: str = "reject",
        existing_title: str = "",
    ) -> None:
        self.existing_deck_id = existing_deck_id
        self.slug = slug
        self.conflict_policy = conflict_policy
        super().__init__(
            message,
            code="DECK_CONFLICT",
            details={
                "existing_deck_id": existing_deck_id,
                "slug": slug,
                "conflict_policy": conflict_policy,
                "existing_title": existing_title,
            },
        )


class QuizNotFoundError(QuizError):
    """Raised when a requested deck, draft, or card does not exist."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="NOT_FOUND")


# ---------------------------------------------------------------------------
# QuestionTypePlugin Item Validation Seam (extended in M3-3)
# ---------------------------------------------------------------------------

ItemPayloadValidator = Callable[[QuizItemInput, int], list[ValidationIssue]]
_ITEM_VALIDATORS: dict[str, ItemPayloadValidator] = {}


def register_item_payload_validator(question_type: str, validator: ItemPayloadValidator) -> None:
    """Register or override a question-type item payload validator (M3-3 plugin hook)."""
    _ITEM_VALIDATORS[question_type] = validator


def validate_answer_dimensions(
    payload: dict[str, Any] | None, index: int = 0
) -> list[ValidationIssue]:
    """Validate optional ``payload.answer_dimensions`` multi-dimension answer contract.

    Expected shape::

        {
            "<dim_key>": {
                "label": "Display Label",   # optional str
                "answer": "Canonical",      # required non-empty str
                "aliases": ["Alt 1", ...]   # optional list[str]
            }
        }
    """
    issues: list[ValidationIssue] = []
    if not isinstance(payload, dict):
        return issues
    raw_dims = payload.get("answer_dimensions")
    if raw_dims is None:
        return issues
    if not isinstance(raw_dims, dict):
        issues.append(
            ValidationIssue(
                level="error",
                path=f"items[{index}].payload.answer_dimensions",
                code="INVALID_FIELD_TYPE",
                message="payload.answer_dimensions must be an object mapping dimension keys to specs",
            )
        )
        return issues

    for dim_key, spec in raw_dims.items():
        if not isinstance(dim_key, str) or not dim_key.strip():
            issues.append(
                ValidationIssue(
                    level="error",
                    path=f"items[{index}].payload.answer_dimensions",
                    code="INVALID_DIMENSION_KEY",
                    message="answer_dimensions keys must be non-empty strings",
                )
            )
            continue
        dim_path = f"items[{index}].payload.answer_dimensions.{dim_key}"
        if not isinstance(spec, dict):
            issues.append(
                ValidationIssue(
                    level="error",
                    path=dim_path,
                    code="INVALID_FIELD_TYPE",
                    message=f"answer_dimensions.{dim_key} must be an object",
                )
            )
            continue
        ans = spec.get("answer")
        if not isinstance(ans, str) or not ans.strip():
            issues.append(
                ValidationIssue(
                    level="error",
                    path=f"{dim_path}.answer",
                    code="INVALID_FIELD_TYPE",
                    message=f"answer_dimensions.{dim_key}.answer must be a non-empty string",
                )
            )
        label = spec.get("label")
        if label is not None and not isinstance(label, str):
            issues.append(
                ValidationIssue(
                    level="error",
                    path=f"{dim_path}.label",
                    code="INVALID_FIELD_TYPE",
                    message=f"answer_dimensions.{dim_key}.label must be a string",
                )
            )
        aliases = spec.get("aliases")
        if aliases is not None:
            if not isinstance(aliases, list) or not all(isinstance(a, str) for a in aliases):
                issues.append(
                    ValidationIssue(
                        level="error",
                        path=f"{dim_path}.aliases",
                        code="INVALID_FIELD_TYPE",
                        message=f"answer_dimensions.{dim_key}.aliases must be a list of strings",
                    )
                )
    return issues


def extract_deck_dimensions(
    deck_meta: dict[str, Any] | None,
    items: list[dict[str, Any]],
) -> list[dict[str, str]]:
    """Derive ordered ``[{"key": ..., "label": ...}]`` dimension list for a deck.

    Ordering prefers ``deck.meta.dimensions`` when present, then appends any
    additional dimension keys discovered across item payloads in order of first
    appearance.
    """
    discovered: dict[str, str] = {}
    for item in items:
        payload = item.get("payload") if isinstance(item, dict) else None
        if not isinstance(payload, dict):
            continue
        dims = payload.get("answer_dimensions")
        if not isinstance(dims, dict):
            continue
        for raw_key, spec in dims.items():
            key = str(raw_key or "").strip()
            if not key or not isinstance(spec, dict):
                continue
            if not str(spec.get("answer") or "").strip():
                continue
            label = str(spec.get("label") or "").strip() or key
            if key not in discovered:
                discovered[key] = label

    ordered: list[dict[str, str]] = []
    seen: set[str] = set()

    meta_dims = (
        deck_meta.get("dimensions")
        if isinstance(deck_meta, dict)
        else None
    )
    if isinstance(meta_dims, list):
        for entry in meta_dims:
            if isinstance(entry, dict):
                key = str(entry.get("key") or "").strip()
                if not key or key in seen:
                    continue
                label = (
                    str(entry.get("label") or "").strip()
                    or discovered.get(key)
                    or key
                )
                seen.add(key)
                ordered.append({"key": key, "label": label})
            elif isinstance(entry, str):
                key = entry.strip()
                if not key or key in seen:
                    continue
                seen.add(key)
                ordered.append({"key": key, "label": discovered.get(key) or key})

    for key, label in discovered.items():
        if key not in seen:
            seen.add(key)
            ordered.append({"key": key, "label": label})

    return ordered


def _default_validate_text_recall(item: QuizItemInput, index: int) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    case_sensitive = item.payload.get("case_sensitive")
    if case_sensitive is not None and not isinstance(case_sensitive, bool):
        issues.append(
            ValidationIssue(
                level="error",
                path=f"items[{index}].payload.case_sensitive",
                code="INVALID_FIELD_TYPE",
                message="payload.case_sensitive must be a boolean",
            )
        )
    issues.extend(validate_answer_dimensions(item.payload, index))
    return issues


def _default_validate_svg_map_click(item: QuizItemInput, index: int) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    region_id = item.payload.get("region_id")
    region_ids = item.payload.get("region_ids")
    has_single = isinstance(region_id, str) and bool(region_id.strip())
    has_multi = (
        isinstance(region_ids, list)
        and len(region_ids) > 0
        and all(isinstance(r, str) and bool(r.strip()) for r in region_ids)
    )
    if not (has_single or has_multi):
        issues.append(
            ValidationIssue(
                level="error",
                path=f"items[{index}].payload",
                code="MISSING_SVG_REGION",
                message="svg_map_click item payload must provide non-empty 'region_id' or 'region_ids'",
            )
        )
    return issues


register_item_payload_validator("text_recall", _default_validate_text_recall)
register_item_payload_validator("svg_map_click", _default_validate_svg_map_click)


def validate_item_payload_for_type(
    question_type: str, item: QuizItemInput, index: int = 0
) -> list[ValidationIssue]:
    """Validate an item's type-specific payload via the registered plugin hook."""
    validator = _ITEM_VALIDATORS.get(question_type)
    if validator is None:
        return [
            ValidationIssue(
                level="error",
                path=f"items[{index}]",
                code="UNSUPPORTED_QUESTION_TYPE",
                message=f"No validator registered for question_type={question_type!r}",
            )
        ]
    return validator(item, index)
