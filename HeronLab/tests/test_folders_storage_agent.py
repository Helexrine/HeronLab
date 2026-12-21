"""Tests for Virtual Folders, Safe Storage Migration, Workspace Agent Tools/Harness, and Pipeline Traces."""
from __future__ import annotations

import os
import shutil
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.core.agent_harness import build_llm_messages, run_agent_turn_stream
from backend.core.agent_tools import (
    delete_folder_agents_md,
    execute_tool,
    get_folder_agents_md_path,
    read_folder_agents_md_for_workspace,
    resolve_safe_path,
)
from backend.core.config import is_disk_root, read_pointer_data_root
from backend.core.db import HeronDB, reset_db_singleton
from backend.core.llm_client import ReasoningTracker
from backend.main import create_app


def _fresh_dir(name: str) -> Path:
    root = Path(__file__).resolve().parent / ".test_tmp" / name
    if root.exists():
        shutil.rmtree(root, ignore_errors=True)
    os.makedirs(root, exist_ok=True)
    return root


def _make_client(tmp: Path) -> tuple[TestClient, HeronDB]:
    data_root = tmp / "heron_data"
    pointer_dir = tmp / "pointer"
    os.makedirs(data_root, exist_ok=True)
    os.makedirs(pointer_dir, exist_ok=True)
    os.environ["HERON_DATA_ROOT"] = str(data_root)
    os.environ["HERON_POINTER_DIR"] = str(pointer_dir)
    db = HeronDB(db_path=data_root / "heron.db")
    reset_db_singleton(db)
    app = create_app()
    return TestClient(app), db


def test_folder_crud_reorder_and_delete() -> None:
    tmp = _fresh_dir("folders_crud")
    try:
        client, db = _make_client(tmp)

        # Create two textbook workspaces and one folder
        ws1 = client.post(
            "/api/modules/textbook/workspaces",
            json={"title": "Pure Math 1", "subject": "Math"},
        ).json()
        ws2 = client.post(
            "/api/modules/textbook/workspaces",
            json={"title": "Physics 1", "subject": "Physics"},
        ).json()

        f1 = client.post(
            "/api/folders", json={"module_type": "textbook", "name": "A-Level"}
        ).json()
        assert f1["name"] == "A-Level"
        assert f1["collapsed"] is False

        # Collapse & rename folder
        f1_upd = client.put(
            f"/api/folders/{f1['id']}", json={"name": "CIE A-Level", "collapsed": True}
        ).json()
        assert f1_upd["name"] == "CIE A-Level"
        assert f1_upd["collapsed"] is True

        # Move ws1 into folder and reorder
        res_reorder = client.post(
            "/api/folders/reorder",
            json={
                "module_type": "textbook",
                "folder_orders": [{"id": f1["id"], "sort_order": 0}],
                "item_orders": [
                    {"id": ws1["id"], "folder_id": f1["id"], "sort_order": 0},
                    {"id": ws2["id"], "folder_id": "", "sort_order": 1},
                ],
            },
        )
        assert res_reorder.status_code == 200
        assert db.get_workspace(ws1["id"])["folder_id"] == f1["id"]

        # Delete folder -> ws1 returns to root (folder_id == '')
        res_del = client.delete(f"/api/folders/{f1['id']}")
        assert res_del.status_code == 200
        assert res_del.json() == {"deleted": True}
        assert db.get_workspace(ws1["id"])["folder_id"] == ""
    finally:
        reset_db_singleton(None)


def test_disk_root_guard_and_storage_migration() -> None:
    tmp = _fresh_dir("storage_migration")
    try:
        assert is_disk_root(Path("C:\\")) is True
        assert is_disk_root(Path("D:/")) is True
        assert is_disk_root(Path("/")) is True
        assert is_disk_root(Path(r"\\server\share\\")) is True
        assert is_disk_root(tmp / "valid_sub") is False

        client, db = _make_client(tmp)
        ws = client.post(
            "/api/modules/textbook/workspaces",
            json={"title": "Chemistry", "subject": "Chem"},
        ).json()
        old_ws_path = Path(ws["workspace_path"])
        (old_ws_path / "note.md").write_text("hello chem", encoding="utf-8")

        # Reject disk root via API
        bad_res = client.post(
            "/api/global/storage/migrate-data-root",
            json={"target_path": "C:\\"},
        )
        assert bad_res.status_code == 400

        # Reject subdirectory of current data_root
        sub_res = client.post(
            "/api/global/storage/migrate-data-root",
            json={"target_path": str(db.get_data_root() / "nested")},
        )
        assert sub_res.status_code == 400

        # Valid migration
        new_root = tmp / "migrated_data"
        ok_res = client.post(
            "/api/global/storage/migrate-data-root",
            json={"target_path": str(new_root)},
        )
        assert ok_res.status_code == 200
        body = ok_res.json()
        assert body["migrated"] is True
        assert Path(body["new_path"]) == new_root.resolve()
        assert (new_root / "heron.db").is_file()
        assert read_pointer_data_root() == new_root.resolve()

        migrated_ws = db.get_workspace(ws["id"])
        assert migrated_ws is not None
        assert Path(migrated_ws["workspace_path"]).is_relative_to(new_root.resolve())
        assert (Path(migrated_ws["workspace_path"]) / "note.md").read_text(encoding="utf-8") == "hello chem"

        # Obsidian vault migration
        old_vault = tmp / "old_vault"
        os.makedirs(old_vault, exist_ok=True)
        (old_vault / "inbox_note.md").write_text("vault content", encoding="utf-8")
        db.set_global_setting("obsidian_vault_path", str(old_vault))

        new_vault = tmp / "new_vault"
        vault_res = client.post(
            "/api/global/storage/migrate-obsidian",
            json={"target_path": str(new_vault)},
        )
        assert vault_res.status_code == 200
        assert (new_vault / "inbox_note.md").read_text(encoding="utf-8") == "vault content"
        assert (new_vault / "99_Inbox").is_dir()
        assert db.get_global_settings()["obsidian_vault_path"] == str(new_vault.resolve())
    finally:
        reset_db_singleton(None)


