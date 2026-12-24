"""Cut an Edexcel paper and its mark scheme into questions using the PDF's own layout.

No model is involved. The boundaries come from text the papers always print:
"(Total for Question N is M marks)", the part labels "(a)", "(i)" and the mark
counts "(3)" at the right margin. Each question is kept as an image of the
original page, so formulas and diagrams look exactly as printed; the extracted
text is only for searching. Whether numbers and marks add up is checked by ``ingestion.py``.
"""
from __future__ import annotations

import re
from pathlib import Path

import pymupdf

from .layout import (
    RENDER_DPI, Line, MarkScheme, Part, Question, QuestionPaper, content_clip, fraction, graphics, join, page_lines,
    parts_from_lines, render_question,
)

# Page area that holds question content (points, A4 portrait). Outside it are the
# "DO NOT WRITE" strips, barcodes, page numbers and crop marks.
CONTENT_LEFT, CONTENT_RIGHT = 36.0, 568.0
CONTENT_TOP, CONTENT_BOTTOM = 32.0, 795.0
AREA = pymupdf.Rect(CONTENT_LEFT, CONTENT_TOP, CONTENT_RIGHT, CONTENT_BOTTOM)

_TOTAL_RE = re.compile(r"\(\s*Total\s+for\s+Question\s+(\d+)\s+is\s+(\d+)\s+marks?\s*\)", re.I)
_PAPER_TOTAL_RE = re.compile(r"TOTAL\s+FOR\s+(?:THE\s+)?(?:PAPER|SECTION\s+\w+)\s+IS\s+(\d+)\s+MARKS", re.I)
_COUNT_RE = re.compile(r"There\s+are\s+(\d+)\s+questions", re.I)
_COVER_TOTAL_RE = re.compile(r"total\s+mark\s+for\s+this\s+(?:part\s+of\s+the\s+examination|paper)\s+is\s+(\d+)", re.I)
_QUESTION_NO_RE = re.compile(r"^(\d{1,2})\s*\.(?!\d)\s*")
_MARKS_RE = re.compile(r"\(\s*(\d{1,2})\s*\)\s*$")
_SKIP_RE = re.compile(r"^(?:Question\s+\d+\s+continued|Turn\s+over|BLANK\s+PAGE|DO NOT WRITE.*)$", re.I)


def split_question_paper(pdf_path: Path, out_dir: Path) -> QuestionPaper:
    out_dir.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open(str(pdf_path))
    try:
        figures: dict[int, list[pymupdf.Rect]] = {}
        raw: list[tuple[int, int, list[Line]]] = []
        current: list[Line] = []
        started = False
        expected_count = cover_total = paper_total = 0
        front: list[str] = []

        for number, page in enumerate(doc):
            lines = page_lines(page, number, AREA)
            page_text = " ".join(line.text for line in lines)
            if not started:
                front.append(page.get_text())
            if match := _PAPER_TOTAL_RE.search(page_text):
                paper_total = int(match.group(1))
            for line in lines:
                if not started:
                    first = _QUESTION_NO_RE.match(line.text)
                    if not (first and first.group(1) == "1" and line.x0 < 60):
                        continue
                    started = True
                if _SKIP_RE.match(line.text) or _PAPER_TOTAL_RE.search(line.text):
                    continue
                total = _TOTAL_RE.search(line.text)
                if total:
                    raw.append((int(total.group(1)), int(total.group(2)), current))
                    current = []
                    continue
                current.append(line)
            if started:
                figures[number] = graphics(page, AREA)

        cover = " ".join(" ".join(front).split())
        if match := _COUNT_RE.search(cover):
            expected_count = int(match.group(1))
        if match := _COVER_TOTAL_RE.search(cover):
            cover_total = int(match.group(1))

        questions: list[Question] = []
        for number, marks, lines in raw:
            question = Question(number=number, marks=marks, stem="")
            # A diagram may start a page before any text; the pages come from the text lines.
            if not lines:
                question.warnings.append("没有识别到题目内容")
                questions.append(question)
                continue
            first = _QUESTION_NO_RE.match(lines[0].text)
            if not (first and int(first.group(1)) == number):
                question.warnings.append("开头没有找到题号，题目范围可能不对")
            stem, parts = parts_from_lines(lines, _QUESTION_NO_RE, _MARKS_RE)
            question.image = f"q{number:02d}.png"
            offsets = render_question(doc, lines, figures, out_dir / question.image)
            question.stem = _QUESTION_NO_RE.sub("", join(stem, _MARKS_RE), count=1)
            for label, part_marks, part_lines in parts:
                question.parts.append(
                    Part(
                        label=label,
                        marks=part_marks,
                        text=_QUESTION_NO_RE.sub("", join(part_lines, _MARKS_RE), count=1),
                        top=fraction(part_lines[0], offsets, part_lines[0].y0),
                        bottom=fraction(part_lines[-1], offsets, part_lines[-1].y1),
                    )
                )
            if not question.parts:
                question.warnings.append("没有识别到分值")
                question.parts.append(Part(label="", marks=marks, text=question.stem))
                question.stem = ""
            questions.append(question)

        return QuestionPaper(questions, expected_count or None, paper_total or cover_total or None)
    finally:
        doc.close()


