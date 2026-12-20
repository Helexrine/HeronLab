"""Base abstraction for Memory Quiz producer/importer plugins.

Importers depend strictly one-way on ``QuizImportPayload`` in ``schema.py`` and
are NEVER imported by consumer-core modules (ingestion, plugins, scheduler, cards).
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from ..schema import QuizImportPayload


class QuizImporterPlugin(ABC):
    """Abstract base class for pluggable Quiz producers."""

    source_type: str = ""
    display_name: str = ""

    @abstractmethod
    def produce(self, source: Any, **options: Any) -> QuizImportPayload:
        """Convert an external or local source into a validated ``QuizImportPayload`` v1."""
