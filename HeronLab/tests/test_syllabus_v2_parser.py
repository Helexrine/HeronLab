"""Offline regression tests for ADR-006 v2 syllabus parser, preprocessor, and prompts."""
from __future__ import annotations

import asyncio
import os
import shutil
from pathlib import Path
from typing import Any

import pytest

from backend.modules.syllabus.parser import (
    analyze_syllabus_parts,
    extract_part_points,
    get_pdf_page_preview,
    render_syllabus_v2_markdown,
)
from backend.modules.syllabus.preprocessor import (
    chunk_part_by_topic,
    detect_topic_reset_points,
    extract_pdf_bookmarks_multilevel,
    preprocess_part_markdown,
    sanitize_text_and_latex,
    slice_pdf_page_ranges,
    split_by_pdf_page,
)


class _FakeLLMClient:
    """Minimal async stub matching LLMClient.chat_json signature."""

    def __init__(self, handler) -> None:
        self._handler = handler
        self.calls: list[dict[str, Any]] = []

    async def chat_json(
        self,
        profile_id: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.1,
        **kwargs: Any,
    ) -> Any:
        self.calls.append(
            {
                "profile_id": profile_id,
                "system_prompt": system_prompt,
                "user_prompt": user_prompt,
                "kwargs": kwargs,
            }
        )
        return self._handler(system_prompt, user_prompt, len(self.calls))


def _build_9fm0_fixture_md() -> str:
    """Synthetic Edexcel 9FM0-shaped OCR Markdown (9 content parts all starting at 1.1,
    missing # headings on option papers, non-contiguous pages, D1/D2 glossaries,
    Appendix 2 pseudo-numbered notation table, broken OCR tables, PUA & bare LaTeX)."""
    return """<a id="p0001"></a>
# Pearson Edexcel Level 3 GCE Further Mathematics 9FM0
Issue 4 — Specification (printed cover)

<a id="p0002"></a>
## Contents
Introduction ................................ 1
Assessment overview ........................ 4

<a id="p0005"></a>
## Assessment overview
Students take Paper 1, Paper 2 (Core Pure) and two optional papers (3A–3D, 4A–4D).
Additional optional papers may be entered beyond the minimum 2.
AO1: Use and apply standard techniques. AO2: Reason and communicate.

<a id="p0010"></a>
# Core Pure Mathematics (Paper 1 and Paper 2)
Printed page 6

| Topic | Code | What students need to learn | Guidance |
| --- | --- | --- | --- |
| 1 Proof | 1.1 | Understand proof by mathematical induction \uf0b7 series and divisibility | e.g. \\sum_{i=1}^{n} i = \\frac{n(n+1)}{2} |
| Topics | What students need to learn | Guidance |
| 1.2 | Prove divisibility results using induction | e.g. show 3 divides n^3 - n |
| and matrix power identities \uf0b4 results | | | |
| 2 Complex numbers | 2.1 | Solve quadratic equations with real coefficients using \\sqrt{b^2-4ac} | |

<a id="p0011"></a>
## 3 Matrices
| 3.1 | Multiply matrices and find inverses using \\frac{1}{\\det A} | Include 3x3 matrices |

<a id="p0014"></a>
Core Pure Mathematics continued (Paper 1 & Paper 2)
| 4 Further algebra | 4.1 | Understand roots of polynomials with \\alpha, \\beta, \\gamma | |

<a id="p0020"></a>
Further Pure Mathematics 1 (Option 3A)
Topic 1: Trigonometry
| 1.1 | Use t-formulae for \\sin\\theta and \\cos\\theta | Exclude hyperbolic substitution |
Topic 2: Calculus
| 2.1 | Use Leibnitz theorem and \\int_0^1 f(x) dx | |

<a id="p0025"></a>
Further Pure Mathematics 2 (Option 4A)
Topic 1: Groups
| 1.1 | Understand group axioms and Lagrange's theorem | |
Topic 2: Number theory
| 2.1 | Use Euclidean algorithm and modular arithmetic | |

<a id="p0030"></a>
Further Statistics 1 (Option 3B)
Topic 1: Discrete random variables
| 1.1 | Understand probability generating functions | |
Topic 2: Poisson and binomial distributions
| 2.1 | Use Poisson approximation | |

<a id="p0035"></a>
Further Statistics 2 (Option 4B)
Topic 1: Linear regression
| 1.1 | Understand residual sums of squares | |
Topic 2: Continuous random variables
| 2.1 | Find cumulative distribution functions | |

<a id="p0040"></a>
Further Mechanics 1 (Option 3C)
Topic 1: Momentum and impulse
| 1.1 | Use impulse-momentum principle in 2D | |
Topic 2: Work, energy and power
| 2.1 | Apply conservation of mechanical energy | |

<a id="p0045"></a>
Further Mechanics 2 (Option 4C)
Topic 1: Motion in a circle
| 1.1 | Solve horizontal and vertical circular motion | |
Topic 2: Centres of mass
| 2.1 | Locate centre of mass of uniform laminas | |

<a id="p0050"></a>
Decision Mathematics 1 (Option 3D)
Topic 1: Algorithms
| 1.1 | Apply bubble sort, quick sort and bin packing | |
Topic 2: Graphs and networks
| 2.1 | Use Kruskal's and Prim's algorithms | |

<a id="p0052"></a>
## D1 Glossary
**Path**: A finite sequence of edges where no vertex is repeated.
**Cycle**: A closed path starting and ending at the same vertex.

<a id="p0055"></a>
Decision Mathematics 2 (Option 4D)
Topic 1: Transportation problems
| 1.1 | Apply north-west corner method and stepping-stone method | |
Topic 2: Game theory
| 2.1 | Solve two-person zero-sum games | |

<a id="p0057"></a>
## D2 Glossary
**Domination**: A strategy dominated by another strategy can be removed.

<a id="p0070"></a>
## Appendix 2: Notation
| Ref | Symbol | Meaning |
| --- | --- | --- |
| 1.1 | \\mathbb{R} | The set of real numbers |
| 1.2 | \\mathbb{C} | The set of complex numbers |
| 2.1 | \\sum | Summation |
"""


