"""A made-up paper with transcriptions, stored in the throwaway data root of a UI test.

No Pearson material: the two questions are invented here. Run with HERON_DATA_ROOT set.
"""
from __future__ import annotations

import pymupdf

from backend.core.db import get_db
from backend.modules.past_papers import source, split, store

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


def _page(path, lines: list[str]) -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=420, height=220)
    for number, line in enumerate(lines):
        page.insert_text((28, 40 + 26 * number), line, fontsize=12)
    page.get_pixmap(dpi=150).save(str(path))
    doc.close()


def main() -> None:
    db = get_db()
    relative = f"workspaces/past_papers/{source.SPEC}/2023-06-p01"
    folder = db.get_data_root() / relative
    folder.mkdir(parents=True, exist_ok=True)
    _page(folder / "q01.png", ["1.  A curve has equation  y = x^2 - 4x + 7", "(a) Find the turning point.   (3)",
                               "(b) State where y is decreasing.   (1)"])
    _page(folder / "q02.png", ["2.  Sketch a trapezium.   (2)"])
    _page(folder / "ms01-1.png", ["1(a)  dy/dx = 2x - 4     M1", "      x = 2, y = 3       A1", "1(b)  x < 2              B1"])
    _page(folder / "ms02-1.png", ["2     Correct shape      B1"])
    pid = store.paper_id(source.SPEC, "2023-06", "01")
    store.save_paper(db, {
        "id": pid, "spec": source.SPEC, "series": "2023-06", "paper_code": "01", "dir": relative,
        "qp_url": "", "ms_url": "", "total_marks": 6, "warnings": [],
    })

    def question(number: int, marks: int, stem: str, parts: list[tuple[str, str, int]], ms_text: str) -> dict:
        return split.question_as_dict(split.Question(
            number=number, marks=marks, stem=stem, image=f"q{number:02d}.png",
            parts=[split.Part(label, mark, text) for label, text, mark in parts],
        )) | {"ms_images": [f"ms{number:02d}-1.png"], "ms_text": ms_text}

    store.replace_questions(db, pid, [
        question(1, 4, "A curve has equation y = x 2 - 4x + 7",
                 [("(a)", "Find the coordinates of the turning point of the curve.", 3),
                  ("(b)", "State the range of values of x for which y is decreasing.", 1)],
                 "dy dx = 2x - 4 M1 x = 2 y = 3 A1 x < 2 set notation B1"),
        question(2, 2, "Sketch a trapezium.", [("", "Sketch a trapezium.", 2)], "Correct shape B1"),
    ])
    for number, text, scheme in ((1, QUESTION, SCHEME), (2, "Sketch a trapezium.", "Correct shape B1")):
        store.set_transcript(db, f"{pid}-q{number}", "markdown", text)
        store.set_transcript(db, f"{pid}-q{number}", "ms_markdown", scheme)


if __name__ == "__main__":
    main()
