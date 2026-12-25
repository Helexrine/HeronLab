"""Papers whose PDFs the user has already: cut as the website's would be, without asking the website."""
from __future__ import annotations

import shutil
from pathlib import Path

from ..payload import QuestionSetPayload
from .base import Entry, QuestionImporter, Report, SourceError
from .pdf_importer import PdfPairImporter


class LocalPdfImporter(QuestionImporter):
    source_type = "pdf"

    def __init__(self, layout: PdfPairImporter, paper: Path, scheme: Path | None) -> None:
        self.collections = layout.collections
        self._layout, self._paper, self._scheme = layout, paper, scheme

    def list_entries(self, collection_id: str) -> list[Entry]:
        return []

    def fetch(self, entry: Entry, folder: Path, report: Report) -> None:
        report("复制文件", 0.05)
        shutil.copyfile(self._paper, folder / "paper.pdf")
        if self._scheme:
            shutil.copyfile(self._scheme, folder / "ms.pdf")
        else:
            (folder / "ms.pdf").unlink(missing_ok=True)

    def produce(self, collection_id: str, entry: Entry, folder: Path) -> QuestionSetPayload:
        try:
            payload = self._layout.produce(collection_id, entry, folder)
            if not payload.questions:
                raise SourceError("没有切出任何题目，请确认 PDF 是这门课的原版试卷，不是扫描件")
        except Exception:
            # A later download of the same paper would take these files for its own.
            shutil.rmtree(folder, ignore_errors=True)
            raise
        return payload
