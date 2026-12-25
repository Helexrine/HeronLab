"""Reviewing which target each piece of material belongs to (ADR-014).

A review run holds the chosen material as numbered items, the homes and repeats a
model proposed for them, and what the user decided. The target module says what a
target is; items are read live from their source (``materials``), and what is
approved goes to ``mapping_store``. Functions that take a ``run`` change it in
place, so call them inside ``RunStore.update``.
"""
from __future__ import annotations

import json
import re
import threading
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

from . import mapping_store, materials, text_check
from .db import HeronDB, utc_now

Run = dict[str, Any]
Home = dict[str, Any]

# Runs saved before materials had a shared interface do not name their source. This is
# the only place where the framework names a module.
_FORMER_SOURCE = {"module": "textbook", "kind": "text_item"}


# ---- runs ----
class RunNotFoundError(LookupError):
    """The run does not exist (any more)."""


class RunStore:
    """Runs in one table with the columns ``id, state_json, created_at, updated_at``."""

    def __init__(self, table: str, id_prefix: str) -> None:
        if not re.fullmatch(r"[a-z_]+", table):
            raise ValueError(f"Not a table name: {table}")
        self._table = table
        self._id_prefix = id_prefix
        self._lock = threading.RLock()

    def create(self, db: HeronDB, state: dict[str, Any]) -> Run:
        run_id, now = f"{self._id_prefix}-{uuid.uuid4().hex[:12]}", utc_now()
        with db.connect() as conn:
            conn.execute(
                f"INSERT INTO {self._table} (id, state_json, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (run_id, json.dumps(state, ensure_ascii=False), now, now),
            )
        return self.get(db, run_id)

    def get(self, db: HeronDB, run_id: str) -> Run:
        with self._lock:
            with db.connect() as conn:
                row = conn.execute(f"SELECT * FROM {self._table} WHERE id = ?", (run_id,)).fetchone()
            if row is None:
                raise RunNotFoundError("Mapping run not found")
            return {**json.loads(row["state_json"]), "id": run_id, "created_at": row["created_at"]}

    def update(self, db: HeronDB, run_id: str, change: Callable[[Run], Any]) -> Run:
        """Read, change and write one run without another change getting in between."""
        with self._lock:
            run = self.get(db, run_id)
            change(run)
            state = {k: v for k, v in run.items() if k not in ("id", "created_at")}
            with db.connect() as conn:
                conn.execute(
                    f"UPDATE {self._table} SET state_json = ?, updated_at = ? WHERE id = ?",
                    (json.dumps(state, ensure_ascii=False), utc_now(), run_id),
                )
        return run

    def list(self, db: HeronDB) -> list[Run]:
        """All runs, the newest first."""
        with db.connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM {self._table} ORDER BY created_at DESC, rowid DESC"
            ).fetchall()
        return [{**json.loads(r["state_json"]), "id": r["id"], "created_at": r["created_at"]} for r in rows]

    def delete(self, db: HeronDB, run_id: str) -> None:
        """Forget the working state; approved mappings stay."""
        with db.connect() as conn:
            conn.execute(f"DELETE FROM {self._table} WHERE id = ?", (run_id,))


# ---- material ----
def _source_of(ref: dict[str, Any]) -> tuple[str, str]:
    return ref.get("module") or _FORMER_SOURCE["module"], ref.get("kind") or _FORMER_SOURCE["kind"]


def choose_units(db: HeronDB, units: list[dict[str, str]]) -> dict[str, list[dict[str, Any]]]:
    """The ``sections`` and numbered ``items`` a run starts with.

    A chosen unit is ``{"module", "kind", "workspace_id", "key"}``; ``workspace_id``
    is the container. Every unit must have been prepared.
    """
    sections: list[dict[str, Any]] = []
    items: list[dict[str, Any]] = []
    listed: dict[tuple[str, str, str], tuple[str, dict[str, materials.Unit]]] = {}
    for ref in units:
        module, kind = _source_of(ref)
        source, container_id = materials.require_source(module, kind), ref["workspace_id"]
        place = (module, kind, container_id)
        if place not in listed:
            container = next((c for c in source.list_containers(db) if c.id == container_id), None)
            if container is None:
                raise LookupError("所选的材料已不存在。")
            rows = materials.walk(source.list_units(db, container_id))
            listed[place] = container.title, {u.key: u for u in rows if u.key}
        book, known = listed[place]
        unit = known.get(ref["key"])
        found = source.load_items(db, container_id, [ref["key"]])
        if unit is None or not found:
            raise ValueError("Extract every chosen section first.")
        origin = {"module": module, "kind": kind, "workspace_id": container_id, "key": unit.key}
        sections.append(
            {
                **origin,
                "book": book,
                "code": unit.code,
                "title": unit.title or unit.label,
                "page_start": unit.page,
                "page_end": unit.page_end or unit.page,
                "count": len(found),
            }
        )
        items += [{**origin, "item_id": item.id} for item in found]
    if not items:
        raise ValueError("Choose at least one section.")
    return {"sections": sections, "items": [{"n": n, **item} for n, item in enumerate(items, start=1)]}


