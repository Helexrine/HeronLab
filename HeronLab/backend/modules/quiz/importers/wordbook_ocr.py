"""Wordbook OCR & Markdown importer plugin for Memory Quiz (M3-5 / ADR-008).

Three-stage producer pipeline (strictly one-way onto ``QuizImportPayload`` v1):
1. OCR / Text Extraction: reuse ``backend/core/ocr_providers.py`` for ``.pdf`` or
   read UTF-8 directly for ``.md`` / ``.txt``.
2. Structured Word Entry Extraction: chunk ``raw.md`` and use ``LLMClient`` when
   a profile is available, with deterministic Markdown table/list fallback.
3. Payload Assembly: emit ``QuizImportPayload`` v1 with ``text_recall`` items,
   ``word`` private cards (``structured.senses``), and inline ``assets/raw.md``.
"""
from __future__ import annotations

import asyncio
import re
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.core import ocr_providers
from backend.core.db import get_db
from backend.core.jobs import JobRecord, job_manager
from backend.core.llm_client import LLMClient

from ..cards import resolve_card_by_alias
from .. import sources
from ..ingestion import ingest_payload
from ..schema import (
    MAX_INLINE_ASSET_BYTES,
    SCHEMA_VERSION,
    QuizAssetInput,
    QuizCardInput,
    QuizConflictError,
    QuizDeckInput,
    QuizError,
    QuizImportPayload,
    QuizIntegrityError,
    QuizItemInput,
    QuizNotFoundError,
    QuizValidationError,
    normalize_alias,
)
from .base import QuizImporterPlugin

if TYPE_CHECKING:
    from backend.core.db import HeronDB

SUPPORTED_EXTENSIONS: tuple[str, ...] = (".pdf", ".md", ".txt")
MAX_CHUNK_CHARS = 4000
# Imports belong to no deck yet, so their jobs are listed under this id.
IMPORT_JOBS_ID = "quiz-import"
DEFAULT_SECTION_TITLE = "General"

Report = Callable[..., None]  # same arguments as JobManager.log after the job


def _no_report(*_args: Any, **_kwargs: Any) -> None:
    pass


_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_ANCHOR_OR_COMMENT_RE = re.compile(r"^(?:<a\s+id=[\"'][^\"']*[\"']\s*>\s*</a>|<!--.*?-->)\s*$", re.IGNORECASE)
_INLINE_COMMENT_RE = re.compile(r"<!--.*?-->")
_HR_RE = re.compile(r"^\s*(?:[-*_]\s*){3,}$")
_TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)+\|?\s*$")
_LIST_PREFIX_RE = re.compile(r"^\s*(?:[-*+]\s+|\d+[.)\u3001]\s+)")
_PHONETIC_RE = re.compile(r"(?:/([^/\n]{1,64})/|\[([^\]\n]{1,64})\])")
_POS_TOKEN = (
    r"(?:n|v|vt|vi|adj|adv|prep|conj|pron|int|interj|num|art|det|aux|abbr|pl|"
    r"noun|verb|adjective|adverb|preposition|conjunction|pronoun|interjection)"
)
_POS_PATTERN = rf"{_POS_TOKEN}\.?(?:\s*(?:/|,|&)\s*{_POS_TOKEN}\.?)*"
_POS_PAREN_RE = re.compile(rf"[\(\[\uff08\u3010]\s*({_POS_PATTERN})\s*[\)\]\uff09\u3011]", re.IGNORECASE)
_BOLD_ENTRY_RE = re.compile(r"^\*\*([^*]+?)\*\*\s*(.*)$")
_CONTINUATION_RE = re.compile(
    r"^(example|examples|ex\.?|synonym|synonyms|syn\.?|antonym|antonyms|ant\.?|"
    r"alias|aliases|forms?|note|notes|phonetic|ipa|例句|同义词|近义词|反义词|别名|变形|备注|注释|音标)"
    r"\s*[:\uff1a]\s*(.+)$",
    re.IGNORECASE,
)
_SPLIT_ITEMS_RE = re.compile(r"\s*(?:,|;|/|、|，|；)\s*")
_BR_SPLIT_RE = re.compile(r"\s*<br\s*/?>\s*", re.IGNORECASE)

_COLUMN_SYNONYMS: dict[str, tuple[str, ...]] = {
    "word": ("word", "term", "vocab", "vocabulary", "headword", "entry", "单词", "词汇", "词条", "词"),
    "pos": ("pos", "part of speech", "p.o.s", "word class", "词性"),
    "phonetic": ("phonetic", "ipa", "pronunciation", "pron", "音标", "发音"),
    "meaning": ("meaning", "definition", "def", "gloss", "translation", "释义", "含义", "意思", "翻译", "中文"),
    "aliases": ("alias", "aliases", "form", "forms", "variant", "variants", "别名", "变形", "词形"),
    "examples": ("example", "examples", "sentence", "sentences", "usage", "例句", "示例"),
    "synonyms": ("synonym", "synonyms", "syn", "同义词", "近义词"),
    "antonyms": ("antonym", "antonyms", "ant", "反义词"),
    "notes": ("note", "notes", "remark", "remarks", "comment", "tip", "备注", "注释", "笔记"),
}