def test_agents_md_sessions_and_tree() -> None:
    tmp = _fresh_dir("agent_sessions_tree")
    try:
        client, db = _make_client(tmp)
        ws = client.post(
            "/api/modules/textbook/workspaces",
            json={"title": "Biology", "subject": "Bio"},
        ).json()
        fld = client.post(
            "/api/folders", json={"module_type": "textbook", "name": "Science"}
        ).json()
        client.post(
            "/api/folders/reorder",
            json={
                "module_type": "textbook",
                "folder_orders": [{"id": fld["id"], "sort_order": 0}],
                "item_orders": [{"id": ws["id"], "folder_id": fld["id"], "sort_order": 0}],
            },
        )

        # Agents.md get/save
        g0 = client.get(f"/api/agent/agents-md?module_type=textbook&workspace_id={ws['id']}").json()
        assert g0["exists"] is False
        p1 = client.put(
            "/api/agent/agents-md",
            json={"module_type": "textbook", "workspace_id": ws["id"], "content": "Always cite page numbers."},
        ).json()
        assert p1["exists"] is True
        assert "Always cite page numbers." in p1["content"]

        # Session CRUD & Archive
        ses = client.post(
            "/api/agent/sessions",
            json={"module_type": "textbook", "workspace_id": ws["id"], "title": "Draft 1"},
        ).json()
        assert ses["archived"] is False

        tree_active = client.get("/api/agent/tree?include_archived=false").json()
        tb_mod = next(m for m in tree_active if m["module_type"] == "textbook")
        assert tb_mod["folders"][0]["workspaces"][0]["has_agents_md"] is True
        assert len(tb_mod["folders"][0]["workspaces"][0]["sessions"]) == 1

        # Archive
        upd = client.patch(f"/api/agent/sessions/{ses['id']}", json={"archived": True}).json()
        assert upd["archived"] is True

        tree_no_arch = client.get("/api/agent/tree?include_archived=false").json()
        tb_mod2 = next(m for m in tree_no_arch if m["module_type"] == "textbook")
        assert len(tb_mod2["folders"][0]["workspaces"][0]["sessions"]) == 0

        tree_with_arch = client.get("/api/agent/tree?include_archived=true").json()
        tb_mod3 = next(m for m in tree_with_arch if m["module_type"] == "textbook")
        assert len(tb_mod3["folders"][0]["workspaces"][0]["sessions"]) == 1

        # Presets
        presets = client.get("/api/agent/presets?module_type=textbook").json()
        assert len(presets) >= 2
    finally:
        reset_db_singleton(None)


def test_build_llm_messages_strips_reasoning_and_blocks_traversal() -> None:
    tmp = _fresh_dir("agent_context_sandbox")
    try:
        client, db = _make_client(tmp)
        ws = client.post(
            "/api/modules/textbook/workspaces",
            json={"title": "Further Math", "subject": "Math"},
        ).json()
        ws_root = Path(ws["workspace_path"])
        (ws_root / "Agents.md").write_text("Custom workspace rule.", encoding="utf-8")

        # Traversal must be blocked
        for bad in ("../secret.txt", "..\\..\\etc\\passwd", str(tmp / "outside.txt")):
            try:
                resolve_safe_path(ws_root, bad)
                raise AssertionError(f"Expected ValueError for {bad}")
            except ValueError:
                pass

        # Write & read inside workspace works
        res_w = execute_tool(
            "write_file",
            {"path": "parsed/notes.md", "content": "Line 1\nLine 2"},
            db=db,
            module_type="textbook",
            workspace_id=ws["id"],
            ws_root=ws_root,
        )
        assert "Wrote" in res_w
        res_r = execute_tool(
            "read_file",
            {"path": "parsed/notes.md"},
            db=db,
            module_type="textbook",
            workspace_id=ws["id"],
            ws_root=ws_root,
        )
        assert "Line 1" in res_r

        # Create session with historical reasoning and verify build_llm_messages strips it
        ses = db.create_chat_session("textbook", ws["id"], title="Context Check")
        db.add_chat_message(ses["id"], role="user", content="Hi")
        db.add_chat_message(
            ses["id"],
            role="assistant",
            content="Hello!",
            reasoning="SECRET_HISTORICAL_COT_MUST_NOT_LEAK",
            tool_calls=[{"id": "tc-1", "name": "list_files", "arguments": {"path": "."}}],
        )
        db.add_chat_message(
            ses["id"],
            role="tool",
            content="parsed/notes.md",
            tool_call_id="tc-1",
            tool_name="list_files",
        )
        msgs = build_llm_messages(
            db.list_chat_messages(ses["id"]),
            ws_root=ws_root,
            module_type="textbook",
            workspace_id=ws["id"],
            preset_goal_id="tb-summary-md",
        )
        serialized = str(msgs)
        assert "SECRET_HISTORICAL_COT_MUST_NOT_LEAK" not in serialized
        assert "Custom workspace rule." in msgs[0]["content"]
        assert "parsed/summary.md" in msgs[0]["content"]
        assert "reasoning" not in msgs[2]
        assert "reasoning_content" not in msgs[2]
    finally:
        reset_db_singleton(None)


