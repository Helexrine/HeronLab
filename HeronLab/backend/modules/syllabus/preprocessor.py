"""Deterministic syllabus preprocessing: pdf_page anchoring, Stage 1 signals, table repair,
topic-boundary chunking, and PUA / bare LaTeX sanitization (zero LLM dependency)."""
from __future__ import annotations

import html as html_lib
import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from backend.modules.textbook.book_ingestor import PAGE_ANCHOR_RE

# ---------------------------------------------------------------------------
# 1. pdf_page anchoring helpers (NEVER mix printed page numbers!)
# ---------------------------------------------------------------------------


def split_by_pdf_page(raw_md: str) -> dict[int, str]:
    """Split anchored Markdown into {pdf_page: markdown_text} preserving order."""
    if not raw_md:
        return {}
    matches = list(PAGE_ANCHOR_RE.finditer(raw_md))
    if not matches:
        stripped = raw_md.strip()
        return {1: stripped} if stripped else {}

    pages: dict[int, str] = {}
    for idx, match in enumerate(matches):
        pnum = int(match.group(1))
        start = match.start()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(raw_md)
        chunk = raw_md[start:end].strip()
        if pnum in pages and chunk:
            pages[pnum] = f"{pages[pnum]}\n\n{chunk}"
        else:
            pages[pnum] = chunk
    return pages


def _strip_page_anchor(text: str) -> str:
    return PAGE_ANCHOR_RE.sub("", text).strip()


def slice_pdf_page_ranges(
    raw_md: str,
    page_ranges: list[dict[str, Any]],
) -> tuple[str, list[int]]:
    """Extract concatenated Markdown and ordered unique pdf_pages for one or more page ranges."""
    pages = split_by_pdf_page(raw_md)
    if not pages:
        return "", []
    available = sorted(pages.keys())
    chunks: list[str] = []
    used_pages: list[int] = []
    seen: set[int] = set()

    for rng in page_ranges or []:
        if not isinstance(rng, dict):
            continue
        start = int(rng.get("start_pdf_page") or 0)
        end = int(rng.get("end_pdf_page") or start)
        if start <= 0:
            continue
        if end < start:
            start, end = end, start
        for pnum in available:
            if start <= pnum <= end and pnum not in seen:
                seen.add(pnum)
                used_pages.append(pnum)
                body = pages[pnum]
                if body:
                    chunks.append(body)
    return "\n\n".join(chunks).strip(), used_pages


def get_pdf_page_preview(raw_md: str, pdf_page: int, max_chars: int = 1200) -> dict[str, Any]:
    """Return a clean text preview for a single pdf_page."""
    pnum = int(pdf_page)
    pages = split_by_pdf_page(raw_md)
    if pnum not in pages:
        return {"pdf_page": pnum, "exists": False, "text": ""}
    cleaned = _strip_page_anchor(pages[pnum])
    if max_chars > 0 and len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars].rstrip() + "…"
    return {"pdf_page": pnum, "exists": True, "text": cleaned}


# ---------------------------------------------------------------------------
# 2. PUA garbled glyph repair & bare LaTeX wrapping
# ---------------------------------------------------------------------------

_PUA_MAP: dict[str, str] = {
    # Common Symbol / Wingdings / MathType PUA bullets
    "\uf0b7": "•",
    "\uf0a7": "•",
    "\uf076": "•",
    "\uf0fc": "✓",
    "\uf0a0": " ",
    "\uf020": " ",
    # Operators & relations
    "\uf02b": "+",
    "\uf02d": "−",
    "\uf03d": "=",
    "\uf0b1": "±",
    "\uf0b4": "×",
    "\uf0b8": "÷",
    "\uf0d7": "⋅",
    "\uf0b0": "°",
    "\uf0a2": "′",
    "\uf0b2": "″",
    "\uf0a3": "≤",
    "\uf0b3": "≥",
    "\uf0b9": "≠",
    "\uf0bb": "≈",
    "\uf0ba": "≡",
    "\uf0b5": "∝",
    "\uf0a5": "∞",
    "\uf0f2": "∫",
    "\uf0e5": "∑",
    "\uf0d5": "∏",
    "\uf0d6": "√",
    "\uf0b6": "∂",
    "\uf0d1": "∇",
    "\uf0d0": "∠",
    "\uf05e": "⊥",
    "\uf0c5": "⊕",
    "\uf0c4": "⊗",
    # Set theory & logic
    "\uf0c6": "∅",
    "\uf0c7": "∩",
    "\uf0c8": "∪",
    "\uf0cc": "⊂",
    "\uf0cd": "⊆",
    "\uf0ce": "∈",
    "\uf0cf": "∉",
    "\uf0d9": "∧",
    "\uf0da": "∨",
    "\uf0d8": "¬",  # Symbol font; the Wingdings bullet is handled by _PUA_ARROW_BULLET_RE
    # Arrows
    "\uf0ae": "→",
    "\uf0ac": "←",
    "\uf0ab": "↔",
    "\uf0de": "⇒",
    "\uf0dc": "⇐",
    "\uf0db": "⇔",
    # Greek letters (Symbol font PUA offsets)
    "\uf044": "Δ",
    "\uf050": "Π",
    "\uf053": "Σ",
    "\uf057": "Ω",
    "\uf061": "α",
    "\uf062": "β",
    "\uf064": "δ",
    "\uf065": "ε",
    "\uf066": "φ",
    "\uf067": "γ",
    "\uf06c": "λ",
    "\uf06d": "μ",
    "\uf070": "π",
    "\uf071": "θ",
    "\uf072": "ρ",
    "\uf073": "σ",
    "\uf074": "τ",
    "\uf077": "ω",
    "\uf079": "ψ",
    # Generic private-use bullets occasionally emitted by PDF/OCR engines
    "\ue000": "•",
    "\ue001": "•",
    "\ue002": "−",
    "\ue003": "×",
    "\ue004": "÷",
    "\ue005": "≤",
    "\ue006": "≥",
    "\ue007": "≠",
    "\ue008": "→",
    "\ue009": "⇒",
}

_PUA_RE = re.compile(r"[\uE000-\uF8FF]")

# U+F0D8 is ambiguous: an arrow bullet in Wingdings, but logical NOT in the Symbol font.
# Treat it as a bullet only where a list marker can stand (start of a line, list item, quote
# or table cell) and when prose follows, so formulas such as "¬p" or "¬ A ∧ B" are kept.
_PUA_ARROW_BULLET_RE = re.compile(
    r"(?m)(^[ \t>]*(?:[-*+][ \t]+)?|\|[ \t]*|<br\s*/?>[ \t]*)\uf0d8"
    r"(?=[ \t]*(?:$|\||[^\W\d_]{3,}|[\u4e00-\u9fff])"
    r"|[ \t]+(?:\d|[^\W\d_]{2,}|[Aa][ \t]+[^\W\d_]{2,}))"
)

# Protected spans that must NOT be touched by bare LaTeX wrapping
_PROTECTED_RE = re.compile(
    r"(```[\s\S]*?```"
    r"|`[^`\n]+`"
    r"|\$\$[\s\S]*?\$\$"
    r"|\\\[[\s\S]*?\\\]"
    r"|\\\([\s\S]*?\\\)"
    r"|\$(?!\s)(?:\\.|[^$\n\\])+?(?<!\s)\$"
    r"|<a\s+id=[\"']p\d+[\"']\s*>\s*</a>)",
    flags=re.IGNORECASE,
)

# Balanced 1-level-nested braces for \frac{...}{...}, \sqrt{...}, etc.
_BRACED = r"\{(?:[^{}]|\{[^{}]*\})*\}"
_OPT_BRACKET = r"(?:\[[^\[\]]*\])?"
_SCRIPTS = r"(?:(?:_|\^)(?:" + _BRACED + r"|[A-Za-z0-9+\-\\]+))*"

