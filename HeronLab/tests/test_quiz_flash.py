"""Flash cards: card pictures, recall records, flagged cards and bringing fixes back."""
from __future__ import annotations

import base64
import json
import struct
import tempfile
import zipfile
import zlib
from pathlib import Path

import pytest

from backend.core import config
from backend.core.db import HeronDB
from backend.modules.quiz.importers import zip_package
from backend.modules.quiz.importers.zip_package import read_zip_payload
from backend.modules.quiz.runtime import change_review
from backend.modules.quiz.schema import is_flash_only
from backend.modules.quiz.storage import quiz_workspaces_root as resolve_deck_dir_root
from backend.modules.quiz.cards import get_card, validate_card_structured
from backend.modules.quiz.deck_backup import create_deck_backup, restore_deck_backup
from backend.modules.quiz.deck_editor import delete_deck_item, restore_deck_item
from backend.modules.quiz.flash import (
    apply_fixes,
    export_flagged,
    flag_item,
    list_states,
    record_result,
    unflag_item,
)
from backend.modules.quiz.ingestion import ingest_payload, validate_payload
from backend.modules.quiz.repository import (
    delete_deck_row,
    restore_deck_row_and_children,
    get_deck,
    snapshot_deck_children,
)
from backend.modules.quiz.runtime import list_deck_items
from backend.modules.quiz.schema import QuizValidationError
from backend.modules.quiz.storage import resolve_deck_dir