def test_pipeline_trace_persistence_and_readonly() -> None:
    tmp = _fresh_dir("pipeline_trace")
    try:
        client, db = _make_client(tmp)
        ws = client.post(
            "/api/modules/textbook/workspaces",
            json={"title": "Economics", "subject": "Econ"},
        ).json()

        tracker = ReasoningTracker()
        tid = tracker.start(
            model="deepseek-reasoner",
            profile_name="DeepSeek",
            label="Refine Ch.1",
            module_type="textbook",
            workspace_id=ws["id"],
        )
        tracker.append_reasoning(tid, "Thinking about elasticity...")
        tracker.append_content(tid, '{"knowledge_points": []}')
        tracker.finish(tid, db=db)

        sessions = db.list_chat_sessions("textbook", ws["id"])
        assert len(sessions) == 1
        assert sessions[0]["kind"] == "pipeline_trace"
        msgs = db.list_chat_messages(sessions[0]["id"])
        assert len(msgs) == 1
        assert "Thinking about elasticity..." in msgs[0]["reasoning"]

        # Streaming on pipeline_trace session must be rejected
        resp = client.post(
            f"/api/agent/sessions/{sessions[0]['id']}/stream",
            json={"message": "hello", "model_profile_id": "x", "command_policy": "disabled"},
        )
        assert resp.status_code == 400
    finally:
        reset_db_singleton(None)


def test_mocked_agent_harness_turn_omits_reasoning() -> None:
    import asyncio

    tmp = _fresh_dir("mocked_harness")
    try:
        client, db = _make_client(tmp)
        ws = client.post(
            "/api/modules/textbook/workspaces",
            json={"title": "History", "subject": "Hist"},
        ).json()
        prof = db.create_llm_profile(
            {
                "name": "Mock",
                "base_url": "https://example.com/v1",
                "api_key": "sk-mock123456",
                "model": "mock-reasoner",
            }
        )
        ses = db.create_chat_session("textbook", ws["id"], title="New Chat", model_profile_id=prof["id"])
        db.add_chat_message(ses["id"], role="user", content="Prev question")
        db.add_chat_message(
            ses["id"],
            role="assistant",
            content="Prev answer",
            reasoning="OLD_COT_SHOULD_NOT_BE_SENT",
        )

        captured_messages: list[list[dict]] = []

        async def fake_create(**kwargs):
            captured_messages.append(kwargs["messages"])

            async def _gen():
                yield SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            delta=SimpleNamespace(
                                reasoning_content="New CoT",
                                content="Final answer",
                                tool_calls=None,
                            )
                        )
                    ]
                )

            return _gen()

        async def _run():
            events = []
            with patch("backend.core.agent_harness.AsyncOpenAI") as mock_oai:
                mock_oai.return_value.chat.completions.create = fake_create
                async for ev in run_agent_turn_stream(
                    db=db,
                    session_id=ses["id"],
                    user_message="Next question",
                    model_profile_id=prof["id"],
                    command_policy="disabled",
                ):
                    events.append(ev)
            return events

        events = asyncio.run(_run())
        assert any(e["type"] == "done" for e in events)
        assert len(captured_messages) == 1
        assert "OLD_COT_SHOULD_NOT_BE_SENT" not in str(captured_messages[0])
    finally:
        reset_db_singleton(None)


