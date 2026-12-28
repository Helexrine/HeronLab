import React, { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useI18n } from "../../../i18n";
import { CustomSelect } from "../../CustomSelect";
import type { PageHeaderMenuItem } from "../PageHeader";
import { SidebarFrame } from "../SidebarFrame";
import { SidebarGroup } from "../SidebarGroup";
import { SidebarRow } from "../SidebarRow";
import { SidebarViewSwitch } from "../SidebarViewSwitch";
import { useListPrefs } from "../useListPrefs";
import { ItemMenu, PopupMenu } from "./ItemMenu";
import { listedBy } from "./mapLayout";
import {
  belowOf,
  childIds,
  hasBelow,
  hasBranches,
  keysAlong,
  orderedBranches,
  outlineOf,
  pathTo,
  type PlaceRef,
} from "./outlineData";
import { searchItems } from "./search";
import type { MapItem, MapLabels, TextHit } from "./types";
import { type ItemDrop, useItemDrag } from "./useItemDrag";
import "./map.css";

const VIEWS = ["current", "all"] as const;

interface ItemOutlineProps {
  /** Items without an item above them come first. */
  items: MapItem[];
  centerId: string;
  /** The item shown before this one, which tells where the user came from. */
  previousId?: string;
  labels: MapLabels;
  /** Prefix of what is remembered on this computer. */
  storageKey: string;
  onEnter: (id: string) => void;
  /** Buttons above the search box. */
  header?: React.ReactNode;
  /** Without these, rows and headings have no menu button. `lowerId` is set for an item shown as
   *  the one above another. */
  itemMenu?: (id: string, place?: PlaceRef, lowerId?: string) => PageHeaderMenuItem[];
  branchMenu?: (id: string, branchId: string) => PageHeaderMenuItem[];
  /** Without them, there are no "+" buttons, and nothing can be dragged. */
  onAdd?: (id: string, branchId?: string) => void;
  onCreate?: () => void;
  onCreateBranch?: (itemId: string) => void;
  onDrop?: (drop: ItemDrop) => void;
  /** Groups of items with nearly the same name; without it there is nothing to sort. */
  similar?: string[][];
  /** Finds items by their text; a search then lists those after the ones found by name. */
  searchTexts?: (query: string) => Promise<TextHit[]>;
  collapsed: boolean;
  width: number;
  hoverExpand?: boolean;
  onToggleCollapsed: () => void;
  onWidthChange: (width: number) => void;
  footer?: React.ReactNode;
}

/**
 * The list beside the map, built from the same parts as the list of chats. It shows either
 * the item in the centre with its branches, or all items. A row stands for a place, not for an
 * item: an item below several others has one row under each.
 */
