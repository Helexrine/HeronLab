"""Materials and mapping review as frameworks: old runs, foreign sources, doubts, separate runs."""
from __future__ import annotations

import ast
import asyncio
import json
import re
import time
from pathlib import Path
from typing import Any

import pytest
from example_module import materials as notes
from example_module.manifest import MANIFEST as EXAMPLE
from fastapi.testclient import TestClient
from test_textbook_to_cards import Model, book, extract

from backend.core import mapping_review, mapping_store, material_items, materials, module_registry
from backend.core.db import HeronDB, reset_db_singleton
from backend.core.module_registry import ModuleManifest, register_module
from backend.main import create_app
from backend.modules.knowledge import ai as kg_ai
from backend.modules.knowledge import citations
from backend.modules.knowledge import runs as kg_runs
from backend.modules.knowledge import store as knowledge_store

ROOT = Path(__file__).resolve().parents[1]
FORMER = json.loads((ROOT / "tests/fixtures/mapping_runs_before_framework.json").read_text(encoding="utf-8"))
SRC = ROOT / "frontend" / "src"


@pytest.fixture()
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("HERON_DATA_ROOT", str(tmp_path))
    monkeypatch.setattr(kg_ai, "model_for", lambda _db, _step: ("model", "model"))
    monkeypatch.setattr(module_registry, "_MODULES", dict(module_registry._modules()))
    database = HeronDB(tmp_path / "heron.db")
    reset_db_singleton(database)
    yield database
    reset_db_singleton(None)


def rows(db: HeronDB, **where: Any) -> list[dict[str, Any]]:
    return mapping_store.list_by_target(db, target_type="kg_entry", **where)


# ---- runs from before the framework ----
@pytest.fixture()
def former(db: HeronDB, tmp_path: Path) -> HeronDB:
    for title, files in FORMER["files"].items():
        for name, text in files.items():
            path = tmp_path / title / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
    with db.connect() as conn:
        for table, table_rows in FORMER["tables"].items():
            for row in table_rows:
                if table == "workspaces":
                    folder = tmp_path / row["title"]
                    row = {**row, "workspace_path": str(folder), "output_path": str(folder / "output")}
                conn.execute(
                    f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
                    tuple(row.values()),
                )
    return db


def test_former_runs_go_on_with_the_same_result(former: HeronDB) -> None:
    for run in kg_runs.list_runs(former):
        assert kg_runs.view(former, run["id"])["missing"] == 0
    for name, *args in FORMER["steps"]:
        getattr(kg_runs, name)(former, *args)

    graph = knowledge_store.get_graph(former)
    titles = {c["id"]: c["title"] for c in graph["cards"]}
    with former.connect() as conn:
        table = [dict(r) for r in conn.execute("SELECT * FROM knowledge_mappings")]
    for row in table:  # newer than the fixture
        evidence = json.loads(row["evidence_json"])
        evidence.pop("unit", None)
        row["evidence_json"] = json.dumps(evidence, ensure_ascii=False)
    written = [
        {**{k: v for k, v in r.items() if k not in ("id", "created_at", "updated_at")},
         "target_id": titles[r["target_id"]]}
        for r in table
    ]
    assert sorted(written, key=lambda r: (r["source_id"], r["target_id"])) == FORMER["expected"]["mappings"]
    bodies = {t: citations.plain(knowledge_store.get_card_body(former, i) or "") for i, t in titles.items()}
    assert bodies == FORMER["expected"]["bodies"]
    for run_id, state in FORMER["expected"]["states"].items():
        run = kg_runs.get_run(former, run_id)
        for draft in run["drafts"].values():
            draft.pop("read", None)  # newer than the fixture
            draft.pop("edited", None)
            draft.pop("ai", None)
        assert {k: run[k] for k in state} == state


def test_an_approval_from_before_the_check_stays(former: HeronDB) -> None:
    run_id = next(r["id"] for r in kg_runs.list_runs(former) if "Greenwood" in r["sections"][0])
    view = kg_runs.view(former, run_id)
    unsure = next(i for i in view["items"] if i["blocked"])
    assert view["assignments"][str(unsure["n"])]["approved"]
    before = rows(former)
    assert kg_runs.change_homes(former, run_id, "approve", [unsure["n"]], []) == 0
    assert [r["status"] for r in rows(former)] == [r["status"] for r in before]


