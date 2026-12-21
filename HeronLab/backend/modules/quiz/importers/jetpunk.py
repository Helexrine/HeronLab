"""JetPunk map quiz importer plugin and FastAPI sub-router (M3-4 / ADR-008).

Strict isolation & safety boundaries:
- Depends strictly one-way on ``QuizImportPayload`` in ``schema.py`` and the
  unified ingestion gate ``ingestion.py``.
- Strictly read-only (HTTP GET only); NEVER writes back to JetPunk or any
  third-party website.
- Never attempts to solve or bypass anti-bot challenges or CAPTCHAs. When a
  challenge or block response is detected, immediately raises
  :class:`JetPunkAntiBotError` with bilingual instructions to fall back to
  local HTML import.
"""
from __future__ import annotations

import html as html_lib
import json
import re
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend.core.db import get_db

from ..ingestion import ingest_payload
from ..schema import (
    QuizAssetInput,
    QuizCardInput,
    QuizDeckInput,
    QuizError,
    QuizImportPayload,
    QuizIntegrityError,
    QuizItemInput,
    QuizValidationError,
    normalize_alias,
)
from .base import QuizImporterPlugin

# ---------------------------------------------------------------------------
# Constants & Exceptions
# ---------------------------------------------------------------------------

_ANTIBOT_STATUS_CODES: frozenset[int] = frozenset({403, 429, 503})
_ANTIBOT_MARKERS: tuple[str, ...] = (
    "cf-browser-verification",
    "cf-challenge",
    "challenges.cloudflare.com",
    "cf-turnstile",
    "__cf_chl_",
    "cloudflare challenge",
    "turnstile",
    "g-recaptcha",
    "hcaptcha",
    "verify you are human",
    "just a moment",
    "attention required",
    "checking your browser",
    "enable javascript and cookies to continue",
)

_DEFAULT_HEADERS: dict[str, str] = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8,zh;q=0.7",
}

_FALLBACK_HINT_ZH = (
    "检测到反爬或人机验证拦截，已立即停止抓取（绝不尝试绕过验证码）。"
    "请在浏览器中打开该 JetPunk 页面，将网页另存为本地 HTML 文件，"
    "然后使用「本地 HTML 导入」。"
)
_FALLBACK_HINT_EN = (
    "Anti-bot or CAPTCHA challenge detected; fetching stopped immediately "
    "(challenges are never bypassed). Please open the JetPunk page in your "
    "browser, save it as a local HTML file, and use Local HTML Import."
)
_SVG_MISSING_HINT_ZH = (
    "未在保存的 HTML 中找到地图 SVG（可能是在点击“Start Quiz”之前保存的页面）。"
    "请先在浏览器中点击“Start Quiz”后再另存为 HTML，或在面板的「本地地图 SVG（可选）」中选择对应的 .svg 文件后重试。"
)
_SVG_MISSING_HINT_EN = (
    "No map SVG was found in the saved HTML (the page may have been saved before clicking \"Start Quiz\"). "
    "Please click \"Start Quiz\" in your browser before saving the page, or select a local .svg file "
    "in the \"Local Map SVG (optional)\" picker and try again."
)
_DEFAULT_JETPUNK_ORIGIN = "https://www.jetpunk.com"

_SVG_SHAPE_TAGS: frozenset[str] = frozenset(
    {"path", "polygon", "circle", "rect", "ellipse", "polyline", "line", "g"}
)
_SVG_SKIP_TAGS: frozenset[str] = frozenset(
    {
        "svg",
        "defs",
        "clippath",
        "mask",
        "lineargradient",
        "radialgradient",
        "filter",
        "pattern",
        "style",
        "title",
        "desc",
        "metadata",
    }
)
_SVG_SKIP_IDS: frozenset[str] = frozenset(
    {
        "map",
        "world",
        "bg",
        "background",
        "ocean",
        "water",
        "sea",
        "border",
        "borders",
        "frame",
        "legend",
        "svg",
        "root",
        "layer",
        "layer1",
        "defs",
        "clip",
        "mask",
    }
)

_DANGEROUS_SVG_TAGS_RE = re.compile(
    r"<\s*(script|foreignObject|iframe|object|embed|applet)\b[^>]*>.*?<\s*/\s*\1\s*>",
    re.IGNORECASE | re.DOTALL,
)
_DANGEROUS_SVG_VOID_RE = re.compile(
    r"<\s*/?\s*(script|foreignObject|iframe|object|embed|applet)\b[^>]*>",
    re.IGNORECASE | re.DOTALL,
)
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_TAG_RE = re.compile(r"<(\s*/?\s*)([A-Za-z][A-Za-z0-9:._-]*)((?:\s+[^<>\"']*(?:\"[^\"]*\"|'[^']*')?)*?)\s*(/?)>", re.DOTALL)
_ATTR_RE = re.compile(
    r"""([A-Za-z_:][A-Za-z0-9_.:-]*)\s*(?:=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+)))?"""
)
_URL_ATTRS: frozenset[str] = frozenset(
    {"href", "xlink:href", "src", "action", "formaction"}
)
_DANGEROUS_URI_RE = re.compile(
    r"^(?:javascript|vbscript|data\s*:\s*text/html)\s*:", re.IGNORECASE
)
_CTRL_WS_RE = re.compile(r"[\x00-\x20]+")
_DANGEROUS_STYLE_RE = re.compile(
    r"(?:javascript\s*:|vbscript\s*:|expression\s*\()", re.IGNORECASE
)
_HTML_TAG_STRIP_RE = re.compile(r"<[^>]+>", re.DOTALL)
_WS_RE = re.compile(r"\s+")
_ISO_CODE_RE = re.compile(r"^[A-Za-z]{2,3}$")
_REGEX_META_RE = re.compile(r"[\\\[\]\(\)\{\}\*\+\?\|]")
_SCRIPT_RE = re.compile(
    r"<script\b([^>]*)>(.*?)</script\s*>", re.IGNORECASE | re.DOTALL
)
_H1_RE = re.compile(r"<h1\b[^>]*>(.*?)</h1>", re.IGNORECASE | re.DOTALL)
_TITLE_RE = re.compile(r"<title\b[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_SVG_TOKEN_RE = re.compile(r"<(\s*/?\s*)svg\b[^>]*>", re.IGNORECASE)
_SVG_ELEMENT_RE = re.compile(
    r"<([A-Za-z][A-Za-z0-9:._-]*)\b([^>]*?)(/?)>", re.DOTALL
)
_SVG_OPEN_TAG_RE = re.compile(r"<\s*svg\b([^>]*)>", re.IGNORECASE | re.DOTALL)
_SVG_DEFS_RE = re.compile(r"<\s*defs\b[^>]*>.*?<\s*/\s*defs\s*>", re.IGNORECASE | re.DOTALL)
_SVG_SYMBOL_RE = re.compile(r"<\s*symbol\b[^>]*>.*?<\s*/\s*symbol\s*>", re.IGNORECASE | re.DOTALL)
_SVG_META_CONTAINER_RE = re.compile(
    r"<\s*(clippath|mask|lineargradient|radialgradient)\b[^>]*>.*?<\s*/\s*\1\s*>",
    re.IGNORECASE | re.DOTALL,
)
_SVG_DRAWABLE_SHAPE_RE = re.compile(
    r"<\s*(?:path|polygon|circle|rect|ellipse|polyline|line)\b",
    re.IGNORECASE,
)
_SHADOW_TEMPLATE_RE = re.compile(
    r"<\s*template\b[^>]*\bshadowrootmode\s*=[^>]*>.*?<\s*/\s*template\s*>",
    re.IGNORECASE | re.DOTALL,
)
_ZERO_DIM_STYLE_RE = re.compile(
    r"(?:^|;)\s*(?:width|height)\s*:\s*0(?:px|em|rem|%)?\s*(?:;|$)",
    re.IGNORECASE,
)
_ZERO_DIM_ATTR_RE = re.compile(r"^\s*0(?:px|em|rem|%)?\s*$", re.IGNORECASE)
_EXTENSION_SVG_MARKER_RE = re.compile(
    r"(?:\bimt-|immersive-translate)",
    re.IGNORECASE,
)
_EXTENSION_ATTR_RE = re.compile(
    r"""(?:class|id)\s*=\s*["'][^"']*(?:\bimt-|immersive-translate)""",
    re.IGNORECASE,
)
_LINK_TAG_RE = re.compile(r"<\s*link\b([^>]*)>", re.IGNORECASE | re.DOTALL)
_SVG_URL_PROP_RE = re.compile(
    r"""["']svg_?[Uu]rl["']\s*:\s*["']([^"']+\.svg[^"']*)["']""",
    re.IGNORECASE,
)
_TYPEIN_KEY_STRIP_RE = re.compile(r"[\W_]+", re.UNICODE)
_JS_ASSIGN_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"_page\.data\.quiz\s*=", re.IGNORECASE),
    re.compile(r"_page\.data\s*=", re.IGNORECASE),
    re.compile(r"\b(?:var|let|const)\s+_page\s*=", re.IGNORECASE),
    re.compile(r"(?<![.\w$])_page\s*=", re.IGNORECASE),
    re.compile(r"window\.__INITIAL_STATE__\s*=", re.IGNORECASE),
    re.compile(r"window\.__PRELOADED_STATE__\s*=", re.IGNORECASE),
    re.compile(r"window\.__NEXT_DATA__\s*=", re.IGNORECASE),
    re.compile(r"\b(?:var|let|const)\s+(?:quizData|quiz|data)\s*=", re.IGNORECASE),
)
_ANSWERS_PROP_RE = re.compile(r"""["']?answers["']?\s*:\s*\[""", re.IGNORECASE)
_ALLOWED_LOCAL_SUFFIXES: frozenset[str] = frozenset({".html", ".htm"})
_ALLOWED_SVG_SUFFIXES: frozenset[str] = frozenset({".svg"})


