"""Built-in ``text_recall`` QuestionTypePlugin implementation."""
from __future__ import annotations

import re
import unicodedata
from typing import Any

from ..schema import QuizItemInput, ValidationIssue, validate_answer_dimensions
from .base import AnswerCheckResult, QuestionTypePlugin

_WHITESPACE_RE = re.compile(r"\s+")
_EDGE_PUNCT_RE = re.compile(
    r"^[\s\.,;:!?\u3002\uff0c\uff1b\uff1a\uff01\uff1f'\"`\u2018\u2019\u201c\u201d\(\)\[\]\{\}\u3010\u3011]+|"
    r"[\s\.,;:!?\u3002\uff0c\uff1b\uff1a\uff01\uff1f'\"`\u2018\u2019\u201c\u201d\(\)\[\]\{\}\u3010\u3011]+$"
)


def _strip_diacritics(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def _damerau_levenshtein(a: str, b: str) -> int:
    """Compute optimal string alignment (restricted Damerau-Levenshtein) distance."""
    la, lb = len(a), len(b)
    if a == b:
        return 0
    if la == 0:
        return lb
    if lb == 0:
        return la
    prev2: list[int] = []
    prev1 = list(range(lb + 1))
    for i in range(1, la + 1):
        curr = [i] + [0] * lb
        ai = a[i - 1]
        for j in range(1, lb + 1):
            cost = 0 if ai == b[j - 1] else 1
            best = min(
                prev1[j] + 1,       # deletion
                curr[j - 1] + 1,    # insertion
                prev1[j - 1] + cost,  # substitution
            )
            if (
                i > 1
                and j > 1
                and ai == b[j - 2]
                and a[i - 2] == b[j - 1]
            ):
                best = min(best, prev2[j - 2] + 1)  # transposition
            curr[j] = best
        prev2 = prev1
        prev1 = curr
    return prev1[lb]


class TextRecallPlugin(QuestionTypePlugin):
    """Lenient text recall plugin for vocabulary, definitions, and short Q&A."""

    question_type = "text_recall"
    supported_quiz_modes = ("sequential", "shuffle")
    default_quiz_mode = "sequential"
    anki_mode = "flashcard"

    def validate_item_payload(
        self, item: QuizItemInput, index: int = 0
    ) -> list[ValidationIssue]:
        issues: list[ValidationIssue] = []
        payload = item.payload or {}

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

        for str_key in ("hint", "explanation", "prompt_sub"):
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

        issues.extend(validate_answer_dimensions(payload, index))

        return issues

    def normalize_answer(
        self, raw: str, *, payload: dict[str, Any] | None = None
    ) -> str:
        opts = payload or {}
        case_sensitive = bool(opts.get("case_sensitive", False))
        text = unicodedata.normalize("NFKC", str(raw or "")).strip()
        text = _WHITESPACE_RE.sub(" ", text)
        text = _EDGE_PUNCT_RE.sub("", text).strip()
        if not case_sensitive:
            text = _strip_diacritics(text).lower()
        return text

    def accepted_answers(
        self,
        *,
        answer_canonical: str,
        aliases: list[str] | None = None,
        payload: dict[str, Any] | None = None,
        dimension_key: str | None = None,
    ) -> tuple[str, list[str]]:
        """Return the canonical answer and aliases that count for a dimension."""
        dim_key = str(dimension_key or "").strip()
        dims = (payload or {}).get("answer_dimensions")
        if dim_key and isinstance(dims, dict):
            dim_spec = dims.get(dim_key)
            if isinstance(dim_spec, dict):
                dim_answer = str(dim_spec.get("answer") or "").strip()
                if dim_answer:
                    raw = dim_spec.get("aliases")
                    return dim_answer, [str(a) for a in raw] if isinstance(raw, list) else []
        return answer_canonical, list(aliases or [])

    def check_answer(
        self,
        user_input: str,
        *,
        answer_canonical: str,
        aliases: list[str] | None = None,
        payload: dict[str, Any] | None = None,
        dimension_key: str | None = None,
        allow_fuzzy: bool = True,
    ) -> AnswerCheckResult:
        opts = payload or {}
        effective_canonical, effective_aliases = self.accepted_answers(
            answer_canonical=answer_canonical,
            aliases=aliases,
            payload=opts,
            dimension_key=dimension_key,
        )

        case_sensitive = bool(opts.get("case_sensitive", False))
        norm_input = self.normalize_answer(user_input, payload=opts)
        norm_canonical = self.normalize_answer(effective_canonical, payload=opts)

        if not norm_input:
            return AnswerCheckResult(
                correct=False,
                matched_answer="",
                normalized_input="",
                expected_canonical=effective_canonical,
                match_type="none",
                similarity=0.0,
                feedback="",
            )

        if norm_input == norm_canonical:
            return AnswerCheckResult(
                correct=True,
                matched_answer=effective_canonical,
                normalized_input=norm_input,
                expected_canonical=effective_canonical,
                match_type="exact",
                similarity=1.0,
                feedback="",
            )

        alias_list = [str(a).strip() for a in (effective_aliases or []) if str(a).strip()]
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
                    expected_canonical=effective_canonical,
                    match_type="alias",
                    similarity=1.0,
                    feedback="",
                )
            norm_aliases.append((alias, norm_a))

        # Lenient spelling tolerance (disabled when allow_fuzzy=False, case_sensitive=True,
        # tolerance=0, or short target answer length <= 3 to prevent false positives like "A" vs "G")
        if not allow_fuzzy:
            max_dist = 0
        else:
            raw_tol = opts.get("fuzzy_tolerance")
            if raw_tol is None:
                max_dist = 0 if case_sensitive else 1
            else:
                max_dist = max(0, min(3, int(raw_tol)))

        if len(norm_canonical) <= 3:
            max_dist = 0

        candidates: list[tuple[str, str]] = [(effective_canonical, norm_canonical), *norm_aliases]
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
            # Never allow fuzzy match for short targets (<= 3 chars); require >= 5 chars
            if max_dist > 0 and len(norm_target) > 3 and len(norm_target) >= 5 and dist <= max_dist:
                if best_match is None or dist < best_match[1]:
                    best_match = (raw_target, dist, sim)

        if best_match is not None:
            matched_raw, _, sim = best_match
            return AnswerCheckResult(
                correct=True,
                matched_answer=matched_raw,
                normalized_input=norm_input,
                expected_canonical=effective_canonical,
                match_type="fuzzy",
                similarity=round(sim, 4),
                feedback=f"Accepted with minor typo (canonical: {effective_canonical})",
            )

        return AnswerCheckResult(
            correct=False,
            matched_answer="",
            normalized_input=norm_input,
            expected_canonical=effective_canonical,
            match_type="none",
            similarity=round(best_similarity, 4),
            feedback="",
        )
