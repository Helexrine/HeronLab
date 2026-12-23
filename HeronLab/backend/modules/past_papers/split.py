"""Cut an Edexcel paper and its mark scheme into questions using the PDF's own layout.

No model is involved. The boundaries come from text the papers always print:
"(Total for Question N is M marks)", the part labels "(a)", "(i)" and the mark
counts "(3)" at the right margin. Each question is kept as an image of the
original page, so formulas and diagrams look exactly as printed; the extracted
text is only for searching. Anything that does not add up becomes a warning.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pymupdf

# Page area that holds question content (points, A4 portrait). Outside it are the
# "DO NOT WRITE" strips, barcodes, page numbers and crop marks.
CONTENT_LEFT, CONTENT_RIGHT = 36.0, 568.0
CONTENT_TOP, CONTENT_BOTTOM = 32.0, 795.0
CROP_LEFT, CROP_RIGHT = 38.0, 558.0
RENDER_DPI = 150

_TOTAL_RE = re.compile(r"\(\s*Total\s+for\s+Question\s+(\d+)\s+is\s+(\d+)\s+marks?\s*\)", re.I)
_PAPER_TOTAL_RE = re.compile(r"TOTAL\s+FOR\s+(?:THE\s+)?(?:PAPER|SECTION\s+\w+)\s+IS\s+(\d+)\s+MARKS", re.I)
_COUNT_RE = re.compile(r"There\s+are\s+(\d+)\s+questions", re.I)
_COVER_TOTAL_RE = re.compile(r"total\s+mark\s+for\s+this\s+(?:part\s+of\s+the\s+examination|paper)\s+is\s+(\d+)", re.I)
_QUESTION_NO_RE = re.compile(r"^(\d{1,2})\s*\.(?!\d)\s*")
_LABEL_RE = re.compile(r"^(?:\(\s*([a-h])\s*\))?\s*(?:\(\s*(i{1,3}|iv|vi{0,3})\s*\))?")
_MARKS_RE = re.compile(r"\(\s*(\d{1,2})\s*\)\s*$")
_SKIP_RE = re.compile(r"^(?:Question\s+\d+\s+continued|Turn\s+over|BLANK\s+PAGE|DO NOT WRITE.*)$", re.I)


@dataclass
class Line:
    page: int
    x0: float
    y0: float
    x1: float
    y1: float
    text: str


@dataclass
class Part:
    label: str
    marks: int
    text: str
    # Vertical extent inside the question image, as fractions of its height.
    top: float = 0.0
    bottom: float = 1.0


@dataclass
class Question:
    number: int
    marks: int
    stem: str
    parts: list[Part] = field(default_factory=list)
    image: str = ""
    warnings: list[str] = field(default_factory=list)


@dataclass
class QuestionPaper:
    questions: list[Question]
    total_marks: int
    warnings: list[str] = field(default_factory=list)


@dataclass
class MarkScheme:
    images: dict[int, list[str]]
    texts: dict[int, str]
    marks: dict[int, int]


def _page_lines(page: pymupdf.Page, number: int) -> list[Line]:
    lines: list[Line] = []
    for block in page.get_text("dict")["blocks"]:
        if block.get("type") != 0:
            continue
        for raw in block["lines"]:
            if abs(raw["dir"][0] - 1.0) > 0.01:  # rotated margin text
                continue
            text = "".join(span["text"] for span in raw["spans"]).replace("\u2009", " ").strip()
            if not text or not text.strip("_ \t"):  # blank, or a ruled answer line
                continue
            x0, y0, x1, y1 = raw["bbox"]
            if x0 < CONTENT_LEFT or x1 > CONTENT_RIGHT or y0 < CONTENT_TOP or y1 > CONTENT_BOTTOM + 12 or y0 > CONTENT_BOTTOM - 8:
                continue
            lines.append(Line(number, x0, y0, x1, y1, re.sub(r"\s+", " ", text)))
    # Reading order: top to bottom, then left to right within one visual row.
    lines.sort(key=lambda line: (round((line.y0 + line.y1) / 8), line.x0))
    return lines


def _graphics(page: pymupdf.Page) -> list[pymupdf.Rect]:
    """Bounding boxes of drawings and pictures that belong to the question area."""
    area = pymupdf.Rect(CONTENT_LEFT, CONTENT_TOP, CONTENT_RIGHT, CONTENT_BOTTOM)
    rects: list[pymupdf.Rect] = []
    found = [pymupdf.Rect(d["rect"]) for d in page.get_drawings()]
    found += [pymupdf.Rect(i["bbox"]) for i in page.get_image_info()]
    for rect in found:
        if rect.x0 < area.x0 - 2 or rect.x1 > area.x1 + 2 or rect.y0 < area.y0 - 2 or rect.y1 > area.y1:
            continue
        if rect.height > area.height * 0.8:  # page frame
            continue
        if rect.height < 2 and rect.width > area.width * 0.6:  # answer rule
            continue
        rects.append(rect)
    return rects


def _parts_from_lines(lines: list[Line]) -> tuple[list[Line], list[tuple[str, int, list[Line]]]]:
    """Split one question's lines into the shared stem and (label, marks, lines) parts."""
    stem: list[Line] = []
    parts: list[tuple[str, int, list[Line]]] = []
    buffer: list[Line] = []
    letter, romans, labelled = "", [], False

    for line in lines:
        body = _QUESTION_NO_RE.sub("", line.text) if line.x0 < 60 else line.text
        if line.x0 < 130:
            match = _LABEL_RE.match(body)
            new_letter, roman = (match.group(1), match.group(2)) if match else (None, None)
            if new_letter or roman:
                if not labelled:
                    stem, buffer, labelled = buffer, [], True
                if new_letter and new_letter != letter:
                    letter, romans = new_letter, []
                if roman and roman not in romans:
                    romans.append(roman)
        buffer.append(line)

        marks = _MARKS_RE.search(line.text)
        if marks and line.x1 > 480 and line.x0 > 300:
            label = f"({letter})" if letter else ""
            if len(romans) == 1:
                label += f"({romans[0]})"
            parts.append((label, int(marks.group(1)), buffer))
            buffer, romans = [], []

    if buffer:
        if parts:
            parts[-1][2].extend(buffer)
        else:
            stem.extend(buffer)
    return stem, parts


