"""The business modules shipped with this build, in display order."""
from __future__ import annotations

from backend.modules.quiz.manifest import MANIFEST as QUIZ
from backend.modules.syllabus.manifest import MANIFEST as SYLLABUS
from backend.modules.textbook.manifest import MANIFEST as TEXTBOOK

BUILTIN_MANIFESTS = (TEXTBOOK, SYLLABUS, QUIZ)