_BARE_LATEX_RE = re.compile(
    r"(?<![A-Za-z\\])("
    # Two-argument commands
    r"\\(?:d?frac|t?frac|binom)" + _BRACED + r"\s*" + _BRACED + _SCRIPTS
    # One-argument commands
    + r"|\\(?:sqrt|vec|hat|bar|tilde|dot|ddot|overline|underline|mathbf|mathbb|mathrm|mathcal|text)"
    + _OPT_BRACKET + _BRACED + _SCRIPTS
    # Big operators / trig / log functions with optional limits/scripts/arg
    + r"|\\(?:i{1,3}nt|oint|sum|prod|lim|limsup|liminf|sin|cos|tan|cot|sec|csc|arcsin|arccos|arctan|sinh|cosh|tanh|ln|log|exp)"
    + r"(?=(?:[_^\s({]|$))" + _SCRIPTS
    # Standalone Greek letters & math symbol commands
    + r"|\\(?:alpha|beta|gamma|delta|epsilon|varepsilon|zeta|eta|theta|vartheta|iota|kappa|lambda|mu|nu|xi|"
    r"pi|varpi|rho|varrho|sigma|varsigma|tau|upsilon|phi|varphi|chi|psi|omega|"
    r"Gamma|Delta|Theta|Lambda|Xi|Pi|Sigma|Upsilon|Phi|Psi|Omega|"
    r"infty|pm|mp|times|div|cdot|cdots|ldots|ddots|dots|leq|le|geq|ge|neq|ne|approx|equiv|sim|propto|"
    r"rightarrow|to|leftarrow|leftrightarrow|Rightarrow|Leftarrow|Leftrightarrow|mapsto|"
    r"in|notin|subset|subseteq|supset|supseteq|cup|cap|setminus|emptyset|varnothing|"
    r"forall|exists|nexists|partial|nabla|angle|triangle|perp|parallel|circ|degree|"
    r"therefore|because|neg|land|lor|oplus|otimes|det|dim|arg|deg|gcd|lcm|mod)"
    + r"(?![A-Za-z])" + _SCRIPTS
    + r")"
)


def sanitize_text_and_latex(text: str) -> tuple[str, list[str]]:
    """Repair Unicode PUA OCR artifacts and wrap bare LaTeX commands in $...$.

    Preserves code fences, inline code, existing $...$/$$...$$ math, and page anchors.
    """
    if not text:
        return "", []
    warnings: list[str] = []

    # Step 1: PUA replacement / removal
    mapped_count = 0
    removed_cps: list[str] = []

    def _replace_pua(match: re.Match[str]) -> str:
        nonlocal mapped_count
        ch = match.group(0)
        if ch in _PUA_MAP:
            mapped_count += 1
            return _PUA_MAP[ch]
        removed_cps.append(f"U+{ord(ch):04X}")
        return ""

    out, bullet_count = _PUA_ARROW_BULLET_RE.subn(r"\1▸", text)
    mapped_count += bullet_count
    out = _PUA_RE.sub(_replace_pua, out)
    if mapped_count:
        warnings.append(f"Repaired {mapped_count} PUA symbol(s) to Unicode glyphs.")
    if removed_cps:
        uniq = sorted(set(removed_cps))
        sample = ", ".join(uniq[:8])
        warnings.append(f"Removed {len(removed_cps)} unmapped PUA character(s): {sample}.")

    # Step 2: Bare LaTeX wrapping outside protected regions
    tokens: list[str] = []

    def _protect(match: re.Match[str]) -> str:
        idx = len(tokens)
        tokens.append(match.group(0))
        return f"\x00HERONPROT{idx}\x00"

    protected = _PROTECTED_RE.sub(_protect, out)

    wrapped_count = 0

    def _wrap_latex(match: re.Match[str]) -> str:
        nonlocal wrapped_count
        expr = match.group(1).strip()
        if not expr:
            return match.group(0)
        wrapped_count += 1
        return f"${expr}$"

    wrapped = _BARE_LATEX_RE.sub(_wrap_latex, protected)
    if wrapped_count:
        warnings.append(f"Wrapped {wrapped_count} bare LaTeX expression(s) in $...$.")

    # Restore protected tokens
    def _restore(match: re.Match[str]) -> str:
        return tokens[int(match.group(1))]

    restored = re.sub(r"\x00HERONPROT(\d+)\x00", _restore, wrapped)
    return restored, warnings


# ---------------------------------------------------------------------------
# 3. Stage 1 deterministic signal extraction
# ---------------------------------------------------------------------------

_ADMIN_KW = (
    "copyright", "contents", "table of contents", "why choose", "introduction",
    "administration", "grade", "contact", "accessibility", "equality", "entries",
    "retake", "changes to this", "how to use", "support and resources",
    "qualification at a glance", "transferable skills", "synoptic", "calculator",
    "malpractice", "resit", "awarding", "prior knowledge", "teaching hours",
    "guided learning",
)

_OVERVIEW_KW = (
    "assessment overview", "assessment objective", "ao1", "ao2", "ao3",
    "appendix 9", "qualification structure", "overview of assessment",
    "paper overview", "assessment structure",
)

_PSEUDO_APPENDIX_RE = re.compile(
    r"^(?:#{1,4}\s*)?(?:\*\*)?(?:appendix\s*2\b|mathematical\s+formulae\b|notation\b|command\s+words?\b|statistical\s+tables?\b)",
    flags=re.IGNORECASE,
)

_PSEUDO_APPENDIX_INLINE_RE = re.compile(
    r"\bappendix\s*2\b|\bmathematical\s+formulae\b|\bcommand\s+words?\b|\bstatistical\s+tables?\b|\bappendix\s+\d+\s*:\s*notation\b",
    flags=re.IGNORECASE,
)

_GLOSSARY_RE = re.compile(r"\bglossary\b", flags=re.IGNORECASE)

_CONTENT_PART_HINT_RE = re.compile(
    r"\b("
    r"core\s+pure(?:\s+mathematics)?(?:\s*\d+)?|"
    r"further\s+pure(?:\s+mathematics)?(?:\s*\d+)?|"
    r"further\s+statistics(?:\s*\d+)?|"
    r"further\s+mechanics(?:\s*\d+)?|"
    r"decision\s+mathematics(?:\s*\d+)?|"
    r"paper\s+[1-4][a-d]?|"
    r"option\s+[1-4][a-d]?|"
    r"subject\s+content"
    r")\b",
    flags=re.IGNORECASE,
)

_PAPER_CODE_RE = re.compile(r"\b(?:paper\s+([1-4][a-d]?)|9[a-z]{2}0/([0-9a-z]{2}))\b", flags=re.IGNORECASE)
_TOPIC_RESET_HEADING_RE = re.compile(
    r"^\s*(?:#{1,4}\s*)?(?:\*\*)?(?:topic\s+)?(1(?:\.1)?)\b[\s:.—\-–]+(.{2,100}?)(?:\*\*)?\s*$",
    flags=re.IGNORECASE,
)
_TOPIC_ANY_NUM_RE = re.compile(
    r"^\s*(?:#{1,4}\s*)?(?:\*\*)?(?:topic\s+)?(\d{1,2})(?:\.(\d{1,2}))?\b[\s:.—\-–]+(.{2,100}?)(?:\*\*)?\s*$",
    flags=re.IGNORECASE,
)
_TABLE_FIRST_NUM_RE = re.compile(r"^\s*\|\s*(?:\*\*)?(?:topic\s+)?(\d{1,2})(?:\.(\d{1,2}))?(?:\*\*)?\b", flags=re.IGNORECASE)
_HTML_TD_NUM_RE = re.compile(
    r"<tr[^>]*>\s*<t[dh][^>]*>\s*(?:<[^>]+>\s*)*(?:topic\s+)?(\d{1,2})(?:\.(\d{1,2}))?\b([^<]*)",
    flags=re.IGNORECASE,
)