def _titles(run: Run) -> dict[str, str]:
    return {s["workspace_id"]: s["book"] for s in [*run.get("others", []), *run["sections"]]}


def _short_names(run: Run) -> dict[str, str]:
    """``H`` for Housecroft in citations, the full title where initials collide."""
    titles = _titles(run)
    initials = [t.strip()[:1].upper() for t in titles.values()]
    return {
        ws: t.strip()[:1].upper() if initials.count(t.strip()[:1].upper()) == 1 else t
        for ws, t in titles.items()
    }


def is_blocked(doubts: list[dict[str, Any]]) -> bool:
    """Whether an unsure reading still waits for the user; such an item cannot be approved."""
    return text_check.pending([d for d in doubts if not d.get("history")])["unsure"] > 0


def resolve_items(db: HeronDB, run: Run, numbers: set[int] | None = None) -> dict[int, dict[str, Any]]:
    """The run's items as they read now, by number; those that are gone are left out.

    ``run["others"]``, if the target module keeps it, refers to items from outside the run that
    its own ones are compared with. They have numbers and a ``book``, but no home.
    """
    titles = _titles(run)
    short = _short_names(run)
    units: dict[tuple[str, str, str], dict[str, None]] = {}
    refs = [ref for ref in [*run["items"], *run.get("others", [])] if numbers is None or ref["n"] in numbers]
    for ref in refs:
        if ref.get("gone"):
            continue
        units.setdefault((*_source_of(ref), ref["workspace_id"]), {})[ref["key"]] = None
    loaded: dict[tuple[str, str, str], dict[str, materials.MaterialItem]] = {}
    for (module, kind, container_id), keys in units.items():
        source = materials.get_source(module, kind)
        try:
            found = source.load_items(db, container_id, list(keys)) if source else []
        except LookupError:
            found = []
        loaded[module, kind, container_id] = {item.id: item for item in found}
    result: dict[int, dict[str, Any]] = {}
    for ref in refs:
        module, kind = _source_of(ref)
        # A reference may carry what is still known of material that is gone.
        if gone := ref.get("gone"):
            result[ref["n"]] = {
                **gone, "n": ref["n"], "id": ref["item_id"], "gone": True, "flagged": False,
                "blocked": False, "doubts": [], "source": {"module": module, "kind": kind},
                "workspace_id": ref["workspace_id"], "key": ref["key"],
                "book": titles[ref["workspace_id"]], "short": short[ref["workspace_id"]],
            }
            continue
        item = loaded[module, kind, ref["workspace_id"]].get(ref["item_id"])
        if item is None:
            continue
        result[ref["n"]] = {
            "n": ref["n"],
            "id": item.id,
            "kind": item.item_kind,
            "text": item.text,
            "page": item.page,
            "flagged": any(not d.get("decision") for d in item.doubts),
            "blocked": is_blocked(item.doubts),
            "doubts": item.doubts,
            "source": {"module": module, "kind": kind},
            "workspace_id": ref["workspace_id"],
            "key": ref["key"],
            "book": titles[ref["workspace_id"]],
            "short": short[ref["workspace_id"]],
            "version": item.version,
            "chapter_no": item.chapter_no,
            "evidence": item.evidence,
        }
    return result


# ---- what needs no approval ----
def _is_sure(row: dict[str, Any]) -> bool:
    """Whether a proposed mapping may be confirmed without the user, as far as the mapping itself says.

    A match with a whole chapter is too rough, and what the user turned down stays with the user.
    """
    evidence = row["evidence"]
    return evidence.get("confident") is True and not evidence.get("no_auto") and row["match_level"] != "coarse"