def test_folder_agents_md_api_tree_and_delete() -> None:
    tmp = _fresh_dir("folder_agents_api")
    try:
        client, db = _make_client(tmp)
        ws = client.post(
            "/api/modules/textbook/workspaces",
            json={"title": "Chemistry", "subject": "Chem"},
        ).json()
        fld = client.post(
            "/api/folders", json={"module_type": "textbook", "name": "Science"}
        ).json()
        client.post(
            "/api/folders/reorder",
            json={
                "module_type": "textbook",
                "folder_orders": [{"id": fld["id"], "sort_order": 0}],
                "item_orders": [{"id": ws["id"], "folder_id": fld["id"], "sort_order": 0}],
            },
        )

        # ensure_data_root_layout creates the folders root
        assert (db.get_data_root() / "folders").is_dir()

        # Tree initially reports no folder Agents.md
        tree0 = client.get("/api/agent/tree?include_archived=false").json()
        tb0 = next(m for m in tree0 if m["module_type"] == "textbook")
        assert tb0["folders"][0]["id"] == fld["id"]
        assert tb0["folders"][0]["has_agents_md"] is False

        expected_path = db.get_data_root() / "folders" / "textbook" / fld["id"] / "Agents.md"

        # Missing folder Agents.md -> GET reports exists false
        g0_res = client.get(
            f"/api/agent/folder-agents-md?module_type=textbook&folder_id={fld['id']}"
        )
        assert g0_res.status_code == 200
        g0 = g0_res.json()
        assert g0["module_type"] == "textbook"
        assert g0["folder_id"] == fld["id"]
        assert g0["exists"] is False
        assert g0["content"] == ""
        assert Path(g0["path"]).resolve() == expected_path.resolve()
        assert not expected_path.exists()

        # PUT creates the folder Agents.md
        rule = "Always answer in English. Cite page numbers."
        p1_res = client.put(
            "/api/agent/folder-agents-md",
            json={"module_type": "textbook", "folder_id": fld["id"], "content": rule},
        )
        assert p1_res.status_code == 200
        p1 = p1_res.json()
        assert p1["module_type"] == "textbook"
        assert p1["folder_id"] == fld["id"]
        assert p1["exists"] is True
        assert p1["content"] == rule
        assert Path(p1["path"]).resolve() == expected_path.resolve()
        assert expected_path.is_file()
        assert expected_path.read_text(encoding="utf-8") == rule

        # GET reads the persisted content back
        g1_res = client.get(
            f"/api/agent/folder-agents-md?module_type=textbook&folder_id={fld['id']}"
        )
        assert g1_res.status_code == 200
        g1 = g1_res.json()
        assert g1["exists"] is True
        assert g1["content"] == rule

        # Tree now reports folder has_agents_md true; workspace file stays separate
        tree1 = client.get("/api/agent/tree?include_archived=false").json()
        tb1 = next(m for m in tree1 if m["module_type"] == "textbook")
        assert tb1["folders"][0]["has_agents_md"] is True
        assert tb1["folders"][0]["workspaces"][0]["has_agents_md"] is False

        # 404 when module_type mismatches or folder does not exist
        assert (
            client.get(
                f"/api/agent/folder-agents-md?module_type=syllabus&folder_id={fld['id']}"
            ).status_code
            == 404
        )
        assert (
            client.get(
                "/api/agent/folder-agents-md?module_type=textbook&folder_id=fld-missing"
            ).status_code
            == 404
        )
        assert (
            client.put(
                "/api/agent/folder-agents-md",
                json={
                    "module_type": "syllabus",
                    "folder_id": fld["id"],
                    "content": "Mismatched write must be rejected.",
                },
            ).status_code
            == 404
        )
        assert (
            client.put(
                "/api/agent/folder-agents-md",
                json={"module_type": "textbook", "folder_id": "fld-missing", "content": "x"},
            ).status_code
            == 404
        )
        assert expected_path.read_text(encoding="utf-8") == rule

        # DELETE folder removes its Agents.md directory
        del_res = client.delete(f"/api/folders/{fld['id']}")
        assert del_res.status_code == 200
        assert del_res.json() == {"deleted": True}
        assert not expected_path.exists()
        assert not expected_path.parent.exists()
        assert (db.get_data_root() / "folders").is_dir()

        # Cleanup of a missing folder's Agents.md is harmless; deleting a missing folder stays 404
        delete_folder_agents_md(db.get_data_root(), "textbook", fld["id"])
        assert client.delete(f"/api/folders/{fld['id']}").status_code == 404
    finally:
        reset_db_singleton(None)


