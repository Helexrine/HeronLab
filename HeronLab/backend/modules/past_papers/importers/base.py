"""What a source of papers has to provide.

An importer only turns its own material into a ``QuestionSetPayload``. Checking, storing, transcribing
and searching are the same for all of them. To add one, write the class and list it in ``__init__.py``.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Callable, TypedDict

from ..payload import Collection, QuestionSetPayload

Report = Callable[..., None]


class SourceError(Exception):
    """The list or a file could not be read; the message is shown to the user."""


class SourceUnavailable(SourceError):
    """The website refuses or cannot be reached, so asking for the next paper would be pointless."""


class Entry(TypedDict):
    """One paper the website offers. Kept in ``catalog-<collection>.json``."""

    series: str
    paper_code: str
    paper_name: str
    qp_url: str
    ms_url: str


class QuestionImporter(ABC):
    source_type: str
    collections: tuple[Collection, ...]
    """The subjects it can import; their ids are unique over all importers."""

    @abstractmethod
    def list_entries(self, collection_id: str) -> list[Entry]:
        """Ask the website which papers it has, newest first."""

    @abstractmethod
    def fetch(self, entry: Entry, folder: Path, report: Report) -> None:
        """Download the files of one paper; what is on disk already is not requested again."""

    @abstractmethod
    def produce(self, collection_id: str, entry: Entry, folder: Path) -> QuestionSetPayload:
        """Cut the downloaded files into questions, with their images in the same folder."""

    def paper_name(self, paper: dict[str, Any]) -> str:
        """How a stored paper is called, without its sitting."""
        return paper["paper_code"]
