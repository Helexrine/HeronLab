"""What importers share whose papers are two PDFs, a question paper and a mark scheme."""
from __future__ import annotations

from pathlib import Path
from typing import Callable

from ..payload import Answer, Part, Question, QuestionSet, QuestionSetPayload
from .base import Entry, QuestionImporter, Report
from .layout import MarkScheme, QuestionPaper
from .web import WebClient


class PdfPairImporter(QuestionImporter):
    client: WebClient
    split_paper: Callable[[Path, Path], QuestionPaper]
    """(PDF, folder for the images) of the question paper."""
    split_scheme: Callable[[Path, Path, int], MarkScheme]
    """The same for the mark scheme, with the number of questions to look for."""

    def fetch(self, entry: Entry, folder: Path, report: Report) -> None:
        report("下载试卷", 0.05)
        self.client.fetch(entry["qp_url"], folder / "paper.pdf")
        if entry.get("ms_url"):
            report("下载评分标准", 0.3)
            self.client.fetch(entry["ms_url"], folder / "ms.pdf")

    def produce(self, collection_id: str, entry: Entry, folder: Path) -> QuestionSetPayload:
        paper = self.split_paper(folder / "paper.pdf", folder)
        scheme = MarkScheme(images={}, texts={}, marks={})
        if (folder / "ms.pdf").is_file():
            scheme = self.split_scheme(folder / "ms.pdf", folder, len(paper.questions))
        return QuestionSetPayload(
            collection=next(c for c in self.collections if c.id == collection_id),
            set=QuestionSet(
                series=entry["series"], paper_code=entry["paper_code"], question_url=entry["qp_url"],
                answer_url=entry.get("ms_url", ""), expected_questions=paper.stated_count,
                expected_marks=paper.stated_marks,
            ),
            questions=[
                Question(
                    label=str(question.number), marks=question.marks, stem=question.stem, image=question.image,
                    warnings=question.warnings, parts=[Part(**vars(part)) for part in question.parts],
                    answer=Answer(
                        images=scheme.images[question.number], text=scheme.texts.get(question.number, ""),
                        marks=scheme.marks.get(question.number),
                    ) if question.number in scheme.images else None,
                )
                for question in paper.questions
            ],
        )
