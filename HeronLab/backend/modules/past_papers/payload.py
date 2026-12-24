"""The one format in which questions enter the question bank.

Importers and the MCP tools produce a ``QuestionSetPayload``; ``ingestion.py`` checks and stores it.
What a source does not have (a year, marks, an answer) is left empty, never made up.
"""
from __future__ import annotations

import hashlib
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

IMAGE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,80}\.(?:png|jpe?g|gif|webp)", re.I)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Collection(_Strict):
    """What the questions belong to: one subject of an exam board, a workbook, a topic."""

    id: str = Field(
        pattern=r"^[a-z0-9][a-z0-9-]{0,39}$",
        description="Stable id, e.g. 'ocr-h432'. Sets with the same id are listed together.",
    )
    title: str = Field(min_length=1, max_length=120)
    subject: str = Field(default="", max_length=60)
    board: str = Field(default="", max_length=60, description="Exam board; empty for anything but exam papers.")
    kind: Literal["past_paper", "exercise", "other"] = "other"


class Part(_Strict):
    label: str = Field(default="", max_length=20, description="As printed: '(a)' or '(b)(ii)'.")
    text: str = Field(default="", max_length=20000)
    marks: int | None = Field(default=None, ge=0, le=100)
    top: float = Field(default=0.0, ge=0, le=1, description="Where the part starts in the question's image, 0 to 1.")
    bottom: float = Field(default=1.0, ge=0, le=1)


class Answer(_Strict):
    markdown: str = Field(default="", max_length=200000, description="Mark scheme or answer; formulas as $LaTeX$.")
    images: list[str] = Field(default_factory=list, max_length=40)
    text: str = Field(default="", max_length=200000, description="Plain text used only for searching.")
    marks: int | None = Field(default=None, ge=0, le=200, description="Total printed in the mark scheme, if any.")


class Question(_Strict):
    label: str = Field(min_length=1, max_length=20, description="Number as printed: '7' or '12.3'.")
    marks: int | None = Field(default=None, ge=0, le=200)
    markdown: str = Field(default="", max_length=50000, description="The whole question; formulas as $LaTeX$.")
    image: str = Field(default="", description="Image of the question. Either this or markdown is needed.")
    stem: str = Field(default="", max_length=20000, description="Plain text shared by the parts, for searching.")
    parts: list[Part] = Field(default_factory=list, max_length=60)
    answer: Answer | None = None
    warnings: list[str] = Field(default_factory=list, description="What the user should look at.")


class Asset(_Strict):
    name: str = Field(description="File name, used as is in 'image', 'images' and ![](name.png).")
    content_base64: str

    @field_validator("name")
    @classmethod
    def _plain_name(cls, value: str) -> str:
        if not IMAGE_NAME.fullmatch(value):
            raise ValueError("must be a plain png, jpg, gif or webp file name without folders")
        return value


class QuestionSet(_Strict):
    """Questions that belong together: one paper, one chapter."""

    title: str = Field(default="", max_length=120, description="Needed unless there is a series and a paper code.")
    series: str = Field(default="", pattern=r"^(\d{4}-\d{2})?$", description="Exam sitting as YYYY-MM.")
    paper_code: str = Field(default="", pattern=r"^[a-z0-9-]{0,20}$", description="Lower case, e.g. '01'.")
    question_url: str = Field(default="", max_length=1000)
    answer_url: str = Field(default="", max_length=1000)
    expected_questions: int | None = Field(default=None, ge=0, description="Stated by the source, for checking.")
    expected_marks: int | None = Field(default=None, ge=0, description="Stated by the source, for checking.")
    warnings: list[str] = Field(default_factory=list)


class QuestionSetPayload(_Strict):
    schema_version: Literal[1] = 1
    collection: Collection
    set: QuestionSet
    questions: list[Question] = Field(max_length=500)
    assets: list[Asset] = Field(default_factory=list, max_length=300)

    @property
    def code(self) -> str:
        """Paper code, or a stable stand-in made from the title."""
        return self.set.paper_code or "s" + hashlib.sha1(self.set.title.encode()).hexdigest()[:10]

    @property
    def set_id(self) -> str:
        return set_id(self.collection.id, self.set.series, self.code)

    @property
    def relative_dir(self) -> str:
        return relative_dir(self.collection.id, self.set.series, self.code)


def set_id(collection: str, series: str, code: str) -> str:
    return "-".join(part for part in (collection, series, f"p{code}") if part)


def relative_dir(collection: str, series: str, code: str) -> str:
    """Folder of a set below the data root."""
    return f"workspaces/past_papers/{collection}/" + "-".join(part for part in (series, f"p{code}") if part)
