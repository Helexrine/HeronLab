"""Tests for deterministic TOC slicing, chapter sub-agent Block/Warn quality gate, and Markdown rendering."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from backend.modules.textbook.book_ingestor import slice_book_by_toc
from backend.modules.textbook.chapter_harness import (
    build_chapter_output_schema_guide,
    render_chapter_markdown,
    validate_chapter_payload,
)
from backend.modules.textbook.settings import BUILTIN_PRESETS


def _fresh_dir(name: str) -> Path:
    root = Path(__file__).resolve().parent / ".test_tmp" / name
    if root.exists():
        shutil.rmtree(root)
    os.makedirs(root, exist_ok=True)
    return root


SAMPLE_BOOK_MD = """<a id="p0001"></a>
<!-- blk b0001-0 -->
## Chapter 1: Algebraic Methods
<!-- blk b0001-1 -->
Proof by contradiction assumes the negation of the statement.

<a id="p0002"></a>
<!-- blk b0002-0 -->
Example: Prove that $\\sqrt{2}$ is irrational.

<a id="p0010"></a>
<!-- blk b0010-0 -->
## Chapter 2: Radians
<!-- blk b0010-1 -->
Arc length is $l = r\\theta$ where $\\theta$ is in radians.
"""


def test_deterministic_toc_slicing() -> None:
    ws_dir = _fresh_dir("slicing")
    chapters = [
        {"chapter_no": "1", "title": "Algebraic Methods", "start_page": 1, "end_page": 5, "sections": []},
        {"chapter_no": "2", "title": "Radians", "start_page": 10, "end_page": 15, "sections": []},
    ]
    sliced = slice_book_by_toc(ws_dir, SAMPLE_BOOK_MD, chapters)
    assert len(sliced) == 2
    ch1_text = (ws_dir / sliced[0]["chapter_md_rel"]).read_text(encoding="utf-8")
    ch2_text = (ws_dir / sliced[1]["chapter_md_rel"]).read_text(encoding="utf-8")
    assert "Proof by contradiction" in ch1_text
    assert "Arc length" not in ch1_text
    assert "Arc length" in ch2_text


def test_quality_gate_blocks_fake_block_id_and_unbalanced_latex() -> None:
    preset = BUILTIN_PRESETS["pure_math_derivation"]
    bad_payload = {
        "chapter_no": "1",
        "chapter_title": "Algebraic Methods",
        "glossary": [],
        "themes": [],
        "knowledge_points": [
            {
                "id": "KP-BOOK-1.1-1",
                "section": "1.1",
                "title": "Proof by contradiction",
                "pages": ["1", "2"],
                "block_ids": ["b9999-99"],  # Fake block ID
                "core_statement": "Assume $\\sqrt{2} = a/b is rational.",  # Unbalanced $
                "derivation_or_proof": "",
                "formulas_with_examples": [],
            }
        ],
    }
    blocks, warns = validate_chapter_payload(bad_payload, SAMPLE_BOOK_MD, preset)
    assert any("non-existent block_ids" in e for e in blocks)
    assert any("unbalanced LaTeX" in e for e in blocks)
    assert any("no derivation/proof" in w for w in warns)


def test_valid_chapter_passes_gate_and_renders_english_markdown() -> None:
    preset = BUILTIN_PRESETS["applied_science_glossary"]
    good_payload = {
        "chapter_no": "2",
        "chapter_title": "Radians",
        "overview": "Introduces radian measure and circular arc/sector formulae.",
        "glossary": [
            {
                "term": "Radian",
                "symbol": "\\text{rad}",
                "definition": "Angle subtended at the centre by an arc equal in length to the radius.",
                "intuition": "Natural dimensionless angle unit for calculus.",
                "page": "10",
            }
        ],
        "themes": [
            {
                "no": 1,
                "title": "Circular Measure",
                "guidance": "Always convert angles to radians before applying arc and sector rules.",
                "kp_ids": ["KP-P2-2.1-1"],
            }
        ],
        "knowledge_points": [
            {
                "id": "KP-P2-2.1-1",
                "section": "2.1",
                "title": "Arc length in radians",
                "pages": ["10"],
                "block_ids": ["b0010-1"],
                "core_statement": "For a circle of radius $r$, arc length is $l = r\\theta$.",
                "derivation_or_proof": "By proportion, $\\frac{l}{2\\pi r} = \\frac{\\theta}{2\\pi} \\implies l = r\\theta$.",
                "formulas_with_examples": [
                    {
                        "name": "Arc length",
                        "formula_latex": "l = r\\theta",
                        "conditions": "$\\theta$ in radians.",
                        "worked_example_problem": "Radius $5$ cm, angle $0.4$ rad.",
                        "worked_example_solution": "$l = 5 \\times 0.4 = 2.0\\text{ cm}$.",
                        "source_page": "10",
                    }
                ],
                "pitfalls": ["Forgetting to convert degrees to radians."],
                "prereq_notes": "Circle circumference $2\\pi r$.",
            }
        ],
    }
    blocks, warns = validate_chapter_payload(good_payload, SAMPLE_BOOK_MD, preset)
    assert blocks == []
    assert warns == []

    md = render_chapter_markdown(
        good_payload,
        doc_id="doc-tb-p2-ch02",
        subject="AL-Mathematics",
        syllabus_id="syl-1",
        book_code="P2",
        chapter_no="2",
        preset_id="applied_science_glossary",
    )
    assert "heron_managed: true" in md
    assert "## Original Textbook Index" in md
    assert "## Terminology & Notation Glossary" in md
    assert "**Derivation / Proof**" in md
    assert "**Worked Example:**" in md
    assert "## Formula Quick Reference" in md
    assert "| Arc length | $l = r\\theta$ |" in md
    assert "| `$" not in md


def test_preset_toggles_control_schema_and_rendered_sections() -> None:
    payload = {
        "chapter_no": "2",
        "chapter_title": "Radians",
        "glossary": [
            {"term": "Radian", "symbol": "\\text{rad}", "definition": "Def", "intuition": "Int", "page": "10"}
        ],
        "themes": [],
        "knowledge_points": [
            {
                "id": "KP-P2-2.1-1",
                "section": "2.1",
                "title": "Arc length",
                "pages": ["10"],
                "block_ids": ["b0010-1"],
                "core_statement": "Arc length is $l = r\\theta$.",
                "derivation_or_proof": "Proof chain.",
                "formulas_with_examples": [
                    {
                        "name": "Arc length",
                        "formula_latex": "l = r\\theta",
                        "conditions": "$\\theta$ in rad.",
                        "worked_example_problem": "Find $l$.",
                        "worked_example_solution": "$l = 2$.",
                        "source_page": "10",
                    }
                ],
            }
        ],
    }

    minimal_preset = {
        "id": "minimal",
        "require_glossary": False,
        "require_derivation": False,
        "require_formula_examples": False,
    }
    guide = build_chapter_output_schema_guide(minimal_preset)
    assert "OMIT — return an empty array `[]`" in guide
    assert "OMIT — return an empty string" in guide

    md_min = render_chapter_markdown(
        payload,
        doc_id="doc-tb-p2-ch02",
        subject="AL-Mathematics",
        syllabus_id="syl-1",
        book_code="P2",
        chapter_no="2",
        preset_id="minimal",
        preset=minimal_preset,
    )
    assert "## Terminology & Notation Glossary" not in md_min
    assert "**Derivation / Proof**" not in md_min
    assert "**Worked Example:**" not in md_min
    assert "| Arc length | $l = r\\theta$ |" in md_min
