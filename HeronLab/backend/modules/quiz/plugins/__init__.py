"""Built-in QuestionTypePlugin registrations for Memory Quiz."""
from __future__ import annotations

from .base import (
    AnswerCheckResult,
    QuestionTypePlugin,
    get_question_type_plugin,
    list_question_type_plugins,
    register_question_type_plugin,
)
from .text_recall import TextRecallPlugin

# Register built-in M3-3 plugins on import.
register_question_type_plugin(TextRecallPlugin())

__all__ = [
    "AnswerCheckResult",
    "QuestionTypePlugin",
    "TextRecallPlugin",
    "get_question_type_plugin",
    "list_question_type_plugins",
    "register_question_type_plugin",
]
