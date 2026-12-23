import React, { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import type { KnowledgeCard } from "../../api";
import { CustomSelect } from "../../components/CustomSelect";
import type { PageHeaderMenuItem } from "../../components/framework/PageHeader";
import { SidebarFrame } from "../../components/framework/SidebarFrame";
import { SidebarGroup } from "../../components/framework/SidebarGroup";
import { SidebarRow } from "../../components/framework/SidebarRow";
import { SidebarViewSwitch } from "../../components/framework/SidebarViewSwitch";
import { useListPrefs } from "../../components/framework/useListPrefs";
import { useI18n } from "../../i18n";
import { CardMenu, PopupMenu } from "./CardMenu";
import { searchCards, similarCards } from "./cardNames";
import { listedBy } from "./mapLayout";
import { ReviewMark } from "./ReviewMark";
import {
  belowOf,
  childIds,
  hasBelow,
  keysAlong,
  outlineOf,
  pathTo,
  type OutlineEntry,
  type OutlineGroup,
  type PlaceRef,
} from "./outlineData";
import { type CardDrop, useCardDrag } from "./useCardDrag";

const STORAGE_KEY = "heron.knowledge.outline.v2";
const VIEWS = ["current", "all"] as const;

interface CardOutlineProps {
  /** Cards without a card above them come first. */
  cards: KnowledgeCard[];
  centerId: string;
  /** The card shown before this one, which tells where the user came from. */
  previousId?: string;
  /** `lowerId` is set for a card shown as the one above another. */
  cardMenu: (card: KnowledgeCard, place?: PlaceRef, lowerId?: string) => PageHeaderMenuItem[];
  branchMenu: (card: KnowledgeCard, branchId: string) => PageHeaderMenuItem[];
  onEnter: (cardId: string) => void;
  onAdd: (card: KnowledgeCard, branchId?: string) => void;
  onDrop: (drop: CardDrop) => void;
  onCreate: () => void;
  collapsed: boolean;
  width: number;
  onToggleCollapsed: () => void;
  onWidthChange: (width: number) => void;
}

/**
 * The list beside the map, built from the same parts as the list of chats. It shows either
 * the card in the centre with its branches, or all cards. A row stands for a place, not for a
 * card: a card below several others has one row under each.
 */
export const CardOutline: React.FC<CardOutlineProps> = ({
  cards,
  centerId,
  previousId,
  cardMenu,
  branchMenu,
  onEnter,
  onAdd,
  onDrop,
  onCreate,
  collapsed,
  width,
  onToggleCollapsed,
  onWidthChange,
}) => {
  const { t } = useI18n();
  const { view, setView, isOpen, setOpen, resetClosed } = useListPrefs(STORAGE_KEY, VIEWS);
  const [query, setQuery] = useState("");
  const [topicId, setTopicId] = useState("");
  const [scope, setScope] = useState<"all" | "toSort">("all");
  /** The place the user clicked, of a card that has several. */
  const [clicked, setClicked] = useState<{ cardId: string; ownerId?: string } | null>(null);
  const [choice, setChoice] = useState<{ drop: CardDrop; x: number; y: number } | null>(null);
  const listRef = useRef<HTMLDivElement | null>(null);

  const byId = useMemo(() => new Map(cards.map((c) => [c.id, c])), [cards]);
  const upper = useMemo(() => listedBy(cards, "child"), [cards]);
  const linkedFrom = useMemo(() => listedBy(cards, "related"), [cards]);
  const topics = useMemo(() => outlineOf(cards, byId), [cards, byId]);
  const similar = useMemo(() => similarCards(cards), [cards]);
  const loose = useMemo(() => cards.filter((c) => !upper.has(c.id) && !hasBelow(c)), [cards, upper]);

  const { drag, start, wasDragged, canTake } = useCardDrag(byId, listRef, (drop, at) => {
    // A card that already has a place can move, or be listed in both.
    if (drop.fromBranchId) setChoice({ drop, ...at });
    else onDrop(drop);
  });

  const clickedOwner = clicked?.cardId === centerId ? clicked.ownerId : undefined;
  const path = useMemo(
    () => pathTo(centerId, upper, [clickedOwner, previousId]),
    [centerId, upper, clickedOwner, previousId]
  );
  const ownerOnPath = path[path.length - 2];
  const pathKeys = useMemo(() => keysAlong(path, byId), [path, byId]);
  const pathKey = pathKeys.join(" ");

  // Follow the map: what leads to the card in the centre opens, even if it was closed before.
  useEffect(() => {
    resetClosed(pathKey.split(" "));
    setClicked((prev) => (prev && prev.cardId !== centerId ? null : prev));
  }, [pathKey, centerId, resetClosed]);

  useEffect(() => {
    listRef.current?.querySelector(".is-selected")?.scrollIntoView({ block: "nearest" });
  }, [pathKey, centerId, view]);

  const topic = topics.find((g) => g.card.id === topicId);
  const inTopic = useMemo(
    () => topic && new Set([topic.card.id, ...belowOf(topic.card, byId)]),
    [topic, byId]
  );
  const showsAll = view === "all";
  const isShown = (card: KnowledgeCard) => !showsAll || !inTopic || inTopic.has(card.id);

  const names = (ids: string[]) => ids.map((id) => byId.get(id)?.title).join(" › ");
  const upperTitles = (card: KnowledgeCard, exceptId?: string) =>
    (upper.get(card.id) ?? [])
      .filter((c) => c.id !== exceptId)
      .map((c) => c.title)
      .join("、");
  const alsoIn = (card: KnowledgeCard, exceptId?: string) => {
    const places = upperTitles(card, exceptId);
    return places && t("knowledge.alsoIn", { places });
  };
  const isIn = (card: KnowledgeCard) =>
    upper.has(card.id) ? t("knowledge.isIn", { places: upperTitles(card) }) : t("knowledge.noParent");

  const go = (card: KnowledgeCard, place?: PlaceRef) => {
    if (wasDragged()) return;
    setClicked({ cardId: card.id, ownerId: place?.ownerId });
    onEnter(card.id);
  };

  const dropProps = (key: string, ownerId: string, branchId?: string) => ({
    "data-key": key,
    "data-owner": ownerId,
    "data-branch": branchId,
    className: `${drag?.targetKey === key ? "is-drag-over" : ""} ${
      drag && !canTake(ownerId, drag.card) ? "is-blocked" : ""
    }`,
  });
  const tooltip = (card: KnowledgeCard) =>
    `${[card.title, ...card.aliases].join("、")}\n${t("knowledge.dragHint")}`;
  const menu = (title: string, items: PageHeaderMenuItem[]) => (
    <CardMenu label={t("knowledge.manage", { title })} items={items} />
  );
  const addButton = (card: KnowledgeCard, title: string, branchId?: string) => (
    <button
      type="button"
      className="side-group-new"
      title={t("knowledge.addCard")}
      aria-label={t("knowledge.addUnder", { title })}
      onClick={() => onAdd(card, branchId)}
    >
      +
    </button>
  );

  const row = (
    card: KnowledgeCard,
    key: string,
    {
      meta,
      place,
      lowerId,
      isPlace = false,
    }: {
      meta?: string;
      place?: PlaceRef;
      lowerId?: string;
      /** Whether the row stands for one of the places in the whole graph. */
      isPlace?: boolean;
    }
  ) => {
    const isCenter = isPlace && card.id === centerId;
    const selected = isCenter && place?.ownerId === ownerOnPath;
    const props = dropProps(key, card.id);
    const below = childIds(card).length;
    return (
      <SidebarRow
        key={key}
        {...props}
        className={`${props.className} ${isCenter && !selected ? "is-same" : ""}`}
        data-outline-card={card.title}
        title={card.title}
        tooltip={tooltip(card)}
        meta={meta}
        end={
          <>
            {card.review === "active" && <ReviewMark />}
            {below > 0 && (
              <span className="side-row-time">{t("knowledge.belowCount", { count: below })}</span>
            )}
          </>
        }
        selected={selected}
        onPress={(e) => start(e, card, place)}
        onClick={() => go(card, place)}
        actions={menu(card.title, cardMenu(card, place, lowerId))}
      />
    );
  };

  const renderCurrent = () => {
    const center = byId.get(centerId);
    if (!center) return null;
    const above = upper.get(centerId) ?? [];
    const linked = linkedFrom.get(centerId) ?? [];
    const section = (key: string, title: string, count: number, children: React.ReactNode) => (
      <SidebarGroup
        key={key}
        title={title}
        count={count}
        open={isOpen(key)}
        onToggle={() => setOpen(key, !isOpen(key))}
      >
        {children}
      </SidebarGroup>
    );
    return (
      <>
        {above.length > 0 &&
          section(
            "upper",
            t("knowledge.upper"),
            above.length,
            above.map((card) =>
              row(card, `upper/${card.id}`, {
                meta: names(pathTo(card.id, upper).slice(0, -1)),
                lowerId: centerId,
              })
            )
          )}
        {center.branches.map((b) => (
          <SidebarGroup
            key={b.id}
            title={b.title}
            count={b.card_ids.length}
            note={b.kind === "related" ? t("knowledge.kindRelated") : undefined}
            open={isOpen(b.id)}
            onToggle={() => setOpen(b.id, !isOpen(b.id))}
            headerProps={{
              ...(b.kind === "child" ? dropProps(b.id, centerId, b.id) : {}),
              "data-outline-branch": b.title,
            }}
            actions={menu(b.title, branchMenu(center, b.id))}
            buttons={addButton(center, b.title, b.id)}
          >
            {b.card_ids.map((id) => {
              const card = byId.get(id);
              return (
                card &&
                row(card, `${b.id}/${id}`, {
                  meta: b.kind === "child" ? alsoIn(card, centerId) : undefined,
                  place: { id: b.id, ownerId: centerId },
                })
              );
            })}
          </SidebarGroup>
        ))}
        {linked.length > 0 &&
          section(
            "linked",
            t("knowledge.linkedFrom"),
            linked.length,
            linked.map((card) => row(card, `linked/${card.id}`, {}))
          )}
        {!hasBelow(center) && (
          <div className="dir-empty muted kg-outline-empty">
            {t("knowledge.noneBelow")}
            <button type="button" onClick={() => onAdd(center)}>
              {t("knowledge.addCard")}
            </button>
          </div>
        )}
      </>
    );
  };

  const entryRow = ({ card, place, branchTitle }: OutlineEntry, groupKey: string) =>
    row(card, `${groupKey}/${place?.id}/${card.id}`, {
      meta: [branchTitle, alsoIn(card, place?.ownerId)].filter(Boolean).join(" · "),
      place,
      isPlace: true,
    });

  const renderGroup = (
    group: OutlineGroup,
    level: "section" | "folder" | "group"
  ): React.ReactNode => {
    const { key, card, place } = group;
    const open = isOpen(key, pathKeys.includes(key));
    const isCenter = card.id === centerId;
    const selected = isCenter && pathKeys.includes(key);
    const props = dropProps(key, card.id);
    return (
      <SidebarGroup
        key={key}
        level={level}
        title={card.title}
        count={group.count}
        note={[group.trail.join(" › "), alsoIn(card, place?.ownerId)].filter(Boolean).join(" · ")}
        tooltip={tooltip(card)}
        open={open}
        onToggle={() => setOpen(key, !open)}
        onOpen={() => go(card, place)}
        onPress={(e) => start(e, card, place)}
        selected={selected}
        headerProps={{
          ...props,
          className: `${props.className} ${isCenter && !selected ? "is-same" : ""}`,
          "data-outline-card": card.title,
        }}
        actions={menu(card.title, cardMenu(card, place))}
        buttons={addButton(card, card.title)}
      >
        {open && (
          <>
            {group.entries.map((entry) => entryRow(entry, key))}
            {group.groups.map((g) => renderGroup(g, level === "section" ? "folder" : "group"))}
          </>
        )}
      </SidebarGroup>
    );
  };

  const looseGroup = (
    <SidebarGroup
      key="loose"
      title={t("knowledge.noParent")}
      count={loose.length}
      open={isOpen("loose")}
      onToggle={() => setOpen("loose", !isOpen("loose"))}
    >
      {loose.map((card) => row(card, `loose/${card.id}`, { isPlace: true }))}
    </SidebarGroup>
  );

  const renderToSort = () => {
    const alike = similar.filter((group) => group.some(isShown));
    const count = new Set(alike.flat()).size;
    const showsLoose = !topic && loose.length > 0;
    if (!showsLoose && count === 0) return null;
    return (
      <>
        {showsLoose && looseGroup}
        {count > 0 && (
          <SidebarGroup
            title={t("knowledge.maybeSame")}
            count={count}
            open={isOpen("similar")}
            onToggle={() => setOpen("similar", !isOpen("similar"))}
          >
            {alike.flatMap((group, i) =>
              group.map((card) =>
                row(card, `similar/${i}/${card.id}`, {
                  meta: [
                    t("knowledge.sameAs", {
                      titles: group.filter((c) => c !== card).map((c) => c.title).join("、"),
                    }),
                    isIn(card),
                  ].join(" · "),
                })
              )
            )}
          </SidebarGroup>
        )}
      </>
    );
  };

  const renderList = () => {
    if (query.trim()) {
      const found = searchCards(cards, query).filter(isShown);
      return found.length > 0
        ? found.map((card) => row(card, `found/${card.id}`, { meta: isIn(card) }))
        : null;
    }
    if (!showsAll) return renderCurrent();
    if (scope === "toSort") return renderToSort();
    return (
      <>
        {topics.filter((g) => !topic || g === topic).map((g) => renderGroup(g, "section"))}
        {!topic && loose.length > 0 && looseGroup}
      </>
    );
  };

  const mark = (card: KnowledgeCard, shape: "square" | "circle") => (
    <button
      key={card.id}
      type="button"
      className={`dir-shape-${shape} ${card.id === path[0] ? "is-active" : ""}`}
      title={card.title}
      aria-label={card.title}
      onClick={() => onEnter(card.id)}
    />
  );

  return (
    <>
      <SidebarFrame
        title={t("knowledge.outline")}
        collapsed={collapsed}
        width={width}
        onToggleCollapsed={onToggleCollapsed}
        onWidthChange={onWidthChange}
        actions={
          <button
            type="button"
            className="icon-btn-utility"
            title={t("knowledge.newCard")}
            aria-label={t("knowledge.newCard")}
            onClick={onCreate}
          >
            +
          </button>
        }
        collapsedList={
          <>
            {topics.map((g) => mark(g.card, "square"))}
            {loose.map((card) => mark(card, "circle"))}
          </>
        }
      >
        <div className="side-filters">
          <input
            type="search"
            className="side-list-search"
            placeholder={t("knowledge.search")}
            aria-label={t("knowledge.search")}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Escape") setQuery("");
            }}
          />
          {showsAll && (
            <div className="side-filter-row">
              <CustomSelect
                compact
                ariaLabel={t("knowledge.filter.topic")}
                value={topic?.card.id ?? ""}
                options={[
                  { value: "", label: t("knowledge.filter.allTopics") },
                  ...topics.map((g) => ({ value: g.card.id, label: g.card.title })),
                ]}
                onChange={setTopicId}
              />
              <CustomSelect
                compact
                ariaLabel={t("knowledge.filter.scope")}
                value={scope}
                options={[
                  { value: "all", label: t("knowledge.filter.allCards") },
                  { value: "toSort", label: t("knowledge.toSort") },
                ]}
                onChange={(value) => setScope(value as "all" | "toSort")}
              />
            </div>
          )}
          <SidebarViewSwitch
            label={t("knowledge.view")}
            value={view}
            options={VIEWS.map((value) => ({ value, label: t(`knowledge.view.${value}`) }))}
            onChange={setView}
          />
        </div>
        <div ref={listRef} className={`side-list kg-outline ${drag ? "is-filing" : ""}`}>
          {renderList() ?? <div className="dir-empty muted">{t("knowledge.noMatch")}</div>}
        </div>
      </SidebarFrame>
      {drag &&
        createPortal(
          <div className="dir-drag-ghost kg-drag-label" style={{ left: drag.x + 12, top: drag.y + 12 }}>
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
    </>
  );
};
