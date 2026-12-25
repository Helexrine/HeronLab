"""From a digitized book to approved card text, with scripted model answers only."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pymupdf
import pytest

from backend.core import mapping_store, material_items
from backend.core.db import HeronDB
from backend.core.ocr_providers import assemble_paddle_pages
from backend.modules.knowledge import ai as kg_ai
from backend.modules.knowledge import runs as kg_runs
from backend.modules.knowledge import store as knowledge_store
from backend.modules.textbook.items import chunk_text, extract_sections
from backend.modules.textbook.state import load_state, save_state

BOOK = """<a id="p0513"></a>
<!-- pdf_page 12 printed_page 513 -->

## 15.5 Hydrides

### Trihydrides, EH3

Thermal stability falls from NH3 to BiH3.

<a id="p0514"></a>
<!-- pdf_page 13 printed_page 514 -->

The rate of inversion is of the order of 109 s-1. In water NH3 + H2O gives NH4 + OH.

### Hydrides E2H4

Hydrazine is a liquid.

## 15.6 Nitrides

Nitrides are many.
"""


class Model:
    """Answers each call with the next prepared object."""

    def __init__(self, *answers: Any) -> None:
        self.answers = list(answers)
        self.requests: list[str] = []

    async def chat_json(self, profile_id: str, system_prompt: str, user_prompt: str, **_: Any) -> Any:
        self.requests.append(user_prompt)
        return self.answers.pop(0)


@pytest.fixture()
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> HeronDB:
    monkeypatch.setenv("HERON_DATA_ROOT", str(tmp_path))
    database = HeronDB(tmp_path / "heron.db")
    monkeypatch.setattr(kg_ai, "model_for", lambda _db, _step: ("model", "model"))
    return database


PRINTED = "<p>The rate of inversion is of the order of 10<sup>9</sup> s<sup>-1</sup>.</p>"


def add_pdf(folder: Path, scanned: bool = False) -> None:
    """The book's own PDF, whose page 514 states the rate as text or only as a picture."""
    with pymupdf.open() as pdf:
        for _ in range(13):
            pdf.new_page()
        box = (50, 50, 500, 200)
        pdf[12].insert_htmlbox(box, PRINTED)
        if scanned:
            picture = pdf[12].get_pixmap(dpi=50)
            pdf.delete_page(12)
            page = pdf.new_page()
            page.insert_image(page.rect, pixmap=picture)
            page.insert_htmlbox(box, PRINTED)  # what another recognition made of the picture
        pdf.save(folder / "book.pdf")
    state = load_state(folder)
    state["book"] = {**(state.get("book") or {}), "source_file": str(folder / "book.pdf")}
    save_state(folder, state)


def book(db: HeronDB, tmp_path: Path, title: str) -> dict[str, Any]:
    folder = tmp_path / title
    (folder / "parsed").mkdir(parents=True)
    (folder / "parsed" / "book_full.md").write_text(BOOK, encoding="utf-8")
    add_pdf(folder)
    return db.create_workspace(
        module_type="textbook", slug=title.lower(), title=title, subject="Chemistry",
        workspace_path=folder, output_path=folder / "output",
    )


ITEMS = {
    "items": [
        {"kind": "fact", "text": "Thermal stability falls from NH3 to BiH3.", "page": 513},
        {"kind": "data", "text": "Rate of inversion of NH3 is of the order of 109 s-1.", "page": 514},
        {"kind": "reaction", "text": "NH3 + H2O gives NH4+ + OH-.", "page": 514},
    ],
    "suspects": [
        {"from": "109 s-1", "to": "10^9 s^-1", "page": 514, "confident": True, "reason": "上标"},
        {"from": "NH4 + OH", "to": "NH4+ + OH-", "page": 514, "confident": False, "reason": "电荷"},
        {"from": "not in the book", "to": "x", "page": 514, "confident": True},
    ],
}


def extract(db: HeronDB, workspace: dict[str, Any], answer: Any = ITEMS) -> str:
    folder = Path(workspace["workspace_path"])
    section = next(s for s in material_items.read_sections(folder) if s["title"].startswith("Trihydrides"))
    asyncio.run(extract_sections(db, workspace, [section["key"]], client=Model(answer), profile_id="model"))
    return section["key"]