def png(shade: int) -> bytes:
    """A real one-pixel PNG, different for every shade."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(bytes([0, shade])))
        + chunk(b"IEND", b"")
    )


def asset(name: str, shade: int) -> dict:
    return {"ref": f"assets/{name}", "content_base64": base64.b64encode(png(shade)).decode()}


def payload(title: str = "Flash deck") -> dict:
    def item(n: int, **extra) -> dict:
        return {
            "item_order": n,
            "section_title": "Aldol",
            "prompt": "Which reaction?",
            "answer_canonical": "Aldol Condensation",
            "asset_ref": f"assets/front{n}.png",
            "card_ref": "Aldol Condensation",
            "card_type": "generic",
            "disambiguation_hint": "flash test",
            "payload": {"source": {"pdf_page": 23, "book_page": 4}, **extra},
        }

    return {
        "schema_version": 1,
        "deck": {"title": title, "question_type": "text_recall", "meta": {"default_play_mode": "flash"}},
        "items": [item(1), item(2, flash_flag={"reasons": ["mechanism"], "note": "arrows"})],
        "cards": [
            {
                "card_type": "generic",
                "canonical_name": "Aldol Condensation",
                "disambiguation_hint": "flash test",
                "structured": {"images": [{"ref": "assets/mech.png", "kind": "mechanism"}]},
            }
        ],
        "assets": [asset("front1.png", 1), asset("front2.png", 2), asset("mech.png", 3)],
    }


@pytest.fixture()
def db(monkeypatch: pytest.MonkeyPatch):
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        monkeypatch.setenv("HERON_DATA_ROOT", str(root))
        config._DATA_ROOT_OVERRIDE = None
        yield HeronDB(db_path=root / "heron.db")


def load(db, data: dict | None = None, policy: str = "reject") -> tuple[str, list[dict]]:
    result = ingest_payload(db, data or payload(), mode="commit", conflict_policy=policy)
    return result.deck_id, list_deck_items(db, result.deck_id)


def states(db, deck_id: str) -> dict[str, dict]:
    return {s["item_id"]: s for s in list_states(db, deck_id)}


def test_import_links_one_card_and_takes_initial_flags(db) -> None:
    deck_id, items = load(db)
    assert items[0]["card_id"] and items[0]["card_id"] == items[1]["card_id"]
    assert "flash_flag" not in items[1]["payload"]
    flagged = states(db, deck_id)[items[1]["id"]]
    assert flagged["flagged"] and flagged["reasons"] == ["mechanism"] and flagged["note"] == "arrows"
    images = get_card(db, items[0]["card_id"])["structured"]["images"]
    assert images == [{"ref": "assets/mech.png", "kind": "mechanism"}]


def test_card_pictures_must_be_local_and_present(db) -> None:
    for ref in ("https://example.com/a.png", "../a.png", "smiles:CC"):
        with pytest.raises(QuizValidationError):
            validate_card_structured("generic", {"images": [{"ref": ref}]})
    data = payload()
    data["assets"] = data["assets"][:2]
    result = validate_payload(db, data)
    assert not result.valid
    assert [e.code for e in result.errors] == ["MISSING_ASSET"]
    data = payload()
    data["items"][0]["payload"]["flash_flag"] = {"reasons": ["nonsense"]}
    assert not validate_payload(db, data).valid


def test_results_and_flags_are_kept_and_checked(db) -> None:
    deck_id, items = load(db)
    first = items[0]["id"]
    record_result(db, deck_id, first, "unknown")
    state = record_result(db, deck_id, first, "known")
    assert state["last_result"] == "known" and state["seen_count"] == 2
    assert flag_item(db, deck_id, first, [], "")["flagged"]  # reasons are optional
    assert unflag_item(db, deck_id, first)["last_result"] == "known"
    with pytest.raises(QuizValidationError):
        flag_item(db, deck_id, first, ["nonsense"])


def test_state_follows_item_delete_and_undo(db) -> None:
    deck_id, items = load(db)
    second = items[1]["id"]
    token = delete_deck_item(db, deck_id, second)["undo_token"]
    assert second not in states(db, deck_id)
    restore_deck_item(db, deck_id, token)
    assert states(db, deck_id)[second]["reasons"] == ["mechanism"]


def test_state_follows_archive_snapshot_and_deck_backup(db) -> None:
    deck_id, items = load(db)
    record_result(db, deck_id, items[0]["id"], "unknown")
    before = states(db, deck_id)
    row, children = get_deck(db, deck_id), snapshot_deck_children(db, deck_id)
    delete_deck_row(db, deck_id)
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM quiz_flash_state").fetchone()[0] == 0
    restore_deck_row_and_children(db, row, children)
    assert states(db, deck_id) == before

    name = create_deck_backup(db, deck_id)["filename"]
    restore_deck_backup(db, deck_id, name)
    assert states(db, deck_id) == before


def test_reimport_starts_a_clean_copy(db) -> None:
    deck_id, items = load(db)
    record_result(db, deck_id, items[0]["id"], "known")
    again, new_items = load(db, policy="create_new")
    assert again != deck_id
    assert [s["last_result"] for s in states(db, again).values()] == [""]  # only the initial flag


def test_export_fix_and_take_back(db) -> None:
    deck_id, items = load(db)
    first, second = items[0]["id"], items[1]["id"]
    record_result(db, deck_id, first, "unknown")
    flag_item(db, deck_id, first, ["bad_crop"], "cut off")
    exported = export_flagged(db, deck_id)
    folder = Path(exported["path"])
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    assert [e["item_id"] for e in manifest["items"]] == [first, second]
    assert manifest["items"][0]["source"] == {"pdf_page": 23, "book_page": 4}
    assert (folder / manifest["items"][0]["front_image"]).read_bytes() == png(1)

    # Nothing edited: nothing changes and both stay flagged.
    assert apply_fixes(db, deck_id, exported["name"])["updated"] == 0

    (folder / manifest["items"][0]["front_image"]).write_bytes(png(9))
    (folder / manifest["items"][0]["back_images"][0]["file"]).write_bytes(png(8))
    manifest["items"][0]["answer_canonical"] = "Aldol Reaction"
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    done = apply_fixes(db, deck_id, exported["name"])
    assert done["updated"] == 1 and done["skipped"] == 1

    after = {i["id"]: i for i in list_deck_items(db, deck_id)}
    assert set(after) == {first, second}
    assert after[first]["answer_canonical"] == "Aldol Reaction"
    assert after[first]["asset_ref"] != "assets/front1.png"  # a new name, so no stale cache
    deck_dir = resolve_deck_dir(db, deck_id, create=False)
    assert (deck_dir / after[first]["asset_ref"]).read_bytes() == png(9)
    assert (deck_dir / "assets/front1.png").read_bytes() == png(1)  # backups still resolve
    ref = get_card(db, after[first]["card_id"])["structured"]["images"][0]["ref"]
    assert (deck_dir / ref).read_bytes() == png(8)
    assert after[second]["card_id"] == after[first]["card_id"]
    state = states(db, deck_id)
    assert not state[first]["flagged"] and state[first]["last_result"] == "unknown"
    assert state[second]["flagged"]


def test_a_fixed_card_is_not_overwritten_by_another_import(db) -> None:
    deck_id, items = load(db)
    exported = export_flagged(db, deck_id)
    folder = Path(exported["path"])
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    (folder / manifest["items"][0]["back_images"][0]["file"]).write_bytes(png(7))
    apply_fixes(db, deck_id, exported["name"])
    fixed_card = list_deck_items(db, deck_id)[0]["card_id"]
    fixed = get_card(db, fixed_card)["structured"]["images"]

    other, other_items = load(db, policy="create_new")
    assert other_items[0]["card_id"] and other_items[0]["card_id"] != fixed_card
    assert get_card(db, fixed_card)["structured"]["images"] == fixed


def test_fixes_are_checked_before_anything_is_written(db) -> None:
    deck_id, items = load(db)
    exported = export_flagged(db, deck_id)
    folder = Path(exported["path"])
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    for bad in ({"front_image": "../manifest.json"}, {"card_id": "card-elsewhere"}):
        edited = json.loads(json.dumps(manifest))
        edited["items"][0].update(bad)
        (folder / "manifest.json").write_text(json.dumps(edited), encoding="utf-8")
        with pytest.raises(QuizValidationError):
            apply_fixes(db, deck_id, exported["name"])
    with pytest.raises(QuizValidationError):
        apply_fixes(db, deck_id, "../flagged")
    assert states(db, deck_id)[items[1]["id"]]["flagged"]


def make_zip(path: Path, files: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return path


def deck_zip_files(prefix: str = "") -> dict[str, bytes]:
    data = payload()
    assets = data.pop("assets")
    files = {f"{prefix}deck.json": json.dumps(data).encode()}
    for a in assets:
        files[f"{prefix}{a['ref']}"] = base64.b64decode(a["content_base64"])
    return files


@pytest.mark.parametrize("prefix", ["", "book/"])
def test_zip_deck_imports_like_a_json_one(db, tmp_path, prefix) -> None:
    path = make_zip(tmp_path / "deck.zip", deck_zip_files(prefix))
    deck_id, items = load(db, read_zip_payload(path))
    deck_dir = resolve_deck_dir(db, deck_id, create=False)
    assert (deck_dir / items[0]["asset_ref"]).read_bytes() == png(1)
    assert states(db, deck_id)[items[1]["id"]]["flagged"]


@pytest.mark.parametrize(
    "extra",
    ["../evil.png", "assets/../../evil.png", "assets/run.exe", "notes.txt", "second.json"],
)
def test_zip_refuses_stray_and_escaping_files(tmp_path, extra) -> None:
    path = make_zip(tmp_path / "deck.zip", {**deck_zip_files(), extra: b"x"})
    with pytest.raises(QuizValidationError):
        read_zip_payload(path)


def test_zip_refuses_oversized_content(tmp_path, monkeypatch) -> None:
    path = make_zip(tmp_path / "deck.zip", deck_zip_files())
    monkeypatch.setattr(zip_package, "MAX_UNPACKED_BYTES", 10)
    with pytest.raises(QuizValidationError):
        read_zip_payload(path)
    (tmp_path / "bad.zip").write_bytes(b"not a zip")
    with pytest.raises(QuizValidationError):
        read_zip_payload(tmp_path / "bad.zip")


def test_failed_picture_write_leaves_no_half_deck(db, tmp_path, monkeypatch) -> None:
    data = read_zip_payload(make_zip(tmp_path / "deck.zip", deck_zip_files()))
    real = Path.write_bytes

    def fail_on_second(self, content):
        if self.name == "front2.png":
            raise OSError("disk full")
        return real(self, content)

    monkeypatch.setattr(Path, "write_bytes", fail_on_second)
    with pytest.raises(OSError):
        ingest_payload(db, data, mode="commit")
    with db.connect() as conn:
        for table in ("quiz_decks", "quiz_items", "quiz_flash_state"):
            assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
    assert not (resolve_deck_dir_root(db) / "flash-deck").exists()


def test_flash_only_decks_are_not_added_to_review(db) -> None:
    data = payload()
    data["deck"]["meta"]["play_modes"] = ["flash"]
    deck_id, items = load(db, data)
    assert change_review(db, "add", deck_ids=[deck_id])["changed"] == []
    assert change_review(db, "add", item_ids=[items[0]["id"]])["changed"] == []
    other, _ = load(db, payload("Open deck"))
    assert len(change_review(db, "add", deck_ids=[other])["changed"]) == 2


def test_play_mode_restriction_is_read_leniently() -> None:
    assert is_flash_only({"play_modes": ["flash", "nonsense"]})
    for meta in ({}, {"play_modes": []}, {"play_modes": "flash"}, {"play_modes": ["nonsense"]}):
        assert not is_flash_only(meta)


def test_explanation_pictures_must_come_with_the_package(db) -> None:
    data = {
        "schema_version": 1,
        "deck": {"title": "Crops"},
        "items": [{"prompt": "Q", "answer_canonical": "A"}],
    }
    for bad in (["assets/gone.png"], ["../x.png"], [3], "assets/gone.png"):
        data["items"][0]["payload"] = {"explanation_images": bad}
        result = validate_payload(db, data)
        assert not result.valid
        assert result.errors[0].path.startswith("items[0].payload.explanation_images")


def test_a_deck_larger_than_sqlite_cache_imports(db) -> None:
    data = {
        "schema_version": 1,
        "deck": {"title": "Big deck"},
        "items": [
            {"prompt": f"Q{n}", "answer_canonical": f"A{n}", "payload": {"explanation": "x" * 4000}}
            for n in range(1000)
        ],
    }
    assert ingest_payload(db, data, mode="commit").items_imported == 1000