def classify_section_role(title: str) -> tuple[str, bool, str]:
    """Classify a section title as (role, is_excluded, reason)."""
    low = (title or "").strip().lower()
    if not low:
        return "reference", True, "Empty heading"
    if _GLOSSARY_RE.search(low):
        return "glossary", False, "Glossary reference section"
    if _PSEUDO_APPENDIX_RE.search(low) or _PSEUDO_APPENDIX_INLINE_RE.search(low):
        return "reference", True, "Pseudo-numbered appendix / notation / formulae"
    if any(k in low for k in _OVERVIEW_KW):
        return "reference", True, "Assessment overview / AO metadata"
    if "appendix" in low:
        return "reference", True, "Appendix (default excluded)"
    if any(k in low for k in _ADMIN_KW):
        return "reference", True, "Administrative / front-matter section"
    return "content", False, ""


def extract_pdf_bookmarks_multilevel(
    pdf_path: Path | None,
    max_level: int = 3,
) -> list[dict[str, Any]]:
    """Extract PDF outline bookmarks preserving levels 1..max_level using raw pdf_page."""
    if not pdf_path:
        return []
    p = Path(pdf_path)
    if not p.exists() or p.suffix.lower() != ".pdf":
        return []
    try:
        import pymupdf

        doc = pymupdf.open(str(p))
        raw_toc = doc.get_toc() or []
        doc.close()
    except Exception:
        return []

    bookmarks: list[dict[str, Any]] = []
    for item in raw_toc:
        if len(item) < 3:
            continue
        lvl, title, pdf_page = int(item[0]), str(item[1]).strip(), int(item[2])
        if lvl < 1 or lvl > max_level or not title or pdf_page <= 0:
            continue
        role, excluded, reason = classify_section_role(title)
        bookmarks.append(
            {
                "level": lvl,
                "title": title,
                "pdf_page": pdf_page,
                "role_hint": role,
                "excluded_hint": excluded,
                "reason": reason,
            }
        )
    return bookmarks


def _extract_paper_markers(text: str) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for m in _PAPER_CODE_RE.finditer(text):
        val = f"Paper {m.group(1).upper()}" if m.group(1) else m.group(2).upper()
        if val not in seen:
            seen.add(val)
            found.append(val)
    # Handle "Paper 1 and Paper 2" / "Papers 1 and 2" / "Paper 1 & 2"
    for m in re.finditer(r"\bpapers?\s+([1-4])\s*(?:and|&|/|,)\s*([1-4])\b", text, flags=re.IGNORECASE):
        for g in (m.group(1), m.group(2)):
            val = f"Paper {g}"
            if val not in seen:
                seen.add(val)
                found.append(val)
    return found


def extract_page_skeleton(raw_md: str, max_lines_per_page: int = 8) -> list[dict[str, Any]]:
    """Extract a lightweight structural skeleton per pdf_page."""
    pages = split_by_pdf_page(raw_md)
    skeleton: list[dict[str, Any]] = []
    for pnum in sorted(pages.keys()):
        body = _strip_page_anchor(pages[pnum])
        non_empty = [ln.strip() for ln in body.splitlines() if ln.strip()]
        headings: list[str] = []
        notable: list[str] = []
        for ln in non_empty:
            clean = re.sub(r"<[^>]+>", " ", ln)
            clean = re.sub(r"\s+", " ", clean).strip()
            if not clean:
                continue
            is_heading = ln.startswith("#")
            is_bold = ln.startswith("**") and len(clean) <= 140
            is_hint = bool(
                _CONTENT_PART_HINT_RE.search(clean)
                or _GLOSSARY_RE.search(clean)
                or _PSEUDO_APPENDIX_RE.search(clean)
                or any(k in clean.lower() for k in _OVERVIEW_KW)
            )
            if is_heading:
                headings.append(clean[:140])
            if (is_heading or is_bold or is_hint) and clean[:140] not in notable:
                notable.append(clean[:140])
            elif len(notable) < 3 and len(clean) <= 140:
                notable.append(clean[:140])
            if len(notable) >= max_lines_per_page:
                break

        title_lines = [ln for ln in notable[:2] if not ln.startswith("|")]
        joined_title = " | ".join(title_lines)
        joined_head = " | ".join(notable[:4])
        role_hint = ""
        excluded_hint = False
        if _GLOSSARY_RE.search(joined_title):
            role_hint = "glossary"
        elif _PSEUDO_APPENDIX_RE.search(joined_title) or _PSEUDO_APPENDIX_INLINE_RE.search(joined_title):
            role_hint = "reference"
            excluded_hint = True
        elif any(k in joined_title.lower() for k in _OVERVIEW_KW):
            role_hint = "reference"
            excluded_hint = True
        elif any(k in joined_title.lower() for k in ("contents", "table of contents", "copyright", "administration")):
            role_hint = "reference"
            excluded_hint = True
        elif headings or _CONTENT_PART_HINT_RE.search(joined_head):
            role_hint = "content"

        skeleton.append(
            {
                "pdf_page": pnum,
                "headings": headings[:5],
                "lines": notable[:max_lines_per_page],
                "paper_markers": _extract_paper_markers(joined_head),
                "role_hint": role_hint,
                "excluded_hint": excluded_hint,
            }
        )
    return skeleton


def detect_topic_reset_points(raw_md: str) -> list[dict[str, Any]]:
    """Detect pages where Topic 1 / 1.1 numbering starts or resets (new Part boundary)."""
    pages = split_by_pdf_page(raw_md)
    resets: list[dict[str, Any]] = []
    last_major = 0
    last_reset_page = -99
    in_excluded = False

    for pnum in sorted(pages.keys()):
        body = _strip_page_anchor(pages[pnum])
        lines = [ln.strip() for ln in body.splitlines() if ln.strip()]
        non_table_head = [ln for ln in lines[:2] if not ln.startswith("|")]
        title_sample = " ".join(non_table_head)
        title_low = title_sample.lower()
        head_sample = " ".join(lines[:5])

        if title_sample and _GLOSSARY_RE.search(title_sample):
            in_excluded = True
            last_major = 0
            continue
        if title_sample and (_PSEUDO_APPENDIX_RE.search(title_sample) or _PSEUDO_APPENDIX_INLINE_RE.search(title_sample)):
            in_excluded = True
            last_major = 0
            continue
        if non_table_head and any(k in title_low for k in _OVERVIEW_KW):
            in_excluded = True
            last_major = 0
            continue
        # Exit excluded state when a clear content part heading shows up
        if in_excluded and _CONTENT_PART_HINT_RE.search(title_sample or head_sample):
            in_excluded = False
        if in_excluded:
            continue

        # Collect numeric topic/code markers on this page
        page_reset_hit: tuple[str, str, str] | None = None
        page_max_major = 0
        for ln in lines:
            if ln.startswith("|"):
                # Skip table separator lines
                if re.match(r"^\|\s*:?-{2,}", ln):
                    continue
                m_tbl = _TABLE_FIRST_NUM_RE.match(ln)
                if m_tbl:
                    maj = int(m_tbl.group(1))
                    sub = m_tbl.group(2)
                    code = f"{maj}.{sub}" if sub else str(maj)
                    cells = [c.strip() for c in ln.strip("|").split("|")]
                    title = cells[1][:80] if len(cells) > 1 else cells[0][:80]
                    if maj == 1 and (sub in (None, "1")):
                        if page_reset_hit is None:
                            page_reset_hit = (code, title, ln[:120])
                    page_max_major = max(page_max_major, maj)
                continue

            m_html = _HTML_TD_NUM_RE.search(ln)
            if m_html:
                maj = int(m_html.group(1))
                sub = m_html.group(2)
                code = f"{maj}.{sub}" if sub else str(maj)
                title = re.sub(r"<[^>]+>", " ", m_html.group(3)).strip()[:80]
                if maj == 1 and (sub in (None, "1")) and page_reset_hit is None:
                    page_reset_hit = (code, title, code + " " + title)
                page_max_major = max(page_max_major, maj)
                continue

            m_head = _TOPIC_ANY_NUM_RE.match(ln)
            if m_head:
                maj = int(m_head.group(1))
                sub = m_head.group(2)
                title = m_head.group(3).strip()[:80]
                # Guard against false positives like "2024" or "1.5 marks"
                if maj == 0 or maj > 25 or re.match(r"^(marks?|hours?|minutes?|%|years?)\b", title, flags=re.IGNORECASE):
                    continue
                code = f"{maj}.{sub}" if sub else str(maj)
                if maj == 1 and (sub in (None, "1")) and page_reset_hit is None:
                    page_reset_hit = (code, title, ln[:120])
                page_max_major = max(page_max_major, maj)

        # Emit reset when:
        # - first time seeing 1 / 1.1
        # - previous page(s) reached major >= 2 and now we see 1 / 1.1 again
        # - a clear new Paper/Part hint appears on this page after a previous reset
        has_new_part_title = bool(_CONTENT_PART_HINT_RE.search(head_sample))
        if page_reset_hit is not None:
            is_first = not resets
            jumped_back = last_major >= 2
            new_part_header = has_new_part_title and pnum > last_reset_page
            if is_first or jumped_back or new_part_header:
                # Avoid emitting duplicate reset on the exact same start (e.g., Topic 1 on p10, 1.1 on p10)
                if pnum != last_reset_page:
                    resets.append(
                        {
                            "pdf_page": pnum,
                            "marker": f"{page_reset_hit[0]}",
                            "code": page_reset_hit[0],
                            "title": page_reset_hit[1],
                            "context": head_sample[:200],
                        }
                    )
                    last_reset_page = pnum
                    last_major = max(1, page_max_major)
                    continue
        if page_max_major > last_major:
            last_major = page_max_major

    return resets


