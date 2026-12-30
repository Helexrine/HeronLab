"""QuestionTypePlugin abstraction and registry for Memory Quiz.

Consumer-core plugins strictly validate item payloads, normalize answers,
and evaluate user responses without importing any producer/importer code.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Literal

from pydantic import BaseModel

from ..schema import (
    QuizItemInput,
    ValidationIssue,
    register_item_payload_validator,
)


class AnswerCheckResult(BaseModel):
    correct: bool
    matched_answer: str = ""
    normalized_input: str = ""
    expected_canonical: str = ""
    match_type: Literal["exact", "alias", "fuzzy", "ambiguous", "none"] = "none"
    similarity: float = 0.0
    feedback: str = ""


class QuestionTypePlugin(ABC):
    """Abstract base class for Memory Quiz question type plugins."""

    question_type: str = ""
    supported_quiz_modes: tuple[str, ...] = ("sequential",)
    default_quiz_mode: str = "sequential"
    anki_mode: str = "flashcard"

    @abstractmethod
    def validate_item_payload(
        self, item: QuizItemInput, index: int = 0
    ) -> list[ValidationIssue]:
        """Validate question-type-specific fields on ``item.payload``."""

    @abstractmethod
    def normalize_answer(
        self, raw: str, *, payload: dict[str, Any] | None = None
    ) -> str:
        """Normalize raw user input or candidate answer text."""

    @abstractmethod
    def check_answer(
        self,
        user_input: str,
        *,
        answer_canonical: str,
        aliases: list[str] | None = None,
        payload: dict[str, Any] | None = None,
    ) -> AnswerCheckResult:
        """Evaluate ``user_input`` against canonical answer and aliases."""

    def descriptor(self) -> dict[str, Any]:
        return {
            "question_type": self.question_type,
            "supported_quiz_modes": list(self.supported_quiz_modes),
            "default_quiz_mode": self.default_quiz_mode,
            "anki_mode": self.anki_mode,
        }


_PLUGIN_REGISTRY: dict[str, QuestionTypePlugin] = {}


def register_question_type_plugin(plugin: QuestionTypePlugin) -> None:
    """Register a QuestionTypePlugin and hook its validator into ``schema.py``."""
    qtype = str(plugin.question_type or "").strip()
    if not qtype:
        raise ValueError("QuestionTypePlugin.question_type must not be empty")
    _PLUGIN_REGISTRY[qtype] = plugin
    register_item_payload_validator(qtype, plugin.validate_item_payload)


def get_question_type_plugin(question_type: str) -> QuestionTypePlugin:
    """Retrieve a registered plugin by ``question_type`` or raise KeyError."""
    qtype = str(question_type or "").strip()
    plugin = _PLUGIN_REGISTRY.get(qtype)
    if plugin is None:
        raise KeyError(f"No QuestionTypePlugin registered for question_type={qtype!r}")
    return plugin


def list_question_type_plugins() -> list[dict[str, Any]]:
    """Return descriptors for all registered question type plugins."""
    return [plugin.descriptor() for plugin in _PLUGIN_REGISTRY.values()]