def test_former_runs_open_without_their_source(former: HeronDB) -> None:
    del module_registry._MODULES["textbook"]
    client = TestClient(create_app(), base_url="http://127.0.0.1")
    for run in client.get("/api/knowledge/mapping/runs").json():
        view = client.get(f"/api/knowledge/mapping/runs/{run['id']}").json()
        assert view["items"] == [] and view["missing"] == 4 and view["cards"]
    # Material that is gone cannot be approved, and what was approved is not lost.
    approved = len(rows(former, statuses=["confirmed"]))
    run_id = next(r["id"] for r in kg_runs.list_runs(former) if "Housecroft" in r["sections"][0])
    assert kg_runs.change_homes(former, run_id, "approve", [2], []) == 1
    assert len(rows(former, statuses=["confirmed"])) == approved
    place = f"/api/materials/containers/{FORMER['tables']['workspaces'][0]['id']}/pages/513/image"
    assert client.get(place).status_code == 404


# ---- a source nobody has heard of ----
def test_a_foreign_source_goes_through_the_whole_review(db: HeronDB) -> None:
    notes.reset()
    register_module(EXAMPLE)
    kg_ai.save_settings(db, {"auto_confirm": "off"})
    asked = Model(
        {"cards": [{"title": "Ammonia", "items": [1, 2]}], "reply": ""},
        {"assignments": [{"item": 1, "cards": ["k1"], "confident": True},
                         {"item": 2, "cards": ["k1"], "confident": True}]},
        {"markdown": "It smells at 5 ppm [#1] and boils at -33 C [#2]."},
    )
    with TestClient(create_app(), base_url="http://127.0.0.1") as client:
        modules = {m["id"]: m for m in client.get("/api/modules-manager/modules").json()}
        assert set(modules["example"]["materials"]) & set(modules["knowledge"]["mapping_target"]["accepts"])
        source = next(s for s in client.get("/api/materials/sources").json() if s["module"] == "example")
        assert source["can_prepare"] and not source["has_settings"]
        base = f"/api/materials/example/{source['kind']}"
        container = client.get(f"{base}/containers").json()["containers"][0]["id"]
        units = f"{base}/containers/{container}/units"
        assert client.get(units).json()[0]["children"][0]["state"] == "not_prepared"
        ref = {"module": "example", "kind": source["kind"], "workspace_id": container, "key": "day1"}
        with pytest.raises(ValueError):
            kg_runs.create_run(db, [ref])
        job = client.post(f"{base}/containers/{container}/prepare", json={"keys": ["day1"]}).json()
        for _ in range(100):
            if client.get(f"/api/jobs/{job['id']}").json()["finished_at"]:
                break
            time.sleep(0.02)
        assert client.get(units).json()[0]["children"][0]["item_count"] == 2

        run_id = kg_runs.create_run(db, [ref])["id"]
        asyncio.run(kg_ai.propose_cards(db, asked, run_id))
        kg_runs.confirm_cards(db, run_id)
        asyncio.run(kg_ai.assign_items(db, asked, run_id))
        url = f"/api/knowledge/mapping/runs/{run_id}"
        view = client.post(f"{url}/homes", json={"action": "approve", "numbers": [1, 2]}).json()
        assert view["skipped"] == 1
        assert [view["assignments"][n]["approved"] for n in "12"] == [True, False]
        decide = f"{units}/day1/doubts/n1"
        assert client.post(decide, json={"decision": "accept"}).status_code == 200
        assert client.post(decide.replace("n1", "n9"), json={"decision": "accept"}).status_code == 404
        view = client.post(f"{url}/homes", json={"action": "approve", "numbers": [1, 2]}).json()
        assert view["skipped"] == 0 and view["items"][1]["text"] == "It boils at -33 C."
    assert {(r["source_type"], r["source_version"], r["evidence"]["note"]) for r in rows(db)} == {
        ("example_note", "v7", "Lab notes")
    }
    asyncio.run(kg_ai.write_card(db, asked, run_id, "k1"))
    assert "[L]" in kg_runs.view(db, run_id)["cards"][0]["draft"]["rendered"]  # no pages to link to


