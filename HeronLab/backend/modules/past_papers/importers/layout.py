"""Reading a printed paper by its layout; what the exam boards' splitters share.

Positions are in points on an A4 portrait page.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

CROP_LEFT, CROP_RIGHT = 38.0, 558.0
RENDER_DPI = 150  # keep equal to service.PAGE_DPI

_LABEL_RE = re.compile(r"^\*?\s*(?:\(\s*([a-h])\s*\))?\s*(?:\(\s*(i{1,3}|iv|vi{0,3})\s*\))?")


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
    # As printed on the cover or at the end; None when not found.
    stated_count: int | None
    stated_marks: int | None


@dataclass
class MarkScheme:
    images: dict[int, list[str]]
    texts: dict[int, str]
    marks: dict[int, int]


def page_lines(page: pymupdf.Page, number: int, area: pymupdf.Rect) -> list[Line]:
    """The text inside ``area`` in reading order, without empty answer lines."""
    lines: list[Line] = []
    for block in page.get_text("dict")["blocks"]:
        if block.get("type") != 0:
            continue
        for raw in block["lines"]:
            if abs(raw["dir"][0] - 1.0) > 0.01:  # rotated margin text
                continue
            text = "".join(span["text"] for span in raw["spans"]).replace("\u2009", " ").strip()
            if not text or not text.strip("_. \t"):  # blank, or a ruled answer line
                continue
            x0, y0, x1, y1 = raw["bbox"]
            if x0 < area.x0 or x1 > area.x1 or y0 < area.y0 or y1 > area.y1 + 12 or y0 > area.y1 - 8:
                continue
            lines.append(Line(number, x0, y0, x1, y1, re.sub(r"\s+", " ", text)))
    # Reading order: top to bottom, then left to right within one visual row.
    lines.sort(key=lambda line: (round((line.y0 + line.y1) / 8), line.x0))
    return lines


def graphics(page: pymupdf.Page, area: pymupdf.Rect) -> list[pymupdf.Rect]:
    """Bounding boxes of drawings and pictures that belong to the question area."""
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


def parts_from_lines(
    lines: list[Line], number_re: re.Pattern[str], marks_re: re.Pattern[str], *, label_right: float = 130,
    marks_left: float = 300,
) -> tuple[list[Line], list[tuple[str, int, list[Line]]]]:
    """Split one question's lines into the shared stem and (label, marks, lines) parts.

    A part ends at its marks at the right margin.
    """
    stem: list[Line] = []
    parts: list[tuple[str, int, list[Line]]] = []
    buffer: list[Line] = []
    letter, romans, labelled, label, new = "", [], False, "", False

    for line in lines:
        body = number_re.sub("", line.text) if line.x0 < 60 else line.text
        if line.x0 < label_right:
            match = _LABEL_RE.match(body)
            new_letter, roman = (match.group(1), match.group(2)) if match else (None, None)
            if new_letter or roman:
                new = True
                if not labelled:
                    stem, buffer, labelled = buffer, [], True
                if new_letter and new_letter != letter:
                    letter, romans = new_letter, []
                if roman and roman not in romans:
                    romans.append(roman)
        buffer.append(line)

        marks = marks_re.search(line.text)
        if marks and line.x1 > 480 and line.x0 > marks_left:
            if new:  # else marks are given twice within one part
                label = (f"({letter})" if letter else "") + (f"({romans[0]})" if len(romans) == 1 else "")
            parts.append((label, int(marks.group(1)), buffer))
            buffer, romans, new = [], [], False

    if buffer:
        if parts:
            parts[-1][2].extend(buffer)
        else:
            stem.extend(buffer)
    return stem, parts


def join(lines: list[Line], marks_re: re.Pattern[str]) -> str:
    rows = (re.sub(r"\s*\.{4,}\s*", " ", marks_re.sub("", line.text)).strip() for line in lines)
    return "\n".join(row for row in rows if row)


def render_question(
    doc: pymupdf.Document, lines: list[Line], figures: dict[int, list[pymupdf.Rect]], out: Path
) -> list[tuple[int, pymupdf.Rect, float]]:
    """Write the question as one image; returns (page, clip, offset in the image) per page."""
    segments: list[tuple[int, pymupdf.Rect]] = []
    for number in sorted({line.page for line in lines}):
        own = [line for line in lines if line.page == number]
        top = min(line.y0 for line in own)
        bottom = max(line.y1 for line in own)
        # Diagrams reach above or below the text around them.
        for rect in figures.get(number, []):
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


def fraction(line: Line, offsets: list[tuple[int, pymupdf.Rect, float]], edge: float) -> float:
    height = sum(clip.height for _, clip, _ in offsets)
    for number, clip, offset in offsets:
        if number == line.page:
            return round(min(max((offset + edge - clip.y0) / height, 0.0), 1.0), 4)
    return 0.0


def content_clip(page: pymupdf.Page) -> pymupdf.Rect | None:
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
