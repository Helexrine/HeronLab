"""Read the public past paper list and PDFs from Pearson Edexcel's website.

The past papers page is filled in by the browser from a search service (Algolia);
the page itself carries the public search settings, so they are read from there
rather than stored here. Files under ``/secure/`` (papers Pearson keeps for teachers) are never touched.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import unquote, urlencode, urljoin, urlparse

from ..payload import Collection
from . import edexcel_split as split
from .base import Entry, SourceError
from .pdf_importer import PdfPairImporter
from .web import WebClient

SITE = "https://qualifications.pearson.com"
SITE_HOST = "qualifications.pearson.com"
LIST_PAGE = f"{SITE}/en/support/support-topics/exams/past-papers.html"

SPEC = "9ma0"
PAPER_NAMES = {
    "01": "Paper 1 Pure",
    "02": "Paper 2 Pure",
    "03": "Paper 3 Statistics & Mechanics",
    "31": "Paper 31 Statistics",
    "32": "Paper 32 Mechanics",
}

MAX_RESULT_PAGES = 5

_FILE_RE = re.compile(rf"{SPEC}[-_ ](01|02|03|31|32)[-_ ](que|qp|rms|msc|ms)[-_ ](\d{{8}})[^/]*\.pdf$", re.I)
_MONTHS = {
    name: number
    for number, name in enumerate(
        ("january", "february", "march", "april", "may", "june",
         "july", "august", "september", "october", "november", "december"), start=1
    )
}


@dataclass(frozen=True)
class SearchSettings:
    app_id: str
    api_key: str
    index: str

    @property
    def url(self) -> str:
        return f"https://{self.app_id.lower()}-dsn.algolia.net/1/indexes/{self.index}/query"


def parse_search_settings(html: str) -> SearchSettings:
    def read(name: str) -> str:
        match = re.search(rf'value="([^"]*)"\s+class="{name}"', html)
        return match.group(1) if match else ""

    found = SearchSettings(read("algoliaAppId"), read("algoliaAPIKey"), read("algoliaIndexName"))
    # The app id becomes part of a host name, so it has to look like one.
    if not (re.fullmatch(r"[A-Z0-9]{6,20}", found.app_id) and found.api_key
            and re.fullmatch(r"[A-Za-z0-9_-]+", found.index)):
        raise SourceError("官网页面的结构变了，读不到试卷列表的查询方式")
    return found


class Client(WebClient):
    def __init__(self, **timing: Any) -> None:
        super().__init__(SITE, is_public_pdf, **timing)

    def list_documents(self) -> list[dict[str, Any]]:
        """All search hits for this specification's question papers and mark schemes."""
        with self.lock:
            settings = parse_search_settings(self.site_get(LIST_PAGE).text)
            filters = " OR ".join(
                f'category:"Pearson-UK:Document-Type/{kind}"' for kind in ("Question-paper", "Mark-scheme")
            )
            hits: list[dict[str, Any]] = []
            for page in range(MAX_RESULT_PAGES):
                params = urlencode({"query": SPEC.upper(), "filters": filters, "hitsPerPage": 1000, "page": page})
                response = self.send(
                    "POST",
                    settings.url,
                    json={"params": params},
                    headers={
                        "X-Algolia-Application-Id": settings.app_id,
                        "X-Algolia-API-Key": settings.api_key,
                    },
                )
                if response.status_code != 200:
                    raise SourceError(f"试卷列表查询返回 HTTP {response.status_code}")
                body = response.json()
                hits.extend(body.get("hits") or [])
                if page + 1 >= int(body.get("nbPages") or 0):
                    break
            return hits


def is_public_pdf(url: str) -> bool:
    parsed = urlparse(url)
    path = unquote(parsed.path).lower()
    return (
        parsed.scheme == "https"
        and parsed.netloc == SITE_HOST
        and path.startswith("/content/dam/pdf/")
        and path.endswith(".pdf")
        and "/secure/" not in path
        and "/../" not in path
    )


def _series_of(hit: dict[str, Any], kind: str, date: str) -> str:
    """The exam sitting as ``YYYY-MM``, from the hit's category or else the file date."""
    for category in hit.get("category") or []:
        match = re.search(r"Exam-Series/([A-Za-z]+)-(\d{4})$", str(category))
        if match and match.group(1).lower() in _MONTHS:
            return f"{match.group(2)}-{_MONTHS[match.group(1).lower()]:02d}"
    year, month = int(date[:4]), int(date[4:6])
    if kind == "ms":  # published about two months after the sitting
        month -= 2
        if month < 1:
            year, month = year - 1, month + 12
    season = 6 if month <= 8 else 10
    return f"{year}-{season:02d}"


def parse_documents(hits: list[dict[str, Any]]) -> list[Entry]:
    """Pair question papers with mark schemes by sitting and paper number.

    Only files anyone can download are listed; a sitting whose paper is locked
    does not appear.
    """
    papers: dict[tuple[str, str], dict[str, Any]] = {}
    for hit in hits:
        raw = next(
            (str(hit[k]) for k in ("url", "id", "objectID") if str(hit.get(k) or "").lower().endswith(".pdf")), ""
        )
        url = urljoin(SITE, raw) if raw else ""
        match = _FILE_RE.search(unquote(urlparse(url).path))
        if not match or hit.get("secure") in (True, "true") or not is_public_pdf(url):
            continue
        code, kind, date = match.group(1), match.group(2).lower(), match.group(3)
        kind = "qp" if kind in ("que", "qp") else "ms"
        series = _series_of(hit, kind, date)
        entry = papers.setdefault(
            (series, code),
            {"series": series, "paper_code": code, "paper_name": PAPER_NAMES[code], "qp_url": "", "ms_url": ""},
        )
        # Re-issued files share a sitting; keep the newest one.
        key = f"{kind}_url"
        if not entry[key] or date > entry.get(f"{kind}_date", ""):
            entry[key], entry[f"{kind}_date"] = url, date

    listed = [
        {k: v for k, v in entry.items() if not k.endswith("_date")}
        for entry in papers.values()
        if entry["qp_url"]
    ]
    listed.sort(key=lambda e: e["paper_code"])
    listed.sort(key=lambda e: e["series"], reverse=True)
    return listed


shared_client = Client()


class EdexcelImporter(PdfPairImporter):
    source_type = "edexcel"
    client = shared_client
    split_paper = staticmethod(split.split_question_paper)
    split_scheme = staticmethod(split.split_mark_scheme)
    collections = (
        Collection(id=SPEC, title=f"Edexcel {SPEC.upper()}", subject="数学", board="Edexcel", kind="past_paper"),
    )

    def list_entries(self, collection_id: str) -> list[Entry]:
        papers = parse_documents(shared_client.list_documents())
        if not papers:
            raise SourceError(f"官网返回的列表里没有认得出的 {collection_id.upper()} 试卷")
        return papers

    def paper_name(self, paper: dict[str, Any]) -> str:
        return PAPER_NAMES.get(paper["paper_code"], paper["paper_code"])