def test_folder_agents_md_injection_order_and_ungrouped() -> None:
    tmp = _fresh_dir("folder_agents_prompt")
    try:
        client, db = _make_client(tmp)
        ws = client.post(
            "/api/modules/textbook/workspaces",
            json={"title": "Physics", "subject": "Phys"},
        ).json()
        ws2 = client.post(
            "/api/modules/textbook/workspaces",
            json={"title": "Math", "subject": "Math"},
        ).json()
        fld = client.post(
            "/api/folders", json={"module_type": "textbook", "name": "Grouped"}
        ).json()
        other_fld = client.post(
            "/api/folders", json={"module_type": "textbook", "name": "Other"}
        ).json()
        client.post(
            "/api/folders/reorder",
            json={
                "module_type": "textbook",
                "folder_orders": [
                    {"id": fld["id"], "sort_order": 0},
                    {"id": other_fld["id"], "sort_order": 1},
                ],
                "item_orders": [{"id": ws["id"], "folder_id": fld["id"], "sort_order": 0}],
            },
        )
        client.put(
            "/api/agent/folder-agents-md",
            json={"module_type": "textbook", "folder_id": fld["id"], "content": "FOLDER_RULE_ALPHA"},
        )
        client.put(
            "/api/agent/folder-agents-md",
            json={
                "module_type": "textbook",
                "folder_id": other_fld["id"],
                "content": "FOLDER_RULE_OTHER",
            },
        )
        ws_root = Path(ws["workspace_path"])
        (ws_root / "Agents.md").write_text("WORKSPACE_RULE_BETA", encoding="utf-8")

        # Grouped workspace inherits only its own folder's instructions
        has_folder, folder_content = read_folder_agents_md_for_workspace(db, "textbook", ws["id"])
        assert has_folder is True
        assert "FOLDER_RULE_ALPHA" in folder_content
        assert "FOLDER_RULE_OTHER" not in folder_content

        msgs = build_llm_messages(
            [],
            ws_root=ws_root,
            module_type="textbook",
            workspace_id=ws["id"],
            preset_goal_id="tb-summary-md",
            folder_agents_content=folder_content,
        )
        system = msgs[0]["content"]
        assert "FOLDER_RULE_ALPHA" in system
        assert "WORKSPACE_RULE_BETA" in system
        assert "## Folder Agents.md Instructions" in system
        assert "## Workspace Agents.md Instructions" in system
        assert system.index("Use the provided workspace tools") < system.index(
            "## Folder Agents.md Instructions"
        )
        assert system.index("## Folder Agents.md Instructions") < system.index(
            "## Workspace Agents.md Instructions"
        )
        assert system.index("## Workspace Agents.md Instructions") < system.index(
            "## Preset Goal Directive"
        )

        # Ungrouped workspace gets no folder instructions (even if other folders define them)
        has_ungrouped, ungrouped_content = read_folder_agents_md_for_workspace(
            db, "textbook", ws2["id"]
        )
        assert has_ungrouped is False
        assert ungrouped_content == ""
        msgs_ungrouped = build_llm_messages(
            [],
            ws_root=Path(ws2["workspace_path"]),
            module_type="textbook",
            workspace_id=ws2["id"],
            folder_agents_content=ungrouped_content,
        )
        ung_system = msgs_ungrouped[0]["content"]
        assert "## Folder Agents.md Instructions" not in ung_system
        assert "FOLDER_RULE_OTHER" not in ung_system

        # Unknown workspace resolves to no folder instructions
        assert read_folder_agents_md_for_workspace(db, "textbook", "ws-missing") == (False, "")
    finally:
        reset_db_singleton(None)


def test_harness_turn_reads_latest_folder_agents_md_each_step() -> None:
    import asyncio

    tmp = _fresh_dir("folder_agents_harness")
    try:
        client, db = _make_client(tmp)
        ws = client.post(
            "/api/modules/textbook/workspaces",
            json={"title": "Biology", "subject": "Bio"},
        ).json()
        fld = client.post(
            "/api/folders", json={"module_type": "textbook", "name": "Lab"}
        ).json()
        client.post(
            "/api/folders/reorder",
            json={
                "module_type": "textbook",
                "folder_orders": [{"id": fld["id"], "sort_order": 0}],
                "item_orders": [{"id": ws["id"], "folder_id": fld["id"], "sort_order": 0}],
            },
        )
        folder_file = get_folder_agents_md_path(db.get_data_root(), "textbook", fld["id"])
        folder_file.parent.mkdir(parents=True, exist_ok=True)
        folder_file.write_text("STEP_ONE_FOLDER_RULE", encoding="utf-8")

        prof = db.create_llm_profile(
            {
                "name": "Mock",
                "base_url": "https://example.com/v1",
                "api_key": "sk-mock123456",
                "model": "mock-model",
            }
        )
        ses = db.create_chat_session(
            "textbook", ws["id"], title="Folder Injection", model_profile_id=prof["id"]
        )
        captured_messages: list[list[dict]] = []

        async def fake_create(**kwargs):
            captured_messages.append(kwargs["messages"])
            if len(captured_messages) == 1:
                # Change instructions before step 2 so the harness must re-read them.
                folder_file.write_text("STEP_TWO_FOLDER_RULE", encoding="utf-8")

                async def _tool_gen():
                    yield SimpleNamespace(
                        choices=[
                            SimpleNamespace(
                                delta=SimpleNamespace(
                                    reasoning_content="",
                                    content="",
                                    tool_calls=[
                                        SimpleNamespace(
                                            index=0,
                                            id="tc-1",
                                            function=SimpleNamespace(
                                                name="list_files", arguments='{"path": "."}'
                                            ),
                                        )
                                    ],
                                )
                            )
                        ]
                    )

                return _tool_gen()

            async def _final_gen():
                yield SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            delta=SimpleNamespace(
                                reasoning_content="",
                                content="Done",
                                tool_calls=None,
                            )
                        )
                    ]
                )

            return _final_gen()

        async def _run():
            events = []
            with patch("backend.core.agent_harness.AsyncOpenAI") as mock_oai:
                mock_oai.return_value.chat.completions.create = fake_create
                async for ev in run_agent_turn_stream(
                    db=db,
                    session_id=ses["id"],
                    user_message="Check the workspace",
                    model_profile_id=prof["id"],
                    command_policy="disabled",
                ):
                    events.append(ev)
            return events

        events = asyncio.run(_run())
        assert any(e["type"] == "done" for e in events)
        assert len(captured_messages) == 2
        first_system = captured_messages[0][0]["content"]
        second_system = captured_messages[1][0]["content"]
        assert "## Folder Agents.md Instructions" in first_system
        assert "STEP_ONE_FOLDER_RULE" in first_system
        assert "STEP_TWO_FOLDER_RULE" in second_system
        assert "STEP_ONE_FOLDER_RULE" not in second_system
    finally:
        reset_db_singleton(None)