def test_sections_follow_headings_and_pages() -> None:
    sections = material_items.split_sections(BOOK)
    assert [(s["code"], s["title"], s["level"], s["page_start"], s["page_end"]) for s in sections] == [
        ("15.5", "Hydrides", 1, 513, 513),
        ("", "Trihydrides, EH3", 2, 513, 514),
        ("", "Hydrides E2H4", 2, 514, 514),
        ("15.6", "Nitrides", 1, 514, 514),
    ]
    assert sections[0]["text"] == ""
    assert "[page 514]" in sections[1]["text"] and "Hydrazine" not in sections[1]["text"]
    assert len(chunk_text(sections[1]["text"], 40)) > 1
    assert all(part.startswith("[page ") for part in chunk_text(sections[1]["text"], 40))


def test_suspected_errors_stay_flagged_until_decided(db: HeronDB, tmp_path: Path) -> None:
    workspace = book(db, tmp_path, "Housecroft")
    key = extract(db, workspace)
    folder = Path(workspace["workspace_path"])
    data = material_items.load(folder, key)
    assert data is not None and len(data["corrections"]) == 2
    fact, rate, reaction = material_items.view(data)
    assert not fact["flagged"]
    assert "10^9 s^-1" in rate["text"] and not rate["flagged"]  # sure, and the PDF says so too
    assert data["corrections"][0]["auto"]
    assert "NH4 + OH" in reaction["text"] and reaction["flagged"]  # unsure: the book's words

    data = material_items.decide(folder, key, "c1", "keep")
    assert "109 s-1" in material_items.view(data)[1]["text"]
    data = material_items.decide(folder, key, "c2", "custom", "NH4(+) + OH(-)")
    assert not any(i["flagged"] for i in material_items.view(data))
    assert "NH4(+)" in material_items.view(data)[2]["text"]


def test_book_to_card_text_needs_approval_at_every_step(db: HeronDB, tmp_path: Path) -> None:
    kg_ai.save_settings(db, {"auto_confirm": "off"})
    books = [book(db, tmp_path, name) for name in ("Greenwood", "Housecroft")]
    refs = [{"workspace_id": w["id"], "key": extract(db, w)} for w in books]
    ammonia = knowledge_store.create_card(db, "氨")
    knowledge_store.save_card_body(db, ammonia, "旧短文")

    run = kg_runs.create_run(db, refs)
    model = Model(
        {"cards": [
            {"title": "Group 15 hydrides", "parent": None, "items": [1]},
            {"title": "Ammonia", "aliases": ["NH3"], "existing": "氨", "parent": "Group 15 hydrides", "items": [2, 3]},
        ], "reply": "单独建卡"},
        {"assignments": [
            {"item": 1, "cards": ["k1"], "confident": True},
            {"item": 2, "cards": ["k2"], "confident": True},
            {"item": 3, "cards": ["k2"], "confident": False},
            {"item": 5, "cards": ["k2", "k1"], "confident": True},
        ], "unassigned": [{"item": 4, "reason": "重复"}],
           "duplicates": [{"items": [2, 5], "type": "same", "confident": True}]},
        {"edits": [
            {"after": 1, "markdown": "**Rate.** $NH_3$ inverts at $10^{9}$ s$^{-1}$ [#2,5]. It boils at 238.5 K [#2]."},
        ]},
    )
    asyncio.run(kg_ai.propose_cards(db, model, run["id"]))
    cards = kg_runs.get_run(db, run["id"])["cards"]
    assert cards[1]["existing_id"] == ammonia and cards[1]["parent"] == "k1"
    assert len(knowledge_store.get_graph(db)["cards"]) == 1  # a proposal changes nothing

    kg_runs.confirm_cards(db, run["id"])
    graph = {c["title"]: c for c in knowledge_store.get_graph(db)["cards"]}
    assert "氨" in graph["Ammonia"]["aliases"] and graph["Ammonia"]["id"] == ammonia
    assert graph["Group 15 hydrides"]["branches"][0]["card_ids"] == [ammonia]

    asyncio.run(kg_ai.assign_items(db, model, run["id"]))
    view = kg_runs.view(db, run["id"])
    assert view["assignments"]["6"]["reason"] == "AI 没有处理"  # nothing is silently lost
    assert view["assignments"]["4"] == {
        "cids": [], "confident": False, "approved": False, "reason": "重复", "dropped": False
    }
    assert not mapping_store.list_by_target(db, target_type="kg_entry")
    with pytest.raises(ValueError):
        asyncio.run(kg_ai.write_card(db, model, run["id"], "k2"))

    # Item 3 has an unsure reading, which must be settled before it can be approved.
    assert kg_runs.change_homes(db, run["id"], "approve", [3], []) == 1
    material_items.decide(Path(books[0]["workspace_path"]), refs[0]["key"], "c2", "keep")
    assert kg_runs.change_homes(db, run["id"], "approve", [2, 3, 5], []) == 0
    kg_runs.change_duplicates(db, run["id"], ["d1"], "approve")
    confirmed = mapping_store.list_by_target(db, target_type="kg_entry", statuses=["confirmed"])
    assert len(confirmed) == 4  # item 5 has two homes

    asyncio.run(kg_ai.write_card(db, model, run["id"], "k2"))
    assert "Same, state once: 2, 5" in model.requests[-1]
    draft = kg_runs.view(db, run["id"])["cards"][1]["draft"]
    assert "[G p. 514](#src/" in draft["rendered"] and "[H p. 514](#src/" in draft["rendered"]
    assert draft["unsupported"] == ["238.5 K"]
    assert [i["n"] for i in draft["unused"]] == [3]
    assert knowledge_store.get_card_body(db, ammonia) == "旧短文"

    with pytest.raises(ValueError):
        kg_runs.write_draft(db, run["id"], "k2", "append")  # it holds the old text already
    kg_runs.write_draft(db, run["id"], "k2", "replace")
    body = knowledge_store.get_card_body(db, ammonia) or ""
    assert body.startswith("旧短文") and "[#" not in body and "p. 514" in body
    with pytest.raises(ValueError):
        kg_runs.write_draft(db, run["id"], "k2", "replace")

    kg_runs.change_homes(db, run["id"], "remove", [5], [], "k1")
    assert len(mapping_store.list_by_target(db, target_type="kg_entry", statuses=["confirmed"])) == 3


