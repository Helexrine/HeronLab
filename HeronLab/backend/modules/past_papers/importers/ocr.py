"""Read the public past papers of the exam board OCR (Oxford Cambridge and RSA) from its website.

Not to be confused with text recognition. The assessment page of each subject lists all its papers as plain
links, grouped by sitting, so one request gives the whole list.
"""
from __future__ import annotations

import re
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

from ..payload import Collection
from . import ocr_split as split
from .base import Entry, SourceError
from .pdf_importer import PdfPairImporter
from .web import WebClient

SITE = "https://www.ocr.org.uk"
_COURSES = f"{SITE}/qualifications/as-and-a-level"

SUBJECTS: dict[str, tuple[str, str, dict[str, str]]] = {
    # collection id: (unit code, page with the papers, paper names)
    "ocr-h432": ("H432", f"{_COURSES}/chemistry-a-h032-h432-from-2015/assessment/", {
        "01": "Paper 1 Periodic table, elements and physical chemistry",
        "02": "Paper 2 Synthesis and analytical techniques",
        "03": "Paper 3 Unified chemistry",
    }),
    "ocr-h556": ("H556", f"{_COURSES}/physics-a-h156-h556-from-2015/assessment/", {
        "01": "Paper 1 Modelling physics",
        "02": "Paper 2 Exploring physics",
        "03": "Paper 3 Unified physics",
    }),
}

_MONTHS = {"june": "06", "october": "10", "november": "11"}
_SERIES_RE = re.compile(r"(\d{4})\s*-\s*(\w+)\s+series", re.I)
_PATH_RE = re.compile(r"/images/\d+-[\w.-]+\.pdf", re.I)


def is_public_pdf(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.scheme == "https" and parsed.netloc == "www.ocr.org.uk" and bool(_PATH_RE.fullmatch(parsed.path))


class _Links(HTMLParser):
    """Collects (sitting heading, link text, address, unit code beside the link)."""

    def __init__(self) -> None:
        super().__init__()
        self.found: list[list[str]] = []
        self._heading = ""
        self._into = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag in ("h3", "h4"):
            self._heading, self._into = "", "heading"
        elif tag == "a":
            self.found.append([self._heading, "", values.get("href") or "", ""])
            self._into = "link"
        elif tag == "span" and "unit-code" in (values.get("class") or "") and self.found:
            self._into = "code"

    def handle_endtag(self, tag: str) -> None:
        if tag in ("h3", "h4", "a") or (tag == "span" and self._into == "code"):
            self._into = ""

    def handle_data(self, data: str) -> None:
        if self._into == "heading":
            self._heading += data
        elif self._into == "link":
            self.found[-1][1] += data
        elif self._into == "code":
            self.found[-1][3] += data


def parse_page(html: str, unit: str, names: dict[str, str]) -> list[Entry]:
    """Pair the question papers and mark schemes of one A level; AS papers have another unit code."""
    parser = _Links()
    parser.feed(html)
    papers: dict[tuple[str, str], Entry] = {}
    for heading, text, href, code in parser.found:
        series = _SERIES_RE.search(heading)
        number = re.fullmatch(rf"{unit}[A-Z]?/(\d\d)", code.strip())
        kind = re.match(r"(question paper|mark scheme)\b", text.strip(), re.I)
        url = urljoin(SITE, href)
        if not (series and number and kind and number[1] in names and series[2].lower() in _MONTHS):
            continue
        # A notice of a mistake in the paper, not a paper.
        if re.search(r"erratum|correction", text, re.I) or not is_public_pdf(url):
            continue
        sitting = f"{series[1]}-{_MONTHS[series[2].lower()]}"
        entry = papers.setdefault((sitting, number[1]), {
            "series": sitting, "paper_code": number[1], "paper_name": names[number[1]], "qp_url": "", "ms_url": "",
        })
        key = "qp_url" if kind[1].lower() == "question paper" else "ms_url"
        entry[key] = entry[key] or url
    listed = sorted((entry for entry in papers.values() if entry["qp_url"]), key=lambda e: e["paper_code"])
    return sorted(listed, key=lambda e: e["series"], reverse=True)


shared_client = WebClient(SITE, is_public_pdf)


class OcrImporter(PdfPairImporter):
    source_type = "ocr"
    client = shared_client
    split_paper = staticmethod(split.split_question_paper)
    split_scheme = staticmethod(split.split_mark_scheme)
    units = {collection: unit for collection, (unit, _, _) in SUBJECTS.items()}
    names = {collection: papers for collection, (_, _, papers) in SUBJECTS.items()}
    autumn = "11"
    collections = (
        Collection(id="ocr-h432", title="OCR H432", subject="化学 A", board="OCR", kind="past_paper"),
        Collection(id="ocr-h556", title="OCR H556", subject="物理 A", board="OCR", kind="past_paper"),
    )

    def list_entries(self, collection_id: str) -> list[Entry]:
        unit, page, names = SUBJECTS[collection_id]
        papers = parse_page(self.client.page(page), unit, names)
        if not papers:
            raise SourceError(f"官网页面里没有认得出的 {unit} 试卷")
        return papers