def test_pdf_page_anchoring_and_preview() -> None:
    raw_md = _build_9fm0_fixture_md()
    pages = split_by_pdf_page(raw_md)
    assert 10 in pages and 14 in pages and 52 in pages and 70 in pages
    assert "Printed page 6" in pages[10]

    # Non-contiguous pdf_page slicing preserves order and deduplicates
    sliced, used = slice_pdf_page_ranges(
        raw_md,
        [
            {"start_pdf_page": 10, "end_pdf_page": 11, "role": "content"},
            {"start_pdf_page": 14, "end_pdf_page": 14, "role": "content"},
        ],
    )
    assert used == [10, 11, 14]
    assert "1.1" in sliced and "3.1" in sliced and "4.1" in sliced
    assert "Trigonometry" not in sliced

    prev = get_pdf_page_preview(raw_md, 10, max_chars=200)
    assert prev["pdf_page"] == 10
    assert prev["exists"] is True
    assert "<a id=" not in prev["text"]
    assert "Core Pure Mathematics" in prev["text"]
    assert len(prev["text"]) <= 201

    missing = get_pdf_page_preview(raw_md, 999)
    assert missing == {"pdf_page": 999, "exists": False, "text": ""}


def test_sanitize_pua_and_bare_latex_without_double_wrapping() -> None:
    src = (
        "Item \uf0b7 compute \uf0f2 or \\int_0^1 x^2 dx and \\frac{dy}{dx} with \\alpha + \\beta and \\sqrt{x+1}.\n"
        "Unknown glyph \ue999 here.\n"
        "Already wrapped: $\\frac{1}{2}$ and $$\\sum_{i=1}^n i$$.\n"
        "Code inline: `\\frac{a}{b}`.\n"
        "```tex\n\\int_0^1 f(x) dx\n```\n"
        "<a id=\"p0010\"></a>"
    )
    cleaned, warns = sanitize_text_and_latex(src)
    assert "\uf0b7" not in cleaned and "•" in cleaned
    assert "\uf0f2" not in cleaned and "∫" in cleaned
    assert "\ue999" not in cleaned
    assert "$\\frac{dy}{dx}$" in cleaned
    assert "$\\int_0^1$" in cleaned
    assert "$\\sqrt{x+1}$" in cleaned
    assert "$\\alpha$" in cleaned and "$\\beta$" in cleaned
    # No double-wrapping!
    assert "$$\\frac{1}{2}$$" not in cleaned
    assert "$$$$" not in cleaned
    assert "$\\frac{1}{2}$" in cleaned
    assert "`\\frac{a}{b}`" in cleaned
    assert "```tex\n\\int_0^1 f(x) dx\n```" in cleaned
    assert "<a id=\"p0010\"></a>" in cleaned
    assert any("PUA" in w for w in warns)
    assert any("bare LaTeX" in w for w in warns)


