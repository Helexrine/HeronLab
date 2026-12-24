"""The sources papers can be imported from."""
from __future__ import annotations

from ..payload import Collection
from .base import QuestionImporter
from .edexcel import EdexcelImporter
from .ocr import OcrImporter

IMPORTERS: tuple[QuestionImporter, ...] = (EdexcelImporter(), OcrImporter())


def collections() -> list[Collection]:
    return [collection for importer in IMPORTERS for collection in importer.collections]


def find(collection_id: str) -> QuestionImporter | None:
    """The importer of a collection; none for collections that were pushed."""
    return next((i for i in IMPORTERS if any(c.id == collection_id for c in i.collections)), None)
