"""Mapping material onto knowledge cards: runs, approvals, drafts and settings."""
from __future__ import annotations

from functools import partial
from typing import Any, Awaitable, Callable, Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from backend.core.db import get_db
from backend.core.jobs import JobRecord, job_manager
from backend.core.text_models import TextClient

from . import ai as kg_ai
from . import runs as kg_runs
from .router import _http_errors

router = APIRouter(prefix="/api/knowledge/mapping", tags=["knowledge"])


class SectionRef(BaseModel):
    """A unit of a material source; ``workspace_id`` is its container."""

    module: str
    kind: str
    workspace_id: str
    key: str


class NewRun(BaseModel):
    sections: list[SectionRef] = Field(..., min_length=1)


class CardList(BaseModel):
    cards: list[dict[str, Any]]


class ChatMessage(BaseModel):
    message: str = Field(..., min_length=1)


class ChatDecision(BaseModel):
    apply: bool


class HomeChange(BaseModel):
    action: Literal["approve", "remove", "set", "drop", "restore", "reopen"]
    numbers: list[int]
    cids: list[str] = []
    cid: str = ""


class NewCardForItems(BaseModel):
    title: str = Field(..., min_length=1)
    numbers: list[int]


class DuplicateChange(BaseModel):
    ids: list[str]
    action: Literal["approve", "reject", "same", "differs", "reopen"]


class RenameCard(BaseModel):
    title: str = Field(..., min_length=1)


class DraftRequest(BaseModel):
    feedback: str = ""


class DraftBatchRequest(BaseModel):
    cids: list[str] = []
    feedback: str = ""
    only_missing: bool = False


class DraftApplyMany(BaseModel):
    cids: list[str]


class DraftText(BaseModel):
    markdown: str


class DraftWrite(BaseModel):
    mode: Literal["replace", "append", "keep"]


def _start_with_job(
    kind: str, run_id: str, title: str, work: Callable[[JobRecord], Awaitable[str | None]]
) -> dict[str, Any]:
    """Run a model step in the background; one step per run at a time. What it returns is its last message."""
    for job in job_manager.list_jobs(workspace_id=run_id):
        if job["status"] in ("queued", "running", "cancelling"):
            with _http_errors():
                raise ValueError("上一步还在进行中。")

    async def _run(job: JobRecord) -> dict[str, Any]:
        job_manager.log(job, title, stage=kind, indeterminate=True)
        if message := await work(job):
            job_manager.log(job, message)
        return {"run_id": run_id}

    return job_manager.submit(kind, run_id, title, _run).to_dict()


def _start(kind: str, run_id: str, title: str, work: Callable[[], Awaitable[str | None]]) -> dict[str, Any]:
    return _start_with_job(kind, run_id, title, lambda _job: work())


def _view(run_id: str) -> dict[str, Any]:
    with _http_errors():
        return kg_runs.view(get_db(), run_id)


@router.get("/settings")
def get_settings() -> dict[str, Any]:
    db = get_db()
    return {
        "settings": kg_ai.get_settings(db),
        "defaults": kg_ai.DEFAULT_PROMPTS,
        # The books cited on cards; ``short`` is what citations call them now.
        "books": kg_runs.material_of(db).books(),
    }


@router.put("/settings")
def save_settings(payload: dict[str, Any]) -> dict[str, Any]:
    with _http_errors():
        kg_ai.save_settings(get_db(), payload)
    return get_settings()


@router.get("/runs")
def list_runs() -> list[dict[str, Any]]:
    return kg_runs.list_runs(get_db())


@router.post("/runs")
async def create_run(payload: NewRun) -> dict[str, Any]:
    db = get_db()
    with _http_errors():
        kg_ai.model_for(db, "card")
        run = kg_runs.create_run(db, [s.model_dump() for s in payload.sections])
    job = _start("kg_cards", run["id"], "AI 列卡片清单", partial(kg_ai.propose_cards, db, TextClient(db), run["id"]))
    return {"run_id": run["id"], "job": job}


@router.get("/runs/{run_id}")
def get_run(run_id: str) -> dict[str, Any]:
    db = get_db()
    # Text settled since the proposal, by the user or by newer rules, needs no second approval.
    if kg_ai.get_settings(db)["auto_confirm"] == "on":
        with _http_errors():
            kg_runs.confirm_settled(db, run_id)
    return _view(run_id)


@router.delete("/runs/{run_id}")
def delete_run(run_id: str) -> dict[str, bool]:
    kg_runs.delete_run(get_db(), run_id)
    return {"deleted": True}


@router.post("/runs/{run_id}/cards/propose")
async def propose_again(run_id: str) -> dict[str, Any]:
    db = get_db()
    with _http_errors():
        kg_ai.model_for(db, "card")
        kg_runs.get_run(db, run_id)
    return _start("kg_cards", run_id, "AI 列卡片清单", partial(kg_ai.propose_cards, db, TextClient(db), run_id))


@router.put("/runs/{run_id}/cards")
def save_cards(run_id: str, payload: CardList) -> dict[str, Any]:
    with _http_errors():
        kg_runs.save_cards(get_db(), run_id, payload.cards)
    return _view(run_id)


@router.post("/runs/{run_id}/chat")
async def chat(run_id: str, payload: ChatMessage) -> dict[str, Any]:
    db = get_db()
    with _http_errors():
        kg_ai.model_for(db, "card")
        kg_runs.get_run(db, run_id)
    work = partial(kg_ai.discuss_cards, db, TextClient(db), run_id, payload.message.strip())
    return _start("kg_chat", run_id, "和 AI 商量颗粒度", work)