def test_data_migration_preserves_folder_agents_md() -> None:
    tmp = _fresh_dir("folder_agents_migration")
    try:
        client, db = _make_client(tmp)
        ws = client.post(
            "/api/modules/textbook/workspaces",
            json={"title": "Geography", "subject": "Geo"},
        ).json()
        fld = client.post(
            "/api/folders", json={"module_type": "textbook", "name": "Fieldwork"}
        ).json()
        client.post(
            "/api/folders/reorder",
            json={
                "module_type": "textbook",
                "folder_orders": [{"id": fld["id"], "sort_order": 0}],
                "item_orders": [{"id": ws["id"], "folder_id": fld["id"], "sort_order": 0}],
            },
        )
        rule = "FIELDWORK_RULE"
        put_res = client.put(
            "/api/agent/folder-agents-md",
            json={"module_type": "textbook", "folder_id": fld["id"], "content": rule},
        )
        assert put_res.status_code == 200
        old_data_root = db.get_data_root()
        old_file = old_data_root / "folders" / "textbook" / fld["id"] / "Agents.md"
        assert old_file.is_file()

        new_root = tmp / "migrated_data"
        migrate_res = client.post(
            "/api/global/storage/migrate-data-root",
            json={"target_path": str(new_root)},
        )
        assert migrate_res.status_code == 200
        body = migrate_res.json()
        assert body["migrated"] is True
        assert Path(body["new_path"]) == new_root.resolve()
        new_file = new_root.resolve() / "folders" / "textbook" / fld["id"] / "Agents.md"
        assert new_file.is_file()
        assert new_file.read_text(encoding="utf-8") == rule
        assert not (old_data_root / "folders").exists()

        # Migrated workspace still inherits folder instructions from the new data root
        has_folder, folder_content = read_folder_agents_md_for_workspace(db, "textbook", ws["id"])
        assert has_folder is True
        assert folder_content == rule
    finally:
        reset_db_singleton(None)


def test_think_tag_stream_parser_cross_chunk_and_unclosed() -> None:
    from backend.core.llm_client import ThinkTagStreamParser

    # 1. Cross-chunk <think> and </think> at start of stream
    p1 = ThinkTagStreamParser()
    events1 = []
    for chunk in ("<thi", "nk>step 1 ", "step 2</th", "ink>Final ", "answer"):
        events1.extend(p1.feed(chunk))
    events1.extend(p1.flush())
    reasoning1 = "".join(t for k, t in events1 if k == "reasoning")
    content1 = "".join(t for k, t in events1 if k == "content")
    assert reasoning1 == "step 1 step 2"
    assert content1 == "Final answer"

    # 2. Mid-content unclosed <think> must NOT swallow subsequent prose
    p2 = ThinkTagStreamParser()
    events2 = []
    for chunk in ("Here is ", "<thi", "nk> tag in prose ", "with more text"):
        events2.extend(p2.feed(chunk))
    events2.extend(p2.flush())
    reasoning2 = "".join(t for k, t in events2 if k == "reasoning")
    content2 = "".join(t for k, t in events2 if k == "content")
    assert reasoning2 == ""
    assert content2 == "Here is <think> tag in prose with more text"

    # 3. Mid-content paired <think>...</think> routes inner text to reasoning
    p3 = ThinkTagStreamParser()
    events3 = []
    for chunk in ("Part 1. <thi", "nk>inner ", "thought</th", "ink> Part 2."):
        events3.extend(p3.feed(chunk))
    events3.extend(p3.flush())
    reasoning3 = "".join(t for k, t in events3 if k == "reasoning")
    content3 = "".join(t for k, t in events3 if k == "content")
    assert reasoning3 == "inner thought"
    assert content3 == "Part 1.  Part 2."

    # 4. Trailing '<' at EOF is flushed as content
    p4 = ThinkTagStreamParser()
    events4 = p4.feed("x <") + p4.flush()
    assert "".join(t for k, t in events4 if k == "content") == "x <"


