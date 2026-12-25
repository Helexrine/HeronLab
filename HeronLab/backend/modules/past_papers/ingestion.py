"""The only way into the question bank: validate a payload, check it for gaps, store it as a whole."""
from __future__ import annotations

import base64
import binascii
import hashlib
import re
import shutil
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from backend.core.db import HeronDB

from . import store
from .payload import Question, QuestionSetPayload

OWN_SOURCES = ("pdf", "file", "manual", "mcp")
"""Import sources besides the websites; ``source_type`` of a set names the one it came through."""

MAX_IMAGE_BYTES = 10 * 1024 * 1024
_SIGNATURES = (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF87a", b"GIF89a")
_IMAGE_REF = re.compile(r"(!\[[^\]]*\]\(\s*|<img\b[^>]*?\bsrc\s*=\s*[\"']?)([^)\s\"'>]+)", re.I)


class PayloadError(Exception):
    """The payload cannot be stored; ``issues`` says where and why."""

    def __init__(self, issues: list[dict[str, str]]) -> None:
        super().__init__("；".join(f"{issue['path']}: {issue['message']}" for issue in issues[:5]))
        self.issues = issues


class DuplicateSetError(Exception):
    """The set is already there. It is never overwritten, because it may have been proofread."""


# ---- validating what comes from outside ----
def _decode(content: str) -> bytes:
    if len(content) > MAX_IMAGE_BYTES * 4 // 3 + 4:
        raise ValueError(f"larger than {MAX_IMAGE_BYTES // 1024 // 1024} MB")
    try:
        data = base64.b64decode(content, validate=True)
    except binascii.Error as exc:
        raise ValueError("not valid base64") from exc
    if not data.startswith(_SIGNATURES) and not (data[:4] == b"RIFF" and data[8:12] == b"WEBP"):
        raise ValueError("not a png, jpg, gif or webp image")
    return data


def parse(raw: Any) -> tuple[QuestionSetPayload, dict[str, bytes]]:
    """A payload from outside with its images decoded, or a ``PayloadError`` that lists every problem."""
    try:
        payload = QuestionSetPayload.model_validate(raw)
    except ValidationError as exc:
        raise PayloadError([
            {"path": ".".join(map(str, item["loc"])) or "payload", "message": item["msg"]} for item in exc.errors()
        ]) from exc
    issues: list[dict[str, str]] = []

    def refuse(path: str, message: str) -> None:
        issues.append({"path": path, "message": message})

    if not payload.questions:
        refuse("questions", "at least one question is needed")
    if not payload.set.title and not (payload.set.series and payload.set.paper_code):
        refuse("set.title", "needed unless both series and paper_code are given")
    images: dict[str, bytes] = {}
    for index, asset in enumerate(payload.assets):
        if asset.name.lower() in map(str.lower, images):  # one file on Windows
            refuse(f"assets.{index}.name", "used twice")
        try:
            images[asset.name] = _decode(asset.content_base64)
        except ValueError as exc:
            refuse(f"assets.{index}.content_base64", str(exc))
            images[asset.name] = b""
    for index, question in enumerate(payload.questions):
        path = f"questions.{index}"
        if not question.markdown.strip() and not question.image:
            refuse(path, "needs markdown or an image")
        answer = question.answer
        if answer and not answer.markdown.strip() and not answer.images:
            refuse(f"{path}.answer", "needs markdown or images; leave it out if there is no answer")
        named = [(f"{path}.image", question.image)] if question.image else []
        named += [(f"{path}.markdown", ref) for _, ref in _IMAGE_REF.findall(question.markdown)]
        if answer:
            named += [(f"{path}.answer.images", name) for name in answer.images]
            named += [(f"{path}.answer.markdown", ref) for _, ref in _IMAGE_REF.findall(answer.markdown)]
        for where, name in named:
            if name not in images:
                refuse(where, f"image {name[:80]!r} is not among the assets; web addresses are not allowed")
    if issues:
        raise PayloadError(issues)
    return payload, images


def _stored_name(name: str) -> str:
    """Pushed images are kept as figures, which the page knows how to show."""
    return f"fig-{name}"


def _with_stored_names(payload: QuestionSetPayload) -> QuestionSetPayload:
    payload = payload.model_copy(deep=True)

    def rename(text: str) -> str:
        return _IMAGE_REF.sub(lambda m: m.group(1) + _stored_name(m.group(2)), text)

    for question in payload.questions:
        question.markdown = rename(question.markdown)
        question.image = question.image and _stored_name(question.image)
        if question.answer:
            question.answer.markdown = rename(question.answer.markdown)
            question.answer.images = [_stored_name(name) for name in question.answer.images]
    return payload


# ---- checking numbers and marks, the same for every source ----
def check_marks(total: int, parts: list[int]) -> list[str]:
    """0 stands for marks that are not known."""
    if not total or not any(parts) or sum(parts) == total:
        return []
    return [f"小问分值合计 {sum(parts)}，题目总分是 {total}"]


def numbers(questions: list[Question]) -> list[int]:
    """Printed numbers where they are plain and distinct, else the position."""
    labels = [question.label for question in questions]
    if all(re.fullmatch(r"[1-9]\d{0,3}", label) for label in labels) and len(set(labels)) == len(labels):
        return [int(label) for label in labels]
    return list(range(1, len(labels) + 1))


def self_check(payload: QuestionSetPayload) -> None:
    """Add a warning wherever the numbers do not add up. Whatever has none needs no look from the user."""
    questions, about = payload.questions, payload.set
    is_paper = payload.collection.kind == "past_paper"
    has_answers = any(question.answer for question in questions)
    seen: set[str] = set()
    for index, question in enumerate(questions, start=1):
        if question.label in seen:
            question.warnings.append(f"题号重复：{question.label}")
        elif is_paper and question.label != str(index):
            question.warnings.append(f"题号不连续：这里应该是第 {index} 题")
        seen.add(question.label)
        question.warnings += check_marks(question.marks or 0, [part.marks or 0 for part in question.parts])
        answer = question.answer
        if is_paper and has_answers and not answer:
            question.warnings.append("没有找到这一题的评分标准")
        elif answer and answer.marks and question.marks and answer.marks != question.marks:
            question.warnings.append(f"评分标准写 {answer.marks} 分，试卷写 {question.marks} 分")

    total = sum(question.marks or 0 for question in questions)
    if not questions:
        about.warnings.append("没有识别到任何题目")
    if about.expected_questions and about.expected_questions != len(questions):
        about.warnings.append(f"封面写着 {about.expected_questions} 题，实际切出 {len(questions)} 题")
    if about.expected_marks and about.expected_marks != total:
        about.warnings.append(f"整卷应为 {about.expected_marks} 分，各题合计 {total} 分")
    if is_paper and questions and not has_answers:
        about.warnings.append("评分标准没有切出来" if about.answer_url else "这套卷子没有评分标准")


# ---- storing ----
def ingest(db: HeronDB, payload: QuestionSetPayload, source_type: str) -> str:
    """Store a set whose images are already in its folder; returns the set's id."""
    if store.get_paper(db, payload.set_id):
        raise DuplicateSetError(payload.set_id)
    self_check(payload)
    store.add_set(db, payload, numbers(payload.questions), source_type)
    return payload.set_id


def ingest_pushed(db: HeronDB, raw: Any, source_type: str) -> dict[str, Any]:
    """Validate and store a payload from outside. Nothing is left behind when it fails."""
    payload, images = parse(raw)
    if store.get_paper(db, payload.set_id):
        raise DuplicateSetError(payload.set_id)
    payload = _with_stored_names(payload)
    folder: Path = db.get_data_root() / payload.relative_dir
    existed = folder.exists()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        for name, content in images.items():
            (folder / _stored_name(name)).write_bytes(content)
        ingest(db, payload, source_type)
    except BaseException:
        if not existed:
            shutil.rmtree(folder, ignore_errors=True)
        raise
    return summary(payload)


def add_by_hand(
    db: HeronDB, *, collection: str, set: str, label: str, marks: int | None, markdown: str, answer: str,
    assets: list[dict[str, str]],
) -> dict[str, str]:
    """Add one typed question to the set called ``set`` in ``collection``; either is made when it is not there."""
    collection, set, label = collection.strip(), set.strip(), label.strip()
    known = next((c for c in store.list_collections(db) if c["title"] == collection), None)
    about = {key: known[key] for key in ("id", "title", "subject", "board", "kind")} if known else {
        "id": "own-" + hashlib.sha1(collection.encode()).hexdigest()[:10], "title": collection, "kind": "exercise",
    }
    question: dict[str, Any] = {"label": label, "marks": marks, "markdown": markdown}
    if answer.strip():
        question["answer"] = {"markdown": answer}
    raw = {"collection": about, "set": {"title": set}, "questions": [question], "assets": assets}
    with store.lock:
        payload, images = parse(raw)
        pid = payload.set_id
        if not store.get_paper(db, pid):
            ingest_pushed(db, raw, "manual")
            return {"paper_id": pid, "question_id": store.question_ids(db, pid)[0]}
        payload = _with_stored_names(payload)
        folder = db.get_data_root() / payload.relative_dir
        written = [folder / _stored_name(name) for name in images]
        if any(path.exists() for path in written):
            raise ValueError("图片重名，请重新粘贴图片")
        try:
            folder.mkdir(parents=True, exist_ok=True)
            for path, content in zip(written, images.values()):
                path.write_bytes(content)
            return {"paper_id": pid, "question_id": store.append_question(db, pid, payload.questions[0])}
        except BaseException:
            for path in written:
                path.unlink(missing_ok=True)
            raise


def summary(payload: QuestionSetPayload) -> dict[str, Any]:
    """What was taken in and what the checks found, for the one who sent it."""
    return {
        "set_id": payload.set_id,
        "questions": len(payload.questions),
        "answers": sum(question.answer is not None for question in payload.questions),
        "warnings": payload.set.warnings + [
            f"{question.label}: {warning}" for question in payload.questions for warning in question.warnings
        ],
    }