class JetPunkAntiBotError(QuizError):
    """Raised immediately when JetPunk returns an anti-bot or CAPTCHA challenge."""

    def __init__(
        self,
        message: str | None = None,
        *,
        url: str = "",
        status_code: int | None = None,
        marker: str = "",
    ) -> None:
        details: dict[str, Any] = {
            "fallback_action": "local_html_import",
            "hint_zh": _FALLBACK_HINT_ZH,
            "hint_en": _FALLBACK_HINT_EN,
        }
        if url:
            details["url"] = url
        if status_code is not None:
            details["status_code"] = int(status_code)
        if marker:
            details["marker"] = marker
        final_message = message or f"{_FALLBACK_HINT_ZH} / {_FALLBACK_HINT_EN}"
        super().__init__(final_message, code="ANTIBOT_BLOCKED", details=details)


class JetPunkSvgMissingError(QuizError):
    """Raised when no usable map SVG can be resolved for a JetPunk quiz."""

    def __init__(self, message: str | None = None, *, svg_url: str = "") -> None:
        details: dict[str, Any] = {
            "fallback_action": "provide_local_svg",
            "hint_zh": _SVG_MISSING_HINT_ZH,
            "hint_en": _SVG_MISSING_HINT_EN,
        }
        if svg_url:
            details["svg_url"] = svg_url
        final_message = message or f"{_SVG_MISSING_HINT_ZH} / {_SVG_MISSING_HINT_EN}"
        super().__init__(final_message, code="SVG_MISSING", details=details)


# ---------------------------------------------------------------------------
# Internal Helpers
# ---------------------------------------------------------------------------


def _detect_antibot_marker(html_text: str) -> str:
    lowered = html_text.lower()
    for marker in _ANTIBOT_MARKERS:
        if marker in lowered:
            return marker
    return ""


def _strip_html_text(raw: str) -> str:
    if not raw:
        return ""
    cleaned = _HTML_TAG_STRIP_RE.sub(" ", str(raw))
    cleaned = html_lib.unescape(cleaned)
    return _WS_RE.sub(" ", cleaned).strip()


def _parse_attrs(attr_str: str) -> dict[str, str]:
    attrs: dict[str, str] = {}
    for match in _ATTR_RE.finditer(attr_str or ""):
        name = match.group(1)
        val = (
            match.group(2)
            if match.group(2) is not None
            else match.group(3)
            if match.group(3) is not None
            else match.group(4)
            if match.group(4) is not None
            else ""
        )
        attrs[name] = html_lib.unescape(val)
    return attrs


def _parse_attrs_lower(attr_str: str) -> dict[str, str]:
    return {k.lower(): v for k, v in _parse_attrs(attr_str).items()}


def _is_dangerous_uri(value: str) -> bool:
    unescaped = html_lib.unescape(value or "")
    compact = _CTRL_WS_RE.sub("", unescaped)
    return bool(_DANGEROUS_URI_RE.match(compact))


def _sanitize_tag_match(match: re.Match[str]) -> str:
    slash_prefix = (match.group(1) or "").strip()
    tag_name = match.group(2)
    attr_str = match.group(3) or ""
    self_close = match.group(4) or ""
    if slash_prefix:
        return f"</{tag_name}>"

    kept_attrs: list[str] = []
    for attr_match in _ATTR_RE.finditer(attr_str):
        raw_name = attr_match.group(1)
        lower_name = raw_name.lower()
        if lower_name.startswith("on"):
            continue
        if attr_match.group(2) is not None:
            val = attr_match.group(2)
            quote = '"'
        elif attr_match.group(3) is not None:
            val = attr_match.group(3)
            quote = "'"
        elif attr_match.group(4) is not None:
            val = attr_match.group(4)
            quote = '"'
        else:
            kept_attrs.append(raw_name)
            continue

        if lower_name in _URL_ATTRS and _is_dangerous_uri(val):
            continue
        if lower_name == "style" and _DANGEROUS_STYLE_RE.search(html_lib.unescape(val)):
            continue
        kept_attrs.append(f"{raw_name}={quote}{val}{quote}")

    attr_joined = f" {' '.join(kept_attrs)}" if kept_attrs else ""
    close_joined = " /" if self_close else ""
    return f"<{tag_name}{attr_joined}{close_joined}>"


def _strip_sprite_containers(svg_text: str) -> str:
    """Remove ``<defs>``, ``<symbol>``, and non-rendered container blocks for map detection."""
    cleaned = _SVG_DEFS_RE.sub("", svg_text)
    cleaned = _SVG_SYMBOL_RE.sub("", cleaned)
    cleaned = _SVG_META_CONTAINER_RE.sub("", cleaned)
    return cleaned


def _is_candidate_map_svg(svg_text: str) -> bool:
    """Return True if ``svg_text`` looks like a real map SVG (not an icon sprite or extension SVG)."""
    if not svg_text or "<svg" not in svg_text.lower():
        return False
    open_match = _SVG_OPEN_TAG_RE.search(svg_text)
    if not open_match:
        return False
    raw_open_attrs = open_match.group(1) or ""
    if _EXTENSION_SVG_MARKER_RE.search(raw_open_attrs):
        return False
    attrs = _parse_attrs_lower(raw_open_attrs)
    width = attrs.get("width", "")
    height = attrs.get("height", "")
    if (width and _ZERO_DIM_ATTR_RE.match(width)) or (height and _ZERO_DIM_ATTR_RE.match(height)):
        return False
    style = attrs.get("style", "")
    if style and _ZERO_DIM_STYLE_RE.search(style):
        return False
    if _EXTENSION_ATTR_RE.search(svg_text):
        return False

    visible_body = _strip_sprite_containers(svg_text)
    if not _SVG_DRAWABLE_SHAPE_RE.search(visible_body):
        return False
    if not _index_svg_elements(visible_body):
        return False
    return True