_LLM_SYSTEM_PROMPT = (
    "You are a vocabulary wordbook parser. Extract every vocabulary entry from the provided "
    "Markdown chunk as strict JSON with the shape:\n"
    '{"entries": [{"word": str, "pos": str, "meaning": str, "section_title": str, '
    '"aliases": [str], "examples": [str], "synonyms": [str], "antonyms": [str], '
    '"phonetic": str, "notes": str}]}\n'
    "Rules:\n"
    "- Keep `word` concise (the headword or phrase being memorized).\n"
    "- Keep `meaning` concise and accurate (preserve the original language of definitions).\n"
    "- Use empty strings or empty lists for missing fields; never invent fake words.\n"
    "- Return ONLY valid JSON with no markdown commentary."
)


# ---------------------------------------------------------------------------
# Entry Normalization & Markdown Chunking
# ---------------------------------------------------------------------------


def _split_list(value: Any, *, allow_slash: bool = True) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        raw_items = [str(v).strip() for v in value]
    else:
        text = str(value).strip()
        if not text:
            return []
        pattern = _SPLIT_ITEMS_RE if allow_slash else re.compile(r"\s*(?:,|;|、|，|；)\s*")
        raw_items = [p.strip() for p in pattern.split(text)]
    out: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        cleaned = item.strip(" \t-*•")
        if not cleaned:
            continue
        key = normalize_alias(cleaned)
        if key and key not in seen:
            seen.add(key)
            out.append(cleaned)
    return out