# ---- unchecked text ----
def start(db: HeronDB, workspace: dict[str, Any], key: str, title: str = "Ammonia") -> str:
    kg_ai.save_settings(db, {"auto_confirm": "off"})  # see test_auto_confirm.py
    run_id = kg_runs.create_run(db, [{"workspace_id": workspace["id"], "key": key}])["id"]
    model = Model(
        {"cards": [{"title": title, "items": [1, 2, 3]}, {"title": f"{title} 2"}], "reply": ""},
        {"assignments": [{"item": n, "cards": ["k1"], "confident": True} for n in (1, 2, 3)]},
    )
    asyncio.run(kg_ai.propose_cards(db, model, run_id))
    kg_runs.confirm_cards(db, run_id)
    asyncio.run(kg_ai.assign_items(db, model, run_id))
    return run_id


def test_an_unsure_text_cannot_be_approved_until_it_is_checked(db: HeronDB, tmp_path: Path) -> None:
    workspace = book(db, tmp_path, "Housecroft")
    key = extract(db, workspace)
    run_id = start(db, workspace, key)
    client = TestClient(create_app(), base_url="http://127.0.0.1")
    url = f"/api/knowledge/mapping/runs/{run_id}"
    items = {i["n"]: i for i in client.get(url).json()["items"]}
    # The correction of item 2 is certain and needs nobody.
    assert [(items[n]["flagged"], items[n]["blocked"]) for n in (1, 2, 3)] == [
        (False, False), (False, False), (True, True),
    ]
    view = client.post(f"{url}/homes", json={"action": "approve", "numbers": [1, 2, 3]}).json()
    assert view["skipped"] == 1 and len(rows(db, statuses=["confirmed"])) == 2
    # Its home can be changed, and a card can be made for it, but neither approves it.
    view = client.post(f"{url}/homes", json={"action": "set", "numbers": [3], "cids": ["k2"]}).json()
    assert view["assignments"]["3"]["cids"] == ["k2"] and not view["assignments"]["3"]["approved"]
    view = client.post(f"{url}/new-card", json={"title": "Water", "numbers": [3]}).json()
    assert not view["assignments"]["3"]["approved"]
    assert len(rows(db, statuses=["confirmed"])) == 2

    doubt = next(d for d in items[3]["doubts"] if not d["confident"])
    decide = f"/api/materials/textbook/text_item/containers/{workspace['id']}/units/{key}/doubts/{doubt['id']}"
    assert client.post(decide, json={"decision": "custom", "custom": "NH4(+) + OH(-)"}).json() == {"ok": True}
    # The book's own page shows the same decision.
    page = client.get(f"/api/modules/textbook/workspaces/{workspace['id']}/sections/{key}/items").json()
    assert next(c for c in page["corrections"] if c["id"] == doubt["id"])["decision"] == "custom"
    assert "NH4(+)" in page["items"][2]["text"]
    view = client.post(f"{url}/homes", json={"action": "approve", "numbers": [3]}).json()
    assert view["skipped"] == 0 and view["assignments"]["3"]["approved"]
    # The two cards it was moved away from are remembered as turned down.
    assert sorted(r["status"] for r in rows(db)) == ["confirmed"] * 3 + ["rejected"] * 2

    # Taking the decision back later does not take the approval back.
    client.post(decide, json={"decision": ""})
    view = client.get(url).json()
    assert view["items"][2]["blocked"] and view["assignments"]["3"]["approved"]


def test_a_draft_is_checked_against_the_text_as_it_reads_now(db: HeronDB, tmp_path: Path) -> None:
    workspace = book(db, tmp_path, "Housecroft")
    key = extract(db, workspace)
    run_id = start(db, workspace, key)
    kg_runs.change_homes(db, run_id, "approve", [2], [])
    kg_runs.save_draft(db, run_id, "k1", "It inverts 42 times [#2].")
    draft = lambda: kg_runs.view(db, run_id)["cards"][0]["draft"]  # noqa: E731
    assert draft()["unsupported"] == ["42"]
    material_items.decide(Path(workspace["workspace_path"]), key, "c1", "custom", "42 s-1")
    assert draft()["unsupported"] == []
    assert rows(db)[0]["status"] == "confirmed"  # checking a text does not make its mapping stale