def test_extracting_again_marks_old_mappings_stale(db: HeronDB, tmp_path: Path) -> None:
    workspace = book(db, tmp_path, "Housecroft")
    key = extract(db, workspace)
    item = material_items.load(Path(workspace["workspace_path"]), key)["items"][0]  # type: ignore[index]
    mapping_store.upsert_mappings(db, [{
        "source_type": "textbook_kp", "source_workspace_id": workspace["id"], "source_id": item["id"],
        "target_type": "kg_entry", "target_id": "kg-x", "match_level": "direct", "status": "confirmed",
    }])
    extract(db, workspace)
    assert mapping_store.list_by_target(db, target_type="kg_entry")[0]["status"] == "stale"


def test_paddle_pages_become_anchored_markdown(tmp_path: Path) -> None:
    pages = [{"width": 100, "height": 200, "blocks": [],
              "markdown": "## 15.5 Hydrides\n<table><tr><td>a</td><td>b</td></tr></table>\n<img src=x>"}]
    (tmp_path / "paddle_pages.json").write_text(json.dumps(pages), encoding="utf-8")
    markdown, meta = assemble_paddle_pages(tmp_path, -501)
    assert '<a id="p0502"></a>' in markdown and "| a | b |" in markdown and "<img" not in markdown
    assert meta["page_count"] == 1 and (tmp_path / "paddle_layout.json").is_file()