def _join(lines: list[Line]) -> str:
    rows = (_MARKS_RE.sub("", line.text).strip() for line in lines)
    return "\n".join(row for row in rows if row)


def _render_question(
    doc: pymupdf.Document, lines: list[Line], graphics: dict[int, list[pymupdf.Rect]], out: Path
) -> list[tuple[int, pymupdf.Rect, float]]:
    """Write the question as one image; returns (page, clip, offset in the image) per page."""
    segments: list[tuple[int, pymupdf.Rect]] = []
    for number in sorted({line.page for line in lines}):
        own = [line for line in lines if line.page == number]
        top = min(line.y0 for line in own)
        bottom = max(line.y1 for line in own)
        # Diagrams reach above or below the text around them.
        for rect in graphics.get(number, []):
            top, bottom = min(top, rect.y0), max(bottom, rect.y1)
        segments.append((number, pymupdf.Rect(CROP_LEFT, max(top - 6, 0), CROP_RIGHT, bottom + 6)))

    width = CROP_RIGHT - CROP_LEFT
    height = sum(clip.height for _, clip in segments)
    sheet = pymupdf.open()
    page = sheet.new_page(width=width, height=height)
    offsets: list[tuple[int, pymupdf.Rect, float]] = []
    y = 0.0
    for number, clip in segments:
        page.show_pdf_page(pymupdf.Rect(0, y, width, y + clip.height), doc, number, clip=clip)
        offsets.append((number, clip, y))
        y += clip.height
    page.get_pixmap(dpi=RENDER_DPI).save(str(out))
    sheet.close()
    return offsets


def _fraction(line: Line, offsets: list[tuple[int, pymupdf.Rect, float]], edge: float) -> float:
    height = sum(clip.height for _, clip, _ in offsets)
    for number, clip, offset in offsets:
        if number == line.page:
            return round(min(max((offset + edge - clip.y0) / height, 0.0), 1.0), 4)
    return 0.0