def _infer_part_code(title: str, idx: int) -> str:
    low = title.lower()
    if "core pure" in low:
        return "CP"
    m = re.search(r"further\s+pure(?:\s+mathematics)?\s*([1-4])", low)
    if m:
        return f"FP{m.group(1)}"
    m = re.search(r"further\s+statistics\s*([1-4])", low)
    if m:
        return f"FS{m.group(1)}"
    m = re.search(r"further\s+mechanics\s*([1-4])", low)
    if m:
        return f"FM{m.group(1)}"
    m = re.search(r"decision\s+mathematics\s*([1-4])", low)
    if m:
        return f"D{m.group(1)}"
    m = re.search(r"\b(fp[1-4]|fs[1-4]|fm[1-4]|d[1-4]|cp[1-2]?)\b", low)
    if m:
        return m.group(1).upper()
    m = re.search(r"\bpaper\s*([1-4][a-d]?)\b", low)
    if m:
        return f"P{m.group(1).upper()}"
    return f"P{idx}"


def _infer_metadata(raw_md: str) -> dict[str, str]:
    opening = raw_md[:8000]
    low = opening.lower()
    exam_board = ""
    if "edexcel" in low or "pearson" in low:
        exam_board = "Edexcel"
    elif "cambridge" in low or "caie" in low:
        exam_board = "CAIE"
    elif "aqa" in low:
        exam_board = "AQA"
    elif "ocr" in low and ("oxford" in low or "cambridge" in low or "h240" in low or "h245" in low):
        exam_board = "OCR"

    spec_code = ""
    m_code = re.search(r"\b(9[A-Z]{2}0|8[A-Z]{2}0|9709|9231|9702|9701|9700|7357|7367|H\d{3})\b", opening)
    if m_code:
        spec_code = m_code.group(1)

    spec_version = ""
    m_ver = re.search(r"\b(Issue\s+\d+(?:\.\d+)?|Version\s+\d+(?:\.\d+)?)\b", opening, flags=re.IGNORECASE)
    if m_ver:
        spec_version = m_ver.group(1)

    return {
        "exam_board": exam_board,
        "spec_code": spec_code,
        "spec_version": spec_version,
    }


def _infer_part_title_for_page(skeleton_by_page: dict[int, dict[str, Any]], pnum: int, fallback: str) -> str:
    # Look at current page first, then immediately preceding page
    for candidate_p in (pnum, pnum - 1):
        sk = skeleton_by_page.get(candidate_p)
        if not sk:
            continue
        for ln in sk.get("headings") or sk.get("lines") or []:
            clean = re.sub(r"^#+\s*", "", ln).replace("**", "").strip()
            if _CONTENT_PART_HINT_RE.search(clean) and not _PSEUDO_APPENDIX_RE.search(clean):
                return clean[:120]
    return fallback


def _merge_contiguous_ranges(pages: list[int], role: str) -> list[dict[str, Any]]:
    if not pages:
        return []
    uniq = sorted(set(pages))
    ranges: list[dict[str, Any]] = []
    start = end = uniq[0]
    for p in uniq[1:]:
        if p == end + 1:
            end = p
        else:
            ranges.append({"start_pdf_page": start, "end_pdf_page": end, "role": role})
            start = end = p
    ranges.append({"start_pdf_page": start, "end_pdf_page": end, "role": role})
    return ranges


def build_stage1_signals(raw_md: str, pdf_path: Path | None = None) -> dict[str, Any]:
    """Collect all deterministic Stage 1 structural signals for Part detection."""
    pages = split_by_pdf_page(raw_md)
    total_pages = max(pages.keys()) if pages else 0
    bookmarks = extract_pdf_bookmarks_multilevel(pdf_path, max_level=3)
    skeleton = extract_page_skeleton(raw_md)
    resets = detect_topic_reset_points(raw_md)
    meta = _infer_metadata(raw_md)

    overview_pages: list[int] = []
    glossary_pages: list[int] = []
    excluded_pages: list[dict[str, Any]] = []
    for sk in skeleton:
        p = sk["pdf_page"]
        joined = " | ".join(sk["lines"][:3])
        if sk["role_hint"] == "glossary":
            glossary_pages.append(p)
        elif sk["excluded_hint"]:
            if any(k in joined.lower() for k in _OVERVIEW_KW):
                overview_pages.append(p)
            excluded_pages.append({"pdf_page": p, "title": joined[:100], "reason": "Auto-detected auxiliary/admin page"})

    return {
        "total_pdf_pages": total_pages,
        "meta_hint": meta,
        "bookmarks": bookmarks,
        "page_skeleton": skeleton,
        "topic_resets": resets,
        "overview_pages": overview_pages,
        "glossary_pages": glossary_pages,
        "excluded_pages": excluded_pages,
    }


