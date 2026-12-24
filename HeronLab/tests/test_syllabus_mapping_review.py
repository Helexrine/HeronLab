"""The syllabus on materials and mapping review: old mappings, approvals, and no needless model calls."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend.core import llm_client, mapping_store, module_registry
from backend.core.db import HeronDB, reset_db_singleton
from backend.main import create_app
from backend.modules.syllabus import library, mapper, review
from backend.modules.syllabus.settings import save_syllabus_settings

FIXTURE = json.loads(
    (Path(__file__).resolve().parent / "fixtures" / "syllabus_mappings_before_review.json").read_text(encoding="utf-8")
)
ONE = FIXTURE["expected"]["one"]["syllabus_id"]
TWO = FIXTURE["expected"]["two"]["syllabus_id"]
BOOKS = {w["title"]: w["id"] for w in FIXTURE["tables"]["workspaces"]}
A, B = BOOKS["Inorganic Chemistry"], BOOKS["Physical Chemistry"]
POINTS = {
    (p["syllabus_id"], f"{part['part_code']}:{p['code']}"): p["point_id"]
    for p in FIXTURE["tables"]["syllabus_library_points"]
    for part in FIXTURE["tables"]["syllabus_parts"]
    if part["id"] == p["part_id"]
}


def point(key: str, syllabus: str = ONE) -> str:
    return POINTS[syllabus, key]


def load(db: HeronDB, folder: Path, *, mappings: bool = True) -> None:
    for title, files in FIXTURE["files"].items():
        for name, text in files.items():
            path = folder / title / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
    with db.connect() as conn:
        for table, rows in FIXTURE["tables"].items():
            if table == "knowledge_mappings" and not mappings:
                continue
            for row in rows:
                if table == "workspaces":
                    home = folder / row["title"]
                    row = {**row, "workspace_path": str(home), "output_path": str(home / "output")}
                conn.execute(
                    f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
                    tuple(row.values()),
                )
    save_syllabus_settings({"mapping_profile_id": FIXTURE["tables"]["llm_profiles"][0]["id"]}, db)


@pytest.fixture()
def empty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("HERON_DATA_ROOT", str(tmp_path))

    async def refuse(*_args: Any, **kwargs: Any) -> Any:
        raise AssertionError(f"The model was asked: {kwargs.get('label')}")

    monkeypatch.setattr(llm_client.LLMClient, "chat_json", refuse)
    database = HeronDB(tmp_path / "heron.db")
    reset_db_singleton(database)
    yield database
    reset_db_singleton(None)


@pytest.fixture()
def db(empty: HeronDB, tmp_path: Path) -> HeronDB:
    load(empty, tmp_path)
    return empty


@pytest.fixture()
def client(db: HeronDB) -> TestClient:
    return TestClient(create_app(), base_url="http://127.0.0.1")


def table(db: HeronDB) -> list[dict[str, Any]]:
    with db.connect() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM knowledge_mappings ORDER BY id")]


def row(db: HeronDB, source_id: str, target: str, syllabus: str = ONE) -> dict[str, Any]:
    return next(
        r for r in mapping_store.list_by_target(db, target_type="syllabus_point", target_scope_id=syllabus)
        if r["source_id"] == source_id and r["target_id"] == target
    )


def answering(monkeypatch: pytest.MonkeyPatch, answers: dict[str, Any]) -> list[str]:
    asked: list[str] = []

    async def fake(_self: Any, **kwargs: Any) -> Any:
        asked.append(kwargs["label"])
        return answers.get(kwargs["label"], {})

    monkeypatch.setattr(llm_client.LLMClient, "chat_json", fake)
    return asked


def outline(db: HeronDB, syllabus: str, **options: Any) -> str:
    text, _ = mapper.render_syllabus_mapping_outline(syllabus, db=db, **options)
    return "\n".join(line for line in text.split("\n") if not line.startswith("updated_at:"))


def open_all(client: TestClient, syllabus: str = ONE) -> dict[str, Any]:
    return client.post(f"/api/modules/syllabus/{syllabus}/mapping/review", json={"everything": True}).json()


def homes(client: TestClient, action: str, numbers: list[int], **extra: Any) -> dict[str, Any]:
    response = client.post(
        f"/api/modules/syllabus/{ONE}/mapping/review/homes", json={"action": action, "numbers": numbers, **extra}
    )
    assert response.status_code == 200, response.text
    return response.json()


def number(view: dict[str, Any], source_id: str) -> int:
    return next(i["n"] for i in view["items"] if i["id"] == source_id)


# ---- mappings made before ----
def test_old_mappings_stay_as_they_are(db: HeronDB, client: TestClient) -> None:
    before = table(db)
    for name, expected in FIXTURE["expected"].items():
        syllabus = expected["syllabus_id"]
        everything = open_all(client, syllabus)
        client.get(f"/api/modules/syllabus/{syllabus}/mapping/summary")
        assert library.compute_cross_book_coverage(syllabus, db) == expected["coverage"], name
        assert outline(db, syllabus) == expected["outline"]
        assert outline(db, syllabus, include_unconfirmed=False) == expected["outline_confirmed"]
        assert not any(i.get("gone") for i in everything["items"])
    assert table(db) == before


def test_old_mappings_can_be_reviewed_without_a_model(db: HeronDB, client: TestClient) -> None:
    view = open_all(client)
    home = view["assignments"][str(number(view, "tbkp-a-1-1"))]
    assert set(home["cids"]) == {point("P1:1.1"), point("P2:3.1")}
    assert home["approved_cids"] == [point("P1:1.1")] and home["confident_cids"] == []
    rejected = view["assignments"][str(number(view, f"tbkp-{A}-1-KP-A-1.2"))]
    assert rejected["cids"] == [] and rejected["rejected_cids"] == [point("P1:1.2")]
    stale = view["assignments"][str(number(view, f"tbkp-{A}-2-KP-A-2.1"))]
    assert stale["stale_cids"] == [point("P1:2.1")]
    assert view["targets"][0]["group"].startswith("P1 · Inorganic / 1 Topic 1")


def test_the_same_answers_write_the_same_rows(empty: HeronDB, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    load(empty, tmp_path, mappings=False)
    for name, expected in FIXTURE["expected"].items():
        answering(monkeypatch, FIXTURE["answers"][name])
        result = asyncio.run(mapper.run_mappings_for_syllabus(expected["syllabus_id"], [A, B], db=empty))
        assert not result["warnings"]

    def comparable(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        result = []
        for r in rows:
            evidence = json.loads(r["evidence_json"])
            evidence.pop("confident", None)
            kept = {k: v for k, v in r.items() if k not in ("id", "created_at", "updated_at", "evidence_json")}
            result.append({**kept, "evidence": evidence})
        return sorted(result, key=lambda r: (r["target_scope_id"], r["source_type"], r["source_id"], r["target_id"]))

    assert comparable(table(empty)) == comparable(FIXTURE["mapped"])


# ---- what the user decides ----
def test_decisions_change_only_this_syllabus_row_by_row(db: HeronDB, client: TestClient) -> None:
    other = [r for r in table(db) if r["target_scope_id"] != ONE]
    view = open_all(client)
    one, stale = number(view, "tbkp-a-1-1"), number(view, f"tbkp-{A}-2-KP-A-2.1")

    # Approving under one point leaves the item's other points as they were.
    before = row(db, "tbkp-a-1-1", point("P2:3.1"))
    homes(client, "approve", [one], cid=point("P2:3.1"))
    after = row(db, "tbkp-a-1-1", point("P2:3.1"))
    assert after["status"] == "confirmed" and after["role"] == before["role"] == "secondary"
    assert after["evidence"] == before["evidence"]

    old = row(db, f"tbkp-{A}-2-KP-A-2.1", point("P1:2.1"))
    homes(client, "approve", [stale], cid=point("P1:2.1"))
    new = row(db, f"tbkp-{A}-2-KP-A-2.1", point("P1:2.1"))
    assert (new["status"], new["source_version"]) == ("confirmed", "v2") and new["evidence"] == old["evidence"]

    homes(client, "remove", [one], cid=point("P2:3.1"))
    assert row(db, "tbkp-a-1-1", point("P2:3.1"))["status"] == "rejected"
    assert row(db, "tbkp-a-1-1", point("P1:1.1"))["status"] == "confirmed"
    view = homes(client, "restore", [one], cid=point("P2:3.1"))
    assert row(db, "tbkp-a-1-1", point("P2:3.1"))["status"] == "suggested"
    assert point("P2:3.1") in view["assignments"][str(one)]["cids"]

    homes(client, "set", [one], cids=[point("P1:2.1")])
    assert row(db, "tbkp-a-1-1", point("P1:2.1"))["status"] == "confirmed"
    assert {row(db, "tbkp-a-1-1", point(k))["status"] for k in ("P1:1.1", "P2:3.1")} == {"rejected"}

    view = homes(client, "drop", [one])
    assert view["assignments"][str(one)]["dropped"] and row(db, "tbkp-a-1-1", point("P1:2.1"))["status"] == "rejected"
    assert open_all(client)["assignments"][str(one)]["dropped"]
    assert not homes(client, "restore", [one])["assignments"][str(one)]["dropped"]
    assert [r for r in table(db) if r["target_scope_id"] != ONE] == other


def test_review_and_the_coverage_pages_agree(db: HeronDB, client: TestClient) -> None:
    source = f"tbkp-{A}-2-KP-A-2.1"
    mapping = row(db, source, point("P1:2.1"))
    response = client.patch(f"/api/modules/syllabus/{ONE}/mappings/{mapping['id']}", json={"status": "confirmed"})
    assert (response.json()["status"], response.json()["source_version"]) == ("confirmed", "v2")
    view = open_all(client)
    assert view["assignments"][str(number(view, source))]["approved_cids"] == [point("P1:2.1")]


# ---- choosing material ----
def unit(kind: str, book: str, key: str) -> dict[str, str]:
    return {"module": "textbook", "kind": kind, "workspace_id": book, "key": key}


def test_a_chosen_range_that_is_mapped_is_not_asked_again(db: HeronDB, client: TestClient) -> None:
    units = [unit("chapter_point", A, "1"), unit("chapter", B, "toc")]
    response = client.post(f"/api/modules/syllabus/{ONE}/mappings/run", json={"units": units})
    assert response.json() == {"id": "", "status": "done"}
    view = client.post(f"/api/modules/syllabus/{ONE}/mapping/review", json={"units": units}).json()
    assert {(i["id"], i["source"]["kind"]) for i in view["items"]} == {
        ("tbkp-a-1-1", "chapter_point"), (f"tbkp-{A}-1-KP-A-1.2", "chapter_point"),
        (f"tbtoc-{B}-4", "chapter"), (f"tbtoc-{B}-5", "chapter"),
    }
    summary = client.get(f"/api/modules/syllabus/{ONE}/mapping/summary").json()
    chapter = next(u for u in summary["units"] if (u["workspace_id"], u["key"]) == (A, "1"))
    assert (chapter["asked"], chapter["mapped"], chapter["pending"]) == (True, 2, 1)


def test_new_material_is_asked_once_and_what_has_no_home_says_why(
    db: HeronDB, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    with db.connect() as conn:
        conn.execute("DELETE FROM knowledge_mappings WHERE target_scope_id = ?", (ONE,))
    asked = answering(monkeypatch, {
        "Refine Map (Physical Chemistry Ch.4)": {
            "alignments": [
                {"point_id": point("P2:3.1"), "kp_id": "KP-B-4.1", "confident": True, "note": "yes"},
            ],
            "unassigned": [{"kp_id": "KP-B-4.2", "reason": "考纲里没有"}],
        }
    })
    units = [unit("chapter_point", B, "4")]
    asyncio.run(mapper.run_mappings_for_syllabus(ONE, [], units=units, db=db))
    view = client.post(f"/api/modules/syllabus/{ONE}/mapping/review", json={"units": units}).json()
    first, second = (view["assignments"][str(number(view, f"tbkp-{B}-4-KP-B-4.{i}"))] for i in (1, 2))
    assert first["confident_cids"] == [point("P2:3.1")] and first["notes"] == {point("P2:3.1"): "yes"}
    assert second["cids"] == [] and second["reason"] == "考纲里没有"
    assert review.unasked(db, ONE, units, "") == [] and asked == ["Refine Map (Physical Chemistry Ch.4)"]


def test_asking_again_keeps_what_was_decided_and_can_be_rolled_back(
    db: HeronDB, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = {r["id"]: r for r in table(db)}
    again = {
        "Refine Map (Inorganic Chemistry Ch.1)": {"alignments": [
            {"point_id": point("P1:1.1"), "kp_id": "KP-A-1.1", "role": "example", "note": "changed"},
            {"point_id": point("P1:1.2"), "kp_id": "KP-A-1.2", "role": "example", "note": "changed"},
            {"point_id": point("P2:3.2"), "kp_id": "KP-A-1.2", "note": "new"},
        ]}
    }
    answering(monkeypatch, again)
    units = [unit("chapter_point", A, "1")]
    asyncio.run(mapper.run_mappings_for_syllabus(ONE, [], units=units, db=db))
    after = {r["id"]: r for r in table(db)}
    decided = [i for i, r in before.items() if r["status"] in ("confirmed", "rejected")]
    assert all(after[i] == before[i] for i in decided)
    assert len(after) == len(before) + 1

    def snapshot() -> set[tuple[str, ...]]:
        return {
            (r["id"], r["source_id"], r["target_id"], r["status"], r["role"], r["evidence_json"]) for r in table(db)
        }

    async def cancelled() -> None:
        event = asyncio.Event()

        async def stop(_self: Any, **_kwargs: Any) -> Any:
            event.set()
            return {"alignments": [{"point_id": point("P2:3.2"), "kp_id": "KP-A-2.1"}]}

        monkeypatch.setattr(llm_client.LLMClient, "chat_json", stop)
        with pytest.raises(asyncio.CancelledError):
            await mapper.run_mappings_for_syllabus(
                ONE, [], units=[unit("chapter_point", A, "2"), unit("chapter_point", B, "4")], db=db,
                cancel_event=event, should_rollback=lambda: True,
            )

    kept, asked = snapshot(), review.records.find(db, ONE)["asked"]
    asyncio.run(cancelled())
    assert snapshot() == kept and review.records.find(db, ONE)["asked"] == asked


def _aligned(*pairs: tuple[str, str]) -> dict[str, Any]:
    return {"alignments": [{"kp_id": kp, "point_id": point(key), "role": "example", "note": "run"} for kp, key in pairs]}


@pytest.mark.parametrize("stale_only", [False, True])
def test_rolling_back_keeps_what_the_user_decided_during_the_run(
    db: HeronDB, client: TestClient, monkeypatch: pytest.MonkeyPatch, stale_only: bool
) -> None:
    """Only what the job wrote and nobody touched since is taken back."""
    mine = f"tbkp-{A}-1-KP-A-1.2"
    outside = f"tbkp-{A}-2-KP-A-2.2"
    if stale_only:
        mapping_store.update_status(db, row(db, "tbkp-a-1-1", point("P2:3.1"))["id"], "stale")
    before = {r["id"]: r for r in table(db)}
    decided: dict[str, dict[str, Any]] = {}
    calls: list[str] = []

    def act() -> None:
        view = open_all(client)
        one, two = number(view, "tbkp-a-1-1"), number(view, mine)
        homes(client, "approve", [one], cid=point("P2:3.1"))
        homes(client, "remove", [one], cid=point("P1:2.1"))
        homes(client, "set", [two], cids=[point("P2:3.1")])
        url = f"/api/modules/syllabus/{ONE}/mappings/{row(db, outside, point('P1:2.1'))['id']}"
        assert client.patch(url, json={"status": "confirmed"}).status_code == 200
        for source_id, key in [
            ("tbkp-a-1-1", "P2:3.1"), ("tbkp-a-1-1", "P1:2.1"),
            (mine, "P2:3.2"), (mine, "P2:3.1"), (outside, "P1:2.1"),
        ]:
            found = row(db, source_id, point(key))["id"]
            decided[found] = next(r for r in table(db) if r["id"] == found)

    async def fake(_self: Any, **kwargs: Any) -> Any:
        calls.append(kwargs["label"])
        if kwargs["label"].endswith("Ch.1)"):
            return _aligned(
                ("KP-A-1.1", "P2:3.1"), ("KP-A-1.1", "P1:2.1"), ("KP-A-1.1", "P2:3.2"), ("KP-A-1.2", "P2:3.2")
            )
        if len(calls) == 2:
            act()  # while the second chapter is being asked about
            if stale_only:
                raise asyncio.CancelledError()
            return _aligned(("KP-A-2.1", "P1:2.1"), ("KP-A-2.2", "P1:2.1"), ("KP-A-2.1", "P2:3.2"))
        raise asyncio.CancelledError()

    monkeypatch.setattr(llm_client.LLMClient, "chat_json", fake)
    stop = {"db": db, "cancel_event": asyncio.Event(), "should_rollback": lambda: True}
    job = (
        mapper.recompute_stale_mappings(ONE, **stop)
        if stale_only
        else mapper.run_mappings_for_syllabus(
            ONE, [], units=[unit("chapter_point", A, "1"), unit("chapter_point", A, "2"),
                            unit("chapter_point", B, "4")], **stop,
        )
    )
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(job)

    assert len(calls) == (2 if stale_only else 3)
    statuses = [r["status"] for r in decided.values()]
    assert statuses == ["confirmed", "rejected", "rejected", "confirmed", "confirmed"]
    # The decisions stay; every other row is as it was, and what the job added is gone.
    assert {r["id"]: r for r in table(db)} == {**before, **decided}


def test_refining_a_chapter_again_shows_in_the_review(db: HeronDB, client: TestClient, tmp_path: Path) -> None:
    path = tmp_path / "Physical Chemistry" / "parsed" / "kp" / "ch04.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**payload, "version": 2}), encoding="utf-8")
    assert mapping_store.mark_chapter_mappings_stale(db, B, "4", current_version="v2")
    view = open_all(client)
    home = view["assignments"][str(number(view, f"tbkp-{B}-4-KP-B-4.1"))]
    assert set(home["stale_cids"]) == {point("P2:3.1"), point("P1:1.1")}


def test_without_the_source_old_mappings_can_still_be_seen_and_rejected(
    db: HeronDB, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    modules = {k: v for k, v in module_registry._modules().items() if k != "textbook"}
    monkeypatch.setattr(module_registry, "_MODULES", modules)
    before = table(db)
    view = open_all(client)
    assert view["items"] and all(i["gone"] for i in view["items"])
    assert table(db) == before
    one = number(view, "tbkp-a-1-1")
    item = next(i for i in view["items"] if i["n"] == one)
    assert (item["text"], item["book"], item["page"]) == ("Ionic bonding", "Inorganic Chemistry", 3)
    assert homes(client, "approve", [one], cid=point("P2:3.1"))["skipped"] == 1
    assert homes(client, "set", [one], cids=[point("P1:2.1")])["skipped"] == 1
    assert table(db) == before
    homes(client, "remove", [one], cid=point("P2:3.1"))
    assert row(db, "tbkp-a-1-1", point("P2:3.1"))["status"] == "rejected"


def test_deleting_the_syllabus_forgets_its_record(db: HeronDB, client: TestClient) -> None:
    open_all(client)
    open_all(client, TWO)
    assert review.records.find(db, ONE)
    library.delete_library_syllabus(ONE, db)
    assert review.records.find(db, ONE) is None and review.records.find(db, TWO)