def test_agent_harness_finish_reason_length_and_truncated_tool_call() -> None:
    import asyncio

    tmp = _fresh_dir("harness_length_truncation")
    try:
        client, db = _make_client(tmp)
        ws = client.post(
            "/api/modules/textbook/workspaces",
            json={"title": "Chemistry", "subject": "Chem"},
        ).json()
        prof = db.create_llm_profile(
            {
                "name": "Mock",
                "base_url": "https://example.com/v1",
                "api_key": "sk-mock123456",
                "model": "mock-model",
            }
        )

        # Case A: Text output truncated with finish_reason="length"
        ses_a = db.create_chat_session("textbook", ws["id"], title="Truncated Text", model_profile_id=prof["id"])

        async def fake_create_text_trunc(**_kwargs):
            async def _gen():
                yield SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            delta=SimpleNamespace(content="Partial answer...", reasoning_content="", tool_calls=None),
                            finish_reason=None,
                        )
                    ]
                )
                yield SimpleNamespace(
                    choices=[SimpleNamespace(delta=None, finish_reason="length")]
                )

            return _gen()

        async def _run_a():
            events = []
            with patch("backend.core.agent_harness.AsyncOpenAI") as mock_oai:
                mock_oai.return_value.chat.completions.create = fake_create_text_trunc
                async for ev in run_agent_turn_stream(
                    db=db,
                    session_id=ses_a["id"],
                    user_message="Explain everything",
                    model_profile_id=prof["id"],
                    command_policy="disabled",
                ):
                    events.append(ev)
            return events

        events_a = asyncio.run(_run_a())
        done_a = next(e for e in events_a if e["type"] == "done")
        assert done_a["finish_reason"] == "length"
        msgs_a = db.list_chat_messages(ses_a["id"])
        asst_a = [m for m in msgs_a if m["role"] == "assistant"][-1]
        assert "Partial answer..." in asst_a["content"]
        assert "finish_reason=length" in asst_a["content"]

        # Case B: Tool call JSON truncated with finish_reason="length" -> clear tool error -> recovery
        ses_b = db.create_chat_session("textbook", ws["id"], title="Truncated Tool", model_profile_id=prof["id"])
        call_count = 0

        async def fake_create_tool_trunc(**_kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                async def _gen_trunc():
                    yield SimpleNamespace(
                        choices=[
                            SimpleNamespace(
                                delta=SimpleNamespace(
                                    content="",
                                    reasoning_content="",
                                    tool_calls=[
                                        SimpleNamespace(
                                            index=0,
                                            id="tc-trunc-1",
                                            function=SimpleNamespace(
                                                name="write_file",
                                                arguments='{"path": "a.md", "content": "cut off',
                                            ),
                                        )
                                    ],
                                ),
                                finish_reason="length",
                            )
                        ]
                    )

                return _gen_trunc()

            async def _gen_recover():
                yield SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            delta=SimpleNamespace(
                                content="Recovered after truncation.",
                                reasoning_content="",
                                tool_calls=None,
                            ),
                            finish_reason="stop",
                        )
                    ]
                )

            return _gen_recover()

        async def _run_b():
            events = []
            with patch("backend.core.agent_harness.AsyncOpenAI") as mock_oai:
                mock_oai.return_value.chat.completions.create = fake_create_tool_trunc
                async for ev in run_agent_turn_stream(
                    db=db,
                    session_id=ses_b["id"],
                    user_message="Write big file",
                    model_profile_id=prof["id"],
                    command_policy="disabled",
                ):
                    events.append(ev)
            return events

        events_b = asyncio.run(_run_b())
        tool_results = [e for e in events_b if e["type"] == "tool_result"]
        assert len(tool_results) == 1
        assert tool_results[0]["tool_call"]["status"] == "error"
        assert "finish_reason='length'" in tool_results[0]["tool_call"]["output"]
        assert call_count == 2
    finally:
        reset_db_singleton(None)


def test_agent_harness_max_steps_limit_notice() -> None:
    import asyncio

    tmp = _fresh_dir("harness_max_steps")
    try:
        client, db = _make_client(tmp)
        ws = client.post(
            "/api/modules/textbook/workspaces",
            json={"title": "Physics", "subject": "Phys"},
        ).json()
        prof = db.create_llm_profile(
            {
                "name": "Mock",
                "base_url": "https://example.com/v1",
                "api_key": "sk-mock123456",
                "model": "mock-model",
            }
        )
        ses = db.create_chat_session("textbook", ws["id"], title="Step Limit", model_profile_id=prof["id"])

        async def fake_loop_tool(**_kwargs):
            async def _gen():
                yield SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            delta=SimpleNamespace(
                                content="",
                                reasoning_content="",
                                tool_calls=[
                                    SimpleNamespace(
                                        index=0,
                                        id="tc-loop",
                                        function=SimpleNamespace(name="list_files", arguments='{"path": "."}'),
                                    )
                                ],
                            ),
                            finish_reason="tool_calls",
                        )
                    ]
                )

            return _gen()

        async def _run():
            events = []
            with patch("backend.core.agent_harness.MAX_AGENT_STEPS", 2), patch(
                "backend.core.agent_harness.AsyncOpenAI"
            ) as mock_oai:
                mock_oai.return_value.chat.completions.create = fake_loop_tool
                async for ev in run_agent_turn_stream(
                    db=db,
                    session_id=ses["id"],
                    user_message="Keep looping",
                    model_profile_id=prof["id"],
                    command_policy="disabled",
                ):
                    events.append(ev)
            return events

        events = asyncio.run(_run())
        done_ev = next(e for e in events if e["type"] == "done")
        assert done_ev["step_limit_reached"] is True
        msgs = db.list_chat_messages(ses["id"])
        last_msg = msgs[-1]
        assert last_msg["role"] == "assistant"
        assert "最大执行步数上限" in last_msg["content"]
    finally:
        reset_db_singleton(None)


