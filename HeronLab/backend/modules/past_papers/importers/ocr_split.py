"""Cut an OCR paper and its mark scheme into questions using the PDF's own layout.

OCR prints a question's number in bold at the left margin and the marks of each part as "[3]" at the right
margin; several questions share a page. There is no total per question, so it is the sum of its parts.
The mark scheme is a table with the columns Question, Answer, Marks and Guidance.
"""
from __future__ import annotations

import re
from pathlib import Path

import pymupdf

from .layout import (
    RENDER_DPI, Line, MarkScheme, Part, Question, QuestionPaper, fraction, graphics, join, page_lines,
    parts_from_lines, render_question,
)

# Between the page number at the top and "Turn over" at the bottom.
AREA = pymupdf.Rect(40.0, 54.0, 560.0, 780.0)

_NUMBER_RE = re.compile(r"^(\d{1,2})\*?(?=\s|\(|$)\s*")
_MARKS_RE = re.compile(r"[\s.]*\[\s*(\d{1,2})\s*\]\s*$")
_COVER_TOTAL_RE = re.compile(r"total\s+marks?\s+for\s+this\s+paper\s+is\s+(\d+)", re.I)
# What follows belongs to no question, up to the next number.
_STOP_RE = re.compile(
    r"^(?:(?:SECTION|Section)\s+[A-Z]|END OF QUESTION PAPER.*|(?:EXTRA|ADDITIONAL) (?:ANSWER|LINED) .*|"
    r"Copyright Information.*)$"
)
_SKIP_RE = re.compile(
    r"^(?:Turn over.*|Additional answer space if required\.?|BLANK PAGE|(?:PLEASE )?DO NOT WRITE.*|© ?OCR.*)$", re.I
)
_MAX_GAP = 3  # a number further ahead than this is not the next question


def _bold_at_margin(page: pymupdf.Page) -> set[tuple[float, float]]:
    """Positions of the lines at the left margin that start in bold; question numbers are printed that way."""
    return {
        (line["bbox"][0], line["bbox"][1])
        for block in page.get_text("dict")["blocks"]
        for line in block.get("lines", [])
        if line["bbox"][0] < 60 and "bold" in line["spans"][0]["font"].lower()
    }


def split_question_paper(pdf_path: Path, out_dir: Path) -> QuestionPaper:
    out_dir.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open(str(pdf_path))
    try:
        lines: list[Line] = []
        # Where a question begins, or (number 0) where something that is no question does.
        marks: list[tuple[int, float, int]] = []
        last = 0
        for index, page in enumerate(doc):
            if index == 0:
                continue  # the cover
            bold = _bold_at_margin(page)
            for line in page_lines(page, index, AREA):
                if _SKIP_RE.match(line.text):
                    continue
                lines.append(line)
                number = _NUMBER_RE.match(line.text)
                if _STOP_RE.match(line.text):
                    marks.append((index, line.y0, 0))
                elif number and (line.x0, line.y0) in bold and last < int(number.group(1)) <= last + _MAX_GAP:
                    last = int(number.group(1))
                    marks.append((index, line.y0, last))
        marks.sort()

        questions: list[Question] = []
        for position, (page_no, top, number) in enumerate(marks):
            if not number:
                continue
            start = (page_no, top - 4)
            end = (marks[position + 1][0], marks[position + 1][1] - 4) if position + 1 < len(marks) else (len(doc), 0.0)
            own = [line for line in lines if start <= (line.page, line.y0) < end]
            # The number may sit a little lower than the text beside it.
            own.sort(key=lambda line: not (line.page == page_no and line.y0 == top and line.x0 < 60))
            figures = {
                index: [rect for rect in graphics(doc[index], AREA) if start <= (index, rect.y0) < end]
                for index in {line.page for line in own}
            }
            questions.append(_question(doc, number, own, figures, out_dir))

        total = _COVER_TOTAL_RE.search(" ".join(doc[0].get_text().split())) if len(doc) else None
        return QuestionPaper(questions, None, int(total.group(1)) if total else None)
    finally:
        doc.close()