@pytest.mark.parametrize(
    ("source", "draft", "flagged"),
    [
        ("The rate constant is 10^9 s-1.", "It is 109 s-1.", True),
        ("The enthalpy is −46 kJ.", "The enthalpy is 46 kJ.", True),
        ("NH4+ forms in water.", "NH4− forms in water.", True),
        ("FNO2 -166", "FNO2 166", True),
        ("Fe(II) salts are green.", "Fe(III) salts are green.", True),
        ("The value is -46.1 kJ.", "The value is 46.1 kJ.", True),
        ("The rate constant is $10^{9}$ s-1.", "It is 10⁹ s-1.", False),
    ],
)
def test_a_lost_power_or_sign_is_flagged(source: str, draft: str, flagged: bool) -> None:
    assert bool(kg_runs.unsupported(draft, [{"text": source}])) is flagged


@pytest.mark.parametrize(
    ("source", "draft"),
    [
        ("ΔfH(FNO2) = −166 kJ mol−1.", "FNO2 -166 kJ mol−1."),
        ("| FNO2 | −166 |", "For FNO2 -166 is listed."),
        ("FNO2 -166", "The value of FNO2 is $-166$."),
        ("ΔfH/kJ mol⁻¹: −46.1", "ΔfH/kJ mol⁻¹ -46.1"),
        ("The bond order is 1/2 or 3/2.", "Bond orders are $\\frac{1}{2}$ and $\\dfrac{3}{2}$."),
        ("Iron(III) and copper(I) salts.", "Fe(III) and Cu(I) salts."),
        ("FeCl3 and CuCl are known.", "Fe(III) and Cu(I) occur in FeCl3 and CuCl."),
    ],
)
def test_text_copied_faithfully_is_not_flagged(source: str, draft: str) -> None:
    assert kg_runs.unsupported(draft, [{"text": source}]) == []


def test_a_range_of_citations_is_read_as_citations() -> None:
    items = {n: {"workspace_id": "w", "page": 500 + n, "short": "H"} for n in range(184, 189)}
    draft = "They are stable [#184–188]."
    assert kg_runs.unsupported(draft, [{"text": "They are stable."}]) == []
    assert kg_runs._cited(draft) == [184, 185, 186, 187, 188]
    assert kg_runs.render_citations(draft, items).count("](#src/w/") == 5


def test_a_draft_says_what_replacing_the_text_would_lose(db: HeronDB, tmp_path: Path) -> None:
    workspace = book(db, tmp_path, "Housecroft")
    key = extract(db, workspace)
    first = start(db, workspace, key)
    kg_runs.change_homes(db, first, "approve", [1], [])
    other = book(db, tmp_path, "Greenwood")
    second = start(db, other, extract(db, other))
    kg_runs.change_homes(db, second, "approve", [2], [])
    card = next(c for c in kg_runs.get_run(db, second)["cards"] if c["cid"] == "k1")["card_id"]
    kg_runs.save_draft(db, second, "k1", "New text [#2].")
    draft = lambda: kg_runs.view(db, second)["cards"][0]["draft"]  # noqa: E731
    assert draft()["outside"] == 0  # nothing to lose while the card has no text
    knowledge_store.save_card_body(db, card, "Old text")
    assert draft()["outside"] == 0  # what the other pass had confirmed is part of the draft's material
    assert [i["book"] for i in draft()["unused"]] == ["Housecroft"]
    kg_runs.change_homes(db, first, "approve", [2], [])
    assert draft()["outside"] == 1


# ---- separate runs and scopes ----
def test_runs_that_share_an_item_do_not_undo_each_other(db: HeronDB, tmp_path: Path) -> None:
    workspace = book(db, tmp_path, "Housecroft")
    key = extract(db, workspace)
    first, second = start(db, workspace, key), None
    kg_runs.change_homes(db, first, "approve", [1], [])
    second = start(db, workspace, key, "Hydrides")  # a new proposal leaves the approval alone
    assert [r["status"] for r in rows(db)] == ["confirmed"]
    kg_runs.change_homes(db, second, "approve", [1], [])
    kg_runs.change_homes(db, second, "drop", [1], [])
    assert sorted(r["status"] for r in rows(db)) == ["confirmed", "rejected"]

    # Both approve the same card: it stays until neither does.
    third = start(db, workspace, key)
    card = next(r["target_id"] for r in rows(db, statuses=["confirmed"]))
    state = lambda: rows(db, target_id=card)[0]  # noqa: E731
    kg_runs.change_homes(db, third, "approve", [1], [])
    assert state()["evidence"] == {"unit": key, "run_id": third, "run_ids": [first, third]}
    kg_runs.change_homes(db, first, "drop", [1], [])
    assert state()["status"] == "confirmed" and state()["evidence"] == {"unit": key, "run_id": third}
    kg_runs.change_homes(db, third, "remove", [1], [], "k1")
    assert state()["status"] == "rejected"


