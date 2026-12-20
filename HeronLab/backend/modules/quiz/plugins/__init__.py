"""Built-in QuestionTypePlugin registrations for Memory Quiz."""
from __future__ import annotations

from .base import (
    AnswerCheckResult,
    QuestionTypePlugin,
    get_question_type_plugin,
    list_question_type_plugins,
    register_question_type_plugin,
)
from .svg_map_click import SvgMapClickPlugin
from .text_recall import TextRecallPlugin

# Register built-in M3-3/M3-4 plugins on import.
register_question_type_plugin(TextRecallPlugin())
register_question_type_plugin(SvgMapClickPlugin())

__all__ = [
    "AnswerCheckResult",
    "QuestionTypePlugin",
    "SvgMapClickPlugin",
    "TextRecallPlugin",
    "get_question_type_plugin",
    "list_question_type_plugins",
    "register_question_type_plugin",
]