def _question(
    doc: pymupdf.Document, number: int, lines: list[Line], figures: dict[int, list[pymupdf.Rect]], out_dir: Path
) -> Question:
    question = Question(number=number, marks=0, stem="", image=f"q{number:02d}.png")
    offsets = render_question(doc, lines, figures, out_dir / question.image)
    stem, parts = parts_from_lines(lines, _NUMBER_RE, _MARKS_RE, label_right=110, marks_left=0)
    question.stem = _NUMBER_RE.sub("", join(stem, _MARKS_RE), count=1)
    for label, marks, own in parts:
        question.parts.append(Part(
            label=label, marks=marks, text=_NUMBER_RE.sub("", join(own, _MARKS_RE), count=1),
            top=fraction(own[0], offsets, own[0].y0), bottom=fraction(own[-1], offsets, own[-1].y1),
        ))
    question.marks = sum(part.marks for part in question.parts)
    if not question.parts:
        question.warnings.append("没有识别到分值")
        question.parts.append(Part(label="", marks=0, text=question.stem))
        question.stem = ""
    return question


# ---- mark scheme ----
_CELL_NUMBER_RE = re.compile(r"^(\d{1,2})\s*\*?\s*(?=\(|[a-h]\b|$)")  # "16", "16 (a)", "19 a"
_SCHEME_END_RE = re.compile(r"Customer (?:Contact|Support) Centre|Need to get in touch|registered company", re.I)


def _cells(page: pymupdf.Page) -> list[tuple[float, float, float, str]]:
    """(top, left, right, text) of every line, from top to bottom."""
    cells = []
    for block in page.get_text("dict")["blocks"]:
        for raw in block.get("lines", []):
            text = "".join(span["text"] for span in raw["spans"]).strip()
            x0, y0, x1, _ = raw["bbox"]
            page_number = text.isdigit() and y0 > page.rect.height - 70 and abs((x0 + x1) - page.rect.width) < 30
            if text and not page_number:
                cells.append((y0, x0, x1, text))
    return sorted(cells)


def _rules(page: pymupdf.Page) -> list[float]:
    """Heights of the horizontal lines of the table."""
    rects = (pymupdf.Rect(drawing["rect"]) for drawing in page.get_drawings())
    return sorted({rect.y0 for rect in rects if rect.height < 3 and rect.width > 15})


def split_mark_scheme(pdf_path: Path, out_dir: Path, question_count: int) -> MarkScheme:
    """Cut the table into strips at the rows where a new question number stands in the first column.

    Its marks are not added up: alternative answers and ways of writing them ("B1 x 6") make the sum unreliable.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    result = MarkScheme(images={}, texts={}, marks={})
    doc = pymupdf.open(str(pdf_path))
    try:
        current = 0
        number_right = 0.0
        for page in doc:
            cells = _cells(page)
            if current and any(_SCHEME_END_RE.search(cell[3]) for cell in cells):
                break
            title = next((cell[0] for cell in cells if cell[3] == "Mark Scheme" and cell[0] < 100), 34.0)
            top = title + 14
            header = next((cell for cell in cells if cell[3] == "Question"), None)
            row = [cell for cell in cells if header and abs(cell[0] - header[0]) < 8]
            if header and any(cell[3].startswith("Mark") for cell in row):
                number_right = header[2]
                top = header[0] + 12
            if not number_right:
                continue  # instructions for examiners

            rules = _rules(page)
            starts: list[tuple[float, int]] = [(top, current)] if current else []
            for y, x0, _, text in cells:
                match = _CELL_NUMBER_RE.match(text)
                if y < top - 2 or x0 >= number_right or not match:
                    continue
                number = int(match.group(1))
                if number <= current:  # a narrow column can break 18 into a 1 above an 8
                    below = next((c[3] for c in cells if 5 < c[0] - y < 15 and abs(c[1] - x0) < 2), "")
                    number = int(text + below) if (text + below).isdigit() else number
                if current < number <= min(current + _MAX_GAP, question_count):
                    current = number
                    starts.append((max((rule for rule in rules if rule <= y + 3), default=y - 3), number))
            bottom = page.rect.height - 40
            for position, (y0, number) in enumerate(starts):
                y1 = starts[position + 1][0] if position + 1 < len(starts) else bottom
                own = [cell for cell in cells if y0 - 2 <= cell[0] < y1 - 2]
                if not own:
                    continue
                # The table ends above the bottom of the page.
                y1 = min(y1, max([cell[0] + 14 for cell in own] + [rule for rule in rules if rule <= y1]) + 3)
                clip = pymupdf.Rect(36, y0 - 1, page.rect.width - 30, y1 + 1)
                images = result.images.setdefault(number, [])
                name = f"ms{number:02d}-{len(images) + 1}.png"
                page.get_pixmap(dpi=RENDER_DPI, clip=clip).save(str(out_dir / name))
                images.append(name)
                result.texts[number] = "\n".join([result.texts.get(number, ""), *(cell[3] for cell in own)]).strip()
    finally:
        doc.close()
    return result
