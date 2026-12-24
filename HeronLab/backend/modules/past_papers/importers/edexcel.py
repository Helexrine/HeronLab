"""Read the public past paper list and PDFs from Pearson Edexcel's website.

The past papers page is filled in by the browser from a search service (Algolia);
the page itself carries the public search settings, so they are read from there
rather than stored here. Rules for every request:
- identifies itself honestly, sends no cookies and never signs in;
- one request at a time with a pause in between, honoring ``robots.txt``;
- never touches ``/secure/`` files (papers Pearson keeps for teachers);
- stops at the first refusal and stays quiet for a cooldown period.
"""
from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from urllib.parse import unquote, urlencode, urljoin, urlparse

import httpx

from backend.core.robots import RobotsRules, parse_retry_after

from ..payload import Answer, Collection, Part, Question, QuestionSet, QuestionSetPayload
from . import edexcel_split as split
from .base import Entry, QuestionImporter, Report, SourceError, SourceUnavailable

SITE = "https://qualifications.pearson.com"
SITE_HOST = "qualifications.pearson.com"
LIST_PAGE = f"{SITE}/en/support/support-topics/exams/past-papers.html"
USER_AGENT = "PastPaperFetcher/1.0 (personal study use)"
ROBOTS_AGENT_TOKEN = "pastpaperfetcher"

SPEC = "9ma0"
PAPER_NAMES = {
    "01": "Paper 1 Pure",
    "02": "Paper 2 Pure",
    "03": "Paper 3 Statistics & Mechanics",
    "31": "Paper 31 Statistics",
    "32": "Paper 32 Mechanics",
}

MIN_INTERVAL_SECONDS = 3.0
COOLDOWN_SECONDS = 30 * 60.0
MAX_PDF_BYTES = 40 * 1024 * 1024
MAX_RESULT_PAGES = 5
_REFUSALS = {401, 403, 429, 503}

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


class Client:
    def __init__(
        self, *, clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep
    ) -> None:
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._last = None
        self._blocked_until = 0.0
        self._robots: RobotsRules | None = None

    def _send(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        if self._clock() < self._blocked_until:
            minutes = int((self._blocked_until - self._clock()) // 60) + 1
            raise SourceUnavailable(f"官网刚才拒绝了请求，约 {minutes} 分钟后再试")
        if self._last is not None:
            wait = self._last + MIN_INTERVAL_SECONDS - self._clock()
            if wait > 0:
                self._sleep(wait)
        headers = {"User-Agent": USER_AGENT, **kwargs.pop("headers", {})}
        try:
            response = httpx.request(method, url, headers=headers, timeout=60.0, follow_redirects=False, **kwargs)
        except httpx.HTTPError as exc:
            raise SourceUnavailable(f"连不上 {urlparse(url).hostname}（{type(exc).__name__}）") from exc
        finally:
            self._last = self._clock()
        if response.status_code in _REFUSALS or response.headers.get("cf-mitigated") == "challenge":
            asked = parse_retry_after(response.headers.get("retry-after")) or 0.0
            self._blocked_until = self._clock() + max(asked, COOLDOWN_SECONDS)
            raise SourceUnavailable(f"官网拒绝了请求（HTTP {response.status_code}），已停止")
        return response

    def _site_get(self, url: str) -> httpx.Response:
        if self._robots is None:
            robots = self._send("GET", f"{SITE}/robots.txt")
            if robots.status_code != 200:
                raise SourceUnavailable(f"读不到官网的抓取规则（HTTP {robots.status_code}），没有继续")
            self._robots = RobotsRules(robots.text, ROBOTS_AGENT_TOKEN)
        if not self._robots.allows(url):
            raise SourceError("官网的抓取规则不允许访问这个地址")
        response = self._send("GET", url)
        if response.status_code != 200:
            raise SourceError(f"官网返回 HTTP {response.status_code}")
        return response

    def list_documents(self) -> list[dict[str, Any]]:
        """All search hits for this specification's question papers and mark schemes."""
        with self._lock:
            settings = parse_search_settings(self._site_get(LIST_PAGE).text)
            filters = " OR ".join(
                f'category:"Pearson-UK:Document-Type/{kind}"' for kind in ("Question-paper", "Mark-scheme")
            )
            hits: list[dict[str, Any]] = []
            for page in range(MAX_RESULT_PAGES):
                params = urlencode({"query": SPEC.upper(), "filters": filters, "hitsPerPage": 1000, "page": page})
                response = self._send(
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

    def download_pdf(self, url: str) -> bytes:
        if not is_public_pdf(url):
            raise SourceError("这个文件不在官网的公开下载范围内")
        with self._lock:
            content = self._site_get(url).content
        if not content.startswith(b"%PDF") or len(content) > MAX_PDF_BYTES:
            raise SourceError("下载到的不是正常的 PDF 文件")
        return content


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


def _fetch(url: str, dest: Path) -> None:
    """Download once; a file already on disk is never requested again."""
    if dest.is_file():
        return
    content = shared_client.download_pdf(url)
    part = dest.with_suffix(".part")
    part.write_bytes(content)
    part.replace(dest)


class EdexcelImporter(QuestionImporter):
    source_type = "edexcel"
    collections = (
        Collection(id=SPEC, title=f"Edexcel {SPEC.upper()}", subject="数学", board="Edexcel", kind="past_paper"),
    )

    def list_entries(self, collection_id: str) -> list[Entry]:
        papers = parse_documents(shared_client.list_documents())
        if not papers:
            raise SourceError(f"官网返回的列表里没有认得出的 {collection_id.upper()} 试卷")
        return papers

    def fetch(self, entry: Entry, folder: Path, report: Report) -> None:
        report("下载试卷", 0.05)
        _fetch(entry["qp_url"], folder / "paper.pdf")
        if entry.get("ms_url"):
            report("下载评分标准", 0.3)
            _fetch(entry["ms_url"], folder / "ms.pdf")

    def produce(self, collection_id: str, entry: Entry, folder: Path) -> QuestionSetPayload:
        paper = split.split_question_paper(folder / "paper.pdf", folder)
        scheme = split.MarkScheme(images={}, texts={}, marks={})
        if (folder / "ms.pdf").is_file():
            scheme = split.split_mark_scheme(folder / "ms.pdf", folder, len(paper.questions))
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

    def paper_name(self, paper: dict[str, Any]) -> str:
        return PAPER_NAMES.get(paper["paper_code"], paper["paper_code"])