_MS_LABEL_RE = re.compile(r"^(\d{1,2})\s*(?:\(\s*[a-h]\s*\)|[a-h]\b|$)")
_MS_NUMBERED_HEADER_RE = re.compile(r"^Qu(?:estion)?\.?\s*(\d{1,2})\b")  # statistics papers: "Qu 3"
_MS_TOTAL_RE = re.compile(r"\(\s*(\d{1,2})\s+marks?\s*\)")
_MS_END_RE = re.compile(r"Registered company number", re.I)


def _ms_header_label(page: pymupdf.Page) -> tuple[bool, int]:
    """Whether the page has a mark table header, and the question number under it (0 = unreadable)."""
    words: list[tuple[float, float, str]] = []
    for block in page.get_text("dict")["blocks"]:
        for raw in block.get("lines", []):
            text = "".join(span["text"] for span in raw["spans"]).strip()
            if text:
                words.append((raw["bbox"][0], raw["bbox"][1], text))
    words.sort(key=lambda w: (w[1], w[0]))
    for x, y, text in words:
        numbered = _MS_NUMBERED_HEADER_RE.match(text)
        if text != "Question" and not numbered:
            continue
        if not any(t == "Scheme" and abs(y2 - y) < 6 for _, y2, t in words):
            continue
        if numbered:
            return True, int(numbered.group(1))
        for x2, y2, label in words:
            if y < y2 < y + 150 and abs(x2 - x) < 45 and (match := _MS_LABEL_RE.match(label)):
                return True, int(match.group(1))
        return True, 0
    return False, 0


def split_mark_scheme(pdf_path: Path, out_dir: Path, question_count: int) -> MarkScheme:
    """Give every page from a question's first mark table to the next one's to that question."""
    out_dir.mkdir(parents=True, exist_ok=True)
    result = MarkScheme(images={}, texts={}, marks={})
    doc = pymupdf.open(str(pdf_path))
    try:
        current = 0
        for page in doc:
            text = page.get_text()
            if _MS_END_RE.search(text):
                break
            has_header, label = _ms_header_label(page)
            if has_header:
                if current < label <= question_count:
                    current = label
                elif not label and (not current or current in result.marks) and current < question_count:
                    current += 1
            if not current:
                continue  # general guidance before the first question
            clip = content_clip(page)
            if clip is None:
                continue
            if match := _MS_TOTAL_RE.search(text):
                result.marks[current] = int(match.group(1))
            images = result.images.setdefault(current, [])
            name = f"ms{current:02d}-{len(images) + 1}.png"
            page.get_pixmap(dpi=RENDER_DPI, clip=clip).save(str(out_dir / name))
            images.append(name)
            result.texts[current] = (result.texts.get(current, "") + "\n" + text).strip()
        return result
    finally:
        doc.close()