@pytest.mark.parametrize(
    ("src", "expected"),
    [
        # Wingdings arrow bullets
        ("\uf0d8 Understand proof", "▸ Understand proof"),
        ("Intro\n  \uf0d8\tUse vectors", "Intro\n  ▸\tUse vectors"),
        ("- \uf0d8 Use vectors", "- ▸ Use vectors"),
        ("\uf0d8Understand proof", "▸Understand proof"),
        ("\uf0d8 A vector has direction", "▸ A vector has direction"),
        ("\uf0d8 理解证明", "▸ 理解证明"),
        ("\uf0d8\nUnderstand proof", "▸\nUnderstand proof"),
        ("| 1.1 | \uf0d8 Use vectors |", "| 1.1 | ▸ Use vectors |"),
        # Symbol-font logical NOT
        ("p \uf0d9 \uf0d8q", "p ∧ ¬q"),
        ("\uf0d8p", "¬p"),
        ("\uf0d8 A \uf0d9 B", "¬ A ∧ B"),
        ("\uf0d8(p \uf0da q)", "¬(p ∨ q)"),
        ("Write \uf0d8 for not", "Write ¬ for not"),
    ],
)
def test_sanitize_distinguishes_arrow_bullet_from_logical_not(src: str, expected: str) -> None:
    cleaned, warns = sanitize_text_and_latex(src)
    assert cleaned == expected
    assert any("PUA" in w for w in warns)


def test_preprocess_table_repairs_md_and_html_rowspan() -> None:
    md_tbl = """<a id="p0010"></a>
| Topic | Code | What students need to learn | Guidance |
| --- | --- | --- | --- |
| 1 Proof | 1.1 | Understand proof by induction | e.g. series |
<a id="p0011"></a>
| Topics | What students need to learn | Guidance |
| --- | --- | --- |
| 1.2 | Prove divisibility results | e.g. 3 divides n^3 - n |
| and matrix power identities | | | |
| 1.3 | Understand proof by contradiction | | |
"""
    repaired, diags = preprocess_part_markdown(md_tbl)
    assert any("subheader" in d.lower() for d in diags)
    assert any("rowspan" in d.lower() for d in diags)
    assert any("continuation" in d.lower() for d in diags)

    lines = [ln for ln in repaired.splitlines() if ln.strip().startswith("|")]
    # Header + separator + 3 repaired data rows (1.1, 1.2 with merged continuation, 1.3)
    assert len(lines) == 5
    # Page anchor preserved!
    assert '<a id="p0011"></a>' in repaired
    # 1.2 shifted right into Code column (col 1) and continuation merged into content (col 2)
    row_12 = lines[3]
    assert row_12.startswith("|  | 1.2 | Prove divisibility results and matrix power identities | e.g. 3 divides n^3 - n |")
    # 1.3 shifted right into Code column
    row_13 = lines[4]
    assert row_13.startswith("|  | 1.3 | Understand proof by contradiction |")

    # HTML table with explicit rowspan and repeated subheader
    html_tbl = """<table>
<tr><th>Topic</th><th>Code</th><th>What students need to learn</th><th>Guidance</th></tr>
<tr><td rowspan="2">1 Proof</td><td>1.1</td><td>Understand induction</td><td>series</td></tr>
<tr><td>1.2</td><td>Prove divisibility</td><td>3 | n^3-n</td></tr>
<tr><th>Topics</th><th>What students need to learn</th><th>Guidance</th><th></th></tr>
<tr><td>and odd/even cases</td><td></td><td></td><td></td></tr>
</table>"""
    repaired_h, diags_h = preprocess_part_markdown(html_tbl)
    assert "<table" not in repaired_h.lower()
    assert any("subheader" in d.lower() for d in diags_h)
    assert any("continuation" in d.lower() for d in diags_h)
    assert "Prove divisibility and odd/even cases" in repaired_h