def infer_draft_parts_deterministic(
    raw_md: str,
    pdf_path: Path | None = None,
) -> dict[str, Any]:
    """Build a valid Stage 1 draft deterministically (zero LLM)."""
    signals = build_stage1_signals(raw_md, pdf_path)
    pages = split_by_pdf_page(raw_md)
    all_pages = sorted(pages.keys())
    if not all_pages:
        return {
            **signals["meta_hint"],
            "route_rules": {},
            "parts": [],
            "excluded_sections": [],
            "warnings": ["Document is empty."],
        }

    skeleton_by_page = {sk["pdf_page"]: sk for sk in signals["page_skeleton"]}
    bookmarks = signals["bookmarks"]
    resets = signals["topic_resets"]
    warnings: list[str] = []

    # Collect special pages (glossary, excluded appendices/admin)
    excluded_page_map: dict[int, tuple[str, str]] = {}
    glossary_page_set: set[int] = set()

    # From skeleton
    for sk in signals["page_skeleton"]:
        p = sk["pdf_page"]
        title_line = (sk["headings"] or sk["lines"] or [""])[0]
        if sk["role_hint"] == "glossary":
            glossary_page_set.add(p)
        elif sk["excluded_hint"]:
            role, is_exc, reason = classify_section_role(title_line)
            if role == "glossary":
                glossary_page_set.add(p)
            elif is_exc:
                excluded_page_map[p] = (title_line[:100], reason or "Excluded auxiliary section")

    # Gather candidate content part starts from bookmarks + resets + strong skeleton markers
    starts: dict[int, str] = {}
    for bm in bookmarks:
        if bm["excluded_hint"]:
            # Mark bookmark page start; we'll fill range below
            excluded_page_map.setdefault(bm["pdf_page"], (bm["title"], bm["reason"]))
            continue
        if bm["role_hint"] == "glossary":
            glossary_page_set.add(bm["pdf_page"])
            continue
        # Use bookmarks that represent real subject parts (level 1-3 matching content hints)
        if bm["level"] == 1 or _CONTENT_PART_HINT_RE.search(bm["title"]):
            starts.setdefault(bm["pdf_page"], bm["title"])

    for rst in resets:
        rp = rst["pdf_page"]
        if rp in excluded_page_map or rp in glossary_page_set:
            continue
        title = _infer_part_title_for_page(skeleton_by_page, rp, rst["title"] or f"Part starting p.{rp}")
        starts.setdefault(rp, title)

    # Also detect strong non-heading Paper/Option titles in skeleton when no reset yet hit that page
    for sk in signals["page_skeleton"]:
        p = sk["pdf_page"]
        if p in excluded_page_map or p in glossary_page_set or p in starts:
            continue
        first = (sk["headings"] or sk["lines"] or [""])[0]
        if _CONTENT_PART_HINT_RE.search(first) and not _PSEUDO_APPENDIX_RE.search(first):
            # Only add if it's clearly a part header (short line or heading) and no start on p-1/p+1
            if len(first) <= 100 and (sk["headings"] or first.lower().startswith(("paper ", "core pure", "further ", "decision ", "option "))):
                if (p - 1) not in starts and (p + 1) not in starts:
                    starts[p] = re.sub(r"^#+\s*", "", first).replace("**", "").strip()

    # Build contiguous excluded spans from sorted excluded_page_map
    # Also expand any glossary page range until the next start or excluded page
    event_pages = sorted(set(starts.keys()) | set(excluded_page_map.keys()) | set(glossary_page_set))
    part_buckets: dict[str, dict[str, Any]] = {}
    part_order: list[str] = []
    excluded_sections: list[dict[str, Any]] = []
    current_part_key: str | None = None
    current_mode: str = "admin"  # "content" | "glossary" | "excluded"

    for p in all_pages:
        if p in glossary_page_set:
            current_mode = "glossary"
            if current_part_key and current_part_key in part_buckets:
                part_buckets[current_part_key]["glossary_pages"].append(p)
            else:
                excluded_sections.append(
                    {"title": f"Glossary (p.{p})", "start_pdf_page": p, "end_pdf_page": p, "reason": "Glossary without preceding part"}
                )
            continue

        if p in excluded_page_map:
            title_exc, reason_exc = excluded_page_map[p]
            current_mode = "excluded"
            if excluded_sections and excluded_sections[-1]["end_pdf_page"] == p - 1 and excluded_sections[-1]["title"] == title_exc:
                excluded_sections[-1]["end_pdf_page"] = p
            elif excluded_sections and excluded_sections[-1]["end_pdf_page"] == p - 1 and excluded_sections[-1]["reason"] == reason_exc:
                excluded_sections[-1]["end_pdf_page"] = p
            else:
                excluded_sections.append(
                    {"title": title_exc or f"Excluded p.{p}", "start_pdf_page": p, "end_pdf_page": p, "reason": reason_exc}
                )
            continue

        if p in starts:
            raw_title = starts[p]
            # Filter out generic container titles like "Subject content" when more specific parts exist
            if raw_title.strip().lower() == "subject content" and len(starts) > 1:
                excluded_sections.append(
                    {"title": raw_title, "start_pdf_page": p, "end_pdf_page": p, "reason": "Section intro header"}
                )
                continue
            code = _infer_part_code(raw_title, len(part_order) + 1)
            # Merge non-contiguous segments that share the exact same recognized part_code (e.g., CP)
            if code in part_buckets and code != f"P{len(part_order) + 1}":
                key = code
            else:
                key = code
                if key in part_buckets:
                    key = f"{code}_{len(part_order) + 1}"
                part_buckets[key] = {
                    "part_code": code if key == code else key,
                    "title": raw_title,
                    "paper_codes": _extract_paper_markers(raw_title),
                    "content_pages": [],
                    "glossary_pages": [],
                }
                part_order.append(key)
            current_part_key = key
            current_mode = "content"
            part_buckets[key]["content_pages"].append(p)
            continue

        # Continue current mode
        if current_mode == "content" and current_part_key:
            part_buckets[current_part_key]["content_pages"].append(p)
        elif current_mode == "glossary" and current_part_key:
            part_buckets[current_part_key]["glossary_pages"].append(p)
        elif current_mode == "excluded" and excluded_sections:
            excluded_sections[-1]["end_pdf_page"] = p
        else:
            # Leading front-matter before first content part
            if excluded_sections and excluded_sections[-1]["reason"] == "Front matter" and excluded_sections[-1]["end_pdf_page"] == p - 1:
                excluded_sections[-1]["end_pdf_page"] = p
            else:
                excluded_sections.append(
                    {"title": "Front matter", "start_pdf_page": p, "end_pdf_page": p, "reason": "Front matter"}
                )

    # Fallback: single compulsory Part covering all non-excluded pages
    if not part_order:
        content_pages = [p for p in all_pages if p not in excluded_page_map]
        if not content_pages:
            content_pages = list(all_pages)
        part_buckets["MAIN"] = {
            "part_code": "MAIN",
            "title": "Main Syllabus Content",
            "paper_codes": [],
            "content_pages": content_pages,
            "glossary_pages": [],
        }
        part_order = ["MAIN"]
        warnings.append("No distinct Part boundaries detected; created single compulsory Part.")

    # Infer requirement, option_group, prerequisites
    existing_codes = {part_buckets[k]["part_code"] for k in part_order}
    parts: list[dict[str, Any]] = []
    has_optional = False
    multi = len(part_order) > 1
    for sort_idx, key in enumerate(part_order, start=1):
        b = part_buckets[key]
        pcode = b["part_code"]
        title = b["title"]
        low = title.lower()
        paper_codes = b["paper_codes"]

        if not multi:
            requirement = "compulsory"
            option_group = ""
        elif pcode.startswith("CP") or "core pure" in low or "compulsory" in low:
            requirement = "compulsory"
            option_group = ""
        elif any(pcode.startswith(pfx) for pfx in ("FP", "FS", "FM", "D")) or "option" in low or "paper 3" in low or "paper 4" in low:
            requirement = "optional"
            option_group = "options"
            has_optional = True
        else:
            requirement = "compulsory"
            option_group = ""

        requires_codes: list[str] = []
        # Detect sequential option prerequisites (e.g., FP2 -> FP1, FS2 -> FS1, FM2 -> FM1, D2 -> D1)
        m_seq = re.match(r"^(FP|FS|FM|D)([2-4])$", pcode)
        if m_seq:
            prev_code = f"{m_seq.group(1)}{int(m_seq.group(2)) - 1}"
            if prev_code in existing_codes:
                requires_codes.append(prev_code)
        # Detect Paper 4X -> 3X prerequisite
        m_p4 = re.match(r"^P4([A-D])$", pcode)
        if m_p4:
            prev_p = f"P3{m_p4.group(1)}"
            if prev_p in existing_codes:
                requires_codes.append(prev_p)

        page_ranges = _merge_contiguous_ranges(b["content_pages"], "content")
        page_ranges.extend(_merge_contiguous_ranges(b["glossary_pages"], "glossary"))
        first_p = page_ranges[0]["start_pdf_page"] if page_ranges else 1
        preview = get_pdf_page_preview(raw_md, first_p, max_chars=400)

        parts.append(
            {
                "part_code": pcode,
                "title": title,
                "paper_codes": paper_codes,
                "requirement": requirement,
                "option_group": option_group,
                "requires_part_codes": requires_codes,
                "page_ranges": page_ranges,
                "preview_text": preview["text"],
                "sort_order": sort_idx,
            }
        )

    route_rules: dict[str, Any] = {}
    if has_optional:
        opt_count = sum(1 for pt in parts if pt["requirement"] == "optional")
        route_rules = {
            "min_optional": min(2, opt_count),
            "max_recommended_optional": min(2, opt_count),
            "allow_extra_optional": True,
        }

    return {
        **signals["meta_hint"],
        "route_rules": route_rules,
        "parts": parts,
        "excluded_sections": excluded_sections,
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# 4. Stage 2 deterministic table preprocessor
# ---------------------------------------------------------------------------

_HEADER_KW_SETS = (
    "topics", "topic", "what students need to learn", "guidance",
    "subject content", "learning objectives", "content", "notes", "examples",
    "specification", "ref", "code", "reference", "sub-topic",
)

_SUB_CODE_RE = re.compile(r"^\d{1,2}\.\d{1,2}(?:\.\d{1,2})?$")
_TOPIC_CODE_RE = re.compile(r"^(?:topic\s+)?(\d{1,2})(?:\b|[\s:.\-])", flags=re.IGNORECASE)
_CODE_PREFIX_RE = re.compile(r"^(\d{1,2}\.\d{1,2}(?:\.\d{1,2})?)\b")
_GUIDANCE_START_RE = re.compile(
    r"^(?:e\.g\.|for example|notes?|exclude|students should|candidates should|questions? will|"
    r"questions? may|to include|including the use of|see appendix|not required|proofs? are|"
    r"knowledge of|learners? should)",
    flags=re.IGNORECASE,
)
_CONTINUATION_START_RE = re.compile(
    r"^(?:[a-z]|and\b|or\b|but\b|with\b|where\b|when\b|which\b|including\b|such as\b|"
    r"in terms of\b|using\b|for\b|to\b|of\b|in\b|by\b|from\b|as\b|at\b|e\.g\.|\([a-z0-9ivx]+\)|[•\-–—*]|[,;:])",
)
_PROSE_START_RE = re.compile(
    r"^(?:understand|use|solve|know|be able|apply|recall|calculate|find|show|prove|"
    r"construct|draw|sketch|interpret|identify|determine|derive|evaluate|express|"
    r"formulate|model|perform|recognise|recognize|state|verify|write|define|describe|explain|"
    r"students|candidates|learners)\b",
    flags=re.IGNORECASE,
)


def _clean_cell(raw: str) -> str:
    txt = re.sub(r"<br\s*/?>", " ", raw, flags=re.IGNORECASE)
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = html_lib.unescape(txt)
    txt = txt.replace("|", "\\|")
    txt = re.sub(r"\s+", " ", txt).strip()
    return txt


def _is_header_row(cells: list[str]) -> bool:
    non_empty = [re.sub(r"[*_`]", "", c).strip().lower() for c in cells if c.strip()]
    if not non_empty:
        return False
    hits = 0
    for c in non_empty:
        if any(kw in c for kw in _HEADER_KW_SETS) and len(c) <= 60:
            hits += 1
    if len(non_empty) >= 2 and hits >= 2:
        return True
    if len(non_empty) == 1 and non_empty[0] in ("topics", "topic", "what students need to learn", "guidance"):
        return True
    # Split/partial repeated headers like "What students need to learn:"
    if any(c.startswith(("what students need to learn", "subject content")) for c in non_empty) and len(" ".join(non_empty)) <= 80:
        return True
    return False


def _is_md_separator_row(line: str) -> bool:
    s = line.strip()
    return bool(re.match(r"^\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)+\|?$", s))


def _split_md_row(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith(r"\|"):
        s = s[:-1]
    parts = re.split(r"(?<!\\)\|", s)
    return [_clean_cell(p) for p in parts]


def _append_text(base: str, extra: str) -> str:
    b = base.strip()
    e = extra.strip()
    if not e:
        return b
    if not b:
        return e
    sep = " " if not b.endswith((";", ".")) else " "
    return f"{b}{sep}{e}"


class _HTMLTableParser(HTMLParser):
    """Parse HTML <table> into rows with rowspan/colspan expansion tracking."""

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[tuple[str, int, int]]] = []  # (text, rowspan, colspan)
        self._in_row = False
        self._in_cell = False
        self._cur_row: list[tuple[str, int, int]] = []
        self._cur_buf: list[str] = []
        self._cur_rs = 1
        self._cur_cs = 1

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t == "tr":
            self._in_row = True
            self._cur_row = []
        elif t in ("td", "th") and self._in_row:
            self._in_cell = True
            self._cur_buf = []
            ad = dict(attrs)
            try:
                self._cur_rs = max(1, int(ad.get("rowspan") or 1))
            except ValueError:
                self._cur_rs = 1
            try:
                self._cur_cs = max(1, int(ad.get("colspan") or 1))
            except ValueError:
                self._cur_cs = 1
        elif t == "br" and self._in_cell:
            self._cur_buf.append(" ")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("td", "th") and self._in_cell:
            self._in_cell = False
            self._cur_row.append((_clean_cell("".join(self._cur_buf)), self._cur_rs, self._cur_cs))
        elif t == "tr" and self._in_row:
            self._in_row = False
            if self._cur_row:
                self.rows.append(self._cur_row)

    def handle_data(self, data: str) -> None:
        if self._in_cell:
            self._cur_buf.append(data)


def _html_table_to_rows(html_block: str) -> tuple[list[list[str]], int]:
    """Convert an HTML <table> block into plain matrix rows, expanding explicit rowspan/colspan."""
    parser = _HTMLTableParser()
    parser.feed(html_block)
    pending_spans: dict[int, tuple[int, str]] = {}  # col -> (remaining_rows, text)
    matrix: list[list[str]] = []
    max_cols = 0

    for raw_row in parser.rows:
        out_row: list[str] = []
        col = 0
        idx = 0
        while idx < len(raw_row) or col in pending_spans:
            if col in pending_spans:
                rem, txt = pending_spans[col]
                out_row.append(txt)
                if rem <= 1:
                    del pending_spans[col]
                else:
                    pending_spans[col] = (rem - 1, txt)
                col += 1
                continue
            txt, rs, cs = raw_row[idx]
            idx += 1
            for _ in range(cs):
                out_row.append(txt)
                if rs > 1:
                    # Leave empty on subsequent spanned rows so downstream knows it's a continuation
                    pending_spans[col] = (rs - 1, "")
                col += 1
        max_cols = max(max_cols, len(out_row))
        matrix.append(out_row)

    for r in matrix:
        if len(r) < max_cols:
            r.extend([""] * (max_cols - len(r)))
    return matrix, max_cols


def _repair_table_rows(rows: list[list[str]]) -> tuple[list[str], list[list[str]], dict[str, int]]:
    """Repair repeated subheaders, rowspan left-shift-1, and unnumbered continuation left-shift-2."""
    stats = {"subheaders_removed": 0, "rowspan_shifted": 0, "continuations_merged": 0}
    if not rows:
        return [], [], stats

    # Determine canonical header and column layout
    header: list[str] = []
    data_start = 0
    for i, r in enumerate(rows):
        if _is_header_row(r):
            header = [c for c in r]
            data_start = i + 1
            break

    max_cols = max((len(r) for r in rows), default=0)
    if header:
        while len(header) < max_cols:
            header.append("")
        num_cols = len(header)
    else:
        num_cols = max(3, max_cols)
        if num_cols >= 4:
            header = ["Topic", "Code", "What students need to learn", "Guidance"] + [""] * (num_cols - 4)
        else:
            header = ["Topics", "What students need to learn", "Guidance"][:num_cols]

    # Identify column roles from header
    hlow = [h.lower() for h in header]
    code_col = next((i for i, h in enumerate(hlow) if any(k in h for k in ("code", "ref", "sub-topic"))), -1)
    guidance_col = next((i for i, h in enumerate(hlow) if any(k in h for k in ("guidance", "notes", "example"))), -1)
    content_col = next((i for i, h in enumerate(hlow) if any(k in h for k in ("learn", "objective", "content", "description"))), -1)

    if content_col < 0:
        content_col = 2 if (num_cols >= 4 and code_col == 1) else (1 if num_cols >= 2 else 0)
    if guidance_col < 0 and num_cols >= 3:
        guidance_col = min(num_cols - 1, content_col + 1)
    if code_col < 0 and num_cols >= 4:
        code_col = 1

    # Detect 4-column layout even if header was missing or generic
    is_four_col = num_cols >= 4 and content_col >= 2

    repaired: list[list[str]] = []
    for raw_r in rows[data_start:]:
        r = [c.strip() for c in raw_r]
        if not any(r):
            continue

        # 1. Strip repeated / split subheader rows
        if _is_header_row(r):
            stats["subheaders_removed"] += 1
            continue

        # Pad short rows to inspect shape
        orig_len = len(r)
        while orig_len > 1 and not r[orig_len - 1]:
            orig_len -= 1
        non_empty_indices = [i for i, c in enumerate(r) if c]

        while len(r) < num_cols:
            r.append("")
        if len(r) > num_cols:
            # Collapse overflow into last column
            r = r[: num_cols - 1] + [" ".join(x for x in r[num_cols - 1 :] if x)]

        c0 = r[0]
        c1 = r[1] if num_cols >= 2 else ""

        # 2. Detect unnumbered continuation row left-shifted by 1 or 2 columns
        if repaired and non_empty_indices:
            c0_has_topic_num = bool(_TOPIC_CODE_RE.match(c0) and not _SUB_CODE_RE.match(c0))
            c0_has_sub_code = bool(_SUB_CODE_RE.match(c0) or _CODE_PREFIX_RE.match(c0))
            c1_has_sub_code = bool(_SUB_CODE_RE.match(c1) or _CODE_PREFIX_RE.match(c1))
            rest_empty = all(not r[i] for i in range(1, num_cols))

            # Left-shifted by 2 (or 1) unnumbered continuation into col 0
            looks_cont = bool(
                not c0_has_topic_num
                and not c0_has_sub_code
                and not c1_has_sub_code
                and (
                    rest_empty
                    or (is_four_col and not r[1] and not r[2])
                    or (num_cols >= 3 and not r[content_col])
                )
                and (_CONTINUATION_START_RE.match(c0) or (not _PROSE_START_RE.match(c0) and len(c0) > 0))
            )
            # Also handle guidance-only shifted row (e.g. col0="e.g. ..." rest empty)
            is_guidance_only = bool(rest_empty and _GUIDANCE_START_RE.match(c0))
            # Avoid accidentally swallowing a brand-new standalone Topic header like "Algebra" or "Vectors"
            looks_like_topic_title = bool(
                not c0_has_sub_code
                and len(c0) <= 45
                and c0[:1].isupper()
                and not _CONTINUATION_START_RE.match(c0)
                and not _GUIDANCE_START_RE.match(c0)
                and (len(r[1]) > 0 or bool(re.match(r"^(topic|section|unit)\b", c0, flags=re.IGNORECASE)))
            )

            if is_guidance_only and guidance_col >= 0:
                repaired[-1][guidance_col] = _append_text(repaired[-1][guidance_col], c0)
                stats["continuations_merged"] += 1
                continue
            if looks_cont and not looks_like_topic_title:
                target_col = content_col
                # If col0 is a continuation of content and col1 has guidance, merge both cleanly
                if is_four_col and r[1] and _GUIDANCE_START_RE.match(r[1]) and not r[2] and not r[3]:
                    repaired[-1][content_col] = _append_text(repaired[-1][content_col], c0)
                    repaired[-1][guidance_col] = _append_text(repaired[-1][guidance_col], r[1])
                elif num_cols >= 3 and r[1] and _GUIDANCE_START_RE.match(r[1]) and not r[2]:
                    repaired[-1][content_col] = _append_text(repaired[-1][content_col], c0)
                    repaired[-1][guidance_col] = _append_text(repaired[-1][guidance_col], r[1])
                else:
                    repaired[-1][target_col] = _append_text(repaired[-1][target_col], c0)
                stats["continuations_merged"] += 1
                continue

        # 3. Detect rowspan-induced left-shift by 1 column
        should_shift_right = False
        if num_cols >= 3 and not r[num_cols - 1]:
            if is_four_col:
                # In 4-col (Topic | Code | Content | Guidance), a code like "1.2" or prose in col 0 is left-shifted
                if _SUB_CODE_RE.match(c0) or _CODE_PREFIX_RE.match(c0) or (
                    _PROSE_START_RE.match(c0) and not _TOPIC_CODE_RE.match(c0)
                ):
                    should_shift_right = True
            else:
                # In 3-col (Topics | What students need to learn | Guidance),
                # sub-code "1.2 ..." or missing trailing cell with learning-objective prose in col 0 is left-shifted
                if orig_len == num_cols - 1 and (
                    _SUB_CODE_RE.match(c0) or _CODE_PREFIX_RE.match(c0) or _PROSE_START_RE.match(c0)
                ):
                    should_shift_right = True
                elif (
                    (_CODE_PREFIX_RE.match(c0) or _PROSE_START_RE.match(c0))
                    and c1
                    and not _CODE_PREFIX_RE.match(c1)
                    and not _PROSE_START_RE.match(c1)
                    and not r[num_cols - 1]
                ):
                    # e.g. | 1.2 Understand X | e.g. series |  |
                    should_shift_right = True

        if should_shift_right:
            r = [""] + r[: num_cols - 1]
            stats["rowspan_shifted"] += 1

        repaired.append(r)

    return header, repaired, stats


def _render_md_table(header: list[str], rows: list[list[str]]) -> str:
    if not header:
        return ""
    lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join("---" for _ in header) + " |",
    ]
    for r in rows:
        lines.append("| " + " | ".join(r) + " |")
    return "\n".join(lines)