def _extract_svg_blocks(html_text: str) -> list[str]:
    """Extract top-level inline ``<svg>...</svg>`` blocks respecting nesting."""
    # Exclude browser-extension shadow DOM templates (e.g. Immersive Translate).
    searchable = _SHADOW_TEMPLATE_RE.sub("", html_text)
    blocks: list[str] = []
    depth = 0
    start_idx = -1
    for match in _SVG_TOKEN_RE.finditer(searchable):
        token = match.group(0)
        is_close = (match.group(1) or "").strip() == "/"
        is_self_close = token.rstrip().endswith("/>")
        if is_close:
            if depth > 0:
                depth -= 1
                if depth == 0 and start_idx >= 0:
                    blocks.append(searchable[start_idx : match.end()])
                    start_idx = -1
        elif is_self_close:
            if depth == 0:
                blocks.append(token)
        else:
            if depth == 0:
                start_idx = match.start()
            depth += 1
    return blocks


def _score_svg_block(svg_text: str) -> tuple[int, int, int]:
    id_count = 0
    shape_count = 0
    for match in _SVG_ELEMENT_RE.finditer(svg_text):
        tag = match.group(1).lower().split(":")[-1]
        if tag in _SVG_SHAPE_TAGS:
            shape_count += 1
        attrs = _parse_attrs_lower(match.group(2))
        if attrs.get("id", "").strip():
            id_count += 1
    return (id_count, shape_count, len(svg_text))


def _index_svg_elements(clean_svg: str) -> list[dict[str, str]]:
    """Index SVG elements that carry an ``id`` attribute along with label metadata."""
    elements: list[dict[str, str]] = []
    pos = 0
    length = len(clean_svg)
    while pos < length:
        match = _SVG_ELEMENT_RE.search(clean_svg, pos)
        if not match:
            break
        raw_tag = match.group(1)
        tag = raw_tag.lower().split(":")[-1]
        attrs = _parse_attrs_lower(match.group(2))
        self_close = bool(match.group(3))
        pos = match.end()

        elem_id = attrs.get("id", "").strip()
        if not elem_id or tag in _SVG_SKIP_TAGS:
            continue

        title_text = ""
        if not self_close:
            # Look only inside the immediate element body for a <title>...</title> child.
            close_re = re.compile(rf"</\s*{re.escape(raw_tag)}\s*>", re.IGNORECASE)
            close_match = close_re.search(clean_svg, pos)
            inner = clean_svg[pos : close_match.start()] if close_match else ""
            # Avoid stealing a child element's <title> inside a large <g> container.
            if tag == "g":
                first_shape = re.search(
                    r"<\s*(?:path|polygon|circle|rect|ellipse|polyline|line|g)\b",
                    inner,
                    re.IGNORECASE,
                )
                title_scope = inner[: first_shape.start()] if first_shape else inner
            else:
                title_scope = inner
            t_match = _TITLE_RE.search(title_scope)
            if t_match:
                title_text = _strip_html_text(t_match.group(1))

        data_name = (
            attrs.get("data-name")
            or attrs.get("data-country")
            or attrs.get("data-label")
            or attrs.get("data-title")
            or ""
        ).strip()
        aria_label = (attrs.get("aria-label") or "").strip()
        code = (
            attrs.get("data-code")
            or attrs.get("data-iso")
            or attrs.get("data-iso2")
            or attrs.get("data-iso3")
            or ""
        ).strip()
        if not code and _ISO_CODE_RE.match(elem_id):
            code = elem_id.upper()

        elements.append(
            {
                "id": elem_id,
                "tag": tag,
                "data_name": data_name,
                "aria_label": aria_label,
                "title_text": title_text,
                "code": code.upper() if code and _ISO_CODE_RE.match(code) else code,
            }
        )
    return elements


def _extract_balanced_json(text: str, start_idx: int) -> str | None:
    """Extract a balanced JSON object or array starting at ``start_idx``."""
    n = len(text)
    while start_idx < n and text[start_idx].isspace():
        start_idx += 1
    if start_idx >= n or text[start_idx] not in "{[":
        return None
    open_ch = text[start_idx]
    close_ch = "}" if open_ch == "{" else "]"
    depth = 0
    in_str: str | None = None
    escape = False
    for idx in range(start_idx, n):
        ch = text[idx]
        if in_str is not None:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == in_str:
                in_str = None
            continue
        if ch in ('"', "'"):
            in_str = ch
        elif ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return text[start_idx : idx + 1]
    return None


def _try_parse_json(raw: str) -> Any | None:
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return None


def _find_answers_arrays(node: Any) -> list[list[dict[str, Any]]]:
    """Recursively locate candidate ``answers`` arrays inside parsed JSON."""
    found: list[list[dict[str, Any]]] = []
    if isinstance(node, dict):
        # Prioritize common JetPunk nesting paths first.
        for key in ("quiz", "data", "page", "props", "pageProps", "initialState"):
            if key in node:
                found.extend(_find_answers_arrays(node[key]))
        answers = node.get("answers")
        if isinstance(answers, list) and any(isinstance(x, dict) for x in answers):
            found.append([x for x in answers if isinstance(x, dict)])
        for key, val in node.items():
            if key in ("answers", "quiz", "data", "page", "props", "pageProps", "initialState"):
                continue
            if isinstance(val, (dict, list)):
                found.extend(_find_answers_arrays(val))
    elif isinstance(node, list):
        for item in node:
            if isinstance(item, dict):
                found.extend(_find_answers_arrays(item))
    return found


def _compact_typein_key(text: str) -> str:
    return _TYPEIN_KEY_STRIP_RE.sub("", str(text or "")).upper()


def _find_recommended_typeins(node: Any) -> dict[str, list[Any]]:
    """Recursively locate and merge ``recommendedTypeins`` maps in parsed JSON."""
    merged: dict[str, list[Any]] = {}
    if isinstance(node, dict):
        for key in ("recommendedTypeins", "recommended_typeins"):
            val = node.get(key)
            if isinstance(val, dict):
                for rk, rv in val.items():
                    if isinstance(rv, list):
                        norm_key = _compact_typein_key(rk)
                        if norm_key:
                            merged.setdefault(norm_key, []).extend(rv)
        for key, val in node.items():
            if key in ("recommendedTypeins", "recommended_typeins"):
                continue
            if isinstance(val, (dict, list)):
                nested = _find_recommended_typeins(val)
                for nk, nv in nested.items():
                    merged.setdefault(nk, []).extend(nv)
    elif isinstance(node, list):
        for item in node:
            if isinstance(item, (dict, list)):
                nested = _find_recommended_typeins(item)
                for nk, nv in nested.items():
                    merged.setdefault(nk, []).extend(nv)
    return merged


def _find_svg_url(node: Any) -> str:
    """Recursively locate a ``svgUrl`` string value in parsed JSON."""
    if isinstance(node, dict):
        for key in ("svgUrl", "svg_url"):
            val = node.get(key)
            if isinstance(val, str) and ".svg" in val.lower():
                return val.strip()
        for key in ("data", "quiz", "page", "props", "pageProps", "initialState"):
            if key in node:
                found = _find_svg_url(node[key])
                if found:
                    return found
        for key, val in node.items():
            if key in ("svgUrl", "svg_url", "data", "quiz", "page", "props", "pageProps", "initialState"):
                continue
            if isinstance(val, (dict, list)):
                found = _find_svg_url(val)
                if found:
                    return found
    elif isinstance(node, list):
        for item in node:
            if isinstance(item, (dict, list)):
                found = _find_svg_url(item)
                if found:
                    return found
    return ""