def test_agent_harness_quiz_workspace_source_path_end_to_end() -> None:
    import asyncio
    import json as _json

    tmp = _fresh_dir("harness_quiz_ws_asset")
    try:
        client, db = _make_client(tmp)
        deck = client.post(
            "/api/modules/quiz/decks",
            json={"title": "Organic Chem", "question_type": "text_recall"},
        ).json()
        prof = db.create_llm_profile(
            {
                "name": "Mock",
                "base_url": "https://example.com/v1",
                "api_key": "sk-mock123456",
                "model": "mock-model",
            }
        )
        ses = db.create_chat_session("quiz", deck["id"], title="Quiz Asset Push", model_profile_id=prof["id"])

        svg_markup = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><circle cx="50" cy="50" r="40"/></svg>'
        step = 0

        async def fake_create(**_kwargs):
            nonlocal step
            step += 1
            if step == 1:
                async def _gen1():
                    yield SimpleNamespace(
                        choices=[
                            SimpleNamespace(
                                delta=SimpleNamespace(
                                    content="",
                                    reasoning_content="",
                                    tool_calls=[
                                        SimpleNamespace(
                                            index=0,
                                            id="tc-write-svg",
                                            function=SimpleNamespace(
                                                name="write_file",
                                                arguments=_json.dumps(
                                                    {"path": "draft_assets/benzene.svg", "content": svg_markup}
                                                ),
                                            ),
                                        )
                                    ],
                                ),
                                finish_reason="tool_calls",
                            )
                        ]
                    )

                return _gen1()
            if step == 2:
                payload = {
                    "schema_version": 1,
                    "deck": {
                        "title": "Organic Chem Structures",
                        "slug": "organic-chem-structures",
                        "question_type": "text_recall",
                    },
                    "items": [
                        {
                            "prompt": "Identify this aromatic ring",
                            "answer_canonical": "Benzene",
                            "asset_ref": "assets/benzene.svg",
                        }
                    ],
                    "assets": [
                        {
                            "ref": "assets/benzene.svg",
                            "workspace_source_path": "draft_assets/benzene.svg",
                        }
                    ],
                }

                async def _gen2():
                    yield SimpleNamespace(
                        choices=[
                            SimpleNamespace(
                                delta=SimpleNamespace(
                                    content="",
                                    reasoning_content="",
                                    tool_calls=[
                                        SimpleNamespace(
                                            index=0,
                                            id="tc-upsert-deck",
                                            function=SimpleNamespace(
                                                name="quiz_upsert_deck",
                                                arguments=_json.dumps(
                                                    {
                                                        "payload": payload,
                                                        "mode": "commit",
                                                        "conflict_policy": "create_new",
                                                    }
                                                ),
                                            ),
                                        )
                                    ],
                                ),
                                finish_reason="tool_calls",
                            )
                        ]
                    )

                return _gen2()

            async def _gen3():
                yield SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            delta=SimpleNamespace(content="Deck created with SVG!", reasoning_content="", tool_calls=None),
                            finish_reason="stop",
                        )
                    ]
                )

            return _gen3()

        async def _run():
            events = []
            with patch("backend.core.agent_harness.AsyncOpenAI") as mock_oai:
                mock_oai.return_value.chat.completions.create = fake_create
                async for ev in run_agent_turn_stream(
                    db=db,
                    session_id=ses["id"],
                    user_message="Create a benzene structure deck",
                    model_profile_id=prof["id"],
                    command_policy="disabled",
                ):
                    events.append(ev)
            return events

        events = asyncio.run(_run())
        tool_results = [e for e in events if e["type"] == "tool_result"]
        assert len(tool_results) == 2
        assert tool_results[1]["tool_call"]["status"] == "done"
        upsert_out = _json.loads(tool_results[1]["tool_call"]["output"])
        assert upsert_out["status"] == "committed"
        new_deck_dir = db.get_data_root() / "workspaces" / "quiz" / upsert_out["slug"]
        written_svg = new_deck_dir / "assets" / "benzene.svg"
        assert written_svg.is_file()
        assert written_svg.read_text(encoding="utf-8") == svg_markup
    finally:
        reset_db_singleton(None)