def preprocess_part_markdown(md: str) -> tuple[str, list[str]]:
    """Deterministically repair OCR table artifacts inside a single Part's Markdown.

    Handles both HTML <table> and Markdown pipe tables:
    - Strips repeated / split subheaders across page breaks
    - Restores rowspan-caused left-shift by 1 column
    - Merges unnumbered left-shifted (2-col / 1-col) continuation rows into previous point
    """
    if not md or not md.strip():
        return "", []

    diagnostics: list[str] = []
    totals = {"subheaders_removed": 0, "rowspan_shifted": 0, "continuations_merged": 0}

    # First pass: convert HTML <table>...</table> blocks to repaired Markdown tables
    def _replace_html_table(match: re.Match[str]) -> str:
        raw_tbl = match.group(0)
        # Preserve any embedded page anchors right before the table
        anchors = [m.group(0) for m in PAGE_ANCHOR_RE.finditer(raw_tbl)]
        rows, _max_cols = _html_table_to_rows(raw_tbl)
        if not rows:
            return raw_tbl
        header, repaired, stats = _repair_table_rows(rows)
        for k, v in stats.items():
            totals[k] += v
        prefix = ("\n".join(anchors) + "\n") if anchors else ""
        return prefix + _render_md_table(header, repaired)

    text = re.sub(r"<table\b[^>]*>[\s\S]*?</table>", _replace_html_table, md, flags=re.IGNORECASE)

    # Second pass: repair consecutive Markdown pipe table blocks (even if interrupted by page anchors!)
    lines = text.splitlines()
    out_lines: list[str] = []
    i = 0
    while i < len(lines):
        if lines[i].strip().startswith("|") and "|" in lines[i].strip()[1:]:
            # Collect contiguous table block, allowing blank lines or page anchors in between
            block_rows: list[list[str]] = []
            trailing_anchors: list[str] = []
            j = i
            while j < len(lines):
                s = lines[j].strip()
                if not s:
                    # Peek ahead: if next non-empty line is another pipe table row, bridge across the break
                    k = j + 1
                    while k < len(lines) and (not lines[k].strip() or PAGE_ANCHOR_RE.fullmatch(lines[k].strip())):
                        k += 1
                    if k < len(lines) and lines[k].strip().startswith("|"):
                        for t in range(j + 1, k):
                            anc = lines[t].strip()
                            if anc and PAGE_ANCHOR_RE.fullmatch(anc):
                                trailing_anchors.append(anc)
                        j = k
                        continue
                    break
                if PAGE_ANCHOR_RE.fullmatch(s):
                    k = j + 1
                    while k < len(lines) and not lines[k].strip():
                        k += 1
                    if k < len(lines) and lines[k].strip().startswith("|"):
                        trailing_anchors.append(s)
                        j = k
                        continue
                    break
                if s.startswith("|"):
                    if not _is_md_separator_row(s):
                        block_rows.append(_split_md_row(s))
                    j += 1
                else:
                    break

            if len(block_rows) >= 2:
                # Emit preserved anchors just before the repaired table so pdf_page stays anchored
                for anc in trailing_anchors:
                    out_lines.append(anc)
                header, repaired, stats = _repair_table_rows(block_rows)
                for k, v in stats.items():
                    totals[k] += v
                out_lines.append(_render_md_table(header, repaired))
            else:
                out_lines.extend(lines[i:j])
            i = j
        else:
            out_lines.append(lines[i])
            i += 1

    if totals["subheaders_removed"]:
        diagnostics.append(f"Removed {totals['subheaders_removed']} repeated/split subheader row(s).")
    if totals["rowspan_shifted"]:
        diagnostics.append(f"Restored {totals['rowspan_shifted']} rowspan left-shifted row(s).")
    if totals["continuations_merged"]:
        diagnostics.append(f"Merged {totals['continuations_merged']} continuation row(s) into previous point.")

    return "\n".join(out_lines).strip(), diagnostics