def test_scopes_and_kinds_of_target_are_kept_apart(db: HeronDB, tmp_path: Path) -> None:
    workspace = book(db, tmp_path, "Housecroft")
    key = extract(db, workspace)
    store = mapping_review.RunStore("kg_runs", "test")

    def review(scope: str) -> tuple[str, mapping_review.ReviewTargets]:
        targets = mapping_review.ReviewTargets(
            "syllabus_point", ids=lambda _run: {"p1": f"{scope}-p1"}, scope_id=lambda _run: scope
        )
        chosen = mapping_review.choose_units(db, [{"workspace_id": workspace["id"], "key": key}])
        run_id = store.create(db, {**chosen, "assignments": {}, "duplicates": [], "assigned": False})["id"]
        answer = {"assignments": [{"item": 1, "cards": ["p1"]}]}
        store.update(db, run_id, lambda run: mapping_review.store_proposal(db, run, targets, answer))
        store.update(db, run_id, lambda run: mapping_review.change_homes(db, run, targets, "approve", [1], []))
        return run_id, targets

    cards = start(db, workspace, key)
    kg_runs.change_homes(db, cards, "approve", [1], [])
    one, targets = review("syl-1")
    review("syl-2")
    store.update(db, one, lambda run: mapping_review.change_homes(db, run, targets, "drop", [1], []))
    points = mapping_store.list_by_target(db, target_type="syllabus_point")
    assert {(r["target_scope_id"], r["status"]) for r in points} == {("syl-1", "rejected"), ("syl-2", "confirmed")}
    assert [r["status"] for r in rows(db)] == ["confirmed"]


def test_homes_can_be_kept_somewhere_else(db: HeronDB, tmp_path: Path) -> None:
    workspace = book(db, tmp_path, "Housecroft")
    kept: dict[str, Any] = {}

    class Elsewhere:
        def read(self, _db: HeronDB, _run: dict[str, Any]) -> dict[str, Any]:
            return kept

        def write(self, _db: HeronDB, _run: Any, _targets: Any, homes: dict[str, Any], numbers: set[int]) -> None:
            kept.update({str(n): homes[str(n)] for n in numbers})

    targets = mapping_review.ReviewTargets("syllabus_point", ids=lambda _run: {"p1": "x"}, homes=Elsewhere())
    run = {**mapping_review.choose_units(db, [{"workspace_id": workspace["id"], "key": extract(db, workspace)}]), "id": "r"}
    mapping_review.store_proposal(db, run, targets, {"assignments": [{"item": 1, "cards": ["p1"]}]})
    assert mapping_review.change_homes(db, run, targets, "approve", [1, 3], []) == 0  # 3 has no home
    assert kept["1"]["approved"] and "assignments" not in run
    assert not mapping_store.list_by_target(db, target_type="syllabus_point")


# ---- contents of a book ----
def test_sections_are_filed_under_the_chapters_of_the_book(db: HeronDB, tmp_path: Path) -> None:
    workspace = book(db, tmp_path, "Housecroft")
    folder = Path(workspace["workspace_path"])
    source = materials.require_source("textbook", "text_item")
    plain = source.list_units(db, workspace["id"])
    assert [(u.label, u.key != "", len(u.children)) for u in plain] == [
        ("15.5 Hydrides", False, 2), ("15.6 Nitrides", True, 0),
    ]
    chapters = [
        {"chapter_no": "15", "title": "Group 15", "start_page": 513, "end_page": 514},
        {"chapter_no": "16", "title": "Group 16", "start_page": 540, "end_page": 560, "recognized": False},
    ]
    (folder / "parsed" / "toc.json").write_text(json.dumps({"chapters": chapters}), encoding="utf-8")
    first, second = source.list_units(db, workspace["id"])
    assert (first.label, first.key, first.state) == ("15 Group 15", "", "ready")
    assert [u.label for u in first.children] == ["15.5 Hydrides", "15.6 Nitrides"]
    assert (second.label, second.key, second.state) == ("16 Group 16", "", "unavailable")