def passes_rule(row: dict[str, Any], item: materials.MaterialItem | None) -> bool:
    """The whole rule: also the material is there, is still the same, and its text has been settled."""
    return (
        _is_sure(row) and item is not None and item.version == row["source_version"] and not is_blocked(item.doubts)
    )


def _by_rule(
    db: HeronDB, run: Run, targets: "ReviewTargets", homes: dict[str, Home], items: dict[int, dict[str, Any]]
) -> dict[int, list[str]]:
    """The targets the rule would confirm for the items of a review that wait."""
    found: dict[int, list[str]] = {}
    turned_down: set[tuple[str, str, str]] | None = None
    ids = targets.ids(run)
    for ref in run["items"]:
        n, home = ref["n"], homes.get(str(ref["n"])) or {}
        item = items.get(n)
        if not item or item.get("gone") or item["blocked"]:
            continue
        if "sure_versions" in home:
            cids = [c for c, version in home["sure_versions"].items() if version == item["version"]]
        else:
            source = materials.get_source(*_source_of(ref))
            if (
                not home.get("confident") or home["approved"] or home["dropped"] or home.get("no_auto")
                or source is None or source.match_level == "coarse"
            ):
                continue
            if turned_down is None:
                turned_down = {
                    (r["source_type"], r["source_id"], r["target_id"])
                    for r in mapping_store.list_by_target(
                        db, target_type=targets.target_type, target_scope_id=targets.scope_id(run)
                    )
                    if r["status"] == "rejected" or r["evidence"].get("no_auto")
                }
            # Such a home is approved as a whole, so one doubtful target is enough to leave it.
            cids = home["cids"]
            if any((source.mapping_source_type, ref["item_id"], ids.get(c)) in turned_down for c in cids):
                continue
        if cids:
            found[n] = cids
    return found


