"""Deleting sets and questions and cutting a paper again; each can be taken back for ``KEEP_DAYS`` days.

What is taken out goes to ``.trash/<id>/``: ``rows.json`` with every row that belongs to it, its proofreading,
review schedules and links included, and for a whole set its folder as ``files``.
"""
from __future__ import annotations

import json
import shutil
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from backend.core.db import HeronDB

from . import ingestion, store
from .importers.base import Entry, QuestionImporter, Report, SourceError

KEEP_DAYS = 30


class NotRestorable(Exception):
    """The message says why, for the user."""


def _root(db: HeronDB) -> Path:
    return db.get_data_root() / "workspaces" / "past_papers" / ".trash"


def _move(source: Path, target: Path) -> None:
    try:
        source.rename(target)
    except PermissionError as exc:  # Windows, while another program has one of the files open
        raise SourceError("文件正被其它程序打开（例如 PDF 阅读器），请关掉再试") from exc


def _read(folder: Path) -> dict[str, Any]:
    return json.loads((folder / "rows.json").read_text(encoding="utf-8"))


def remove(db: HeronDB, pid: str, qid: str = "") -> str:
    """Take out a set, or one question of it; returns the id to restore it by."""
    with store.lock:
        rows = store.snapshot(db, pid, qid)
        removed = f"{datetime.now(timezone.utc):%Y%m%d%H%M%S}-{uuid.uuid4().hex[:6]}"
        trash, folder = _root(db) / removed, db.get_data_root() / rows["paper"]["dir"]
        trash.mkdir(parents=True)
        moves = not qid and folder.is_dir()
        try:
            saved = {"deleted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "question": qid, **rows}
            (trash / "rows.json").write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
            if moves:
                _move(folder, trash / "files")
            store.delete(db, rows, whole_set=not qid)
        except BaseException:
            if (trash / "files").is_dir():
                (trash / "files").rename(folder)
            shutil.rmtree(trash, ignore_errors=True)
            raise
        return removed


def restore(db: HeronDB, removed: str, replace: bool = False) -> str:
    """Put back what ``remove`` took out; returns the set's id.

    ``replace`` takes out the set that is there now, which undoes cutting it again.
    """
    with store.lock:
        trash = _root(db) / removed
        if not trash.name == removed or not (trash / "rows.json").is_file():
            raise NotRestorable("已经恢复过了，或者超过了保留时间")
        rows = _read(trash)
        pid, qid = rows["paper"]["id"], rows["question"]
        present = store.get_paper(db, pid) is not None
        if qid and not present:
            raise NotRestorable("这道题所在的那一套已经不在题库里了")
        if store.get_question(db, qid) if qid else present and not replace:
            raise NotRestorable("题库里已经有它了，先删掉现在这份才能恢复")
        swapped = remove(db, pid) if replace and present and not qid else ""
        folder = db.get_data_root() / rows["paper"]["dir"]
        try:
            if (trash / "files").is_dir():
                shutil.rmtree(folder, ignore_errors=True)  # at most left over from a failed import
                folder.parent.mkdir(parents=True, exist_ok=True)
                _move(trash / "files", folder)
            store.put_back(db, rows, whole_set=not qid)
        except BaseException:
            if not qid and folder.is_dir() and not (trash / "files").exists():
                folder.rename(trash / "files")
            if swapped:
                restore(db, swapped)
            raise
        shutil.rmtree(trash, ignore_errors=True)
        return pid


def listing(db: HeronDB) -> list[dict[str, Any]]:
    """What can still be restored, newest first."""
    found = []
    for folder in sorted(_root(db).glob("*/rows.json"), reverse=True):
        rows = _read(folder.parent)
        paper = rows["paper"]
        found.append({
            "id": folder.parent.name, "deleted_at": rows["deleted_at"], "question_count": len(rows["groups"]),
            "question_label": (rows["groups"][0]["label"] or str(rows["groups"][0]["number"])) if rows["question"] else "",
            "collection_title": (rows["collection"] or {}).get("title", paper["spec"]),
            **{key: paper[key] for key in ("title", "series", "paper_code")},
        })
    return found


def purge(db: HeronDB) -> None:
    """Forget for good what was deleted long ago, and what a re-cut that broke off left."""
    limit = f"{datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS):%Y%m%d%H%M%S}"
    for folder in _root(db).glob("*"):
        if folder.name < limit or not (folder / "rows.json").is_file():
            shutil.rmtree(folder, ignore_errors=True)


def cut_again(db: HeronDB, importer: QuestionImporter, pid: str, report: Report) -> str:
    """Cut a stored paper anew from its PDFs; returns the id by which the old version can be restored.

    Texts, decisions and proofreading stay with every question whose page images come out the same;
    review schedules and links stay with every question that is still there.
    """
    paper = store.get_paper(db, pid)
    if not paper:
        raise SourceError("没有这套卷子")
    folder, fresh = db.get_data_root() / paper["dir"], _root(db) / f"cut-{uuid.uuid4().hex[:6]}"
    entry: Entry = {
        "series": paper["series"], "paper_code": paper["paper_code"], "paper_name": importer.paper_name(paper),
        "qp_url": paper["qp_url"], "ms_url": paper["ms_url"],
    }
    try:
        fresh.mkdir(parents=True)
        for name in ("paper.pdf", "ms.pdf"):
            if (folder / name).is_file():
                shutil.copyfile(folder / name, fresh / name)
        report("切题", 0.3)
        payload = importer.produce(paper["spec"], entry, fresh)
        if not payload.questions:
            raise SourceError("重新切题没有切出任何题目，原来的没有改动")
        report("保存", 0.8)
        with store.lock:
            removed = remove(db, pid)
            old = _root(db) / removed / "files"
            try:
                for figure in old.glob("fig-*"):  # the texts that stay refer to them
                    shutil.copyfile(figure, fresh / figure.name)
                _move(fresh, folder)
                ingestion.ingest(db, payload, paper["source_type"])
                store.carry_over(db, _read(old.parent), lambda name: _same(old / name, folder / name))
            except BaseException:
                if store.get_paper(db, pid):
                    store.delete(db, store.snapshot(db, pid), whole_set=True)
                shutil.rmtree(folder, ignore_errors=True)
                restore(db, removed)
                raise
        return removed
    finally:
        shutil.rmtree(fresh, ignore_errors=True)


def _same(old: Path, new: Path) -> bool:
    return old.is_file() and new.is_file() and old.read_bytes() == new.read_bytes()