# ---------------------------------------------------------------------------
# 5. Topic-boundary chunking
# ---------------------------------------------------------------------------

_TOPIC_HEADER_LINE_RE = re.compile(
    r"^\s*(?:#{1,4}\s*)?(?:\*\*)?topic\s+(\d{1,2})\b[\s:.—\-–]*(.*?)(?:\*\*)?\s*$",
    flags=re.IGNORECASE,
)
_NUMERIC_HEADING_RE = re.compile(
    r"^\s*#{1,4}\s*(\d{1,2})\b[\s:.—\-–]+(.{2,100}?)\s*$"
)
_TABLE_TOPIC_CELL_RE = re.compile(
    r"^\s*\|\s*(?:\*\*)?(?:topic\s+)?(\d{1,2})(?:\*\*)?\s+([^|\n]{2,80}?)\s*\|",
    flags=re.IGNORECASE,
)
_TABLE_SPLIT_TOPIC_RE = re.compile(
    r"^\s*\|\s*(?:\*\*)?(?:topic\s+)?(\d{1,2})(?:\*\*)?\s*\|\s*([^|\n]{2,80}?)\s*\|",
    flags=re.IGNORECASE,
)


def _detect_topic_line(line: str) -> tuple[str, str] | None:
    s = line.strip()
    if not s or _is_md_separator_row(s):
        return None
    m = _TOPIC_HEADER_LINE_RE.match(s)
    if m:
        return m.group(1), m.group(2).strip(" -–—:*")
    m = _NUMERIC_HEADING_RE.match(s)
    if m:
        return m.group(1), m.group(2).strip(" -–—:*")
    if s.startswith("|"):
        # Skip sub-point codes like | 1.1 |
        first_cell = _split_md_row(s)[0] if "|" in s[1:] else ""
        if _SUB_CODE_RE.match(first_cell) or _is_header_row(_split_md_row(s)):
            return None
        m = _TABLE_TOPIC_CELL_RE.match(s)
        if m:
            title = m.group(2).strip(" -–—:*")
            if not _SUB_CODE_RE.match(m.group(1)) and not re.match(r"^\d", title):
                return m.group(1), title
        m = _TABLE_SPLIT_TOPIC_RE.match(s)
        if m:
            title = m.group(2).strip(" -–—:*")
            if title and not _SUB_CODE_RE.match(title) and not _PROSE_START_RE.match(title) and len(title) <= 60:
                return m.group(1), title
    return None