def test_chunk_part_by_topic_preserves_topic_and_pdf_pages() -> None:
    big_row = "| 2.1 | " + ("Understand matrices and transformations. " * 20) + " |\n"
    md = (
        '<a id="p0010"></a>\n'
        "### Topic 1: Proof\n"
        "| 1.1 | Induction |\n\n"
        '<a id="p0011"></a>\n'
        "### Topic 2: Matrices\n"
        + big_row
        + '<a id="p0012"></a>\n'
        + big_row
    )
    chunks = chunk_part_by_topic(md, max_chars=900)
    assert len(chunks) >= 3
    assert chunks[0]["current_topic_code"] == "1"
    assert chunks[0]["current_topic_title"] == "Proof"
    assert 10 in chunks[0]["pdf_pages"]
    # Topic 2 split across multiple chunks keeps current_topic_code="2"
    assert all(c["current_topic_code"] == "2" for c in chunks[1:])
    assert all(c["current_topic_title"] == "Matrices" for c in chunks[1:])
    assert 12 in chunks[-1]["pdf_pages"]


def test_multilevel_pdf_bookmarks_preserve_raw_pdf_page() -> None:
    import pymupdf

    tmp = Path(__file__).resolve().parent / ".test_tmp" / "syllabus_v2_bm"
    if tmp.exists():
        shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp, exist_ok=True)
    pdf_path = tmp / "sample_9fm0.pdf"

    doc = pymupdf.open()
    for _ in range(12):
        doc.new_page()
    doc.set_toc(
        [
            [1, "Qualification overview", 1],
            [1, "Subject content", 4],
            [2, "Core Pure Mathematics", 5],
            [3, "Paper 1 and Paper 2", 5],
            [2, "Further Pure Mathematics 1", 8],
            [2, "Appendix 2: Notation", 11],
        ]
    )
    doc.save(str(pdf_path))
    doc.close()

    bms = extract_pdf_bookmarks_multilevel(pdf_path, max_level=3)
    assert len(bms) == 6
    assert any(b["level"] == 3 and b["pdf_page"] == 5 for b in bms)
    app2 = next(b for b in bms if "Appendix 2" in b["title"])
    assert app2["excluded_hint"] is True
    # No offset subtraction!
    assert app2["pdf_page"] == 11


def test_9fm0_stage1_deterministic_detection() -> None:
    raw_md = _build_9fm0_fixture_md()

    resets = detect_topic_reset_points(raw_md)
    reset_pages = [r["pdf_page"] for r in resets]
    # Should detect CP (10) and all 8 optional papers (20, 25, 30, 35, 40, 45, 50, 55), NOT Appendix 2 (70)
    assert 10 in reset_pages
    for expected_p in (20, 25, 30, 35, 40, 45, 50, 55):
        assert expected_p in reset_pages, f"Missing reset on pdf_page {expected_p}: {reset_pages}"
    assert 70 not in reset_pages

    result = asyncio.run(analyze_syllabus_parts(raw_md, pdf_path=None, use_llm=False))
    assert result["exam_board"] == "Edexcel"
    assert result["spec_code"] == "9FM0"
    assert result["spec_version"] == "Issue 4"
    assert result["route_rules"].get("allow_extra_optional") is True

    parts_by_code = {p["part_code"]: p for p in result["parts"]}
    for code in ("CP", "FP1", "FP2", "FS1", "FS2", "FM1", "FM2", "D1", "D2"):
        assert code in parts_by_code, f"Missing part {code}: {list(parts_by_code)}"

    # Core Pure shared by Paper 1 & Paper 2 with non-contiguous content pages
    cp = parts_by_code["CP"]
    assert cp["requirement"] == "compulsory"
    assert "Paper 1" in cp["paper_codes"] and "Paper 2" in cp["paper_codes"]
    assert len(cp["page_ranges"]) >= 1
    assert cp["preview_text"]

    # Prerequisite inference on sequential option pairs
    assert "FP1" in parts_by_code["FP2"]["requires_part_codes"]
    assert "FS1" in parts_by_code["FS2"]["requires_part_codes"]
    assert "FM1" in parts_by_code["FM2"]["requires_part_codes"]
    assert "D1" in parts_by_code["D2"]["requires_part_codes"]

    # D1 & D2 attach glossary ranges instead of mixing into content
    d1_roles = {r["role"] for r in parts_by_code["D1"]["page_ranges"]}
    d2_roles = {r["role"] for r in parts_by_code["D2"]["page_ranges"]}
    assert "content" in d1_roles and "glossary" in d1_roles
    assert "content" in d2_roles and "glossary" in d2_roles

    # Appendix 2 is excluded
    assert any("Appendix 2" in ex["title"] for ex in result["excluded_sections"])