def split_question_paper(pdf_path: Path, out_dir: Path) -> QuestionPaper:
    out_dir.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open(str(pdf_path))
    try:
        warnings: list[str] = []
        graphics: dict[int, list[pymupdf.Rect]] = {}
        raw: list[tuple[int, int, list[Line]]] = []
        current: list[Line] = []
        started = False
        expected_count = cover_total = paper_total = 0
        front: list[str] = []

        for number, page in enumerate(doc):
            lines = _page_lines(page, number)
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
                graphics[number] = _graphics(page)

        cover = " ".join(" ".join(front).split())
        if match := _COUNT_RE.search(cover):
            expected_count = int(match.group(1))
        if match := _COVER_TOTAL_RE.search(cover):
            cover_total = int(match.group(1))

        questions: list[Question] = []
        for index, (number, marks, lines) in enumerate(raw, start=1):
            question = Question(number=number, marks=marks, stem="")
            if number != index:
                question.warnings.append(f"题号不连续：这里应该是第 {index} 题")
            # A diagram may start a page before any text; the pages come from the text lines.
            if not lines:
                question.warnings.append("没有识别到题目内容")
                questions.append(question)
                continue
            first = _QUESTION_NO_RE.match(lines[0].text)
            if not (first and int(first.group(1)) == number):
                question.warnings.append("开头没有找到题号，题目范围可能不对")
            stem, parts = _parts_from_lines(lines)
            question.image = f"q{number:02d}.png"
            offsets = _render_question(doc, lines, graphics, out_dir / question.image)
            question.stem = _QUESTION_NO_RE.sub("", _join(stem), count=1)
            for label, part_marks, part_lines in parts:
                question.parts.append(
                    Part(
                        label=label,
                        marks=part_marks,
                        text=_QUESTION_NO_RE.sub("", _join(part_lines), count=1),
                        top=_fraction(part_lines[0], offsets, part_lines[0].y0),
                        bottom=_fraction(part_lines[-1], offsets, part_lines[-1].y1),
                    )
                )
            if not question.parts:
                question.warnings.append("没有识别到分值")
                question.parts.append(Part(label="", marks=marks, text=question.stem))
                question.stem = ""
            question.warnings.extend(check_marks(marks, [p.marks for p in question.parts]))
            questions.append(question)

        total = sum(q.marks for q in questions)
        stated = paper_total or cover_total
        if not questions:
            warnings.append("没有识别到任何题目")
        if expected_count and expected_count != len(questions):
            warnings.append(f"封面写着 {expected_count} 题，实际切出 {len(questions)} 题")
        if stated and stated != total:
            warnings.append(f"整卷应为 {stated} 分，各题合计 {total} 分")
        return QuestionPaper(questions=questions, total_marks=total, warnings=warnings)
    finally:
        doc.close()


def check_marks(total: int, parts: list[int]) -> list[str]:
    if sum(parts) == total:
        return []
    return [f"小问分值合计 {sum(parts)}，题目总分是 {total}"]


_MS_LABEL_RE = re.compile(r"^(\d{1,2})\s*(?:\(\s*[a-h]\s*\)|[a-h]\b|$)")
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
        if text != "Question" or not any(t == "Scheme" and abs(y2 - y) < 6 for _, y2, t in words):
            continue
        for x2, y2, label in words:
            if y < y2 < y + 150 and abs(x2 - x) < 45 and (match := _MS_LABEL_RE.match(label)):
                return True, int(match.group(1))
        return True, 0
    return False, 0


def _content_clip(page: pymupdf.Page) -> pymupdf.Rect | None:
    box = pymupdf.Rect()
    for block in page.get_text("dict")["blocks"]:
        for raw in block.get("lines", []):
            # The bottom strip only holds page numbers.
            if "".join(s["text"] for s in raw["spans"]).strip() and raw["bbox"][1] < page.rect.height - 45:
                box |= pymupdf.Rect(raw["bbox"])
    for drawing in page.get_drawings():
        rect = pymupdf.Rect(drawing["rect"])
        if rect.height < page.rect.height * 0.95 and rect.y0 < page.rect.height - 45:
            box |= rect
    if box.is_empty:
        return None
    return (box + (-6, -6, 6, 6)) & page.rect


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
            clip = _content_clip(page)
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


def mark_scheme_warnings(question: Question, scheme: MarkScheme) -> list[str]:
    if question.number not in scheme.images:
        return ["没有找到这一题的评分标准"]
    stated = scheme.marks.get(question.number)
    if stated is not None and stated != question.marks:
        return [f"评分标准写 {stated} 分，试卷写 {question.marks} 分"]
    return []


def question_as_dict(question: Question) -> dict[str, Any]:
    return {
        "number": question.number,
        "marks": question.marks,
        "stem": question.stem,
        "image": question.image,
        "warnings": question.warnings,
        "parts": [vars(part).copy() for part in question.parts],
    }