def chunk_part_by_topic(md: str, max_chars: int = 24000) -> list[dict[str, Any]]:
    """Split a Part's Markdown along Topic boundaries while propagating topic & pdf_pages context."""
    if not md or not md.strip():
        return []
    limit = max(500, int(max_chars))

    # Build atomic topic sections
    sections: list[dict[str, Any]] = []
    cur_code = ""
    cur_title = ""
    cur_page: int | None = None
    cur_lines: list[str] = []
    cur_pages: list[int] = []

    def _flush_section() -> None:
        text = "\n".join(cur_lines).strip()
        if not text:
            return
        pages_list = sorted(set(cur_pages)) if cur_pages else ([cur_page] if cur_page else [])
        sections.append(
            {
                "topic_code": cur_code,
                "topic_title": cur_title,
                "pdf_pages": pages_list,
                "lines": list(cur_lines),
                "text": text,
            }
        )

    for ln in md.splitlines():
        anc = PAGE_ANCHOR_RE.search(ln)
        if anc:
            pnum = int(anc.group(1))
            cur_page = pnum
            if pnum not in cur_pages:
                cur_pages.append(pnum)
        topic_hit = _detect_topic_line(ln)
        if topic_hit and topic_hit[0] != cur_code:
            # Avoid flushing only a lone page anchor before the first real topic
            meaningful = any(l.strip() and not PAGE_ANCHOR_RE.fullmatch(l.strip()) for l in cur_lines)
            if meaningful:
                _flush_section()
                cur_lines = []
                cur_pages = [cur_page] if cur_page else []
            cur_code, cur_title = topic_hit
        cur_lines.append(ln)
    _flush_section()

    # Pack sections into chunks respecting Topic boundaries first
    chunks: list[dict[str, Any]] = []
    buf_texts: list[str] = []
    buf_len = 0
    buf_topic_code = ""
    buf_topic_title = ""
    buf_pages: list[int] = []

    def _emit_chunk(text: str, tcode: str, ttitle: str, pgs: list[int]) -> None:
        if not text.strip():
            return
        chunks.append(
            {
                "chunk_index": len(chunks) + 1,
                "current_topic_code": tcode,
                "current_topic_title": ttitle,
                "pdf_pages": sorted(set(pgs)),
                "text": text.strip(),
            }
        )

    def _flush_buf() -> None:
        nonlocal buf_texts, buf_len, buf_topic_code, buf_topic_title, buf_pages
        if buf_texts:
            _emit_chunk("\n\n".join(buf_texts), buf_topic_code, buf_topic_title, buf_pages)
        buf_texts = []
        buf_len = 0
        buf_topic_code = ""
        buf_topic_title = ""
        buf_pages = []

    for sec in sections:
        stext = sec["text"]
        if len(stext) <= limit:
            if buf_texts and (buf_len + len(stext) + 2) > limit:
                _flush_buf()
            if not buf_texts:
                buf_topic_code = sec["topic_code"]
                buf_topic_title = sec["topic_title"]
            buf_texts.append(stext)
            buf_len += len(stext) + 2
            buf_pages.extend(sec["pdf_pages"])
        else:
            # Oversized single topic: flush buffer then split cleanly on line boundaries
            _flush_buf()
            sub_lines: list[str] = []
            sub_len = 0
            sub_pages: list[int] = []
            active_page = sec["pdf_pages"][0] if sec["pdf_pages"] else None
            for ln in sec["lines"]:
                anc = PAGE_ANCHOR_RE.search(ln)
                if anc:
                    active_page = int(anc.group(1))
                if sub_lines and (sub_len + len(ln) + 1) > limit:
                    _emit_chunk(
                        "\n".join(sub_lines),
                        sec["topic_code"],
                        sec["topic_title"],
                        sub_pages or ([active_page] if active_page else []),
                    )
                    sub_lines = []
                    sub_len = 0
                    sub_pages = [active_page] if active_page else []
                sub_lines.append(ln)
                sub_len += len(ln) + 1
                if active_page and active_page not in sub_pages:
                    sub_pages.append(active_page)
            if sub_lines:
                _emit_chunk(
                    "\n".join(sub_lines),
                    sec["topic_code"],
                    sec["topic_title"],
                    sub_pages or sec["pdf_pages"],
                )
    _flush_buf()
    return chunks
