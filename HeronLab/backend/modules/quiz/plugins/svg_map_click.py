"""Built-in ``svg_map_click`` QuestionTypePlugin implementation.

Supports two Quiz modes (``type_to_fill`` and ``click_to_locate``) and Anki
``region_recall`` mode without importing any producer/importer code.
"""
from __future__ import annotations

import unicodedata
from typing import Any

from ..schema import QuizItemInput, ValidationIssue, validate_relative_asset_ref
from .base import AnswerCheckResult, QuestionTypePlugin
from .text_recall import (
    _EDGE_PUNCT_RE,
    _WHITESPACE_RE,
    _damerau_levenshtein,
    _strip_diacritics,
)

REGION_PREFIX = "region:"


def extract_item_region_ids(payload: dict[str, Any] | None) -> list[str]:
    """Return deduplicated non-empty region IDs from an item payload."""
    if not isinstance(payload, dict):
        return []
    seen: set[str] = set()
    regions: list[str] = []

    def _add(raw: Any) -> None:
        if not isinstance(raw, str):
            return
        clean = raw.strip()
        if not clean:
            return
        key = clean.lower()
        if key not in seen:
            seen.add(key)
            regions.append(clean)

    _add(payload.get("region_id"))
    raw_multi = payload.get("region_ids")
    if isinstance(raw_multi, list):
        for entry in raw_multi:
            _add(entry)
    return regions


def _is_region_input(raw: str) -> bool:
    return str(raw or "").strip().lower().startswith(REGION_PREFIX)


def _strip_region_prefix(raw: str) -> str:
    return str(raw or "").strip()[len(REGION_PREFIX) :].strip()


class SvgMapClickPlugin(QuestionTypePlugin):
    """Question type plugin for interactive SVG map recall and click-to-locate."""

    question_type = "svg_map_click"
    supported_quiz_modes = ("type_to_fill", "click_to_locate")
    default_quiz_mode = "type_to_fill"
    anki_mode = "region_recall"

    def validate_item_payload(
        self, item: QuizItemInput, index: int = 0
    ) -> list[ValidationIssue]:
        issues: list[ValidationIssue] = []
        payload = item.payload or {}

        region_id = payload.get("region_id")
        region_ids = payload.get("region_ids")

        if region_id is not None and not isinstance(region_id, str):
            issues.append(
                ValidationIssue(
                    level="error",
                    path=f"items[{index}].payload.region_id",
                    code="INVALID_FIELD_TYPE",
                    message="payload.region_id must be a string",
                )
            )

        if region_ids is not None:
            if not isinstance(region_ids, list) or not all(
                isinstance(r, str) and bool(r.strip()) for r in region_ids
            ):
                issues.append(
                    ValidationIssue(
                        level="error",
                        path=f"items[{index}].payload.region_ids",
                        code="INVALID_FIELD_TYPE",
                        message="payload.region_ids must be a list of non-empty strings",
                    )
                )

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

        map_asset_ref = payload.get("map_asset_ref")
        if map_asset_ref is not None:
            if not isinstance(map_asset_ref, str) or not map_asset_ref.strip():
                issues.append(
                    ValidationIssue(
                        level="error",
                        path=f"items[{index}].payload.map_asset_ref",
                        code="INVALID_ASSET_REF",
                        message="payload.map_asset_ref must be a non-empty relative asset reference",
                    )
                )
            else:
                try:
                    validate_relative_asset_ref(map_asset_ref)
                except ValueError as exc:
                    issues.append(
                        ValidationIssue(
                            level="error",
                            path=f"items[{index}].payload.map_asset_ref",
                            code="INVALID_ASSET_REF",
                            message=str(exc),
                        )
                    )

        case_sensitive = payload.get("case_sensitive")
        if case_sensitive is not None and not isinstance(case_sensitive, bool):
            issues.append(
                ValidationIssue(
                    level="error",
                    path=f"items[{index}].payload.case_sensitive",
                    code="INVALID_FIELD_TYPE",
                    message="payload.case_sensitive must be a boolean",
                )
            )

        fuzzy_tolerance = payload.get("fuzzy_tolerance")
        if fuzzy_tolerance is not None:
            if isinstance(fuzzy_tolerance, bool) or not isinstance(fuzzy_tolerance, int):
                issues.append(
                    ValidationIssue(
                        level="error",
                        path=f"items[{index}].payload.fuzzy_tolerance",
                        code="INVALID_FIELD_TYPE",
                        message="payload.fuzzy_tolerance must be an integer between 0 and 3",
                    )
                )
            elif fuzzy_tolerance < 0 or fuzzy_tolerance > 3:
                issues.append(
                    ValidationIssue(
                        level="error",
                        path=f"items[{index}].payload.fuzzy_tolerance",
                        code="OUT_OF_RANGE",
                        message="payload.fuzzy_tolerance must be between 0 and 3",
                    )
                )

        for str_key in ("hint", "explanation"):
            val = payload.get(str_key)
            if val is not None and not isinstance(val, str):
                issues.append(
                    ValidationIssue(
                        level="error",
                        path=f"items[{index}].payload.{str_key}",
                        code="INVALID_FIELD_TYPE",
                        message=f"payload.{str_key} must be a string",
                    )
                )

        return issues

    def normalize_answer(
        self, raw: str, *, payload: dict[str, Any] | None = None
    ) -> str:
        if _is_region_input(raw):
            return _strip_region_prefix(raw).lower()
        opts = payload or {}
        case_sensitive = bool(opts.get("case_sensitive", False))
        text = unicodedata.normalize("NFKC", str(raw or "")).strip()
        text = _WHITESPACE_RE.sub(" ", text)
        text = _EDGE_PUNCT_RE.sub("", text).strip()
        if not case_sensitive:
            text = _strip_diacritics(text).lower()
        return text

    def check_answer(
        self,
        user_input: str,
        *,
        answer_canonical: str,
        aliases: list[str] | None = None,
        payload: dict[str, Any] | None = None,
    ) -> AnswerCheckResult:
        opts = payload or {}

        # Click-to-locate mode: compare stripped region ID case-insensitively
        if _is_region_input(user_input):
            clicked_norm = _strip_region_prefix(user_input).lower()
            target_regions = extract_item_region_ids(opts)
            if clicked_norm:
                for target in target_regions:
                    if target.lower() == clicked_norm:
                        return AnswerCheckResult(
                            correct=True,
                            matched_answer=target,
                            normalized_input=clicked_norm,
                            expected_canonical=answer_canonical,
                            match_type="exact",
                            similarity=1.0,
                            feedback="",
                        )
            return AnswerCheckResult(
                correct=False,
                matched_answer="",
                normalized_input=clicked_norm,
                expected_canonical=answer_canonical,
                match_type="none",
                similarity=0.0,
                feedback="",
            )

        # Text recall mode (type_to_fill / region_recall)
        case_sensitive = bool(opts.get("case_sensitive", False))
        norm_input = self.normalize_answer(user_input, payload=opts)
        norm_canonical = self.normalize_answer(answer_canonical, payload=opts)

        if not norm_input:
            return AnswerCheckResult(
                correct=False,
                matched_answer="",
                normalized_input="",
                expected_canonical=answer_canonical,
                match_type="none",
                similarity=0.0,
                feedback="",
            )

        if norm_input == norm_canonical:
            return AnswerCheckResult(
                correct=True,
                matched_answer=answer_canonical,
                normalized_input=norm_input,
                expected_canonical=answer_canonical,
                match_type="exact",
                similarity=1.0,
                feedback="",
            )

        alias_list = [str(a).strip() for a in (aliases or []) if str(a).strip()]
        norm_aliases: list[tuple[str, str]] = []
        for alias in alias_list:
            norm_a = self.normalize_answer(alias, payload=opts)
            if not norm_a:
                continue
            if norm_input == norm_a:
                return AnswerCheckResult(
                    correct=True,
                    matched_answer=alias,
                    normalized_input=norm_input,
                    expected_canonical=answer_canonical,
                    match_type="alias",
                    similarity=1.0,
                    feedback="",
                )
            norm_aliases.append((alias, norm_a))

        raw_tol = opts.get("fuzzy_tolerance")
        if raw_tol is None:
            max_dist = 0 if case_sensitive else 1
        else:
            max_dist = max(0, min(3, int(raw_tol)))

        candidates: list[tuple[str, str]] = [(answer_canonical, norm_canonical), *norm_aliases]
        best_similarity = 0.0
        best_match: tuple[str, int, float] | None = None

        for raw_target, norm_target in candidates:
            if not norm_target:
                continue
            dist = _damerau_levenshtein(norm_input, norm_target)
            max_len = max(len(norm_input), len(norm_target))
            sim = max(0.0, 1.0 - (dist / max_len)) if max_len > 0 else 0.0
            if sim > best_similarity:
                best_similarity = sim
            if max_dist > 0 and len(norm_target) >= 5 and dist <= max_dist:
                if best_match is None or dist < best_match[1]:
                    best_match = (raw_target, dist, sim)

        if best_match is not None:
            matched_raw, _, sim = best_match
            return AnswerCheckResult(
                correct=True,
                matched_answer=matched_raw,
                normalized_input=norm_input,
                expected_canonical=answer_canonical,
                match_type="fuzzy",
                similarity=round(sim, 4),
                feedback=f"Accepted with minor typo (canonical: {answer_canonical})",
            )

        return AnswerCheckResult(
            correct=False,
            matched_answer="",
            normalized_input=norm_input,
            expected_canonical=answer_canonical,
            match_type="none",
            similarity=round(best_similarity, 4),
            feedback="",
        )