# ---- declarations ----
def test_kinds_and_target_types_are_declared_once(db: HeronDB) -> None:
    bare = {"name": "", "description": "", "role": "tool", "api_prefix": ""}
    with pytest.raises(ValueError, match="twice"):
        register_module(ModuleManifest(id="odd", materials=(notes.NOTES, notes.NOTES), **bare))
    with pytest.raises(ValueError, match="kg_entry"):
        register_module(ModuleManifest(id="odd", mapping_target=materials.MappingTarget("kg_entry"), **bare))


# ---- no module knows another ----
MODULE_IDS = {"textbook", "syllabus", "quiz", "video_notes", "knowledge"}
FRAMEWORK_FILES = [
    ROOT / "backend/core/materials.py", ROOT / "backend/core/materials_api.py",
    ROOT / "backend/core/mapping_review.py", *(SRC / "components" / "framework").rglob("*.ts*"),
]
def _names(text: str) -> set[str]:
    return set(re.findall(r"""["'`](%s)["'`]""" % "|".join(MODULE_IDS), text))


def test_framework_files_name_no_module() -> None:
    found = {p.name: _names(p.read_text(encoding="utf-8")) for p in FRAMEWORK_FILES}
    # Runs from before the framework do not say where their items come from.
    assert {k: v for k, v in found.items() if v} == {"mapping_review.py": {"textbook"}}
    source = (ROOT / "backend/core/mapping_review.py").read_text(encoding="utf-8")
    assert len(re.findall(r'"textbook"', source)) == 1


def test_backend_modules_do_not_name_each_other() -> None:
    found = set()
    for path in (ROOT / "backend" / "modules").rglob("*.py"):
        owner = path.relative_to(ROOT / "backend" / "modules").parts[0]
        if owner in MODULE_IDS:
            strings = {
                n.value for n in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
                if isinstance(n, ast.Constant) and isinstance(n.value, str)
            }
            found |= {(owner, name) for name in (strings & MODULE_IDS) - {owner}}
    assert found == set()


def _api_owners() -> dict[str, str]:
    """Which module serves each function of ``api.ts`` (split under ``api/*.ts``)."""
    owners: dict[str, str] = {}
    for path in sorted((SRC / "api").glob("*.ts")):
        text = path.read_text(encoding="utf-8")
        match_body = re.search(r"^export const \w+Api = \{", text, re.M)
        if not match_body:
            continue
        bases: dict[str, str] = {}
        for name, value in re.findall(r"^const (\w+) =[^`\"]*[`\"]([^`\"]*)", text, re.M):
            bases[name] = re.sub(r"\$\{(\w+)\}", lambda m: bases.get(m[1], ""), value)
        body = text[match_body.start():]
        parts = re.split(r"^  (\w+): (?=async |\(|req)", body, flags=re.M)
        for name, code in zip(parts[1::2], parts[2::2]):
            for base, value in bases.items():
                code = re.sub(rf"\b{base}\b", value, code)
            if match := re.search(r"/api/(?:modules/)?(%s)\b" % "|".join(MODULE_IDS), code):
                owners[name] = match[1]
    return owners


def test_frontend_modules_do_not_use_each_other() -> None:
    owners = _api_owners()
    assert owners["listSections"] == "textbook" and owners["getMappingRun"] == "knowledge"
    found = set()
    for path in [*(SRC / "modules").rglob("*.ts*"), *(SRC / "components").rglob("*.ts*")]:
        parts = path.relative_to(SRC).parts
        owner = parts[1] if parts[0] == "modules" else ""
        text = path.read_text(encoding="utf-8")
        used = {owners[name] for name in re.findall(r"\bapi\s*\.(\w+)", text) if name in owners}
        used |= set(re.findall(r"/api/modules/(%s)\b" % "|".join(MODULE_IDS), text))
        # "quiz" is also the name of a way to play a deck.
        used |= _names(text) if owner in MODULE_IDS or parts[0] == "components" else set()
        found |= {("/".join(parts), name) for name in used - {owner}}
    assert found == set()
