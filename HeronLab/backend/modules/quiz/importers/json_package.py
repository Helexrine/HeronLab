"""Standard JSON package importer and deck exporter for Memory Quiz."""
from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from ..cards import get_card
from ..repository import get_deck
from ..schema import (
    SCHEMA_VERSION,
    QuizCardInput,
    QuizDeckInput,
    QuizImportPayload,
    QuizItemInput,
    QuizNotFoundError,
    QuizValidationError,
)
from .base import QuizImporterPlugin

if TYPE_CHECKING:
    from backend.core.db import HeronDB


class JsonPackageImporter(QuizImporterPlugin):
    """Parse a standard ``QuizImportPayload`` v1 JSON string or dict."""

    source_type = "json_package"
    display_name = "Standard JSON Package"

    def produce(self, source: Any, **options: Any) -> QuizImportPayload:
        if isinstance(source, QuizImportPayload):
            return source
        if isinstance(source, (bytes, bytearray)):
            source = source.decode("utf-8")
        if isinstance(source, str):
            try:
                parsed = json.loads(source)
            except json.JSONDecodeError as exc:
                raise QuizValidationError(f"Invalid JSON package: {exc}") from exc
        elif isinstance(source, dict):
            parsed = source
        else:
            raise QuizValidationError("JSON package source must be a dict or JSON string")
        try:
            return QuizImportPayload.model_validate(parsed)
        except Exception as exc:
            raise QuizValidationError(f"Invalid QuizImportPayload v1: {exc}") from exc


def export_deck_as_payload(
    db: "HeronDB", deck_id: str, *, include_cards: bool = True
) -> dict[str, Any]:
    """Export an existing deck and its linked private cards as ``QuizImportPayload`` v1."""
    deck = get_deck(db, deck_id)
    if deck is None:
        raise QuizNotFoundError(f"Quiz deck not found: {deck_id}")

    with db.connect() as conn:
        item_rows = conn.execute(
            """
            SELECT * FROM quiz_items
            WHERE deck_id = ?
            ORDER BY section_order ASC, item_order ASC, created_at ASC
            """,
            (deck_id,),
        ).fetchall()

    items_out: list[QuizItemInput] = []
    linked_card_ids: list[str] = []
    for row in item_rows:
        d = dict(row)
        aliases = json.loads(d.get("aliases_json") or "[]")
        payload = json.loads(d.get("payload_json") or "{}")
        card_id = str(d.get("card_id") or "").strip()
        if card_id and card_id not in linked_card_ids:
            linked_card_ids.append(card_id)
        items_out.append(
            QuizItemInput(
                id=str(d["id"]),
                section_title=str(d.get("section_title") or ""),
                section_order=int(d.get("section_order") or 0),
                item_order=int(d.get("item_order") or 0),
                prompt=str(d["prompt"]),
                answer_canonical=str(d["answer_canonical"]),
                aliases=aliases if isinstance(aliases, list) else [],
                payload=payload if isinstance(payload, dict) else {},
                asset_ref=str(d.get("asset_ref") or ""),
                card_id=card_id,
            )
        )

    cards_out: list[QuizCardInput] = []
    if include_cards:
        for cid in linked_card_ids:
            card = get_card(db, cid)
            if card is None:
                continue
            aliases = [
                a["alias_raw"]
                for a in card.get("aliases", [])
                if isinstance(a, dict) and a.get("alias_raw")
            ]
            cards_out.append(
                QuizCardInput(
                    id=card["id"],
                    card_type=card["card_type"],
                    canonical_name=card["canonical_name"],
                    disambiguation_hint=card.get("disambiguation_hint", ""),
                    aliases=aliases,
                    structured=card.get("structured", {}),
                    body_md=card.get("body_md", ""),
                )
            )

    payload_dict: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "deck": QuizDeckInput(
            title=deck["title"],
            slug=deck["slug"],
            description=deck.get("description", ""),
            question_type=deck.get("question_type", "text_recall"),
            source_type="json_package",
            source_ref=deck.get("source_ref", ""),
            version=int(deck.get("version") or 1),
            tags=list(deck.get("tags") or []),
            meta=dict(deck.get("meta") or {}),
        ).model_dump(mode="json"),
        "items": [i.model_dump(mode="json") for i in items_out],
        "cards": [c.model_dump(mode="json") for c in cards_out],
        "assets": [],
        "source_meta": {"exported_from_deck_id": deck_id},
    }
    return payload_dict
