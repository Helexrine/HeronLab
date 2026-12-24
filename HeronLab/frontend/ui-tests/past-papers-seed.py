"""A made-up paper with transcriptions, stored in the throwaway data root of a UI test.

No Pearson material: the two questions are invented here. Run with HERON_DATA_ROOT set.
"""
from __future__ import annotations

import json

import pymupdf

from backend.core.db import get_db
from backend.modules.past_papers import ingestion, service, store
from backend.modules.past_papers.importers import EdexcelImporter
from backend.modules.past_papers.payload import Answer, Part, Question, QuestionSet, QuestionSetPayload

QUESTION = (
    "A curve has equation $y = x2 - 4x + 7$.\n\n"
    "(a) Find the coordinates of the turning point of the curve.\n\n"
    "(b) State the range of values of x for which y is decreasinq."
)
SCHEME = (
    "| Question | Scheme | Marks |\n|---|---|---|\n"
    "| 1(a) | $\\frac{dy}{dx} = 2x - 4$ | M1 |\n"
    "|  | Sets gradient to zero, $x = 2$ and $y = 3$ | A1 |\n"
    "| 1(b) | $x \\lt 2$, accept equivalent set notaton | B1 |"
)

# What an outside AI would hand in: no year, no pictures of the page, one question without marks or answer.
PUSHED = {
    "collection": {"id": "made-up-workbook", "title": "化学练习册", "subject": "化学", "kind": "exercise"},
    "set": {"title": "第 12 章 电极电势"},
    "questions": [
        {
            "label": "12.1", "marks": 3,
            "markdown": "A cell is made from the half-cells $\\mathrm{Zn^{2+}/Zn}$ and $\\mathrm{Cu^{2+}/Cu}$.\n\n"
                        "(a) Write the overall equation.\n\n(b) Calculate the cell potential from "
                        "$-0.76\\,\\mathrm{V}$ and $+0.34\\,\\mathrm{V}$.",
            "parts": [{"label": "(a)", "marks": 1}, {"label": "(b)", "marks": 2}],
            "answer": {"markdown": "(a) $\\mathrm{Zn + Cu^{2+} \\rightarrow Zn^{2+} + Cu}$\n\n"
                                   "(b) $0.34 - (-0.76) = 1.10\\,\\mathrm{V}$"},
        },
        {"label": "12.2", "markdown": "Explain why a salt bridge is needed."},
    ],
}


def _page(path, lines: list[str]) -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=420, height=220)
    for number, line in enumerate(lines):
        page.insert_text((28, 40 + 26 * number), line, fontsize=12)
    page.get_pixmap(dpi=150).save(str(path))
    doc.close()


def main() -> None:
    db = get_db()
    payload = QuestionSetPayload(
        collection=EdexcelImporter.collections[0], set=QuestionSet(series="2023-06", paper_code="01"),
        questions=[
            Question(
                label="1", marks=4, stem="A curve has equation y = x 2 - 4x + 7", image="q01.png",
                parts=[
                    Part(label="(a)", text="Find the coordinates of the turning point of the curve.", marks=3),
                    Part(label="(b)", text="State the range of values of x for which y is decreasing.", marks=1),
                ],
                answer=Answer(images=["ms01-1.png"], text="dy dx = 2x - 4 M1 x = 2 y = 3 A1 x < 2 set notation B1"),
            ),
            Question(
                label="2", marks=2, stem="Sketch a trapezium.", image="q02.png",
                parts=[Part(text="Sketch a trapezium.", marks=2)],
                answer=Answer(images=["ms02-1.png"], text="Correct shape B1"),
            ),
        ],
    )
    folder = db.get_data_root() / payload.relative_dir
    folder.mkdir(parents=True, exist_ok=True)
    _page(folder / "q01.png", ["1.  A curve has equation  y = x^2 - 4x + 7", "(a) Find the turning point.   (3)",
                               "(b) State where y is decreasing.   (1)"])
    _page(folder / "q02.png", ["2.  Sketch a trapezium.   (2)"])
    _page(folder / "ms01-1.png", ["1(a)  dy/dx = 2x - 4     M1", "      x = 2, y = 3       A1", "1(b)  x < 2              B1"])
    _page(folder / "ms02-1.png", ["2     Correct shape      B1"])
    pid = ingestion.ingest(db, payload, "edexcel")
    for number, text, scheme in ((1, QUESTION, SCHEME), (2, "Sketch a trapezium.", "Correct shape B1")):
        store.set_transcript(db, f"{pid}-q{number}", "markdown", text)
        store.set_transcript(db, f"{pid}-q{number}", "ms_markdown", scheme)
    ingestion.ingest_pushed(db, PUSHED, "mcp")
    papers = [
        {"series": series, "paper_code": code, "paper_name": name, "qp_url": "https://example.invalid/a.pdf",
         "ms_url": "" if series == "2025-06" and code == "31" else "https://example.invalid/b.pdf"}
        for series in ("2025-06", "2024-06", "2023-06")
        for code, name in (("01", "Paper 1: Pure"), ("02", "Paper 2: Pure"), ("31", "Paper 31: Statistics"))
    ]
    (service.module_dir(db) / "catalog-9ma0.json").write_text(json.dumps({"papers": papers}), encoding="utf-8")
    papers = [
        {"series": series, "paper_code": code, "paper_name": name, "qp_url": "https://example.invalid/a.pdf",
         "ms_url": "https://example.invalid/b.pdf"}
        for series in ("2025-06", "2024-06")
        for code, name in (("01", "Paper 1 Widgets"), ("02", "Paper 2 Gears"), ("03", "Paper 3 Both"))
    ]
    (service.module_dir(db) / "catalog-ocr-h432.json").write_text(json.dumps({"papers": papers}), encoding="utf-8")


if __name__ == "__main__":
    main()