export const ItemOutline: React.FC<ItemOutlineProps> = ({
  items,
  centerId,
  previousId,
  labels,
  storageKey,
  onEnter,
  header,
  itemMenu,
  branchMenu,
  onAdd,
  onCreate,
  onCreateBranch,
  onDrop,
  similar,
  searchTexts,
  collapsed,
  width,
  hoverExpand = true,
  onToggleCollapsed,
  onWidthChange,
  footer,
}) => {
  const { t } = useI18n();
  const { view, setView, isOpen, setOpen, resetClosed } = useListPrefs(`${storageKey}.outline.v2`, VIEWS);
  const [query, setQuery] = useState("");
  const [topicId, setTopicId] = useState("");
  const [scope, setScope] = useState<"all" | "toSort">("all");
  /** The place the user clicked, of an item that has several. */
  const [clicked, setClicked] = useState<{ itemId: string; ownerId?: string } | null>(null);
  const [choice, setChoice] = useState<{ drop: ItemDrop; x: number; y: number } | null>(null);
  const listRef = useRef<HTMLDivElement | null>(null);
  /** What the texts gave for one query; an answer to an earlier one is not shown. */
  const [inTexts, setInTexts] = useState<{ query: string; hits: TextHit[] }>({ query: "", hits: [] });
  const searchRef = useRef(searchTexts);
  searchRef.current = searchTexts;

  useEffect(() => {
    if (!query.trim() || !searchRef.current) return;
    let current = true;
    const timer = window.setTimeout(() => {
      searchRef.current?.(query).then(
        (hits) => current && setInTexts({ query, hits }),
        () => current && setInTexts({ query, hits: [] })
      );
    }, 200);
    return () => {
      current = false;
      window.clearTimeout(timer);
    };
  }, [query, items]);

  const byId = useMemo(() => new Map(items.map((c) => [c.id, c])), [items]);
  const upper = useMemo(() => listedBy(items, "child"), [items]);
  const linkedFrom = useMemo(() => listedBy(items, "related"), [items]);
  const topics = useMemo(() => outlineOf(items, byId), [items, byId]);
  const alikeGroups = useMemo(
    () => (similar ?? []).map((ids) => ids.flatMap((id) => byId.get(id) ?? [])),
    [similar, byId]
  );
  const loose = useMemo(() => items.filter((c) => !upper.has(c.id) && !hasBranches(c)), [items, upper]);

  const { drag, start, wasDragged, canTake } = useItemDrag(byId, listRef, (drop, at) => {
    // An item that already has a place can move, or be listed in both.
    if (drop.fromBranchId) setChoice({ drop, ...at });
    else onDrop?.(drop);
  });
  const press = onDrop ? start : undefined;

  const clickedOwner = clicked?.itemId === centerId ? clicked.ownerId : undefined;
  const path = useMemo(
    () => pathTo(centerId, upper, [clickedOwner, previousId]),
    [centerId, upper, clickedOwner, previousId]
  );
  const ownerOnPath = path[path.length - 2];
  const pathKeys = useMemo(() => keysAlong(path, byId), [path, byId]);
  const pathKey = pathKeys.join(" ");

  // Follow the map: what leads to the item in the centre opens, even if it was closed before.
  useEffect(() => {
    resetClosed(pathKey.split(" "));
    setClicked((prev) => (prev && prev.itemId !== centerId ? null : prev));
  }, [pathKey, centerId, resetClosed]);

  useEffect(() => {
    listRef.current?.querySelector(".is-selected")?.scrollIntoView({ block: "nearest" });
  }, [pathKey, centerId, view]);

  const topic = topics.find((g) => g.item.id === topicId);
  const inTopic = useMemo(
    () => topic && new Set([topic.item.id, ...belowOf(topic.item, byId)]),
    [topic, byId]
  );
  const hasCenter = byId.has(centerId);
  const showsAll = view === "all" || !hasCenter;
  const isShown = (item: MapItem) => !showsAll || !inTopic || inTopic.has(item.id);

  const names = (ids: string[]) => ids.map((id) => byId.get(id)?.title).join(" › ");
  const upperTitles = (item: MapItem) =>
    (upper.get(item.id) ?? []).map((c) => c.title).join("、");
  const sharedParents = (item: MapItem) =>
    (upper.get(item.id)?.length ?? 0) > 1 ? upperTitles(item) : "";
  const parentSummary = (item: MapItem) => upperTitles(item) || t("map.noParent");

  const go = (item: MapItem, place?: PlaceRef) => {
    if (wasDragged()) return;
    setClicked({ itemId: item.id, ownerId: place?.ownerId });
    onEnter(item.id);
  };

  const dropProps = (
    key: string,
    ownerId: string,
    branchId?: string,
    branchKind?: "child" | "related"
  ) =>
    onDrop
      ? {
          "data-key": key,
          "data-owner": ownerId,
          "data-branch": branchId,
          "data-branch-kind": branchKind,
          className: `${drag?.targetKey === key ? "is-drag-over" : ""} ${
            drag && !canTake(ownerId, drag.item, branchKind) ? "is-blocked" : ""
          }`,
        }
      : { className: "" };
  const tooltip = (item: MapItem) => {
    const names = [item.title, ...(item.aliases ?? [])].join("、");
    return onDrop ? `${names}\n${t("map.dragHint")}` : names;
  };
  const menu = (title: string, entries: PageHeaderMenuItem[]) => (
    <ItemMenu label={t("map.manage", { title })} items={entries} />
  );
  const addButton = (item: MapItem, title: string, branchId?: string) =>
    onAdd && (
      <button
        type="button"
        className="side-group-new"
        title={labels.addItem}
        aria-label={t("map.addUnder", { title })}
        onClick={() => onAdd(item.id, branchId)}
      >
        +
      </button>
    );

  const row = (
    item: MapItem,
    key: string,
    {
      meta,
      place,
      lowerId,
      isPlace = false,
    }: {
      meta?: React.ReactNode;
      place?: PlaceRef;
      lowerId?: string;
      /** Whether the row stands for one of the places in the whole map. */
      isPlace?: boolean;
    }
  ) => {
    const isCenter = isPlace && item.id === centerId;
    const selected = isCenter && place?.ownerId === ownerOnPath;
    const props = dropProps(key, item.id);
    const below = childIds(item).length;
    return (
      <SidebarRow
        key={key}
        {...props}
        className={`${props.className} ${isCenter && !selected ? "is-same" : ""}`}
        data-outline-card={item.title}
        title={item.title}
        tooltip={tooltip(item)}
        meta={meta}
        end={
          <>
            {item.mark}
            {below > 0 && <span className="side-row-time">{t("map.belowCount", { count: below })}</span>}
          </>
        }
        selected={selected}
        onPress={press && ((e) => press(e, item, place))}
        onClick={() => go(item, place)}
        actions={itemMenu && menu(item.title, itemMenu(item.id, place, lowerId))}
      />
    );
  };

  const renderBranchHeaderClass = (
    baseClass: string,
    kind: "child" | "related",
    empty: boolean
  ) =>
    `${baseClass} ${kind === "related" ? "kg-outline-branch--related" : ""} ${
      empty ? "kg-outline-branch--empty" : ""
    }`;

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
            labels.upper,
            above.length,
            above.map((item) =>
              row(item, `upper/${item.id}`, {
                meta: names(pathTo(item.id, upper).slice(0, -1)),
                lowerId: centerId,
              })
            )
          )}
        {orderedBranches(center).map((b) => {
          const props = dropProps(b.id, centerId, b.id, b.kind);
          const empty = b.itemIds.length === 0;
          return (
            <SidebarGroup
              key={b.id}
              title={b.title}
              count={b.itemIds.length}
              note={b.kind === "related" ? t("map.kindRelated") : empty ? t("map.emptyBranch") : undefined}
              open={isOpen(b.id)}
              onToggle={() => setOpen(b.id, !isOpen(b.id))}
              headerProps={{
                ...props,
                className: renderBranchHeaderClass(props.className, b.kind, empty),
                "data-outline-branch": b.title,
                "data-branch-kind": b.kind,
              }}
              actions={branchMenu && menu(b.title, branchMenu(center.id, b.id))}
              buttons={addButton(center, b.title, b.id)}
            >
              {b.itemIds.map((id) => {
                const item = byId.get(id);
                return (
                  item &&
                  row(item, `${b.id}/${id}`, {
                    meta: b.kind === "child" ? sharedParents(item) || undefined : undefined,
                    place: { id: b.id, ownerId: centerId },
                  })
                );
              })}
            </SidebarGroup>
          );
        })}
        {linked.length > 0 &&
          section(
            "linked",
            labels.linkedFrom,
            linked.length,
            linked.map((item) => row(item, `linked/${item.id}`, {}))
          )}
        {!hasBelow(center) && (
          <div className="dir-empty muted kg-outline-empty">
            {labels.noneBelow}
            {onAdd && (
              <button type="button" onClick={() => onAdd(center.id)}>
                {labels.addItem}
              </button>
            )}
          </div>
        )}
        {onCreateBranch && (
          <button
            type="button"
            className="kg-outline-add-branch"
            onClick={() => onCreateBranch(center.id)}
          >
            + {labels.newBranch || t("map.newBranch")}
          </button>
        )}
      </>
    );
  };

  const renderCardNode = (
    item: MapItem,
    key: string,
    place: PlaceRef | undefined,
    ancestors: Set<string>,
    depth: number
  ): React.ReactNode => {
    const shared = sharedParents(item) || undefined;
    if (!hasBranches(item) || ancestors.has(item.id)) {
      return row(item, key, { meta: shared, place, isPlace: true });
    }
    const nextAncestors = new Set(ancestors);
    nextAncestors.add(item.id);
    const open = isOpen(key, pathKeys.includes(key));
    const isCenter = item.id === centerId;
    const selected = isCenter && place?.ownerId === ownerOnPath;
    const props = dropProps(key, item.id);
    const level: "section" | "folder" | "group" =
      depth === 0 ? "section" : depth === 1 ? "folder" : "group";
    const count = belowOf(item, byId).size;
    return (
      <SidebarGroup
        key={key}
        level={level}
        title={item.title}
        count={count}
        note={shared}
        tooltip={tooltip(item)}
        open={open}
        onToggle={() => setOpen(key, !open)}
        onOpen={() => go(item, place)}
        onPress={press && ((e) => press(e, item, place))}
        selected={selected}
        headerProps={{
          ...props,
          className: `${props.className} ${isCenter && !selected ? "is-same" : ""}`,
          "data-outline-card": item.title,
        }}
        actions={itemMenu && menu(item.title, itemMenu(item.id, place))}
        buttons={addButton(item, item.title)}
      >
        {open &&
          orderedBranches(item).map((b) => {
            const branchKey = `${key}/br/${b.id}`;
            const branchOpen = isOpen(branchKey, pathKeys.includes(branchKey));
            const branchProps = dropProps(branchKey, item.id, b.id, b.kind);
            const empty = b.itemIds.length === 0;
            return (
              <SidebarGroup
                key={branchKey}
                level="group"
                title={b.title}
                count={b.itemIds.length}
                note={b.kind === "related" ? t("map.kindRelated") : empty ? t("map.emptyBranch") : undefined}
                open={branchOpen}
                onToggle={() => setOpen(branchKey, !branchOpen)}
                headerProps={{
                  ...branchProps,
                  className: renderBranchHeaderClass(branchProps.className, b.kind, empty),
                  "data-outline-branch": b.title,
                  "data-branch-kind": b.kind,
                }}
                actions={branchMenu && menu(b.title, branchMenu(item.id, b.id))}
                buttons={addButton(item, b.title, b.id)}
              >
                {branchOpen &&
                  b.itemIds.map((id) => {
                    const childItem = byId.get(id);
                    if (!childItem) return null;
                    const childKey = `${branchKey}/${id}`;
                    const childPlace: PlaceRef = { id: b.id, ownerId: item.id };
                    if (b.kind === "related" || nextAncestors.has(id)) {
                      return row(childItem, childKey, {
                        meta: b.kind === "child" ? sharedParents(childItem) || undefined : undefined,
                        place: childPlace,
                        isPlace: b.kind === "child",
                      });
                    }
                    return renderCardNode(childItem, childKey, childPlace, nextAncestors, depth + 1);
                  })}
              </SidebarGroup>
            );
          })}
      </SidebarGroup>
    );
  };

  const looseGroup = (
    <SidebarGroup
      key="loose"
      title={t("map.noParent")}
      count={loose.length}
      open={isOpen("loose")}
      onToggle={() => setOpen("loose", !isOpen("loose"))}
    >
      {loose.map((item) => row(item, `loose/${item.id}`, { isPlace: true }))}
    </SidebarGroup>
  );

  const renderToSort = () => {
    const alike = alikeGroups.filter((group) => group.some(isShown));
    const count = new Set(alike.flat()).size;
    const showsLoose = !topic && loose.length > 0;
    if (!showsLoose && count === 0) return null;
    return (
      <>
        {showsLoose && looseGroup}
        {count > 0 && (
          <SidebarGroup
            title={t("map.maybeSame")}
            count={count}
            open={isOpen("similar")}
            onToggle={() => setOpen("similar", !isOpen("similar"))}
          >
            {alike.flatMap((group, i) =>
              group.map((item) =>
                row(item, `similar/${i}/${item.id}`, {
                  meta: [
                    t("map.sameAs", {
                      titles: group.filter((c) => c !== item).map((c) => c.title).join("、"),
                    }),
                    parentSummary(item),
                  ].join(" · "),
                })
              )
            )}
          </SidebarGroup>
        )}
      </>
    );
  };

  const renderFound = () => {
    const found = searchItems(items, query).filter(isShown);
    const rows = found.map((item) => row(item, `found/${item.id}`, { meta: parentSummary(item) }));
    if (!searchTexts) return rows.length > 0 ? rows : null;
    // Until the answer for what is typed now has come, only the names are known.
    if (inTexts.query !== query) return rows;
    const named = new Set(found.map((item) => item.id));
    const hits = inTexts.hits.flatMap((hit) => {
      const item = byId.get(hit.id);
      return item && !named.has(item.id) && isShown(item) ? [{ item, hit }] : [];
    });
    if (hits.length === 0) return rows.length > 0 ? rows : null;
    return (
      <>
        {rows.length > 0 ? rows : <div className="side-found-note muted">{t("map.noNameMatch")}</div>}
        <div className="side-found-note muted">{t("map.inTexts", { count: hits.length })}</div>
        {hits.map(({ item, hit }) =>
          row(item, `text/${item.id}`, {
            meta: (
              <span className="side-found-text">
                {hit.before}
                <mark>{hit.match}</mark>
                {hit.after}
              </span>
            ),
          })
        )}
      </>
    );
  };

  const renderList = () => {
    if (query.trim()) return renderFound();
    if (!showsAll) return renderCurrent();
    if (similar && scope === "toSort") return renderToSort();
    const shownTopics = topics.filter((g) => !topic || g === topic);
    const showsLoose = !topic && loose.length > 0;
    if (shownTopics.length === 0 && !showsLoose) return null;
    return (
      <>
        {shownTopics.map((g) => renderCardNode(g.item, g.key, undefined, new Set(), 0))}
        {showsLoose && looseGroup}
      </>
    );
  };

  const mark = (item: MapItem, shape: "square" | "circle") => (
    <button
      key={item.id}
      type="button"
      className={`dir-shape-${shape} ${item.id === path[0] ? "is-active" : ""}`}
      title={item.title}
      aria-label={item.title}
      onClick={() => onEnter(item.id)}
    />
  );
  // A module with one topic and nothing to sort needs no filters.
  const showsTopicFilter = showsAll && (Boolean(similar) || topics.length > 1);

  return (
    <>
      <SidebarFrame
        title={t("map.outline")}
        collapsed={collapsed}
        width={width}
        hoverExpand={hoverExpand}
        onToggleCollapsed={onToggleCollapsed}
        onWidthChange={onWidthChange}
        actions={
          onCreate && (
            <button
              type="button"
              className="icon-btn-utility"
              title={labels.newItem}
              aria-label={labels.newItem}
              onClick={onCreate}
            >
              +
            </button>
          )
        }
        collapsedList={
          <>
            {topics.map((g) => mark(g.item, "square"))}
            {loose.map((item) => mark(item, "circle"))}
          </>
        }
      >
        <div className="side-filters">
          {header}
          <input
            type="search"
            className="side-list-search"
            placeholder={t("map.search")}
            aria-label={t("map.search")}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Escape") setQuery("");
            }}
          />
          {showsTopicFilter && (
            <div className="side-filter-row">
              <CustomSelect
                compact
                ariaLabel={t("map.topic")}
                value={topic?.item.id ?? ""}
                options={[
                  { value: "", label: t("map.allTopics") },
                  ...topics.map((g) => ({ value: g.item.id, label: g.item.title })),
                ]}
                onChange={setTopicId}
              />
              {similar && (
                <CustomSelect
                  compact
                  ariaLabel={labels.scope}
                  value={scope}
                  options={[
                    { value: "all", label: labels.allItems },
                    { value: "toSort", label: t("map.toSort") },
                  ]}
                  onChange={(value) => setScope(value as "all" | "toSort")}
                />
              )}
            </div>
          )}
          {hasCenter && (
            <SidebarViewSwitch
              label={t("map.view")}
              value={view}
              options={[
                { value: "current", label: labels.current },
                { value: "all", label: t("map.viewAll") },
              ]}
              onChange={setView}
            />
          )}
        </div>
        <div ref={listRef} className={`side-list kg-outline ${drag ? "is-filing" : ""}`}>
          {renderList() ?? <div className="dir-empty muted">{labels.noMatch}</div>}
        </div>
        {footer}
      </SidebarFrame>
      {drag &&
        createPortal(
          <div className="dir-drag-ghost kg-drag-label" style={{ left: drag.x + 12, top: drag.y + 12 }}>
            {drag.item.title}
          </div>,
          document.body
        )}
      {choice && (
        <PopupMenu
          anchor={{ left: choice.x, top: choice.y, bottom: choice.y }}
          onClose={() => setChoice(null)}
          items={[
            { id: "move", label: t("map.moveHere"), onSelect: () => onDrop?.(choice.drop) },
            {
              id: "both",
              label: labels.alsoHere ?? "",
              onSelect: () => onDrop?.({ ...choice.drop, fromBranchId: undefined }),
            },
          ]}
        />
      )}
    </>
  );
};
