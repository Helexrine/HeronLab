"""Card names in texts: links, suggested connections and the search of texts."""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.core.db import HeronDB, reset_db_singleton
from backend.main import create_app
from backend.modules.knowledge import store
from backend.modules.knowledge.mentions import Names, link_cards, mentions, readable


@pytest.fixture
def env(tmp_path: Path):
    db = HeronDB(db_path=tmp_path / "heron.db")
    db.set_global_setting("data_root", str(tmp_path / "data"))
    reset_db_singleton(db)
    yield TestClient(create_app(), base_url="http://127.0.0.1"), db
    reset_db_singleton(None)


def _card(db: HeronDB, title: str, body: str = "", aliases: tuple[str, ...] = ()) -> str:
    card_id = store.create_card(db, title)
    if aliases:
        store.rename_card(db, card_id, title, aliases)
    if body:
        store.save_card_body(db, card_id, body)
    return card_id


NAMES = Names(
    [("Ammonia", "nh3"), ("NH₃", "nh3"), ("Nitric oxide", "no"), ("NO", "no"), ("oxide", "ox"),
     ("Co", "co"), ("Azide", "az"), ("氨", "an"), ("氨基酸", "aa")]
)


def test_names_are_found_whole_longest_first_and_formulas_keep_their_case() -> None:
    text = "Ammonia gives nitric oxide, $\\mathrm{NH_3}$ and NH3; CO is no Co. Azides, not NH3OH. 氨基酸与氨。"
    assert mentions(text, NAMES, "") == {"nh3": 3, "no": 1, "co": 1, "az": 1, "aa": 1, "an": 1}
    assert mentions("Ammonia", NAMES, "nh3") == {}


def test_links_leave_formulas_code_links_and_citations_whole() -> None:
    text = (
        "Ammonia [G p. 1](#src/book/1/a) and `Ammonia` and $\\mathrm{NH_3}$, "
        "but $2NH_3 + O_2$ and [oxide](http://x) stay. Wow!oxide"
    )
    assert link_cards(text, NAMES, "") == (
        "[Ammonia](#card/nh3) [G p. 1](#src/book/1/a) and `Ammonia` and [$\\mathrm{NH_3}$](#card/nh3), "
        "but $2NH_3 + O_2$ and [oxide](http://x) stay. Wow\\![oxide](#card/ox)"
    )
    assert readable(text).startswith("Ammonia and Ammonia and NH3, but 2NH3 + O2 and oxide stay.")


def test_texts_that_name_each_other_are_suggested_connected_and_undone(env) -> None:
    client, db = env
    hydrazine = _card(db, "Hydrazine", "A weaker base than ammonia. Ammonia oxidation gives it.")
    ammonia = _card(db, "Ammonia", "Used to make hydrazine.", ("NH₃",))
    water = _card(db, "Water", "Dissolves NH3.")

    found = client.get("/api/knowledge/links").json()
    assert found == [
        {"from_id": hydrazine, "to_id": ammonia, "count": 2, "mutual": True},
        {"from_id": water, "to_id": ammonia, "count": 1, "mutual": False},
    ]
    linked = client.get(f"/api/knowledge/cards/{hydrazine}/linked").json()
    assert f"[ammonia](#card/{ammonia})" in linked["linked"] and "#card" not in linked["body"]

    pairs = [{"from_id": f["from_id"], "to_id": f["to_id"]} for f in found]
    done = client.post("/api/knowledge/links/connect", json={"pairs": pairs, "branch_title": "相关"}).json()
    by_id = {c["id"]: c for c in done["cards"]}
    assert [(b["title"], b["kind"], b["card_ids"]) for b in by_id[hydrazine]["branches"]] == [
        ("相关", "related", [ammonia])
    ]
    assert client.get("/api/knowledge/links").json() == []

    undone = client.post("/api/knowledge/links/disconnect", json={"added": done["added"]}).json()
    assert not any(c["branches"] for c in undone["cards"])
    assert client.get("/api/knowledge/links").json() == found


def test_an_existing_related_branch_is_used_and_survives_undo(env) -> None:
    client, db = env
    a, b, c = _card(db, "Alpha"), _card(db, "Beta"), _card(db, "Gamma")
    store.place_card(db, a, card_id=b, branch_title="联系", kind="related")
    store.place_card(db, c, card_id=b, branch_title="相关", kind="child")
    added = store.connect_cards(db, [(a, c), (a, b), (c, a)], "相关")
    assert [x["new_branch"] for x in added] == [False]
    store.disconnect_cards(db, added)
    cards = {x["id"]: x for x in store.get_graph(db)["cards"]}
    assert cards[a]["branches"][0]["card_ids"] == [b]
    # A new related branch keeps off the name of a branch of the other kind.
    store.connect_cards(db, [(c, a)], "相关")
    cards = {x["id"]: x for x in store.get_graph(db)["cards"]}
    assert [x["title"] for x in cards[c]["branches"]] == ["相关", "相关 2"]


def test_dismissed_pairs_stay_away_and_follow_a_merge(env) -> None:
    client, db = env
    a = _card(db, "Alpha", "Like Beta.")
    b = _card(db, "Beta")
    pair = {"pairs": [{"from_id": a, "to_id": b}]}
    assert client.post("/api/knowledge/links/dismiss", json=pair).json() == []
    assert client.get("/api/knowledge/links").json() == []
    other = _card(db, "Bravo")
    client.post(f"/api/knowledge/cards/{b}/merge", json={"into": other})
    assert client.get("/api/knowledge/links").json() == []
    restored = client.post("/api/knowledge/links/restore", json={"pairs": [{"from_id": a, "to_id": other}]})
    assert [(f["from_id"], f["to_id"]) for f in restored.json()] == [(a, other)]


def test_search_finds_words_of_the_text_however_formulas_are_written(env) -> None:
    client, db = env
    hydrazine = _card(db, "Hydrazine", "**Gelatine** is added to suppress the loss of $\\mathrm{NH_3}$ [G p. 3](#src/b/3).")
    _card(db, "Gelatine")

    def search(q: str):
        return client.get("/api/knowledge/search", params={"q": q}).json()

    [hit] = search("gelatine")
    assert (hit["card_id"], hit["match"], hit["before"]) == (hydrazine, "Gelatine", "")
    for query in ("NH3", "NH₃", "nh₃"):
        assert search(query)[0]["match"] == "NH3"
    assert search("src") == [] and search("  ") == []