def test_draft_batch_read_apply_many_and_setting(db: HeronDB, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from backend.modules.knowledge import mapping_router

    # Setting defaults to True and persists boolean toggles.
    assert kg_ai.get_settings(db)["prompt_write_all_after_review"] is True
    kg_ai.save_settings(db, {"prompt_write_all_after_review": False})
    assert kg_ai.get_settings(db)["prompt_write_all_after_review"] is False
    kg_ai.save_settings(db, {"prompt_write_all_after_review": "on"})
    assert kg_ai.get_settings(db)["prompt_write_all_after_review"] is True

    # Setup run with two approved cards: k1 (empty body), k2 (existing body), k3 (no approved items).
    ws = book(db, tmp_path, "Housecroft")
    ref = [{"workspace_id": ws["id"], "key": extract(db, ws)}]
    ammonia = knowledge_store.create_card(db, "氨")
    knowledge_store.save_card_body(db, ammonia, "旧短文")

    run = kg_runs.create_run(db, ref)
    setup_model = Model(
        {"cards": [
            {"title": "Group 15 hydrides", "parent": None, "items": [1]},
            {"title": "Ammonia", "aliases": ["NH3"], "existing": "氨", "parent": "Group 15 hydrides", "items": [2]},
            {"title": "Empty card", "parent": None, "items": []},
        ], "reply": "ok"},
        {"assignments": [
            {"item": 1, "cards": ["k1"], "confident": True},
            {"item": 2, "cards": ["k2"], "confident": True},
        ], "unassigned": [], "duplicates": []},
    )
    asyncio.run(kg_ai.propose_cards(db, setup_model, run["id"]))
    kg_runs.confirm_cards(db, run["id"])
    asyncio.run(kg_ai.assign_items(db, setup_model, run["id"]))
    kg_runs.change_homes(db, run["id"], "approve", [1, 2], [])

    # Test write_cards_batch: single failure does not abort the next card; progress is reported.
    class FlakyModel:
        def __init__(self) -> None:
            self.calls = 0

        async def chat_json(self, profile_id: str, system_prompt: str, user_prompt: str, **_: Any) -> Any:
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("boom")
            return {"edits": [{"after": 1, "markdown": "Rate is $10^{9}$ s$^{-1}$ [#2]."}]}

    logs: list[str] = []
    summary = asyncio.run(
        kg_ai.write_cards_batch(
            db, FlakyModel(), run["id"], cids=[], only_missing=True,
            report=lambda text, **__: logs.append(text),
        )
    )
    assert any("正在写第 1/2 张：Group 15 hydrides" in line for line in logs)
    assert any("正在写第 2/2 张：Ammonia" in line for line in logs)
    assert "失败 1 张" in summary and "boom" in summary
    v = kg_runs.view(db, run["id"])
    assert v["cards"][0]["draft"] is None
    assert v["cards"][1]["draft"] is not None and v["cards"][1]["draft"]["read"] is False
    assert v["cards"][2]["draft"] is None

    # Mark read persists across user edits; AI rewrite resets read to False.
    kg_runs.mark_draft_read(db, run["id"], "k2", True)
    assert kg_runs.view(db, run["id"])["cards"][1]["draft"]["read"] is True
    kg_runs.save_draft(db, run["id"], "k2", "Edited [#2].")
    assert kg_runs.view(db, run["id"])["cards"][1]["draft"]["read"] is True

    # Write only the missing card (k1) via only_missing=True; k2 is skipped.
    m2 = Model({"markdown": "Thermal stability falls from NH3 to BiH3 [#1]."})
    summary2 = asyncio.run(kg_ai.write_cards_batch(db, m2, run["id"], cids=[], only_missing=True))
    assert "1/1" in summary2 and len(m2.requests) == 1
    assert kg_runs.view(db, run["id"])["cards"][0]["draft"]["read"] is False

    # Cancellation stops before generating remaining cards and keeps earlier drafts.
    cancel_event = asyncio.Event()
    cancel_event.set()
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(kg_ai.write_cards_batch(db, Model(), run["id"], cids=["k1", "k2"], cancel_event=cancel_event))
    assert kg_runs.view(db, run["id"])["cards"][0]["draft"] is not None

    # A text that was changed after its update was drafted is left alone.
    knowledge_store.save_card_body(db, ammonia, "旧短文，改过")

    # HTTP routes: verify /drafts/apply-many and /drafts/{cid}/read and /drafts/write-batch routing.
    monkeypatch.setattr(mapping_router, "get_db", lambda: db)
    app = FastAPI()
    app.include_router(mapping_router.router)
    client = TestClient(app)

    res_apply = client.post(f"/api/knowledge/mapping/runs/{run['id']}/drafts/apply-many", json={"cids": ["k1", "k2", "k3"]})
    assert res_apply.status_code == 200
    body = res_apply.json()
    assert body["written_count"] == 1
    assert body["skipped_existing"] == ["k2"]
    assert body["cards"][0]["draft"]["written"] == "replace"
    assert body["cards"][1]["draft"]["written"] == ""
    assert knowledge_store.get_card_body(db, ammonia) == "旧短文，改过"
    assert body["cards"][1]["draft"]["outdated"]
    assert "H p. 513" in (knowledge_store.get_card_body(db, body["cards"][0]["card_id"]) or "")

    res_read = client.post(f"/api/knowledge/mapping/runs/{run['id']}/drafts/k1/read")
    assert res_read.status_code == 200
    assert res_read.json()["cards"][0]["draft"]["read"] is True
    # Rewriting via model resets read back to False.
    kg_runs.save_draft(db, run["id"], "k1", "Fresh [#1].", model="model")
    assert kg_runs.view(db, run["id"])["cards"][0]["draft"]["read"] is False