def test_9fm0_stage1_llm_refinement_and_fallback() -> None:
    raw_md = _build_9fm0_fixture_md()

    def _ok_handler(_sys: str, _usr: str, _n: int) -> dict[str, Any]:
        return {
            "exam_board": "Edexcel",
            "spec_code": "9FM0",
            "spec_version": "Issue 4",
            "route_rules": {"min_optional": 2, "max_recommended_optional": 2, "allow_extra_optional": True},
            "parts": [
                {
                    "part_code": "CP",
                    "title": "Core Pure Mathematics",
                    "paper_codes": ["Paper 1", "Paper 2"],
                    "requirement": "compulsory",
                    "option_group": "",
                    "requires_part_codes": [],
                    "page_ranges": [
                        {"start_pdf_page": 10, "end_pdf_page": 11, "role": "content"},
                        {"start_pdf_page": 14, "end_pdf_page": 14, "role": "content"},
                    ],
                },
                {
                    "part_code": "D1",
                    "title": "Decision Mathematics 1",
                    "paper_codes": ["Paper 3D"],
                    "requirement": "optional",
                    "option_group": "options",
                    "requires_part_codes": [],
                    "page_ranges": [
                        {"start_pdf_page": 50, "end_pdf_page": 50, "role": "content"},
                        {"start_pdf_page": 52, "end_pdf_page": 52, "role": "glossary"},
                    ],
                },
            ],
            "excluded_sections": [
                {"title": "Appendix 2: Notation", "start_pdf_page": 70, "end_pdf_page": 70, "reason": "Notation"}
            ],
        }

    ok_res = asyncio.run(
        analyze_syllabus_parts(raw_md, llm_profile="p-test", use_llm=True, llm_client=_FakeLLMClient(_ok_handler))
    )
    cp = next(p for p in ok_res["parts"] if p["part_code"] == "CP")
    assert len(cp["page_ranges"]) == 2
    assert cp["page_ranges"][1] == {"start_pdf_page": 14, "end_pdf_page": 14, "role": "content"}

    # LLM failure falls back gracefully to deterministic draft with warning
    def _boom(_sys: str, _usr: str, _n: int) -> Any:
        raise RuntimeError("LLM timeout")

    fb_res = asyncio.run(
        analyze_syllabus_parts(raw_md, llm_profile="p-test", use_llm=True, llm_client=_FakeLLMClient(_boom))
    )
    assert len(fb_res["parts"]) >= 9
    assert any("failed" in w.lower() for w in fb_res["warnings"])