def _parse_embedded_json_objects(html_text: str) -> tuple[list[Any], list[list[dict[str, Any]]]]:
    """Extract parsed JSON objects and direct ``answers`` arrays from script blocks."""
    parsed_objects: list[Any] = []
    candidate_arrays: list[list[dict[str, Any]]] = []
    for match in _SCRIPT_RE.finditer(html_text):
        attrs = _parse_attrs_lower(match.group(1))
        body = match.group(2) or ""
        script_type = (attrs.get("type") or "").strip().lower()
        script_id = (attrs.get("id") or "").strip().lower()

        if script_type == "application/json" or script_id in (
            "__next_data__",
            "quiz-data",
        ):
            parsed = _try_parse_json(body.strip())
            if parsed is not None:
                parsed_objects.append(parsed)
                candidate_arrays.extend(_find_answers_arrays(parsed))
            continue

        for pat in _JS_ASSIGN_PATTERNS:
            for am in pat.finditer(body):
                raw_json = _extract_balanced_json(body, am.end())
                if not raw_json:
                    continue
                parsed = _try_parse_json(raw_json)
                if parsed is not None:
                    parsed_objects.append(parsed)
                    candidate_arrays.extend(_find_answers_arrays(parsed))

        # Direct fallback for `"answers": [...]` inside mixed JS script blocks.
        for am in _ANSWERS_PROP_RE.finditer(body):
            raw_arr = _extract_balanced_json(body, am.end() - 1)
            if not raw_arr:
                continue
            parsed = _try_parse_json(raw_arr)
            if isinstance(parsed, list) and any(isinstance(x, dict) for x in parsed):
                candidate_arrays.append([x for x in parsed if isinstance(x, dict)])

    return parsed_objects, candidate_arrays


def _extract_svg_url_from_html(html_text: str, parsed_objects: list[Any] | None = None) -> str:
    """Locate a JetPunk map ``svgUrl`` from embedded JSON or ``<link rel='prefetch'>`` tags."""
    if parsed_objects:
        for obj in parsed_objects:
            found = _find_svg_url(obj)
            if found:
                return found

    for m in _SVG_URL_PROP_RE.finditer(html_text):
        candidate = html_lib.unescape(m.group(1)).strip()
        if candidate:
            return candidate

    for m in _LINK_TAG_RE.finditer(html_text):
        attrs = _parse_attrs_lower(m.group(1))
        rel = (attrs.get("rel") or "").lower()
        href = (attrs.get("href") or "").strip()
        if not href or ".svg" not in href.lower():
            continue
        if "prefetch" in rel or ("preload" in rel and (attrs.get("as") or "").lower() in ("image", "")):
            return href
    return ""


def _resolve_svg_url(raw_svg_url: str, source_ref: str = "") -> str:
    """Resolve a potentially relative ``svgUrl`` to an absolute HTTP(S) URL."""
    clean = str(raw_svg_url or "").strip()
    if not clean:
        return ""
    if clean.startswith("//"):
        return f"https:{clean}"
    parsed = urlparse(clean)
    if parsed.scheme.lower() in ("http", "https") and parsed.netloc:
        return clean
    base = _DEFAULT_JETPUNK_ORIGIN
    src_parsed = urlparse(str(source_ref or "").strip())
    if src_parsed.scheme.lower() in ("http", "https") and src_parsed.netloc:
        base = f"{src_parsed.scheme}://{src_parsed.netloc}"
    return urljoin(base, clean)


def _clean_recommended_typein_item(raw: Any) -> str:
    """Extract a clean string alias from a JetPunk ``recommendedTypeins`` entry."""
    if isinstance(raw, dict):
        mode = str(raw.get("mode") or "").strip().lower()
        val = (
            raw.get("val")
            or raw.get("value")
            or raw.get("text")
            or raw.get("display")
            or raw.get("name")
            or raw.get("pattern")
            or ""
        )
        if mode == "r":
            text = _strip_html_text(str(val or ""))
            if not text:
                return ""
            if text.startswith("^") and text.endswith("$"):
                inner = text[1:-1].strip()
                if inner and not _REGEX_META_RE.search(inner) and "^" not in inner and "$" not in inner:
                    return inner
                return ""
            if "^" in text or "$" in text or _REGEX_META_RE.search(text):
                return ""
            return text
    return _clean_alias_value(raw)


def _clean_alias_value(raw: Any) -> str:
    if isinstance(raw, dict):
        raw = (
            raw.get("val")
            or raw.get("value")
            or raw.get("text")
            or raw.get("display")
            or raw.get("name")
            or raw.get("pattern")
            or ""
        )
    text = _strip_html_text(str(raw or ""))
    if not text:
        return ""
    if text.startswith("^") and text.endswith("$"):
        inner = text[1:-1].strip()
        if inner and not _REGEX_META_RE.search(inner):
            return inner
    if _REGEX_META_RE.search(text):
        return ""
    return text


def _dedupe_aliases(canonical: str, raw_aliases: list[str]) -> list[str]:
    canon_norm = normalize_alias(canonical)
    seen: set[str] = {canon_norm} if canon_norm else set()
    cleaned: list[str] = []
    for raw in raw_aliases:
        val = _strip_html_text(str(raw or ""))
        norm = normalize_alias(val)
        if not val or not norm or norm in seen:
            continue
        seen.add(norm)
        cleaned.append(val)
    return cleaned


