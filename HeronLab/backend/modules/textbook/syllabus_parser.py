"""Backward-compatibility re-export shim for backend.modules.syllabus.parser."""
from backend.modules.syllabus.parser import (
    SYLLABUS_CLEAN_EXTRACT_PROMPT,
    SYLLABUS_SYSTEM_PROMPT,
    SYLLABUS_TOC_CLASSIFY_PROMPT,
    SYLLABUS_TOC_SYSTEM_PROMPT,
    clean_and_extract_syllabus,
    extract_syllabus_points,
    extract_syllabus_toc,
    load_syllabus,
    parse_syllabus_markdown,
    render_readable_syllabus_markdown,
    render_toc_raw_markdown,
    save_syllabus_manual,
    slice_syllabus_sections,
)

__all__ = [
    "SYLLABUS_CLEAN_EXTRACT_PROMPT",
    "SYLLABUS_SYSTEM_PROMPT",
    "SYLLABUS_TOC_CLASSIFY_PROMPT",
    "SYLLABUS_TOC_SYSTEM_PROMPT",
    "clean_and_extract_syllabus",
    "extract_syllabus_points",
    "extract_syllabus_toc",
    "load_syllabus",
    "parse_syllabus_markdown",
    "render_readable_syllabus_markdown",
    "render_toc_raw_markdown",
    "save_syllabus_manual",
    "slice_syllabus_sections",
]