def test_stage2_per_part_namespace_dedup_glossary_and_warnings() -> None:
    raw_md = _build_9fm0_fixture_md()
    stage1 = asyncio.run(analyze_syllabus_parts(raw_md, use_llm=False))
    parts = stage1["parts"]
    assert len(parts) >= 9

    def _stage2_handler(sys_prompt: str, user_prompt: str, _n: int) -> dict[str, Any]:
        if "glossary or reference" in sys_prompt.lower():
            return {"cleaned_markdown": "**Path**: finite sequence without repeated vertex."}
        # Return code "1.1" for EVERY part, plus duplicate "1.2" and skipped "1.4" on CP
        if "Part: [CP]" in user_prompt:
            return {
                "cleaned_markdown": "### Topic 1: Proof\n- Compute \\frac{1}{2} \uf0b7 ok",
                "points": [
                    {
                        "topic_code": "1",
                        "topic_title": "Proof",
                        "code": "1.1",
                        "parent_code": "1",
                        "title": "Induction \uf0b7 series",
                        "description": "Prove \\sum_{i=1}^n i = \\frac{n(n+1)}{2}",
                        "guidance": "",
                        "pdf_pages": [10],
                    },
                    {
                        "topic_code": "1",
                        "topic_title": "Proof",
                        "code": "1.2",
                        "parent_code": "1",
                        "title": "Divisibility first",
                        "description": "First occurrence",
                        "guidance": "",
                        "pdf_pages": [10],
                    },
                    {
                        "topic_code": "1",
                        "topic_title": "Proof",
                        "code": "1.2",
                        "parent_code": "1",
                        "title": "Divisibility duplicate",
                        "description": "Duplicate within same part",
                        "guidance": "",
                        "pdf_pages": [10],
                    },
                    {
                        "topic_code": "1",
                        "topic_title": "Proof",
                        "code": "1.4",
                        "parent_code": "1",
                        "title": "Skipped 1.3 check",
                        "description": "Triggers missing code warning",
                        "guidance": "",
                        "pdf_pages": [10],
                    },
                ],
            }
        # Optional parts all reuse code "1.1"
        return {
            "cleaned_markdown": "### Topic 1\n- Core objective",
            "points": [
                {
                    "topic_code": "1",
                    "topic_title": "Intro",
                    "code": "1.1",
                    "parent_code": "1",
                    "title": "First point of part",
                    "description": "Scoped strictly to this part",
                    "guidance": "",
                    "pdf_pages": [],
                }
            ],
        }

    client = _FakeLLMClient(_stage2_handler)
    all_points: list[dict[str, Any]] = []
    part_markdowns: dict[str, dict[str, str]] = {}
    cp_result: dict[str, Any] = {}
    d1_result: dict[str, Any] = {}

    for idx, part in enumerate(parts, start=1):
        p = {**part, "id": f"pt-{idx}"}
        res = asyncio.run(extract_part_points(raw_md, p, llm_profile="p-test", llm_client=client))
        if p["part_code"] == "CP":
            cp_result = res
        if p["part_code"] == "D1":
            d1_result = res
        part_markdowns[p["id"]] = {
            "cleaned_markdown": res["cleaned_markdown"],
            "appendix_markdown": res["appendix_markdown"],
        }
        for pt in res["points"]:
            all_points.append({**pt, "part_id": p["id"], "part_code": p["part_code"]})

    # Every single one of the 9 parts keeps its own code="1.1"!
    one_point_ones = [pt for pt in all_points if pt["code"] == "1.1"]
    assert len(one_point_ones) == len(parts)
    assert len({pt["part_code"] for pt in one_point_ones}) == len(parts)

    # Within CP: duplicate 1.2 deduplicated, skipped 1.3 warned, PUA & bare LaTeX repaired
    cp_codes = [pt["code"] for pt in cp_result["points"]]
    assert cp_codes == ["1.1", "1.2", "1.4"]
    assert cp_result["points"][0]["title"] == "Induction • series"
    assert "$\\frac{n(n+1)}{2}$" in cp_result["points"][0]["description"]
    assert "$\\frac{1}{2}$" in cp_result["cleaned_markdown"]
    assert any("duplicate code '1.2'" in w.lower() for w in cp_result["warnings"])
    assert any("1.3" in w for w in cp_result["warnings"])

    # D1 glossary goes ONLY to appendix_markdown, NEVER into points
    assert "### Glossary" in d1_result["appendix_markdown"]
    assert "Path" in d1_result["appendix_markdown"]
    assert all("path" not in pt["title"].lower() for pt in d1_result["points"])

    # Render v2 readable markdown
    rendered = render_syllabus_v2_markdown(
        syllabus={"title": "Edexcel 9FM0", "subject": "Further Maths", "exam_board": "Edexcel", "spec_code": "9FM0", "spec_version": "Issue 4"},
        parts=[{**p, "id": f"pt-{i}"} for i, p in enumerate(parts, start=1)],
        points=all_points,
        part_markdowns=part_markdowns,
    )
    assert "schema_version: 2" in rendered
    assert "## [CP] " in rendered
    assert "## [D1] " in rendered
    assert "### Glossary" in rendered

    # Fallback rendering without part_markdowns emits Topic & Point headings
    rendered_pts_only = render_syllabus_v2_markdown(
        syllabus={"title": "Edexcel 9FM0", "subject": "Further Maths"},
        parts=[{**parts[0], "id": "pt-1"}],
        points=[pt for pt in all_points if pt["part_code"] == "CP"],
        part_markdowns=None,
    )
    assert "### Topic 1: Proof" in rendered_pts_only
    assert "#### [1.1] Induction • series" in rendered_pts_only


def test_stage2_empty_content_range_emits_warning() -> None:
    empty_part = {
        "id": "pt-empty",
        "part_code": "EMPTY",
        "title": "Empty Part",
        "page_ranges": [{"start_pdf_page": 999, "end_pdf_page": 1000, "role": "content"}],
    }
    res = asyncio.run(
        extract_part_points("<a id=\"p0001\"></a>\nHello", empty_part, llm_profile="p-test", llm_client=_FakeLLMClient(lambda *_: {}))
    )
    assert res["points"] == []
    assert any("empty" in w.lower() for w in res["warnings"])