def _dedupe_strings(values: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for v in values:
        clean = str(v or "").strip()
        if clean and clean not in seen:
            seen.add(clean)
            out.append(clean)
    return out


class _SvgMatcher:
    """Resolve region IDs or country names/codes to SVG element IDs."""

    def __init__(self, svg_elements: list[dict[str, str]]) -> None:
        self.elements = svg_elements
        self.exact_ids: dict[str, str] = {}
        self.lower_ids: dict[str, str] = {}
        self.by_code: dict[str, list[str]] = {}
        self.by_name: dict[str, list[str]] = {}

        for el in svg_elements:
            eid = el["id"]
            self.exact_ids[eid] = eid
            self.lower_ids.setdefault(eid.lower(), eid)

            code = (el.get("code") or "").strip().upper()
            if code:
                self.by_code.setdefault(code, []).append(eid)

            for label in (el.get("data_name"), el.get("aria_label"), el.get("title_text")):
                norm = normalize_alias(label or "")
                if norm:
                    self.by_name.setdefault(norm, []).append(eid)

    def match_id(self, candidate: str) -> str | None:
        clean = str(candidate or "").strip()
        if not clean:
            return None
        if clean in self.exact_ids:
            return self.exact_ids[clean]
        low = clean.lower()
        if low in self.lower_ids:
            return self.lower_ids[low]
        for prefix in ("country-", "region-", "path-", "id-"):
            if f"{prefix}{low}" in self.lower_ids:
                return self.lower_ids[f"{prefix}{low}"]
            if low.startswith(prefix) and low[len(prefix) :] in self.lower_ids:
                return self.lower_ids[low[len(prefix) :]]
        return None

    def resolve_region_ids(
        self,
        *,
        explicit_ids: list[str],
        country_code: str,
        canonical: str,
        aliases: list[str],
    ) -> list[str]:
        matched: list[str] = []
        for cand in explicit_ids:
            hit = self.match_id(cand)
            if hit:
                matched.append(hit)
        if matched:
            return _dedupe_strings(matched)

        if country_code:
            code_hits = self.by_code.get(country_code.upper(), [])
            if code_hits:
                return _dedupe_strings(code_hits)

        for name in [canonical, *aliases]:
            norm = normalize_alias(name)
            if norm and norm in self.by_name:
                return _dedupe_strings(self.by_name[norm])

        # Last-chance check if canonical itself matches an SVG element id.
        id_hit = self.match_id(canonical)
        if id_hit:
            return [id_hit]
        return []


def _extract_from_embedded_json(
    html_text: str,
    matcher: _SvgMatcher,
    warnings: list[str],
    *,
    parsed_objects: list[Any] | None = None,
    candidate_arrays: list[list[dict[str, Any]]] | None = None,
) -> list[dict[str, Any]]:
    if parsed_objects is None or candidate_arrays is None:
        parsed_objects, candidate_arrays = _parse_embedded_json_objects(html_text)

    if not candidate_arrays:
        return []

    recommended_typeins: dict[str, list[Any]] = {}
    for obj in parsed_objects:
        found = _find_recommended_typeins(obj)
        for nk, nv in found.items():
            recommended_typeins.setdefault(nk, []).extend(nv)

    best_array = max(candidate_arrays, key=len)
    regions: list[dict[str, Any]] = []
    for entry in best_array:
        canonical = ""
        for key in ("display", "answer", "name", "text", "label", "title"):
            val = entry.get(key)
            if isinstance(val, str) and _strip_html_text(val):
                canonical = _strip_html_text(val)
                break
        if not canonical:
            continue

        raw_aliases: list[str] = []
        for key in ("typeins", "aliases", "alts", "alternates", "accepted"):
            val = entry.get(key)
            if isinstance(val, list):
                for item in val:
                    cleaned = _clean_alias_value(item)
                    if cleaned:
                        raw_aliases.append(cleaned)
            elif isinstance(val, str):
                cleaned = _clean_alias_value(val)
                if cleaned:
                    raw_aliases.append(cleaned)
        if isinstance(entry.get("typein"), str):
            cleaned = _clean_alias_value(entry["typein"])
            if cleaned:
                raw_aliases.append(cleaned)

        typein_key = _compact_typein_key(canonical)
        if typein_key and typein_key in recommended_typeins:
            for item in recommended_typeins[typein_key]:
                cleaned = _clean_recommended_typein_item(item)
                if cleaned:
                    raw_aliases.append(cleaned)

        clean_aliases = _dedupe_aliases(canonical, raw_aliases)

        hint = ""
        for key in ("hint", "clue", "prompt", "question", "capital", "description", "desc"):
            val = entry.get(key)
            if isinstance(val, str) and _strip_html_text(val):
                hint = _strip_html_text(val)
                break

        country_code = ""
        for key in ("country_code", "iso_code", "iso2", "iso3", "iso", "code", "alpha2", "alpha3"):
            val = entry.get(key)
            if isinstance(val, str) and val.strip():
                stripped = val.strip()
                if _ISO_CODE_RE.match(stripped):
                    country_code = stripped.upper()
                    break

        explicit_svg_ids: list[str] = []
        explicit_keys = (
            "path",
            "paths",
            "svg_id",
            "svgId",
            "svg_ids",
            "svgIds",
            "region_id",
            "regionId",
            "region_ids",
            "regionIds",
            "element_id",
            "elementId",
            "map_id",
            "mapId",
            "path_id",
            "pathId",
            "path_ids",
            "target",
            "targets",
        )
        for key in explicit_keys:
            val = entry.get(key)
            if isinstance(val, str) and val.strip():
                explicit_svg_ids.append(val.strip())
            elif isinstance(val, list):
                explicit_svg_ids.extend(
                    str(v).strip() for v in val if isinstance(v, str) and str(v).strip()
                )

        # Also test non-numeric `id` / `code` as potential SVG id hints.
        fallback_ids = list(explicit_svg_ids)
        for key in ("id", "code", "iso", "iso2", "iso3", "country_code"):
            val = entry.get(key)
            if isinstance(val, str) and val.strip() and not val.strip().isdigit():
                fallback_ids.append(val.strip())

        region_ids = matcher.resolve_region_ids(
            explicit_ids=fallback_ids,
            country_code=country_code,
            canonical=canonical,
            aliases=clean_aliases,
        )
        if not region_ids:
            if explicit_svg_ids:
                region_ids = _dedupe_strings(explicit_svg_ids)
                warnings.append(
                    f"Region '{canonical}' explicit SVG id(s) {region_ids} not found in inline SVG."
                )
            else:
                warnings.append(
                    f"Skipped embedded JSON answer '{canonical}': no matching SVG region id found."
                )
                continue

        regions.append(
            {
                "canonical": canonical,
                "aliases": clean_aliases,
                "hint": hint,
                "region_ids": region_ids,
                "country_code": country_code,
            }
        )
    return regions


class _TableParser(HTMLParser):
    """Lightweight HTML table extractor preserving ``data-*`` attributes."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[list[dict[str, Any]]] = []
        self._in_table = False
        self._current_table: list[dict[str, Any]] = []
        self._in_row = False
        self._row_attrs: dict[str, str] = {}
        self._cells: list[dict[str, Any]] = []
        self._in_cell = False
        self._cell_tag = ""
        self._cell_attrs: dict[str, str] = {}
        self._cell_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        low = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if low == "table":
            self._in_table = True
            self._current_table = []
        elif low == "tr" and self._in_table:
            self._in_row = True
            self._row_attrs = attr_map
            self._cells = []
        elif low in ("td", "th") and self._in_row:
            self._in_cell = True
            self._cell_tag = low
            self._cell_attrs = attr_map
            self._cell_text = []

    def handle_data(self, data: str) -> None:
        if self._in_cell:
            self._cell_text.append(data)

    def handle_endtag(self, tag: str) -> None:
        low = tag.lower()
        if low in ("td", "th") and self._in_cell:
            text = _WS_RE.sub(" ", "".join(self._cell_text)).strip()
            self._cells.append(
                {
                    "tag": self._cell_tag,
                    "attrs": self._cell_attrs,
                    "text": text,
                }
            )
            self._in_cell = False
        elif low == "tr" and self._in_row:
            if self._cells:
                self._current_table.append(
                    {"attrs": self._row_attrs, "cells": self._cells}
                )
            self._in_row = False
        elif low == "table" and self._in_table:
            if self._current_table:
                self.tables.append(self._current_table)
            self._in_table = False


def _extract_from_tables(
    html_text: str, matcher: _SvgMatcher, warnings: list[str]
) -> list[dict[str, Any]]:
    parser = _TableParser()
    parser.feed(html_text)
    if not parser.tables:
        return []

    best_regions: list[dict[str, Any]] = []
    for table in parser.tables:
        name_col: int | None = None
        hint_col: int | None = None
        id_col: int | None = None
        alias_col: int | None = None
        code_col: int | None = None

        first_row = table[0]
        if all(c["tag"] == "th" for c in first_row["cells"]):
            for idx, cell in enumerate(first_row["cells"]):
                header = cell["text"].lower()
                if any(k in header for k in ("svg", "region id", "map id", "path id")) or header == "id":
                    id_col = idx
                elif any(k in header for k in ("alias", "alt", "accept", "typein")):
                    alias_col = idx
                elif any(k in header for k in ("hint", "clue", "capital", "prompt", "desc")):
                    hint_col = idx
                elif any(k in header for k in ("iso", "code")):
                    code_col = idx
                elif any(k in header for k in ("country", "region", "name", "answer", "territory")):
                    name_col = idx
            data_rows = table[1:]
        else:
            data_rows = table

        regions: list[dict[str, Any]] = []
        for row in data_rows:
            cells = row["cells"]
            if not cells:
                continue
            row_attrs = row["attrs"]
            merged_attrs = dict(row_attrs)
            for c in cells:
                for k, v in c["attrs"].items():
                    if k.startswith("data-") and k not in merged_attrs and v:
                        merged_attrs[k] = v

            canonical = ""
            if name_col is not None and name_col < len(cells):
                canonical = cells[name_col]["text"].strip()
            if not canonical:
                canonical = (
                    merged_attrs.get("data-name")
                    or merged_attrs.get("data-country")
                    or ""
                ).strip()
            if not canonical:
                for idx, cell in enumerate(cells):
                    if idx in (id_col, code_col, alias_col):
                        continue
                    if cell["text"].strip():
                        canonical = cell["text"].strip()
                        break
            if not canonical:
                continue

            hint = (
                cells[hint_col]["text"].strip()
                if hint_col is not None and hint_col < len(cells)
                else ""
            )

            raw_aliases: list[str] = []
            if alias_col is not None and alias_col < len(cells):
                raw_aliases.extend(
                    part.strip()
                    for part in re.split(r"[,;/|]", cells[alias_col]["text"])
                    if part.strip()
                )
            if merged_attrs.get("data-aliases"):
                raw_aliases.extend(
                    part.strip()
                    for part in re.split(r"[,;/|]", merged_attrs["data-aliases"])
                    if part.strip()
                )
            clean_aliases = _dedupe_aliases(canonical, raw_aliases)

            country_code = ""
            code_cand = (
                cells[code_col]["text"].strip()
                if code_col is not None and code_col < len(cells)
                else ""
            ) or (merged_attrs.get("data-code") or merged_attrs.get("data-iso") or "").strip()
            if code_cand and _ISO_CODE_RE.match(code_cand):
                country_code = code_cand.upper()

            explicit_ids: list[str] = []
            for key in ("data-id", "data-region", "data-region-id", "data-svg-id"):
                val = (merged_attrs.get(key) or "").strip()
                if val:
                    explicit_ids.extend(
                        part.strip() for part in val.split(",") if part.strip()
                    )
            if id_col is not None and id_col < len(cells):
                val = cells[id_col]["text"].strip()
                if val:
                    explicit_ids.extend(
                        part.strip() for part in val.split(",") if part.strip()
                    )

            region_ids = matcher.resolve_region_ids(
                explicit_ids=explicit_ids,
                country_code=country_code,
                canonical=canonical,
                aliases=clean_aliases,
            )
            if not region_ids:
                warnings.append(
                    f"Skipped table row '{canonical}': no matching SVG region id found."
                )
                continue

            regions.append(
                {
                    "canonical": canonical,
                    "aliases": clean_aliases,
                    "hint": hint,
                    "region_ids": region_ids,
                    "country_code": country_code,
                }
            )

        if len(regions) > len(best_regions):
            best_regions = regions
    return best_regions


def _extract_from_svg_elements(svg_elements: list[dict[str, str]]) -> list[dict[str, Any]]:
    grouped: dict[str, dict[str, Any]] = {}
    order: list[str] = []

    for el in svg_elements:
        eid = el["id"]
        if eid.lower() in _SVG_SKIP_IDS:
            continue
        display_name = (
            el.get("data_name") or el.get("aria_label") or el.get("title_text") or ""
        ).strip()
        if not display_name:
            continue
        norm = normalize_alias(display_name)
        if not norm:
            continue
        code = (el.get("code") or "").strip().upper()
        if norm not in grouped:
            grouped[norm] = {
                "canonical": display_name,
                "aliases": [],
                "hint": "",
                "region_ids": [eid],
                "country_code": code if code and _ISO_CODE_RE.match(code) else "",
            }
            order.append(norm)
        else:
            if eid not in grouped[norm]["region_ids"]:
                grouped[norm]["region_ids"].append(eid)
            if not grouped[norm]["country_code"] and code and _ISO_CODE_RE.match(code):
                grouped[norm]["country_code"] = code

    return [grouped[k] for k in order]


def _extract_title(html_text: str, title_override: str) -> str:
    override = str(title_override or "").strip()
    if override:
        return override
    h1_match = _H1_RE.search(html_text)
    if h1_match:
        h1_text = _strip_html_text(h1_match.group(1))
        if h1_text:
            return h1_text
    title_match = _TITLE_RE.search(html_text)
    if title_match:
        t_text = _strip_html_text(title_match.group(1))
        t_text = re.sub(r"\s*[-|]\s*JetPunk\s*$", "", t_text, flags=re.IGNORECASE).strip()
        if t_text:
            return t_text
    return "Imported JetPunk Map Quiz"


# ---------------------------------------------------------------------------
# Importer Plugin
# ---------------------------------------------------------------------------


class JetPunkImporter(QuizImporterPlugin):
    """Read-only JetPunk map quiz importer producing ``QuizImportPayload`` v1."""

    source_type = "jetpunk"
    display_name = "JetPunk Map Importer"

    def fetch_url(self, url: str, *, timeout: float = 15.0) -> str:
        """Fetch a JetPunk page using HTTP GET only.

        Immediately raises :class:`JetPunkAntiBotError` on HTTP 403/429/503 or
        when Cloudflare / Turnstile / CAPTCHA challenge markers appear.
        """
        clean_url = str(url or "").strip()
        parsed = urlparse(clean_url)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
            raise QuizValidationError(
                f"Invalid URL {clean_url!r}: only http:// and https:// URLs are supported."
            )

        try:
            response = httpx.get(
                clean_url,
                timeout=timeout,
                follow_redirects=True,
                headers=dict(_DEFAULT_HEADERS),
            )
        except httpx.HTTPError as exc:
            raise QuizError(
                f"Failed to fetch JetPunk URL {clean_url!r}: {exc}",
                code="FETCH_ERROR",
                details={"url": clean_url},
            ) from exc

        if response.status_code in _ANTIBOT_STATUS_CODES:
            raise JetPunkAntiBotError(
                url=clean_url,
                status_code=response.status_code,
            )

        html_text = response.text or ""
        marker = _detect_antibot_marker(html_text)
        if marker:
            raise JetPunkAntiBotError(
                url=clean_url,
                status_code=response.status_code,
                marker=marker,
            )

        if response.status_code >= 400:
            raise QuizError(
                f"JetPunk server returned HTTP {response.status_code} for {clean_url!r}",
                code="FETCH_ERROR",
                details={"url": clean_url, "status_code": response.status_code},
            )

        if not html_text.strip():
            raise QuizValidationError(f"Fetched HTML page is empty: {clean_url!r}")
        return html_text

    def sanitize_svg(self, svg_text: str) -> str:
        """Strip executable or unsafe SVG constructs while preserving map geometry."""
        raw = str(svg_text or "").strip()
        if not raw:
            return ""
        cleaned = _HTML_COMMENT_RE.sub("", raw)
        cleaned = _DANGEROUS_SVG_TAGS_RE.sub("", cleaned)
        cleaned = _DANGEROUS_SVG_VOID_RE.sub("", cleaned)
        cleaned = _TAG_RE.sub(_sanitize_tag_match, cleaned)
        return cleaned.strip()

    def _find_sibling_svg(
        self, html_path: Path, target_filename: str
    ) -> tuple[str, Path | None]:
        """Tier 2: Look for a map SVG in ``<stem>_files/`` or the HTML's directory."""
        files_dir = html_path.parent / f"{html_path.stem}_files"
        search_dirs: list[Path] = []
        if files_dir.is_dir():
            search_dirs.append(files_dir)
        if html_path.parent.is_dir():
            search_dirs.append(html_path.parent)

        # 2a. Exact filename match against svgUrl basename (case-insensitive).
        if target_filename:
            target_low = target_filename.lower()
            for directory in search_dirs:
                try:
                    entries = sorted(directory.iterdir(), key=lambda p: p.name.lower())
                except OSError:
                    continue
                for entry in entries:
                    if not entry.is_file() or entry.suffix.lower() != ".svg":
                        continue
                    if entry.name.lower() == target_low:
                        try:
                            raw = entry.read_text(encoding="utf-8", errors="replace")
                        except OSError:
                            continue
                        clean = self.sanitize_svg(raw)
                        if _is_candidate_map_svg(clean):
                            return clean, entry

        # 2b. Any map-like .svg in <stem>_files/ (scored by region ids & shapes).
        if files_dir.is_dir():
            candidates: list[tuple[tuple[int, int, int], str, Path]] = []
            try:
                entries = sorted(files_dir.iterdir(), key=lambda p: p.name.lower())
            except OSError:
                entries = []
            for entry in entries:
                if not entry.is_file() or entry.suffix.lower() != ".svg":
                    continue
                try:
                    raw = entry.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                clean = self.sanitize_svg(raw)
                if _is_candidate_map_svg(clean):
                    candidates.append((_score_svg_block(clean), clean, entry))
            if candidates:
                _, best_clean, best_path = max(candidates, key=lambda item: item[0])
                return best_clean, best_path

        # 2c. Sibling map-like .svg in the same directory (only if strongly map-like).
        if html_path.parent.is_dir():
            candidates = []
            try:
                entries = sorted(html_path.parent.iterdir(), key=lambda p: p.name.lower())
            except OSError:
                entries = []
            for entry in entries:
                if not entry.is_file() or entry.suffix.lower() != ".svg":
                    continue
                try:
                    raw = entry.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                clean = self.sanitize_svg(raw)
                if not _is_candidate_map_svg(clean):
                    continue
                score = _score_svg_block(clean)
                if score[0] >= 5 or entry.stem.lower() == html_path.stem.lower():
                    candidates.append((score, clean, entry))
            if candidates:
                _, best_clean, best_path = max(candidates, key=lambda item: item[0])
                return best_clean, best_path

        return "", None

    def _fetch_remote_svg(
        self, svg_url: str, warnings: list[str], *, timeout: float = 10.0
    ) -> str:
        """Tier 3: Single read-only HTTP GET for ``svgUrl``; never bypasses anti-bot."""
        if not svg_url:
            return ""
        parsed = urlparse(svg_url)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
            return ""
        headers = {
            **dict(_DEFAULT_HEADERS),
            "Accept": "image/svg+xml,text/xml,application/xml;q=0.9,*/*;q=0.8",
        }
        try:
            response = httpx.get(
                svg_url,
                timeout=timeout,
                follow_redirects=True,
                headers=headers,
            )
        except httpx.HTTPError as exc:
            warnings.append(f"Failed to fetch map SVG from '{svg_url}': {exc}")
            return ""

        if response.status_code in _ANTIBOT_STATUS_CODES:
            warnings.append(
                f"Map SVG fetch blocked (HTTP {response.status_code}) at '{svg_url}'; skipped without retrying."
            )
            return ""

        body = response.text or ""
        if _detect_antibot_marker(body):
            warnings.append(
                f"Map SVG fetch encountered anti-bot challenge at '{svg_url}'; skipped without retrying."
            )
            return ""

        if response.status_code >= 400 or not body.strip():
            warnings.append(
                f"Map SVG fetch returned HTTP {response.status_code} for '{svg_url}'."
            )
            return ""

        clean = self.sanitize_svg(body)
        if not _is_candidate_map_svg(clean):
            warnings.append(f"Fetched SVG from '{svg_url}' is not a valid map SVG.")
            return ""
        return clean

    def _resolve_map_svg(
        self,
        html_text: str,
        *,
        svg_url: str,
        html_path: Path | None,
        svg_path: Path | None,
        allow_network_svg: bool,
        warnings: list[str],
    ) -> tuple[str, str]:
        """Resolve map SVG via 4-tier fallback chain, returning ``(clean_svg, svg_source)``."""
        # Tier 1: Inline map <svg> in HTML (excluding icon sprites & extension SVGs).
        inline_blocks = _extract_svg_blocks(html_text)
        map_candidates: list[tuple[tuple[int, int, int], str]] = []
        for block in inline_blocks:
            clean = self.sanitize_svg(block)
            if _is_candidate_map_svg(clean):
                map_candidates.append((_score_svg_block(clean), clean))
        if map_candidates:
            _, best_inline = max(map_candidates, key=lambda item: item[0])
            return best_inline, "inline"

        # Tier 2: Sibling saved assets folder (<stem>_files/ or same directory).
        if html_path is not None:
            target_filename = Path(urlparse(svg_url).path).name if svg_url else ""
            sibling_svg, sibling_path = self._find_sibling_svg(html_path, target_filename)
            if sibling_svg and sibling_path is not None:
                warnings.append(f"Loaded map SVG from sibling local file: {sibling_path.name}")
                return sibling_svg, "sibling_file"

        # Tier 3: Single read-only HTTP GET to resolved svgUrl.
        if allow_network_svg and svg_url:
            remote_svg = self._fetch_remote_svg(svg_url, warnings)
            if remote_svg:
                warnings.append(f"Loaded map SVG via read-only GET from: {svg_url}")
                return remote_svg, "remote_svg_url"

        # Tier 4: Explicit caller-supplied local svg_path.
        if svg_path is not None:
            if not svg_path.exists() or not svg_path.is_file():
                raise QuizValidationError(f"Local SVG file not found: {svg_path}")
            if svg_path.suffix.lower() not in _ALLOWED_SVG_SUFFIXES:
                raise QuizValidationError(
                    f"Unsupported SVG file type {svg_path.suffix!r}; only .svg files are allowed."
                )
            raw_svg = svg_path.read_text(encoding="utf-8", errors="replace")
            clean_local = self.sanitize_svg(raw_svg)
            if not clean_local or "<svg" not in clean_local.lower():
                raise QuizValidationError(
                    f"Provided local SVG file is invalid after sanitization: {svg_path}"
                )
            warnings.append(f"Loaded map SVG from provided local file: {svg_path.name}")
            return clean_local, "local_svg_path"

        raise JetPunkSvgMissingError(svg_url=svg_url)

    def parse_html(
        self,
        html: str,
        *,
        source_ref: str = "",
        title_override: str = "",
        tags: list[str] | None = None,
        html_path: Path | str | None = None,
        svg_path: Path | str | None = None,
        allow_network_svg: bool = True,
    ) -> tuple[QuizImportPayload, list[str]]:
        """Parse JetPunk or saved local HTML into a ``QuizImportPayload`` v1."""
        html_text = str(html or "")
        if not html_text.strip():
            raise QuizValidationError("HTML content is empty.")

        warnings: list[str] = []
        title = _extract_title(html_text, title_override)
        parsed_objects, candidate_arrays = _parse_embedded_json_objects(html_text)
        raw_svg_url = _extract_svg_url_from_html(html_text, parsed_objects)
        resolved_svg_url = _resolve_svg_url(raw_svg_url, source_ref=source_ref)

        html_path_obj = Path(html_path) if html_path else None
        svg_path_str = str(svg_path or "").strip()
        svg_path_obj = Path(svg_path_str) if svg_path_str else None

        clean_svg, svg_source = self._resolve_map_svg(
            html_text,
            svg_url=resolved_svg_url,
            html_path=html_path_obj,
            svg_path=svg_path_obj,
            allow_network_svg=allow_network_svg,
            warnings=warnings,
        )

        svg_elements = _index_svg_elements(clean_svg)
        matcher = _SvgMatcher(svg_elements)

        strategy = "embedded_json"
        regions = _extract_from_embedded_json(
            html_text,
            matcher,
            warnings,
            parsed_objects=parsed_objects,
            candidate_arrays=candidate_arrays,
        )
        if not regions:
            table_regions = _extract_from_tables(html_text, matcher, warnings)
            if table_regions:
                regions = table_regions
                strategy = "html_table"
                warnings.append("Used HTML answer table fallback to extract map regions.")
        if not regions:
            svg_regions = _extract_from_svg_elements(svg_elements)
            if svg_regions:
                regions = svg_regions
                strategy = "svg_attributes"
                warnings.append(
                    "Used SVG element attributes (data-name/aria-label/title) fallback to extract map regions."
                )

        if not regions:
            raise QuizValidationError(
                "Could not extract any map region answers from embedded JSON, HTML tables, or SVG attributes."
            )

        today_iso = date.today().isoformat()
        clean_source_ref = str(source_ref or "").strip()
        items: list[QuizItemInput] = []
        cards_by_norm: dict[str, QuizCardInput] = {}

        for idx, reg in enumerate(regions):
            canonical = reg["canonical"]
            aliases = list(reg.get("aliases") or [])
            region_ids = _dedupe_strings(list(reg.get("region_ids") or []))
            primary_id = region_ids[0]
            country_code = str(reg.get("country_code") or "").strip().upper()
            prompt = str(reg.get("hint") or "").strip() or "Locate or name region on map"

            item_payload: dict[str, Any] = {
                "region_id": primary_id,
                "region_ids": region_ids,
                "map_asset_ref": "assets/map.svg",
            }
            if country_code:
                item_payload["country_code"] = country_code

            items.append(
                QuizItemInput(
                    item_order=idx,
                    prompt=prompt,
                    answer_canonical=canonical,
                    aliases=aliases,
                    payload=item_payload,
                    asset_ref="assets/map.svg",
                    card_ref=canonical,
                    card_type="country",
                )
            )

            norm_key = normalize_alias(canonical)
            if norm_key not in cards_by_norm:
                structured: dict[str, Any] = {
                    "facts": [
                        {
                            "label": "Source",
                            "value": clean_source_ref or "JetPunk Local Copy",
                            "as_of": today_iso,
                            "source": "jetpunk",
                        }
                    ]
                }
                if country_code:
                    structured["iso_code"] = country_code
                cards_by_norm[norm_key] = QuizCardInput(
                    card_type="country",
                    canonical_name=canonical,
                    aliases=aliases,
                    structured=structured,
                )
            else:
                existing_card = cards_by_norm[norm_key]
                merged_aliases = _dedupe_aliases(
                    existing_card.canonical_name,
                    [str(a) for a in existing_card.aliases] + aliases,
                )
                existing_card.aliases = merged_aliases
                if country_code and not existing_card.structured.get("iso_code"):
                    existing_card.structured["iso_code"] = country_code

        clean_tags = [str(t).strip() for t in (tags or []) if str(t).strip()]
        description = (
            f"Imported from JetPunk map quiz ({clean_source_ref})"
            if clean_source_ref
            else "Imported from local JetPunk HTML copy"
        )
        deck_meta: dict[str, Any] = {
            "strategy": strategy,
            "map_asset_ref": "assets/map.svg",
            "svg_source": svg_source,
        }
        source_meta: dict[str, Any] = {
            "source_type": "jetpunk",
            "strategy": strategy,
            "source_ref": clean_source_ref,
            "svg_source": svg_source,
            "warnings": list(warnings),
        }
        if resolved_svg_url:
            deck_meta["svg_url"] = resolved_svg_url
            source_meta["svg_url"] = resolved_svg_url

        payload = QuizImportPayload(
            deck=QuizDeckInput(
                title=title,
                description=description,
                question_type="svg_map_click",
                source_type="jetpunk",
                source_ref=clean_source_ref,
                tags=clean_tags,
                meta=deck_meta,
            ),
            items=items,
            cards=list(cards_by_norm.values()),
            assets=[
                QuizAssetInput(
                    ref="assets/map.svg",
                    scope="deck",
                    content_text=clean_svg,
                    mime_type="image/svg+xml",
                )
            ],
            source_meta=source_meta,
        )
        return payload, warnings

    def produce(self, source: Any, **options: Any) -> QuizImportPayload:
        title_override = str(
            options.get("title_override") or options.get("title") or ""
        ).strip()
        tags = options.get("tags")
        source_ref = str(options.get("source_ref") or "").strip()
        svg_path = options.get("svg_path")
        html_path: Path | None = None

        if isinstance(source, Path):
            if not source.is_file():
                raise QuizValidationError(f"Local HTML file not found: {source}")
            if source.suffix.lower() not in _ALLOWED_LOCAL_SUFFIXES:
                raise QuizValidationError(
                    f"Unsupported local file extension {source.suffix!r}; expected .html or .htm"
                )
            html_text = source.read_text(encoding="utf-8", errors="replace")
            ref = source_ref or str(source)
            html_path = source
        elif isinstance(source, str):
            stripped = source.strip()
            parsed = urlparse(stripped)
            if parsed.scheme.lower() in ("http", "https") and parsed.netloc:
                html_text = self.fetch_url(
                    stripped, timeout=float(options.get("timeout", 15.0))
                )
                ref = source_ref or stripped
            elif "<" in stripped:
                html_text = stripped
                ref = source_ref
            else:
                local_path = Path(stripped)
                if local_path.is_file() and local_path.suffix.lower() in _ALLOWED_LOCAL_SUFFIXES:
                    html_text = local_path.read_text(encoding="utf-8", errors="replace")
                    ref = source_ref or str(local_path)
                    html_path = local_path
                else:
                    raise QuizValidationError(
                        "JetPunk source must be an http/https URL, HTML content, or an existing .html/.htm file path."
                    )
        else:
            raise QuizValidationError(
                "JetPunk source must be a URL string, HTML string, or local file Path."
            )

        payload, _warnings = self.parse_html(
            html_text,
            source_ref=ref,
            title_override=title_override,
            tags=list(tags) if tags is not None else None,
            html_path=html_path,
            svg_path=svg_path,
        )
        return payload


# ---------------------------------------------------------------------------
# FastAPI Sub-Router
# ---------------------------------------------------------------------------


class JetPunkFetchUrlRequest(BaseModel):
    url: str
    title: str | None = None
    tags: list[str] | None = None


class JetPunkImportLocalRequest(BaseModel):
    file_path: str | None = None
    svg_path: str | None = None
    html_content: str | None = None
    filename: str | None = None
    source_url: str | None = None
    title: str | None = None
    tags: list[str] | None = None


jetpunk_router = APIRouter(
    prefix="/importers/jetpunk", tags=["quiz-importer-jetpunk"]
)


def _raise_http_for_jetpunk_error(exc: QuizError) -> None:
    detail = {"code": exc.code, "message": str(exc), **exc.details}
    if isinstance(
        exc,
        (JetPunkAntiBotError, JetPunkSvgMissingError, QuizValidationError, QuizIntegrityError),
    ):
        raise HTTPException(status_code=422, detail=detail) from exc
    raise HTTPException(status_code=400, detail=detail) from exc


def _merge_warnings(parser_warnings: list[str], validation_warnings: list[Any]) -> list[str]:
    merged = list(parser_warnings)
    for w in validation_warnings:
        msg = str(getattr(w, "message", w) or "").strip()
        if msg and msg not in merged:
            merged.append(msg)
    return merged


@jetpunk_router.post("/fetch-url")
def api_jetpunk_fetch_url(body: JetPunkFetchUrlRequest) -> dict[str, Any]:
    importer = JetPunkImporter()
    try:
        html_text = importer.fetch_url(body.url)
        payload, parser_warnings = importer.parse_html(
            html_text,
            source_ref=body.url,
            title_override=body.title or "",
            tags=body.tags,
        )
        res = ingest_payload(
            get_db(),
            payload,
            mode="draft",
            channel="importer:jetpunk",
            tool_name="jetpunk_fetch_url",
        )
    except QuizError as exc:
        _raise_http_for_jetpunk_error(exc)

    return {
        "draft_id": res.draft_id,
        "title": payload.deck.title,
        "items_count": len(payload.items),
        "cards_count": len(payload.cards),
        "warnings": _merge_warnings(parser_warnings, res.warnings),
        "source_ref": body.url,
    }


@jetpunk_router.post("/import-local")
def api_jetpunk_import_local(body: JetPunkImportLocalRequest) -> dict[str, Any]:
    importer = JetPunkImporter()
    try:
        file_path_raw = (body.file_path or "").strip()
        svg_path_raw = (body.svg_path or "").strip()
        html_content_raw = body.html_content or ""
        html_path_obj: Path | None = None
        if file_path_raw:
            path = Path(file_path_raw)
            if not path.exists() or not path.is_file():
                raise QuizValidationError(f"Local HTML file not found: {file_path_raw}")
            if path.suffix.lower() not in _ALLOWED_LOCAL_SUFFIXES:
                raise QuizValidationError(
                    f"Unsupported file type {path.suffix!r}; only .html and .htm files are allowed."
                )
            html_text = path.read_text(encoding="utf-8", errors="replace")
            source_ref = (body.source_url or "").strip() or str(path)
            html_path_obj = path
        elif html_content_raw.strip():
            html_text = html_content_raw
            source_ref = (body.source_url or "").strip() or "local://html-paste"
        else:
            raise QuizValidationError(
                "Provide either 'file_path' (.html/.htm) or non-empty 'html_content'."
            )

        payload, parser_warnings = importer.parse_html(
            html_text,
            source_ref=source_ref,
            title_override=body.title or "",
            tags=body.tags,
            html_path=html_path_obj,
            svg_path=svg_path_raw or None,
        )
        res = ingest_payload(
            get_db(),
            payload,
            mode="draft",
            channel="importer:jetpunk",
            tool_name="jetpunk_import_local",
        )
    except QuizError as exc:
        _raise_http_for_jetpunk_error(exc)

    return {
        "draft_id": res.draft_id,
        "title": payload.deck.title,
        "items_count": len(payload.items),
        "cards_count": len(payload.cards),
        "warnings": _merge_warnings(parser_warnings, res.warnings),
        "source_ref": source_ref,
    }