def _repeats_by_rule(run: Run, items: dict[int, dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        d for d in run.get("duplicates") or []
        if d["type"] == "same" and d["confident"] and not d["status"] and not d.get("no_auto")
        and all(n in items and not items[n]["blocked"] for n in d["ns"])
    ]


def outcome(auto: int, waiting: int) -> str:
    """What a mapping job says at its end."""
    return f"自动确认 {auto} 条，待审 {waiting} 条"


def count_by_rule(
    db: HeronDB, run: Run, targets: "ReviewTargets", homes: dict[str, Home], items: dict[int, dict[str, Any]]
) -> int:
    """How much of what waits ``confirm_by_rule`` would confirm."""
    return sum(map(len, _by_rule(db, run, targets, homes, items).values())) + len(_repeats_by_rule(run, items))


def confirm_by_rule(db: HeronDB, run: Run, targets: "ReviewTargets") -> None:
    """Approve what is certain, marked as automatic, so that the user can tell it apart and take it back."""
    homes, items = targets.homes.read(db, run), resolve_items(db, run)
    chosen = _by_rule(db, run, targets, homes, items)
    for n, cids in chosen.items():
        home = homes[str(n)]
        if "approved_cids" in home:
            home["approved_cids"] = [*home["approved_cids"], *cids]
            home["auto_cids"] = [*home["auto_cids"], *cids]
        else:
            home.update(approved=True, auto=True)
    for duplicate in _repeats_by_rule(run, items):
        duplicate.update(status="approved", auto=True)
    if chosen:
        targets.homes.write(db, run, targets, homes, set(chosen))


def confirm_repeats_by_rule(db: HeronDB, run: Run) -> None:
    """Only the repeats: homes that wait are left alone."""
    for duplicate in _repeats_by_rule(run, resolve_items(db, run)):
        duplicate.update(status="approved", auto=True)


def confirm_settled(db: HeronDB, run: Run, targets: "ReviewTargets") -> None:
    """In a review that confirms by itself, confirm what waited only for its text to be settled."""
    homes = targets.homes.read(db, run)
    wanted = run.get("auto_confirm", any(h.get("auto") or h.get("auto_cids") for h in homes.values()))
    if wanted and _by_rule(db, run, targets, homes, resolve_items(db, run)):
        confirm_by_rule(db, run, targets)


# ---- homes ----
class HomeRecord(Protocol):
    """Where the homes of a run's items are kept. Replace it if they are not kept in the run."""

    def read(self, db: HeronDB, run: Run) -> dict[str, Home]:
        """The homes by item number; the caller may change them."""

    def write(self, db: HeronDB, run: Run, targets: "ReviewTargets", homes: dict[str, Home], numbers: set[int]) -> None:
        """Keep the homes; only those of ``numbers`` have changed."""


@dataclass
class ReviewTargets:
    """What the target module tells the review about its targets."""

    target_type: str
    # The targets of this run: the id used in the review -> the id written to the mapping table.
    ids: Callable[[Run], dict[str, str]]
    # Targets that exist once per scope, such as the points of one syllabus.
    scope_id: Callable[[Run], str] = lambda run: ""
    homes: HomeRecord = field(default_factory=lambda: HomesInRun())


class HomesInRun:
    """Homes live in the run; the mapping table only receives what is approved."""

    def read(self, db: HeronDB, run: Run) -> dict[str, Home]:
        return run["assignments"]

    def write(self, db: HeronDB, run: Run, targets: ReviewTargets, homes: dict[str, Home], numbers: set[int]) -> None:
        run["assignments"] = homes
        _sync_mappings(db, run, targets, homes, numbers)


def item_key(ref: dict[str, Any]) -> str:
    """Names one item across runs, for what a run remembers about it."""
    return f"{ref['workspace_id']}/{ref['item_id']}"


class HomesInTable:
    """The rows of the mapping table are the homes, for targets whose suggestions are stored at once.

    A row that is ``suggested`` or ``stale`` waits for review, ``confirmed`` is
    approved and ``rejected`` is kept out. Every target of an item has its own
    state. The run keeps what the table cannot say: ``dropped`` and ``reasons``.
    A reference to material that is gone names its ``source_type``. ``targets`` is
    what a review is given.
    """

    def __init__(self, target_type: str, ids: Callable[[Run], dict[str, str]], scope_id: Callable[[Run], str]) -> None:
        self._targets = ReviewTargets(target_type, ids, scope_id, homes=self)

    @property
    def targets(self) -> "ReviewTargets":
        return self._targets

    def read(self, db: HeronDB, run: Run) -> dict[str, Home]:
        targets = self._targets
        cids = {target: cid for cid, target in targets.ids(run).items()}
        rows = self._rows(db, run)
        dropped, reasons = set(run.get("dropped") or []), run.get("reasons") or {}
        homes: dict[str, Home] = {}
        for ref in run["items"]:
            mine = [r for r in rows.get((self._source_type(ref), ref["item_id"]), []) if r["target_id"] in cids]
            live = sorted(
                (r for r in mine if r["status"] != "rejected"),
                key=lambda r: (r["role"] != "primary", r["target_id"]),
            )
            confident = [cids[r["target_id"]] for r in live if r["evidence"].get("confident") is True]
            approved = [cids[r["target_id"]] for r in live if r["status"] == "confirmed"]
            auto = [cids[r["target_id"]] for r in live if mapping_store.is_auto(r)]
            key = item_key(ref)
            homes[str(ref["n"])] = {
                "cids": [cids[r["target_id"]] for r in live],
                "approved_cids": approved,
                "auto_cids": auto,
                "sure_versions": {
                    cids[r["target_id"]]: r["source_version"] for r in live if r["status"] == "suggested" and _is_sure(r)
                },
                "stale_cids": [cids[r["target_id"]] for r in live if r["status"] == "stale"],
                "rejected_cids": [cids[r["target_id"]] for r in mine if r["status"] == "rejected"],
                "confident_cids": confident,
                "confident": bool(live) and len(confident) == len(live),
                "approved": bool(live) and len(approved) == len(live),
                "dropped": not live and key in dropped,
                "reason": "" if live else reasons.get(key) or ("已移出" if mine else ""),
                "notes": {
                    cids[r["target_id"]]: " — ".join(
                        text for text in (r["evidence"].get("section_label"), r["evidence"].get("note")) if text
                    )
                    for r in live
                },
            }
        return homes

    def write(self, db: HeronDB, run: Run, targets: "ReviewTargets", homes: dict[str, Home], numbers: set[int]) -> None:
        ids, scope = targets.ids(run), targets.scope_id(run)
        rows = self._rows(db, run)
        refs = {ref["n"]: ref for ref in run["items"]}
        items = resolve_items(db, run, numbers)
        dropped, reasons = set(run.get("dropped") or []), dict(run.get("reasons") or {})
        changed: list[dict[str, Any]] = []
        for n in sorted(numbers):
            ref, home, item = refs[n], homes[str(n)], items.get(n)
            present = item if item and not item.get("gone") else None
            source = materials.get_source(*_source_of(ref))
            existing = {r["target_id"]: r for r in rows.get((self._source_type(ref), ref["item_id"]), [])}
            has_primary = any(r["role"] == "primary" and r["status"] != "rejected" for r in existing.values())
            wanted = {ids[c]: c in home["approved_cids"] for c in home["cids"] if c in ids}
            automatic = {ids[c] for c in home["auto_cids"] if c in ids}
            for target_id, approve in wanted.items():
                row = existing.get(target_id)
                if row is None:
                    if present is None or source is None:
                        continue  # material that is gone cannot be mapped anew
                    changed.append(
                        {
                            "source_type": source.mapping_source_type,
                            "source_workspace_id": ref["workspace_id"],
                            "source_id": ref["item_id"],
                            "source_version": present["version"],
                            "source_chapter_no": present["chapter_no"],
                            "target_type": targets.target_type,
                            "target_scope_id": scope,
                            "target_id": target_id,
                            "match_level": source.match_level,
                            "role": "secondary" if has_primary else "primary",
                            "status": "confirmed" if approve else "suggested",
                            "evidence": present["evidence"],
                        }
                    )
                    has_primary = True
                    continue
                status = "confirmed" if approve else row["status"]
                if status == "rejected" or (status == "confirmed" and not approve):
                    status = "suggested"
                by_rule = approve and target_id in automatic
                if status != row["status"] or by_rule != mapping_store.is_auto(row):
                    # Approving what is out of date approves the material as it is now.
                    version = present["version"] if approve and present else row["source_version"]
                    evidence = (
                        {**row["evidence"], "confirmed_by": mapping_store.AUTO} if by_rule
                        else mapping_store.after_decision(row, status)
                    )
                    changed.append({**row, "status": status, "source_version": version, "evidence": evidence})
            changed += [
                {**row, "status": "rejected", "evidence": mapping_store.after_decision(row, "rejected")}
                for target_id, row in existing.items()
                if target_id in ids.values() and target_id not in wanted and row["status"] != "rejected"
            ]
            key = item_key(ref)
            if home["dropped"]:
                dropped.add(key)
            else:
                dropped.discard(key)
            if wanted:
                reasons.pop(key, None)
            elif home.get("reason"):
                reasons[key] = home["reason"]
        mapping_store.upsert_mappings(db, changed, preserve_rejected=False, preserve_confirmed=False)
        run["dropped"], run["reasons"] = sorted(dropped), reasons

    def _rows(self, db: HeronDB, run: Run) -> dict[tuple[str, str], list[dict[str, Any]]]:
        found: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for row in mapping_store.list_by_target(
            db, target_type=self._targets.target_type, target_scope_id=self._targets.scope_id(run)
        ):
            found.setdefault((row["source_type"], row["source_id"]), []).append(row)
        return found

    @staticmethod
    def _source_type(ref: dict[str, Any]) -> str:
        if ref.get("source_type"):
            return ref["source_type"]
        source = materials.get_source(*_source_of(ref))
        return source.mapping_source_type if source else ""


def _claims(row: dict[str, Any]) -> list[str]:
    """The runs that approved a mapping. ``run_ids`` is only there if it was more than one."""
    evidence = row["evidence"]
    return evidence.get("run_ids") or [r for r in [evidence.get("run_id")] if r]


def _claimed_by(runs: list[str]) -> dict[str, Any]:
    return {"run_id": runs[-1], **({"run_ids": runs} if len(runs) > 1 else {})}


def _sync_mappings(
    db: HeronDB, run: Run, targets: ReviewTargets, homes: dict[str, Home], numbers: set[int]
) -> None:
    """Make the mapping table say what this run approved for these items, and leave other runs alone."""
    ids, scope = targets.ids(run), targets.scope_id(run)
    refs = {i["n"]: i for i in run["items"]}
    items = resolve_items(db, run, numbers)
    rows: list[dict[str, Any]] = []
    for n in numbers:
        ref, home = refs[n], homes.get(str(n)) or {}
        source = materials.get_source(*_source_of(ref))
        wanted = (
            [ids[c] for c in home.get("cids", []) if c in ids]
            if home.get("approved") and not home.get("dropped")
            else []
        )
        refused = {ids[c] for c in home.get("refused", []) if c in ids}
        shared: dict[str, list[str]] = {}
        by_user: set[str] = set()
        known: set[str] = set()
        for row in mapping_store.list_by_source(
            db, source_workspace_id=ref["workspace_id"], source_id=ref["item_id"],
            target_type=targets.target_type, target_scope_id=scope,
        ):
            if source and row["source_type"] != source.mapping_source_type:
                continue
            known.add(row["target_id"])
            if row["status"] == "rejected":
                continue
            if row["status"] == "confirmed" and not mapping_store.is_auto(row):
                by_user.add(row["target_id"])
            runs = _claims(row)
            others = [r for r in runs if r != run["id"]]
            if row["target_id"] in wanted:
                shared[row["target_id"]] = others
            elif run["id"] in runs and others:
                # Another run approved it too, so it stays, without this one.
                evidence = {k: v for k, v in row["evidence"].items() if k not in ("run_id", "run_ids")}
                mapping_store.upsert_mappings(
                    db, [{**row, "evidence": {**evidence, **_claimed_by(others)}}],
                    preserve_rejected=False, preserve_confirmed=False,
                )
            elif run["id"] in runs:
                mapping_store.update_status(db, row["id"], "rejected", evidence_patch={"confirmed_by": None})
        item = items.get(n)
        if item is None or source is None:
            continue  # material that is gone cannot be mapped anew
        mapping = {
            "source_type": source.mapping_source_type,
            "source_workspace_id": ref["workspace_id"],
            "source_id": ref["item_id"],
            "source_version": item["version"],
            "source_chapter_no": item["chapter_no"],
            "target_type": targets.target_type,
            "target_scope_id": scope,
            "match_level": source.match_level,
        }
        rows += [
            {
                **mapping,
                "target_id": target_id,
                "role": "primary" if order == 0 else "secondary",
                "status": "confirmed",
                "evidence": {
                    **item["evidence"],
                    # Without its unit, an item could not be read again once this run is forgotten.
                    "unit": ref["key"],
                    **_claimed_by([*shared.get(target_id, []), run["id"]]),
                    **({"confirmed_by": mapping_store.AUTO} if home.get("auto") and target_id not in by_user else {}),
                },
            }
            for order, target_id in enumerate(wanted)
        ]
        # A proposal that was turned down before it was ever approved is remembered for later reviews.
        rows += [
            {**mapping, "target_id": target_id, "status": "rejected", "evidence": item["evidence"]}
            for target_id in sorted(refused - known - set(wanted))
        ]
    mapping_store.upsert_mappings(db, rows, preserve_rejected=False)


def store_proposal(
    db: HeronDB, run: Run, targets: ReviewTargets, answer: dict[str, Any], *, auto_confirm: bool = False
) -> None:
    """The model's homes and repeats. Every item is kept, with a home or without."""
    ids = targets.ids(run)
    numbers = {i["n"] for i in run["items"]}
    homes: dict[str, Home] = {
        str(n): {"cids": [], "confident": False, "approved": False, "reason": "AI 没有处理", "dropped": False}
        for n in numbers
    }
    for raw in answer.get("assignments") or []:
        if not isinstance(raw, dict) or raw.get("item") not in numbers:
            continue
        cids = list(dict.fromkeys(c for c in raw.get("cards") or [] if c in ids))
        if cids:
            homes[str(raw["item"])].update(cids=cids, confident=raw.get("confident") is True, reason="")
    for raw in answer.get("unassigned") or []:
        if isinstance(raw, dict) and raw.get("item") in numbers and not homes[str(raw["item"])]["cids"]:
            homes[str(raw["item"])]["reason"] = str(raw.get("reason") or "").strip()
    duplicates: list[dict[str, Any]] = []
    used: set[int] = set()
    for raw in answer.get("duplicates") or []:
        if not isinstance(raw, dict):
            continue
        ns = sorted({n for n in raw.get("items") or [] if n in numbers and n not in used})
        if len(ns) < 2:
            continue
        used.update(ns)
        duplicates.append(
            {
                "id": f"d{len(duplicates) + 1}",
                "ns": ns,
                "type": "differs" if raw.get("type") == "differs" else "same",
                "confident": raw.get("confident") is True,
                "note": str(raw.get("note") or "").strip(),
                "status": "",
            }
        )
    run["duplicates"], run["assigned"] = duplicates, True
    targets.homes.write(db, run, targets, homes, numbers)
    run["auto_confirm"] = auto_confirm
    if auto_confirm:
        confirm_by_rule(db, run, targets)


def change_homes(
    db: HeronDB, run: Run, targets: ReviewTargets, action: str, numbers: list[int], cids: list[str], cid: str = ""
) -> int:
    """Approve, move, take out, discard or restore items, or let approved ones wait again (``reopen``).

    Returns how many were not approved because their text is unchecked or their
    material is gone. An item given a new home by the user counts as approved,
    unless its text is unchecked. A home with ``approved_cids`` is approved target
    by target, and ``cid`` then says which one.
    """
    ids = targets.ids(run)
    homes = targets.homes.read(db, run)
    chosen = {n for n in numbers if str(n) in homes}
    items = resolve_items(db, run, chosen) if action in ("approve", "set") else {}
    gone = {n for n, item in items.items() if item.get("gone")}
    free = {n for n, item in items.items() if not item["blocked"]} - gone
    skipped = 0
    for n in chosen:
        home = homes[str(n)]
        per_target = "approved_cids" in home
        before = list(home["cids"])
        if action == "approve":
            if per_target:
                waiting = [
                    c for c in home["cids"]
                    if (not cid or c == cid) and (c not in home["approved_cids"] or c in home["auto_cids"])
                ]
            else:
                waiting = [] if home["approved"] and not home.get("auto") else home["cids"]
            if not waiting:
                continue
            if n not in free:
                skipped += 1
            elif per_target:
                home["approved_cids"] = list(dict.fromkeys([*home["approved_cids"], *waiting]))
                home["auto_cids"] = [c for c in home["auto_cids"] if c not in waiting]
                home["dropped"] = False
            else:
                home.update(approved=True, dropped=False)
                home.pop("auto", None)
        elif action == "reopen":
            if per_target:
                home["approved_cids"] = [c for c in home["approved_cids"] if cid and c != cid]
            elif home["approved"]:
                home.update(approved=False, no_auto=True)
                home.pop("auto", None)
        elif action == "remove":
            home["cids"] = [c for c in home["cids"] if c != cid]
            home["approved"] = home["approved"] and bool(home["cids"])
            if not home["cids"]:
                home["reason"] = "已移出"
        elif action == "set":
            if n in gone:
                skipped += 1
                continue
            wanted = [c for c in dict.fromkeys(cids) if c in ids]
            home.update(cids=wanted, approved=bool(wanted) and n in free, dropped=False, confident=True)
            home.pop("auto", None)
            if per_target:
                home["approved_cids"] = [c for c in wanted if n in free or c in home["approved_cids"]]
                home["auto_cids"] = []
        elif action == "drop":
            home.update(cids=[], approved=False, dropped=True)
            home.pop("auto", None)
        elif action == "restore":
            home.update(dropped=False)
            # A target that was taken back is suggested again.
            if cid in home.get("rejected_cids", []):
                home["cids"] = [*home["cids"], cid]
                home["rejected_cids"] = [c for c in home["rejected_cids"] if c != cid]
        else:
            raise ValueError(f"Unknown action: {action}")
        if per_target:
            home["approved_cids"] = [c for c in home["approved_cids"] if c in home["cids"]]
            home["approved"] = bool(home["cids"]) and len(home["approved_cids"]) == len(home["cids"])
        else:
            refused = [
                c for c in dict.fromkeys([*home.pop("refused", []), *before])
                if c not in home["cids"]
            ]
            if refused:
                home["refused"] = refused
    targets.homes.write(db, run, targets, homes, chosen)
    return skipped


def change_duplicates(run: Run, ids: list[str], action: str) -> None:
    for duplicate in run["duplicates"]:
        if duplicate["id"] not in ids:
            continue
        if action == "approve":
            duplicate["status"] = "approved"
        elif action == "reject":
            duplicate["status"] = "rejected"
        elif action in ("same", "differs"):
            duplicate["type"], duplicate["status"] = action, ""
        elif action == "reopen":
            duplicate["status"], duplicate["no_auto"] = "", True
        else:
            raise ValueError(f"Unknown action: {action}")
        duplicate.pop("auto", None)
