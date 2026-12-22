import React, { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import type { KnowledgeCard } from "../../api";
import type { PageHeaderMenuItem } from "../../components/framework/PageHeader";
import { useI18n } from "../../i18n";
import { CardMenu, PopupMenu } from "./CardMenu";
import { searchCards, similarCards } from "./cardNames";
import { isAbove, listedBy } from "./mapLayout";

const DRAG_THRESHOLD = 5;
const INDENT = 14;

interface BranchRef {
  id: string;
  ownerId: string;
}

export interface CardDrop {
  card: KnowledgeCard;
  /** The place the card moves away from; missing when it stays there. */
  fromBranchId?: string;
  ownerId: string;
  /** Missing when it is not clear which branch of the owner is meant. */
  branchId?: string;
}

interface CardOutlineProps {
  /** Cards without a card above them come first. */
  cards: KnowledgeCard[];
  centerId: string;
  /** The card shown before this one, which tells where the user came from. */
  previousId?: string;
  cardMenu: (card: KnowledgeCard, branch?: BranchRef) => PageHeaderMenuItem[];
  branchMenu: (card: KnowledgeCard, branchId: string) => PageHeaderMenuItem[];
  onEnter: (cardId: string) => void;
  onDrop: (drop: CardDrop) => void;
}

/** Where a dragged card would land. */
interface Target {
  key: string;
  ownerId: string;
  branchId?: string;
}

interface Drag {
  card: KnowledgeCard;
  from?: BranchRef;
  x: number;
  y: number;
  target: Target | null;
}

/**
 * All cards as a tree. A row stands for a place, not for a card: a card below several
 * others has one row under each. Row keys are paths of card and branch ids.
 */
export const CardOutline: React.FC<CardOutlineProps> = ({
  cards,
  centerId,
  previousId,
  cardMenu,
  branchMenu,
  onEnter,
  onDrop,
}) => {
  const { t } = useI18n();
  const [query, setQuery] = useState("");
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(new Set());
  const [current, setCurrent] = useState("");
  const [drag, setDrag] = useState<Drag | null>(null);
  const [choice, setChoice] = useState<{ drop: CardDrop; x: number; y: number } | null>(null);
  const listRef = useRef<HTMLDivElement | null>(null);
  const draggedRef = useRef(false);

  const byId = useMemo(() => new Map(cards.map((c) => [c.id, c])), [cards]);
  const parents = useMemo(() => listedBy(cards, "child"), [cards]);
  const similar = useMemo(() => new Set(similarCards(cards).flat()), [cards]);
  const tops = cards.filter((c) => !parents.has(c.id));
  const hasBelow = (card: KnowledgeCard) =>
    card.branches.some((b) => b.kind === "child" && b.card_ids.length > 0);
  const loose = tops.filter((c) => !hasBelow(c));

  // Follow the map: mark the row the user came through, and open the rows above it.
  useEffect(() => {
    const step = (ownerId: string, cardId: string) => {
      const branch = byId
        .get(ownerId)
        ?.branches.find((b) => b.kind === "child" && b.card_ids.includes(cardId));
      return branch && `/${branch.id}/${cardId}`;
    };
    const exists = (path: string) => {
      const ids = path.split("/");
      if (parents.has(ids[0])) return false;
      for (let i = 2; i < ids.length; i += 2) {
        const branch = byId.get(ids[i - 2])?.branches.find((b) => b.id === ids[i - 1]);
        if (!branch?.card_ids.includes(ids[i])) return false;
      }
      return byId.has(ids[0]);
    };
    const pathTo = (cardId: string): string => {
      let path = "";
      let id = cardId;
      const seen = new Set<string>();
      while (!seen.has(id)) {
        seen.add(id);
        const above = parents.get(id);
        if (!above) break;
        const owner = above.find((c) => c.id === previousId) || above[0];
        path = `${step(owner.id, id)}${path}`;
        id = owner.id;
      }
      return `${id}${path}`;
    };
    const next = (() => {
      if (current && exists(current)) {
        if (current.endsWith(centerId)) return current;
        const at = current.indexOf(centerId);
        if (at >= 0) return current.slice(0, at + centerId.length);
        const below = step(current.slice(current.lastIndexOf("/") + 1), centerId);
        if (below) return current + below;
      }
      return pathTo(centerId);
    })();
    setCurrent(next);
    setExpanded((open) => {
      const ids = next.split("/");
      const above = ids.slice(0, -1).map((_, i) => ids.slice(0, i + 1).join("/"));
      return above.every((key) => open.has(key)) ? open : new Set([...open, ...above]);
    });
    // `current` is only the starting point; clicking a row must not run this again.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [byId, parents, centerId, previousId]);

  useEffect(() => {
    listRef.current?.querySelector(".is-current")?.scrollIntoView({ block: "nearest" });
  }, [current]);

  const toggle = (key: string) =>
    setExpanded((open) => {
      const next = new Set(open);
      if (!next.delete(key)) next.add(key);
      return next;
    });

  const go = (card: KnowledgeCard, key: string) => {
    setCurrent(key);
    onEnter(card.id);
  };

  const canTake = (ownerId: string, card: KnowledgeCard) => !isAbove(byId, card.id, ownerId);

  /** The branch a card goes to when it is dropped on another card, if that is clear. */
  const branchFor = (owner: KnowledgeCard, from?: BranchRef) => {
    const below = owner.branches.filter((b) => b.kind === "child");
    const title = from && byId.get(from.ownerId)?.branches.find((b) => b.id === from.id)?.title;
    return below.find((b) => b.title === title) || (below.length === 1 ? below[0] : undefined);
  };

  const startDrag = (e: React.PointerEvent, card: KnowledgeCard, from?: BranchRef) => {
    draggedRef.current = false;
    if (e.button !== 0) return;
    const { pointerId, clientX, clientY } = e;
    let drag: Drag | null = null;
    const onMove = (ev: PointerEvent) => {
      if (ev.pointerId !== pointerId) return;
      if (!drag && Math.hypot(ev.clientX - clientX, ev.clientY - clientY) < DRAG_THRESHOLD) return;
      draggedRef.current = true;
      const row = document
        .elementFromPoint(ev.clientX, ev.clientY)
        ?.closest<HTMLElement>(".kg-row[data-owner]");
      const ownerId = row?.dataset.owner;
      let target: Target | null = null;
      if (row?.dataset.key && ownerId && canTake(ownerId, card)) {
        const owner = byId.get(ownerId);
        const branchId = row.dataset.branch || (owner && branchFor(owner, from)?.id);
        if (!from || branchId !== from.id) target = { key: row.dataset.key, ownerId, branchId };
      }
      drag = { card, from, x: ev.clientX, y: ev.clientY, target };
      setDrag(drag);
      const list = listRef.current?.getBoundingClientRect();
      if (list && ev.clientY < list.top + 24) listRef.current?.scrollBy(0, -12);
      if (list && ev.clientY > list.bottom - 24) listRef.current?.scrollBy(0, 12);
    };
    const finish = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", finish);
      window.removeEventListener("keydown", onKey);
      setDrag(null);
    };
    const onUp = (ev: PointerEvent) => {
      if (ev.pointerId !== pointerId) return;
      const target = drag?.target;
      finish();
      if (!target) return;
      const drop: CardDrop = { card, ownerId: target.ownerId, branchId: target.branchId };
      setExpanded((open) =>
        new Set([...open, target.key, ...(target.branchId ? [`${target.key}/${target.branchId}`] : [])])
      );
      // A card that already has a place can move, or be listed in both.
      if (from) setChoice({ drop: { ...drop, fromBranchId: from.id }, x: ev.clientX, y: ev.clientY });
      else onDrop(drop);
    };
    const onKey = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") finish();
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", finish);
    window.addEventListener("keydown", onKey);
  };

  const caret = (key: string, title: string) => {
    const open = expanded.has(key);
    return (
      <button
        type="button"
        className="kg-row-caret"
        aria-expanded={open}
        aria-label={t(open ? "knowledge.collapse" : "knowledge.expand", { title })}
        onClick={() => toggle(key)}
      >
        <svg viewBox="0 0 24 24" width="12" height="12" fill="currentColor" aria-hidden="true">
          <polygon points={open ? "4,8 20,8 12,19" : "8,4 19,12 8,20"} />
        </svg>
      </button>
    );
  };

  const rowClass = (key: string, extra: string) =>
    `kg-row ${extra} ${drag?.target?.key === key ? "is-target" : ""}`;

  const cardRow = (card: KnowledgeCard, key: string, depth: number, note: string, branch?: BranchRef) => {
    const isCurrent = key === current && !query.trim();
    const blocked = drag && !canTake(card.id, drag.card);
    return (
      <div
        className={rowClass(
          key,
          `${isCurrent ? "is-current" : card.id === centerId ? "is-same" : ""} ${blocked ? "is-blocked" : ""}`
        )}
        style={{ paddingLeft: 4 + depth * INDENT }}
        data-key={key}
        data-owner={card.id}
        data-outline-card={card.title}
      >
        {card.branches.some((b) => b.kind === "child") && !query.trim() ? (
          caret(key, card.title)
        ) : (
          <span style={{ width: 22, flex: "none" }} />
        )}
        <button
          type="button"
          className="kg-row-name"
          title={[card.title, ...card.aliases].join("、")}
          aria-current={isCurrent || undefined}
          onPointerDown={(e) => startDrag(e, card, branch)}
          onClick={() => {
            if (!draggedRef.current) go(card, key);
          }}
        >
          <span>{card.title}</span>
          {note && <small title={note}>{note}</small>}
        </button>
        <CardMenu
          className="kg-row-menu"
          label={t("knowledge.manage", { title: card.title })}
          items={cardMenu(card, branch)}
        />
      </div>
    );
  };

  const tree = (card: KnowledgeCard, key: string, depth: number, branch?: BranchRef): React.ReactNode => {
    const others = (parents.get(card.id) || []).filter((c) => c.id !== branch?.ownerId);
    const note =
      others.length > 0
        ? t("knowledge.alsoIn", { places: others.map((c) => c.title).join("、") })
        : "";
    return (
      <React.Fragment key={key}>
        {cardRow(card, key, depth, note, branch)}
        {expanded.has(key) &&
          card.branches
            .filter((b) => b.kind === "child")
            .map((b) => {
              const branchKey = `${key}/${b.id}`;
              const blocked = drag && !canTake(card.id, drag.card);
              return (
                <React.Fragment key={branchKey}>
                  <div
                    className={rowClass(branchKey, `kg-row--branch ${blocked ? "is-blocked" : ""}`)}
                    style={{ paddingLeft: 4 + (depth + 1) * INDENT }}
                    data-key={branchKey}
                    data-owner={card.id}
                    data-branch={b.id}
                    data-outline-branch={b.title}
                  >
                    {caret(branchKey, b.title)}
                    <button type="button" className="kg-row-name" onClick={() => toggle(branchKey)}>
                      <span>{b.title}</span>
                      {!expanded.has(branchKey) && <small>{b.card_ids.length}</small>}
                    </button>
                    <CardMenu
                      className="kg-row-menu"
                      label={t("knowledge.manage", { title: b.title })}
                      items={branchMenu(card, b.id)}
                    />
                  </div>
                  {expanded.has(branchKey) &&
                    b.card_ids.map((id) => {
                      const child = byId.get(id);
                      return (
                        child &&
                        tree(child, `${branchKey}/${id}`, depth + 2, { id: b.id, ownerId: card.id })
                      );
                    })}
                </React.Fragment>
              );
            })}
      </React.Fragment>
    );
  };

  const placesOf = (card: KnowledgeCard) => (parents.get(card.id) || []).map((c) => c.title).join("、");
  const found = query.trim() ? searchCards(cards, query) : [];
  const toSort = [...new Set([...loose, ...similar])];

  return (
    <nav className="kg-outline" aria-label={t("knowledge.outline")}>
      <input
        type="text"
        placeholder={t("knowledge.search")}
        aria-label={t("knowledge.search")}
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Escape") setQuery("");
        }}
      />
      <div ref={listRef} className={`kg-outline-list ${drag ? "is-filing" : ""}`}>
        {query.trim() ? (
          <>
            {found.length === 0 && <p className="muted">{t("knowledge.noMatch")}</p>}
            {found.map((card) => (
              <React.Fragment key={card.id}>
                {cardRow(
                  card,
                  `found/${card.id}`,
                  0,
                  parents.has(card.id) ? t("knowledge.isIn", { places: placesOf(card) }) : ""
                )}
              </React.Fragment>
            ))}
          </>
        ) : (
          <>
            {tops.filter(hasBelow).map((card) => tree(card, card.id, 0))}
            {toSort.length > 0 && (
              <>
                <div className="kg-outline-heading">{t("knowledge.toSort")}</div>
                {toSort.map((card) => (
                  <React.Fragment key={card.id}>
                    {cardRow(
                      card,
                      loose.includes(card) ? card.id : `similar/${card.id}`,
                      0,
                      t(similar.has(card) ? "knowledge.maybeSame" : "knowledge.noParent")
                    )}
                  </React.Fragment>
                ))}
              </>
            )}
          </>
        )}
      </div>
      {drag &&
        createPortal(
          <div className="kg-drag-label" style={{ left: drag.x + 12, top: drag.y + 12 }}>
            {drag.card.title}
          </div>,
          document.body
        )}
      {choice && (
        <PopupMenu
          anchor={{ left: choice.x, top: choice.y, bottom: choice.y }}
          onClose={() => setChoice(null)}
          items={[
            { id: "move", label: t("knowledge.moveHere"), onSelect: () => onDrop(choice.drop) },
            {
              id: "both",
              label: t("knowledge.alsoHere"),
              onSelect: () => onDrop({ ...choice.drop, fromBranchId: undefined }),
            },
          ]}
        />
      )}
    </nav>
  );
};