def _split_examples(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        raw_items = [str(v).strip() for v in value]
    else:
        text = str(value).strip()
        if not text:
            return []
        parts = _BR_SPLIT_RE.split(text)
        raw_items = []
        for p in parts:
            raw_items.extend(s.strip() for s in re.split(r"\s*(?:;|；)\s*", p) if s.strip())
    out: list[str] = []
    for item in raw_items:
        cleaned = item.strip()
        if cleaned and cleaned not in out:
            out.append(cleaned)
    return out


def _clean_phonetic(raw: str) -> str:
    text = str(raw or "").strip()
    if len(text) >= 2 and ((text[0] == "/" and text[-1] == "/") or (text[0] == "[" and text[-1] == "]")):
        text = text[1:-1].strip()
    return text


def _clean_word_text(raw: str) -> str:
    text = str(raw or "").strip()
    text = re.sub(r"^\*\*|\*\*$", "", text).strip()
    text = re.sub(r"^__|__$", "", text).strip()
    text = re.sub(r"^`(.*)`$", r"\1", text).strip()
    return text


def _normalize_entry(raw: dict[str, Any], *, default_section: str = "") -> dict[str, Any] | None:
    word = _clean_word_text(str(raw.get("word") or raw.get("term") or ""))
    meaning = str(raw.get("meaning") or raw.get("definition") or "").strip()
    if not word or not meaning:
        return None
    pos = str(raw.get("pos") or "").strip()
    section_title = str(raw.get("section_title") or default_section or "").strip()
    phonetic = _clean_phonetic(str(raw.get("phonetic") or ""))
    notes = str(raw.get("notes") or "").strip()
    aliases = _split_list(raw.get("aliases"))
    examples = _split_examples(raw.get("examples"))
    synonyms = _split_list(raw.get("synonyms"))
    antonyms = _split_list(raw.get("antonyms"))
    return {
        "word": word,
        "pos": pos,
        "meaning": meaning,
        "section_title": section_title,
        "aliases": aliases,
        "examples": examples,
        "synonyms": synonyms,
        "antonyms": antonyms,
        "phonetic": phonetic,
        "notes": notes,
    }


def _strip_noise_lines(text: str) -> list[str]:
    out: list[str] = []
    for raw_line in (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if _ANCHOR_OR_COMMENT_RE.match(raw_line.strip()):
            continue
        cleaned = _INLINE_COMMENT_RE.sub("", raw_line).rstrip()
        out.append(cleaned)
    return out


def _split_oversized_chunk(section_title: str, body: str, max_chars: int) -> list[tuple[str, str]]:
    if len(body) <= max_chars:
        return [(section_title, body)]
    chunks: list[tuple[str, str]] = []
    buf: list[str] = []
    buf_len = 0
    lines = body.split("\n")
    for line in lines:
        line_len = len(line) + 1
        if buf and buf_len + line_len > max_chars:
            chunk_text = "\n".join(buf).strip()
            if chunk_text:
                chunks.append((section_title, chunk_text))
            buf = [line]
            buf_len = line_len
        else:
            buf.append(line)
            buf_len += line_len
    if buf:
        chunk_text = "\n".join(buf).strip()
        if chunk_text:
            chunks.append((section_title, chunk_text))
    return chunks


def chunk_wordbook_markdown(raw_md: str, max_chars: int = MAX_CHUNK_CHARS) -> list[tuple[str, str]]:
    """Split wordbook Markdown by headings and bound each chunk to ``max_chars``."""
    safe_max = max(500, int(max_chars or MAX_CHUNK_CHARS))
    lines = _strip_noise_lines(raw_md)
    sections: list[tuple[str, list[str]]] = []
    cur_title = ""
    cur_lines: list[str] = []

    for line in lines:
        m = _HEADING_RE.match(line.strip())
        if m:
            body = "\n".join(cur_lines).strip()
            if body:
                sections.append((cur_title, cur_lines))
            cur_title = m.group(2).strip()
            cur_lines = []
        else:
            cur_lines.append(line)

    if "\n".join(cur_lines).strip():
        sections.append((cur_title, cur_lines))

    chunks: list[tuple[str, str]] = []
    for title, sec_lines in sections:
        body = "\n".join(sec_lines).strip()
        if not body:
            continue
        chunks.extend(_split_oversized_chunk(title, body, safe_max))
    return chunks


# ---------------------------------------------------------------------------
# Deterministic Markdown Wordbook Parser
# ---------------------------------------------------------------------------


def _split_md_table_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in re.split(r"(?<!\\)\|", stripped)]


def _map_table_columns(headers: list[str]) -> dict[int, str]:
    col_map: dict[int, str] = {}
    used_fields: set[str] = set()
    for idx, header in enumerate(headers):
        norm = re.sub(r"[\s_\-]+", " ", header.strip().lower()).strip(" .:*`")
        for field, names in _COLUMN_SYNONYMS.items():
            if field in used_fields:
                continue
            if norm in names or any(norm == n for n in names):
                col_map[idx] = field
                used_fields.add(field)
                break
    if "word" not in used_fields and len(headers) >= 1 and 0 not in col_map:
        col_map[0] = "word"
        used_fields.add("word")
    if "meaning" not in used_fields and len(headers) >= 2:
        for idx in range(len(headers)):
            if idx not in col_map:
                col_map[idx] = "meaning"
                used_fields.add("meaning")
                break
    return col_map


def _extract_inline_pos_and_phonetic(text: str) -> tuple[str, str, str]:
    """Pull optional ``(pos.)``/``[pos.]`` and ``/ipa/`` markers out of a snippet."""
    pos = ""
    phonetic = ""
    rest = text.strip()

    # Extract phonetic /.../ if present
    pm = re.search(r"/([^/\n]{1,64})/", rest)
    if pm:
        phonetic = pm.group(1).strip()
        rest = (rest[: pm.start()] + " " + rest[pm.end() :]).strip()

    # Extract parenthesized/bracketed pos marker
    pos_m = _POS_PAREN_RE.search(rest)
    if pos_m:
        pos = pos_m.group(1).strip()
        rest = (rest[: pos_m.start()] + " " + rest[pos_m.end() :]).strip()
    elif not phonetic:
        # Check bracketed phonetic like [ɪˈfemərəl] only if not a POS tag
        bm = _PHONETIC_RE.search(rest)
        if bm:
            candidate = (bm.group(1) or bm.group(2) or "").strip()
            if candidate and not re.fullmatch(_POS_PATTERN, candidate, flags=re.IGNORECASE):
                phonetic = candidate
                rest = (rest[: bm.start()] + " " + rest[bm.end() :]).strip()

    rest = re.sub(r"\s+", " ", rest).strip()
    return rest, pos, phonetic


def _parse_list_entry_line(line: str, *, section_title: str) -> dict[str, Any] | None:
    stripped = line.strip()
    if not stripped or _HR_RE.match(stripped):
        return None
    if stripped.startswith("|") or stripped.startswith(">"):
        return None

    has_list_prefix = bool(_LIST_PREFIX_RE.match(stripped))
    body = _LIST_PREFIX_RE.sub("", stripped, count=1).strip()
    if not body:
        return None

    # Ignore pure continuation bullets handled by caller
    if has_list_prefix and _CONTINUATION_RE.match(body):
        return None

    word = ""
    pos = ""
    phonetic = ""
    meaning = ""

    # Pattern 1: **word** ...
    bm = _BOLD_ENTRY_RE.match(body)
    if bm:
        word = bm.group(1).strip()
        rest = bm.group(2).strip()
        if not rest:
            return None
        rest, p_pos, p_ipa = _extract_inline_pos_and_phonetic(rest)
        pos = p_pos
        phonetic = p_ipa
        rest = re.sub(r"^(?:[\u2014\u2013:\uff1a\-]+)\s*", "", rest).strip()
        # Handle leading bare pos like "adj. lasting a short time"
        if not pos:
            lead_pos = re.match(rf"^({_POS_TOKEN}\.)\s+(.+)$", rest, flags=re.IGNORECASE)
            if lead_pos:
                pos = lead_pos.group(1).strip()
                rest = lead_pos.group(2).strip()
        meaning = rest
    else:
        # Pattern 2: delimiter-separated (`—`, `–`, `:`, `：`, ` - `)
        delim_match = re.match(
            r"^(.+?)\s*(?:[\u2014\u2013:\uff1a]|\s-\s)\s*(.+)$",
            body,
        )
        if delim_match:
            left = delim_match.group(1).strip()
            right = delim_match.group(2).strip()
            word_part, p_pos, p_ipa = _extract_inline_pos_and_phonetic(left)
            word = word_part
            pos = p_pos
            phonetic = p_ipa
            meaning = right
            if not pos:
                lead_pos = re.match(rf"^({_POS_TOKEN}\.)\s+(.+)$", meaning, flags=re.IGNORECASE)
                if lead_pos:
                    pos = lead_pos.group(1).strip()
                    meaning = lead_pos.group(2).strip()
        elif has_list_prefix:
            # Pattern 3: list item with (pos.) or [pos.] separator and no colon/dash
            pos_split = re.match(rf"^(.+?)\s+[\(\[\uff08\u3010]\s*({_POS_PATTERN})\s*[\)\]\uff09\u3011]\s+(.+)$", body, flags=re.IGNORECASE)
            if pos_split:
                left = pos_split.group(1).strip()
                word, _, phonetic = _extract_inline_pos_and_phonetic(left)
                pos = pos_split.group(2).strip()
                meaning = pos_split.group(3).strip()

    # Guard against parsing normal prose sentences as word entries
    if not word or not meaning:
        return None
    if len(word) > 80 or len(word.split()) > 6:
        return None

    return _normalize_entry(
        {
            "word": word,
            "pos": pos,
            "phonetic": phonetic,
            "meaning": meaning,
            "section_title": section_title,
        },
        default_section=section_title,
    )


def _apply_continuation(entry: dict[str, Any], key_raw: str, value_raw: str) -> None:
    key = key_raw.strip().lower().rstrip(".")
    val = value_raw.strip()
    if not val:
        return
    if key in ("example", "examples", "ex", "例句"):
        entry["examples"] = _split_examples([*entry["examples"], *_split_examples(val)])
    elif key in ("synonym", "synonyms", "syn", "同义词", "近义词"):
        entry["synonyms"] = _split_list([*entry["synonyms"], *_split_list(val)])
    elif key in ("antonym", "antonyms", "ant", "反义词"):
        entry["antonyms"] = _split_list([*entry["antonyms"], *_split_list(val)])
    elif key in ("alias", "aliases", "form", "forms", "别名", "变形"):
        entry["aliases"] = _split_list([*entry["aliases"], *_split_list(val)])
    elif key in ("phonetic", "ipa", "音标"):
        entry["phonetic"] = _clean_phonetic(val)
    elif key in ("note", "notes", "备注", "注释"):
        entry["notes"] = f"{entry['notes']}\n{val}".strip() if entry["notes"] else val


def parse_wordbook_markdown_deterministic(
    raw_md: str,
    *,
    default_section: str = "",
) -> list[dict[str, Any]]:
    """Deterministically parse Markdown tables and heading-grouped word lists into entries."""
    lines = _strip_noise_lines(raw_md)
    entries: list[dict[str, Any]] = []
    section_title = default_section.strip()
    last_entry: dict[str, Any] | None = None
    in_code_fence = False

    i = 0
    total = len(lines)
    while i < total:
        raw_line = lines[i]
        stripped = raw_line.strip()

        if stripped.startswith("```"):
            in_code_fence = not in_code_fence
            last_entry = None
            i += 1
            continue
        if in_code_fence or not stripped or _HR_RE.match(stripped):
            if not stripped:
                last_entry = None
            i += 1
            continue

        # Headings update current section_title
        hm = _HEADING_RE.match(stripped)
        if hm:
            section_title = hm.group(2).strip()
            last_entry = None
            i += 1
            continue

        # Markdown table detection: header row + separator row
        if "|" in stripped and i + 1 < total and _TABLE_SEP_RE.match(lines[i + 1].strip()):
            headers = _split_md_table_row(stripped)
            col_map = _map_table_columns(headers)
            i += 2
            while i < total:
                row_line = lines[i].strip()
                if not row_line or "|" not in row_line:
                    break
                if _TABLE_SEP_RE.match(row_line):
                    i += 1
                    continue
                cells = _split_md_table_row(row_line)
                raw_entry: dict[str, Any] = {"section_title": section_title}
                for col_idx, field in col_map.items():
                    if col_idx < len(cells):
                        raw_entry[field] = cells[col_idx]
                word_cell = str(raw_entry.get("word") or "")
                word_clean, inline_pos, inline_ipa = _extract_inline_pos_and_phonetic(word_cell)
                raw_entry["word"] = word_clean
                if inline_pos and not raw_entry.get("pos"):
                    raw_entry["pos"] = inline_pos
                if inline_ipa and not raw_entry.get("phonetic"):
                    raw_entry["phonetic"] = inline_ipa
                normalized = _normalize_entry(raw_entry, default_section=section_title)
                if normalized is not None:
                    entries.append(normalized)
                i += 1
            last_entry = None
            continue

        # Continuation bullet under previous list entry (indented or unindented keyword:)
        cont_body = _LIST_PREFIX_RE.sub("", stripped, count=1).strip()
        cm = _CONTINUATION_RE.match(cont_body)
        if cm and last_entry is not None:
            _apply_continuation(last_entry, cm.group(1), cm.group(2))
            i += 1
            continue

        # List / key-value entry
        parsed_entry = _parse_list_entry_line(raw_line, section_title=section_title)
        if parsed_entry is not None:
            entries.append(parsed_entry)
            last_entry = parsed_entry
        else:
            last_entry = None
        i += 1

    return entries


# ---------------------------------------------------------------------------
# LLM Extraction & Payload Assembly
# ---------------------------------------------------------------------------


def _extract_llm_entries_list(parsed: Any) -> list[dict[str, Any]]:
    if isinstance(parsed, list):
        return [x for x in parsed if isinstance(x, dict)]
    if isinstance(parsed, dict):
        for key in ("entries", "words", "items", "vocabulary", "data"):
            val = parsed.get(key)
            if isinstance(val, list):
                return [x for x in val if isinstance(x, dict)]
    return []


async def _extract_entries_with_llm(
    db: "HeronDB",
    llm_profile: dict[str, Any],
    chunks: list[tuple[str, str]],
    report: Report,
) -> tuple[list[dict[str, Any]], bool, list[str]]:
    client = LLMClient(db=db)
    entries: list[dict[str, Any]] = []
    warnings: list[str] = []
    used_llm = False

    for idx, (sec_title, chunk_text) in enumerate(chunks):
        report(
            f"Extracting words from part {idx + 1} of {len(chunks)}...",
            stage="wordbook_extract",
            current=idx,
            total=len(chunks),
        )
        user_prompt = (
            f"Section title hint: {sec_title or DEFAULT_SECTION_TITLE}\n\n"
            f"Markdown chunk ({idx + 1}/{len(chunks)}):\n{chunk_text}"
        )
        try:
            raw_json = await client.chat_json(
                profile_id=llm_profile["id"],
                system_prompt=_LLM_SYSTEM_PROMPT,
                user_prompt=user_prompt,
                temperature=0.1,
                label=f"wordbook_extract_{idx + 1}",
                module_type="quiz",
            )
            used_llm = True
            raw_list = _extract_llm_entries_list(raw_json)
            chunk_entries = [
                norm
                for item in raw_list
                if (norm := _normalize_entry(item, default_section=sec_title)) is not None
            ]
            if chunk_entries:
                entries.extend(chunk_entries)
            else:
                fallback = parse_wordbook_markdown_deterministic(chunk_text, default_section=sec_title)
                if fallback:
                    warnings.append(
                        f"Chunk {idx + 1}: LLM returned no entries; fell back to deterministic parser ({len(fallback)} entries)."
                    )
                    entries.extend(fallback)
        except Exception as exc:
            fallback = parse_wordbook_markdown_deterministic(chunk_text, default_section=sec_title)
            warnings.append(
                f"Chunk {idx + 1}: LLM extraction failed ({type(exc).__name__}: {exc}); "
                f"fell back to deterministic parser ({len(fallback)} entries)."
            )
            entries.extend(fallback)

    return entries, used_llm, warnings


def _format_item_prompt(entry: dict[str, Any]) -> str:
    parts: list[str] = []
    pos = str(entry.get("pos") or "").strip()
    meaning = str(entry.get("meaning") or "").strip()
    phonetic = _clean_phonetic(str(entry.get("phonetic") or ""))
    if pos:
        parts.append(f"[{pos}]")
    parts.append(meaning)
    if phonetic:
        parts.append(f"/{phonetic}/")
    return " ".join(p for p in parts if p).strip()


def _format_card_body_md(canonical_name: str, phonetic: str, senses: list[dict[str, Any]], notes: str) -> str:
    lines: list[str] = [f"# {canonical_name}"]
    if phonetic:
        lines.append(f"\n/{phonetic}/")
    for idx, sense in enumerate(senses, start=1):
        pos = sense.get("pos") or ""
        meaning = sense.get("meaning") or ""
        prefix = f"{idx}. " if len(senses) > 1 else "- "
        pos_part = f"*{pos}* " if pos else ""
        lines.append(f"\n{prefix}{pos_part}{meaning}".rstrip())
        for ex in sense.get("examples") or []:
            lines.append(f"  - Example: {ex}")
        if sense.get("synonyms"):
            lines.append(f"  - Synonyms: {', '.join(sense['synonyms'])}")
        if sense.get("antonyms"):
            lines.append(f"  - Antonyms: {', '.join(sense['antonyms'])}")
    if notes:
        lines.append(f"\n---\n{notes}")
    return "\n".join(lines).strip()


def build_wordbook_payload(
    entries: list[dict[str, Any]],
    *,
    raw_md: str,
    title: str,
    source_ref: str = "",
    tags: list[str] | None = None,
    db: "HeronDB | None" = None,
) -> QuizImportPayload:
    """Assemble a validated ``QuizImportPayload`` v1 from normalized wordbook entries."""
    if not entries:
        raise QuizValidationError("No vocabulary entries could be extracted from the wordbook.")

    raw_bytes = raw_md.encode("utf-8")
    if len(raw_bytes) > MAX_INLINE_ASSET_BYTES:
        raise QuizValidationError(
            f"Wordbook raw.md size ({len(raw_bytes)} bytes) exceeds inline asset limit ({MAX_INLINE_ASSET_BYTES} bytes)."
        )

    clean_title = str(title or "").strip() or "Imported Wordbook"
    clean_tags = [str(t).strip() for t in (tags or []) if str(t).strip()]

    section_orders: dict[str, int] = {}
    section_item_counts: dict[str, int] = {}
    items_out: list[QuizItemInput] = []

    # Group card data by normalized word key so duplicate occurrences merge senses cleanly
    card_groups: dict[str, dict[str, Any]] = {}

    for entry in entries:
        word = entry["word"]
        meaning = entry["meaning"]
        pos = entry.get("pos", "")
        phonetic = entry.get("phonetic", "")
        sec_title = entry.get("section_title", "").strip()
        aliases = [
            a for a in (entry.get("aliases") or []) if normalize_alias(a) != normalize_alias(word)
        ]

        if sec_title not in section_orders:
            section_orders[sec_title] = len(section_orders)
        sec_order = section_orders[sec_title]
        item_order = section_item_counts.get(sec_title, 0)
        section_item_counts[sec_title] = item_order + 1

        hint_text = entry.get("notes", "") or (f"Starts with '{word[0]}' ({len(word)} chars)" if word else "")
        item_payload: dict[str, Any] = {
            "pos": pos,
            "phonetic": phonetic,
            "hint": hint_text,
        }

        items_out.append(
            QuizItemInput(
                section_title=sec_title,
                section_order=sec_order,
                item_order=item_order,
                prompt=_format_item_prompt(entry),
                answer_canonical=word,
                aliases=aliases,
                payload=item_payload,
                card_ref=word,
                card_type="word",
            )
        )

        word_key = normalize_alias(word) or word.lower()
        group = card_groups.get(word_key)
        if group is None:
            group = {
                "canonical_name": word,
                "phonetic": phonetic,
                "aliases": [],
                "senses": [],
                "notes": [],
            }
            card_groups[word_key] = group
        if phonetic and not group["phonetic"]:
            group["phonetic"] = phonetic
        for al in aliases:
            if normalize_alias(al) not in {normalize_alias(x) for x in group["aliases"]}:
                group["aliases"].append(al)
        if entry.get("notes"):
            if entry["notes"] not in group["notes"]:
                group["notes"].append(entry["notes"])
        group["senses"].append(
            {
                "pos": pos,
                "meaning": meaning,
                "examples": list(entry.get("examples") or []),
                "synonyms": list(entry.get("synonyms") or []),
                "antonyms": list(entry.get("antonyms") or []),
            }
        )

    cards_out: list[QuizCardInput] = []
    for group in card_groups.values():
        canonical = group["canonical_name"]
        # If an unambiguous existing `word` card already matches via aliases in DB,
        # skip emitting a duplicate card so ingestion links directly via quiz_card_aliases
        # without clobbering user edits or colliding on letter casing.
        if db is not None:
            resolution = resolve_card_by_alias(db, canonical, card_type="word")
            if resolution.matched_card_id and not resolution.ambiguous:
                continue

        structured: dict[str, Any] = {"senses": group["senses"]}
        if group["phonetic"]:
            structured["phonetic"] = group["phonetic"]
        notes_joined = "\n".join(group["notes"]).strip()
        if notes_joined:
            structured["notes"] = notes_joined

        cards_out.append(
            QuizCardInput(
                card_type="word",
                canonical_name=canonical,
                aliases=group["aliases"],
                structured=structured,
                body_md=_format_card_body_md(canonical, group["phonetic"], group["senses"], notes_joined),
            )
        )

    return QuizImportPayload(
        schema_version=SCHEMA_VERSION,
        deck=QuizDeckInput(
            title=clean_title,
            question_type="text_recall",
            source_type="wordbook_ocr",
            source_ref=str(source_ref or ""),
            tags=clean_tags,
        ),
        items=items_out,
        cards=cards_out,
        assets=[
            QuizAssetInput(
                ref="assets/raw.md",
                scope="deck",
                content_text=raw_md,
                mime_type="text/markdown; charset=utf-8",
            )
        ],
        source_meta={
            "importer": "wordbook_ocr",
            "entry_count": len(entries),
            "card_count": len(cards_out),
        },
    )


# ---------------------------------------------------------------------------
# OCR & LLM Profile Resolution Helpers
# ---------------------------------------------------------------------------


def _resolve_ocr_profile(db: "HeronDB", ocr_profile_id: str | None) -> dict[str, Any]:
    clean_id = str(ocr_profile_id or "").strip()
    if clean_id:
        profile = db.get_ocr_profile(clean_id)
        if profile is None:
            raise QuizValidationError(f"OCR profile not found: {clean_id}")
        return profile

    profile = db.get_default_ocr_profile()
    if profile is not None:
        return profile

    profiles = db.list_ocr_profiles()
    enabled = [p for p in profiles if p.get("enabled", True)]
    if enabled:
        return enabled[0]
    raise QuizValidationError(
        "No OCR profile configured. Add an OCR profile in Global Settings before importing PDF wordbooks."
    )


def _resolve_llm_profile(
    db: "HeronDB | None",
    llm_profile_id: str | None,
    *,
    use_llm: bool | None = None,
) -> tuple[dict[str, Any] | None, str]:
    clean_id = str(llm_profile_id or "").strip()
    if clean_id.lower() == "offline" or use_llm is False:
        return None, ""
    if db is None:
        if clean_id:
            raise QuizValidationError(f"Cannot resolve LLM profile {clean_id!r} without database handle.")
        return None, ""
    if clean_id:
        profile = db.get_llm_profile(clean_id)
        if profile is None:
            raise QuizValidationError(f"LLM profile not found: {clean_id}")
        return profile, ""
    profiles = db.list_llm_profiles()
    if profiles:
        return profiles[0], ""
    return None, "No LLM profile configured; used deterministic Markdown parser."


async def _run_pdf_ocr(
    db: "HeronDB",
    pdf_path: Path,
    *,
    ocr_profile_id: str | None = None,
    max_pages: int | None = None,
    report: Report,
) -> tuple[str, list[str]]:
    profile = _resolve_ocr_profile(db, ocr_profile_id)
    warnings: list[str] = []
    if max_pages is not None and int(max_pages) < 1:
        raise QuizValidationError("max_pages must be >= 1")

    with tempfile.TemporaryDirectory(prefix="heron_wordbook_ocr_") as tmp_dir:
        out_dir = Path(tmp_dir)
        ptype = str(profile.get("provider_type") or "")
        cfg = profile.get("config") or {}
        if max_pages is not None:
            if ptype == "vlm_api":
                llm_pid = str(cfg.get("llm_profile_id") or "").strip()
                if not llm_pid:
                    raise QuizValidationError("VLM OCR profile has no vision LLM profile bound.")
                raw_md, _meta = await ocr_providers.run_vlm_ocr(
                    pdf_path=pdf_path,
                    out_dir=out_dir,
                    llm_client=LLMClient(db=db),
                    profile_id=llm_pid,
                    dpi=int(cfg.get("dpi") or 180),
                    max_pages=int(max_pages),
                    report=report,
                )
            elif ptype == "mineru_local":
                raw_md, _meta = await ocr_providers.run_mineru_local_ocr(
                    pdf_path=pdf_path,
                    out_dir=out_dir,
                    exe=str(cfg.get("exe") or ""),
                    host=str(cfg.get("host") or "127.0.0.1"),
                    port=int(cfg.get("port") or 8765),
                    tier=str(cfg.get("tier") or "standard"),
                    ocr_mode=str(cfg.get("ocr_mode") or "auto"),
                    page_range=f"1-{int(max_pages)}",
                    report=report,
                )
            else:
                warnings.append(
                    f"max_pages={max_pages} is not supported for OCR provider_type={ptype!r}; processing full PDF."
                )
                raw_md, _meta = await ocr_providers.run_ocr_with_profile(
                    profile, pdf_path, out_dir, report=report
                )
        else:
            raw_md, _meta = await ocr_providers.run_ocr_with_profile(
                profile, pdf_path, out_dir, report=report
            )

    if not str(raw_md or "").strip():
        raise QuizValidationError(f"OCR returned empty Markdown for {pdf_path.name}.")
    return raw_md, warnings


# ---------------------------------------------------------------------------
# Importer Plugin
# ---------------------------------------------------------------------------


class WordbookOcrImporter(QuizImporterPlugin):
    """Produce ``QuizImportPayload`` v1 from local PDF, Markdown, or text wordbooks."""

    source_type = "wordbook_ocr"
    display_name = "Wordbook OCR Importer"

    def resolve_source(self, source: Any) -> Path:
        if not isinstance(source, (str, Path)):
            raise QuizValidationError("Wordbook source must be a local file path (.pdf, .md, .txt).")
        path = Path(source).expanduser()
        suffix = path.suffix.lower()
        if suffix not in SUPPORTED_EXTENSIONS:
            raise QuizValidationError(
                f"Unsupported wordbook file extension {suffix!r}; expected one of {SUPPORTED_EXTENSIONS}."
            )
        if not path.exists() or not path.is_file():
            raise QuizValidationError(f"Wordbook file not found: {path}")
        return path

    async def aproduce(
        self,
        source: str | Path,
        *,
        title: str | None = None,
        tags: list[str] | None = None,
        ocr_profile_id: str | None = None,
        llm_profile_id: str | None = None,
        max_pages: int | None = None,
        db: "HeronDB | None" = None,
        use_llm: bool | None = None,
        report: Report = _no_report,
    ) -> tuple[QuizImportPayload, dict[str, Any]]:
        file_path = self.resolve_source(source)
        suffix = file_path.suffix.lower()
        warnings: list[str] = []
        used_ocr = False
        used_llm = False

        # Stage 1: OCR / Text extraction
        if suffix == ".pdf":
            active_db = db or get_db()
            raw_md, ocr_warnings = await _run_pdf_ocr(
                active_db,
                file_path,
                ocr_profile_id=ocr_profile_id,
                max_pages=max_pages,
                report=report,
            )
            warnings.extend(ocr_warnings)
            used_ocr = True
        else:
            active_db = db
            try:
                raw_md = file_path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                raw_md = file_path.read_text(encoding="utf-8-sig")
            if not raw_md.strip():
                raise QuizValidationError(f"Wordbook file is empty: {file_path}")

        # Stage 2: Chunk + extract structured word entries
        chunks = chunk_wordbook_markdown(raw_md, max_chars=MAX_CHUNK_CHARS)
        llm_profile, llm_note = _resolve_llm_profile(
            active_db,
            llm_profile_id,
            use_llm=use_llm,
        )
        if llm_note:
            warnings.append(llm_note)

        if llm_profile is not None and active_db is not None and chunks:
            entries, used_llm, llm_warnings = await _extract_entries_with_llm(
                active_db, llm_profile, chunks, report
            )
            warnings.extend(llm_warnings)
        else:
            entries = parse_wordbook_markdown_deterministic(raw_md)

        # Stage 3: Build QuizImportPayload v1
        deck_title = (str(title).strip() if title else "") or file_path.stem
        payload = build_wordbook_payload(
            entries,
            raw_md=raw_md,
            title=deck_title,
            source_ref=str(file_path),
            tags=tags,
            db=active_db,
        )
        meta = {
            "source_ref": str(file_path),
            "used_ocr": used_ocr,
            "used_llm": used_llm,
            "warnings": warnings,
            "raw_md": raw_md,
            "chunks_count": len(chunks),
        }
        return payload, meta

    def produce(self, source: Any, **options: Any) -> QuizImportPayload:
        """Synchronous wrapper for ``QuizImporterPlugin`` compatibility."""
        title = options.get("title")
        tags = options.get("tags")
        ocr_profile_id = options.get("ocr_profile_id")
        llm_profile_id = options.get("llm_profile_id")
        max_pages = options.get("max_pages")
        db = options.get("db")
        use_llm = options.get("use_llm")

        file_path = self.resolve_source(source)
        # Fast synchronous path for local .md/.txt when LLM is skipped or offline
        if file_path.suffix.lower() in (".md", ".txt") and (
            use_llm is False or str(llm_profile_id or "").strip().lower() == "offline" or db is None
        ):
            try:
                raw_md = file_path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                raw_md = file_path.read_text(encoding="utf-8-sig")
            if not raw_md.strip():
                raise QuizValidationError(f"Wordbook file is empty: {file_path}")
            entries = parse_wordbook_markdown_deterministic(raw_md)
            deck_title = (str(title).strip() if title else "") or file_path.stem
            return build_wordbook_payload(
                entries,
                raw_md=raw_md,
                title=deck_title,
                source_ref=str(file_path),
                tags=tags,
                db=db,
            )

        try:
            asyncio.get_running_loop()
        except RuntimeError:
            payload, _meta = asyncio.run(
                self.aproduce(
                    file_path,
                    title=title,
                    tags=tags,
                    ocr_profile_id=ocr_profile_id,
                    llm_profile_id=llm_profile_id,
                    max_pages=max_pages,
                    db=db,
                    use_llm=use_llm,
                )
            )
            return payload
        raise QuizValidationError(
            "Use `await WordbookOcrImporter().aproduce(...)` when calling inside an active event loop."
        )


# ---------------------------------------------------------------------------
# FastAPI sub-router
# ---------------------------------------------------------------------------


def _raise_http_for_quiz_error(exc: QuizError) -> None:
    detail = {"code": exc.code, "message": str(exc), **exc.details}
    if isinstance(exc, QuizNotFoundError):
        raise HTTPException(status_code=404, detail=detail) from exc
    if isinstance(exc, QuizConflictError):
        raise HTTPException(status_code=409, detail=detail) from exc
    if isinstance(exc, (QuizValidationError, QuizIntegrityError)):
        raise HTTPException(status_code=422, detail=detail) from exc
    raise HTTPException(status_code=400, detail=detail) from exc


class WordbookImportLocalRequest(BaseModel):
    file_path: str
    title: str | None = None
    tags: list[str] = Field(default_factory=list)
    ocr_profile_id: str | None = None
    llm_profile_id: str | None = None
    max_pages: int | None = Field(default=None, ge=1)


wordbook_router = APIRouter(prefix="/importers/wordbook", tags=["quiz-importer-wordbook"])


@wordbook_router.post("/import-local")
async def api_import_wordbook_local(body: WordbookImportLocalRequest) -> dict[str, Any]:
    """Start a job that turns a local ``.pdf``, ``.md``, or ``.txt`` wordbook into a draft.

    What can be checked up front is refused with 422. The job's ``result`` holds
    the draft id; a cancelled or failed job leaves no draft behind.
    """
    db = get_db()
    sources.require_enabled_http(db, sources.WORDBOOK)
    importer = WordbookOcrImporter()
    try:
        source = importer.resolve_source(str(body.file_path or "").strip())
        if source.suffix.lower() == ".pdf":
            _resolve_ocr_profile(db, body.ocr_profile_id)
        _resolve_llm_profile(db, body.llm_profile_id)
    except QuizError as exc:
        _raise_http_for_quiz_error(exc)

    async def _run(job: JobRecord) -> dict[str, Any]:
        payload, meta = await importer.aproduce(
            source,
            title=body.title,
            tags=body.tags,
            ocr_profile_id=body.ocr_profile_id,
            llm_profile_id=body.llm_profile_id,
            max_pages=body.max_pages,
            db=db,
            report=job_manager.reporter(job),
        )
        res = ingest_payload(
            db,
            payload,
            mode="draft",
            channel="importer:wordbook_ocr",
            tool_name="wordbook_import_local",
        )
        warnings = [*meta["warnings"], *(issue.message for issue in res.warnings)]
        job_manager.log(job, f"Draft ready: {payload.deck.title} ({len(payload.items)} items)")
        return {
            "draft_id": res.draft_id,
            "title": payload.deck.title,
            "items_count": len(payload.items),
            "cards_count": len(payload.cards),
            "warnings": list(dict.fromkeys(warnings)),
            "source_ref": meta["source_ref"],
            "used_ocr": bool(meta["used_ocr"]),
            "used_llm": bool(meta["used_llm"]),
        }

    job = job_manager.submit(
        "quiz_wordbook_import", IMPORT_JOBS_ID, f"Import Wordbook ({source.name})", _run
    )
    return job.to_dict()