def match_free_type_input(
    plugin: SvgMapClickPlugin,
    user_input: str,
    items: list[dict[str, Any]],
    answered_item_ids: set[str] | None = None,
) -> dict[str, Any] | None:
    """Match free-typed input against unanswered items for ``type_to_fill`` mode.

    Prefers exact matches over alias matches over fuzzy matches, preserving
    item order within each tier.
    """
    raw = str(user_input or "").strip()
    if not raw or _is_region_input(raw):
        return None

    answered = answered_item_ids or set()
    tier_priority = {"exact": 0, "alias": 1, "fuzzy": 2}
    best: tuple[int, int, dict[str, Any]] | None = None

    for idx, item in enumerate(items):
        item_id = str(item.get("id") or "")
        if item_id in answered:
            continue
        payload = item.get("payload") if isinstance(item.get("payload"), dict) else {}
        aliases = item.get("aliases") if isinstance(item.get("aliases"), list) else []
        res = plugin.check_answer(
            raw,
            answer_canonical=str(item.get("answer_canonical") or ""),
            aliases=[str(a) for a in aliases],
            payload=payload,
        )
        if not res.correct:
            continue
        rank = tier_priority.get(res.match_type, 99)
        candidate = {
            "matched": True,
            "item_id": item_id,
            "answer_canonical": str(item.get("answer_canonical") or ""),
            "region_ids": extract_item_region_ids(payload),
            "card_id": str(item.get("card_id") or ""),
            "match_type": res.match_type,
            "similarity": res.similarity,
        }
        if rank == 0:
            return candidate
        if best is None or rank < best[0]:
            best = (rank, idx, candidate)

    return best[2] if best is not None else None
