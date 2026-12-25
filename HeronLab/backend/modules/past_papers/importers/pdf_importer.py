"""What importers share whose papers are two PDFs, a question paper and a mark scheme."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Callable

import pymupdf

from ..payload import Answer, Part, Question, QuestionSet, QuestionSetPayload
from .base import Entry, QuestionImporter, Report, SourceError
from .layout import MarkScheme, QuestionPaper
from .web import WebClient


class PdfPairImporter(QuestionImporter):
    client: WebClient
    split_paper: Callable[[Path, Path], QuestionPaper]
    """(PDF, folder for the images) of the question paper."""
    split_scheme: Callable[[Path, Path, int], MarkScheme]
    """The same for the mark scheme, with the number of questions to look for."""

    units: dict[str, str]
    """The code each subject has on the cover of its papers, by collection."""
    names: dict[str, dict[str, str]]
    """What the papers of each collection are called, by paper code."""
    autumn: str
    """The month that names the sitting held in October."""

    def paper_name(self, paper: dict[str, str]) -> str:
        return self.names[paper["spec"]].get(paper["paper_code"], paper["paper_code"])

    def read_cover(self, pdf: Path) -> dict[str, str] | None:
        """Subject, sitting and paper as printed on the cover; None for a paper of another subject."""
        try:
            with pymupdf.open(pdf) as doc:
                cover = doc[0].get_text()
        except (RuntimeError, ValueError, IndexError) as exc:
            raise SourceError("这个文件不是能打开的 PDF") from exc
        for collection, unit in self.units.items():
            code = re.search(rf"\b{unit}\s*/\s*(\d\d)\b", cover)
            if code and code[1] in self.names[collection]:
                date = re.search(r"\b(May|June|October|November)\s+(20\d\d)\b", cover)
                month = "" if not date else "06" if date[1] in ("May", "June") else self.autumn
                return {
                    "collection": collection, "paper_code": code[1], "series": f"{date[2]}-{month}" if date else "",
                }
        return None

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