@router.post("/runs/{run_id}/chat/{index}")
def decide_chat(run_id: str, index: int, payload: ChatDecision) -> dict[str, Any]:
    def change(run: dict[str, Any]) -> None:
        if run["confirmed"] or not 0 <= index < len(run["chat"]) or not run["chat"][index].get("cards"):
            raise ValueError("This suggestion can no longer be applied.")
        entry = run["chat"][index]
        entry["applied"] = payload.apply
        if payload.apply:
            run["cards"] = entry["cards"]

    with _http_errors():
        kg_runs.update_run(get_db(), run_id, change)
    return _view(run_id)


@router.post("/runs/{run_id}/confirm")
async def confirm(run_id: str) -> dict[str, Any]:
    db = get_db()
    with _http_errors():
        kg_ai.model_for(db, "assign")
        kg_runs.confirm_cards(db, run_id)
    job = _start("kg_assign", run_id, "AI 归属与查重", partial(kg_ai.assign_items, db, TextClient(db), run_id))
    return {"run": _view(run_id), "job": job}


@router.post("/runs/{run_id}/assign")
async def assign_again(run_id: str) -> dict[str, Any]:
    """Ask again after a failed attempt."""
    db = get_db()
    with _http_errors():
        kg_ai.model_for(db, "assign")
        run = kg_runs.get_run(db, run_id)
        if not run["confirmed"] or run["assigned"]:
            raise ValueError("There is nothing to assign.")
    return _start("kg_assign", run_id, "AI 归属与查重", partial(kg_ai.assign_items, db, TextClient(db), run_id))


@router.post("/runs/{run_id}/homes")
def change_homes(run_id: str, payload: HomeChange) -> dict[str, Any]:
    with _http_errors():
        skipped = kg_runs.change_homes(get_db(), run_id, **payload.model_dump())
    return {**_view(run_id), "skipped": skipped}


@router.post("/runs/{run_id}/confirm-by-rule")
def confirm_by_rule(run_id: str) -> dict[str, Any]:
    with _http_errors():
        kg_runs.confirm_by_rule(get_db(), run_id)
    return _view(run_id)


@router.post("/runs/{run_id}/new-card")
def new_card(run_id: str, payload: NewCardForItems) -> dict[str, Any]:
    with _http_errors():
        kg_runs.add_card_for_items(get_db(), run_id, payload.title, payload.numbers)
    return _view(run_id)


@router.post("/runs/{run_id}/duplicates")
def change_duplicates(run_id: str, payload: DuplicateChange) -> dict[str, Any]:
    with _http_errors():
        kg_runs.change_duplicates(get_db(), run_id, payload.ids, payload.action)
    return _view(run_id)


@router.post("/cards/{card_id}/update")
async def update_card(card_id: str) -> dict[str, Any]:
    """Bring the text of one card up to date with its material; opens at the draft."""
    db = get_db()
    with _http_errors():
        kg_ai.model_for(db, "draft")
        run = kg_runs.create_update(db, card_id)
    work = partial(kg_ai.write_card, db, TextClient(db), run["id"], "k1")
    return {"run_id": run["id"], "job": _start("kg_draft", run["id"], "AI 更新短文", work)}


@router.post("/runs/{run_id}/drafts/write-batch")
async def write_drafts_batch(run_id: str, payload: DraftBatchRequest) -> dict[str, Any]:
    db = get_db()
    with _http_errors():
        kg_ai.model_for(db, "draft")
        kg_runs.get_run(db, run_id)

    async def work(job: JobRecord) -> str:
        return await kg_ai.write_cards_batch(
            db,
            TextClient(db),
            run_id,
            cids=payload.cids,
            feedback=payload.feedback,
            only_missing=payload.only_missing,
            report=job_manager.reporter(job),
            cancel_event=job.cancel_event,
        )

    return _start_with_job("kg_draft", run_id, "AI 批量写短文", work)


@router.post("/runs/{run_id}/drafts/apply-many")
def apply_many_drafts(run_id: str, payload: DraftApplyMany) -> dict[str, Any]:
    with _http_errors():
        written_count, skipped_existing = kg_runs.write_drafts_many(get_db(), run_id, payload.cids)
    return {**_view(run_id), "written_count": written_count, "skipped_existing": skipped_existing}


@router.post("/runs/{run_id}/drafts/{cid}")
async def write_draft_with_model(run_id: str, cid: str, payload: DraftRequest) -> dict[str, Any]:
    db = get_db()
    with _http_errors():
        kg_ai.model_for(db, "draft")
        kg_runs.get_run(db, run_id)
    work = partial(kg_ai.write_card, db, TextClient(db), run_id, cid, payload.feedback)
    return _start("kg_draft", run_id, "AI 写短文", work)


@router.put("/runs/{run_id}/drafts/{cid}")
def edit_draft(run_id: str, cid: str, payload: DraftText) -> dict[str, Any]:
    with _http_errors():
        kg_runs.save_draft(get_db(), run_id, cid, payload.markdown)
    return _view(run_id)


@router.post("/runs/{run_id}/drafts/{cid}/read")
def mark_draft_read(run_id: str, cid: str) -> dict[str, Any]:
    with _http_errors():
        kg_runs.mark_draft_read(get_db(), run_id, cid, True)
    return _view(run_id)


@router.post("/runs/{run_id}/drafts/{cid}/write")
def write_draft(run_id: str, cid: str, payload: DraftWrite) -> dict[str, Any]:
    with _http_errors():
        kg_runs.write_draft(get_db(), run_id, cid, payload.mode)
    return _view(run_id)


@router.post("/runs/{run_id}/cards/{cid}/rename")
def rename_run_card(run_id: str, cid: str, payload: RenameCard) -> dict[str, Any]:
    with _http_errors():
        kg_runs.rename_card_in_run(get_db(), run_id, cid, payload.title)
    return _view(run_id)

