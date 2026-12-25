import React, { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import type { FolderItem } from "../../api";
import { useI18n } from "../../i18n";
import { ConfirmModal } from "../ConfirmModal";
import { ModalDialog } from "../ModalDialog";
import { RenameModal } from "../RenameModal";
import "./gridNavigator.css";
import { picked, useDragPick } from "./useDragPick";
import { NewFolderIcon, PencilIcon } from "./icons";
import type { NavigationItem, NavigationRegistration } from "./types";
import { useFolderBoard, type DropPosition } from "./useFolderBoard";

export interface GridSelection {
  itemIds: Set<string>;
  folderIds: Set<string>;
}

/** Checked items and folders; ids that no longer exist drop out by themselves. */
export function useGridSelection(
  items: NavigationItem[],
  folders: FolderItem[]
): [GridSelection, (next: GridSelection) => void] {
  const [stored, setStored] = useState<GridSelection>(() => ({
    itemIds: new Set(),
    folderIds: new Set(),
  }));
  const current = useMemo(
    () => ({
      itemIds: new Set(items.filter((i) => stored.itemIds.has(i.id)).map((i) => i.id)),
      folderIds: new Set(
        folders.filter((f) => stored.folderIds.has(f.id)).map((f) => f.id)
      ),
    }),
    [items, folders, stored]
  );
  return [current, setStored];
}

export interface GridNavigatorProps<T extends NavigationItem> {
  config: NavigationRegistration<T>;
  selection: GridSelection;
  onSelectionChange: (next: GridSelection) => void;
  /** Double click, or Enter on a focused card. */
  onOpen: (id: string) => void;
  /** Throw to keep the rename dialog open and show the message. */
  onRenameItem: (id: string, name: string) => Promise<void>;
  renameItemTitle: string;
  /** "3 quizzes" and the like. */
  formatItemCount: (count: number | string) => string;
  /** Hides items that do not match. Folders stay when an item in them matches. */
  filter?: { matchesItem: (item: T) => boolean; matchesFolder: (f: FolderItem) => boolean };
  /** Splits top-level items under headings. */
  groupBy?: (item: T) => string;
  /** Search and filter controls. */
  filterBar?: React.ReactNode;
  /** Buttons for the checked items; `disabled` rules are up to the module. */
  itemActions?: React.ReactNode;
  itemDangerActions?: React.ReactNode;
  busy?: boolean;
  renderCardBody: (item: T) => React.ReactNode;
  renderCardFooter: (item: T) => React.ReactNode;
  /** Second line of an item inside an opened folder. */
  renderRowMeta: (item: T) => React.ReactNode;
  /** Icon buttons of an item; shown on cards and on folder rows. */
  renderItemTools?: (item: T) => React.ReactNode;
  renderFolderFooter?: (items: T[]) => React.ReactNode;
}

interface DragPayload {
  folderIds: string[];
  itemIds: string[];
  label: string;
}

type DropTarget =
  | { kind: "folder-into"; folderId: string }
  | { kind: "folder-order"; folderId: string; position: DropPosition }
  | { kind: "item-order"; itemId: string; folderId: string; position: DropPosition }
  | { kind: "top-level" };

interface DragState {
  payload: DragPayload;
  x: number;
  y: number;
  target: DropTarget | null;
}

const stop = (e: React.SyntheticEvent) => e.stopPropagation();

const cx = (...names: Array<string | false | undefined>) => names.filter(Boolean).join(" ");

function toggled(set: Set<string>, id: string): Set<string> {
  const next = new Set(set);
  if (!next.delete(id)) next.add(id);
  return next;
}

/**
 * Framework navigation view "grid": folder tiles and item cards with shared
 * selection, drag and drop, and folder management. Modules only fill the cards.
 */
export function GridNavigator<T extends NavigationItem>({
  config,
  selection,
  onSelectionChange,
  onOpen,
  onRenameItem,
  renameItemTitle,
  formatItemCount,
  filter,
  groupBy,
  filterBar,
  itemActions,
  itemDangerActions,
  busy = false,
  renderCardBody,
  renderCardFooter,
  renderRowMeta,
  renderItemTools,
  renderFolderFooter,
}: GridNavigatorProps<T>): React.ReactElement {
  const { t } = useI18n();
  const board = useFolderBoard<T>({
    moduleType: config.moduleType,
    folders: config.folders,
    items: config.items,
    onChanged: config.onFoldersChanged,
  });
  const { sortedFolders, sortedItems, itemsByFolder, ungrouped } = board;

  const [openFolderIds, setOpenFolderIds] = useState<Set<string>>(() => new Set());
  const [error, setError] = useState("");
  const [creatingFolder, setCreatingFolder] = useState(false);
  const [renameTarget, setRenameTarget] = useState<{
    kind: "folder" | "item";
    id: string;
    name: string;
  } | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<FolderItem | null>(null);
  const [moveOpen, setMoveOpen] = useState(false);
  const [moveTargetId, setMoveTargetId] = useState("");
  const [moving, setMoving] = useState(false);

  const run = async (action: () => Promise<void>) => {
    setError("");
    try {
      await action();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  // Selection -------------------------------------------------------------

  const { itemIds: checkedItemIds, folderIds: checkedFolderIds } = selection;
  const checkedCount = checkedItemIds.size + checkedFolderIds.size;
  const onlyFolder =
    checkedFolderIds.size === 1
      ? sortedFolders.find((f) => checkedFolderIds.has(f.id)) ?? null
      : null;

  const selectOnlyItem = (id: string) => {
    onSelectionChange({ itemIds: new Set([id]), folderIds: new Set() });
    config.onSelect(id);
  };
  const selectOnlyFolder = (id: string) => {
    onSelectionChange({ itemIds: new Set(), folderIds: new Set([id]) });
    config.onSelect("");
  };
  const clearSelection = () => {
    onSelectionChange({ itemIds: new Set(), folderIds: new Set() });
    config.onSelect("");
  };
  const clearOnBackground = (e: React.MouseEvent) => {
    if (e.target === e.currentTarget) clearSelection();
  };

  // A box drawn over cards and rows ticks them; their ids say which of the two they are.
  const dragPick = useDragPick((ids, on) => {
    const of = (kind: string) =>
      ids.filter((id) => id.startsWith(`${kind}:`)).map((id) => id.slice(kind.length + 1));
    onSelectionChange({
      itemIds: picked(checkedItemIds, of("item"), on),
      folderIds: picked(checkedFolderIds, of("folder"), on),
    });
  });

  // Drag and drop ---------------------------------------------------------

  const [drag, setDrag] = useState<DragState | null>(null);
  const dragRef = useRef<DragState | null>(null);
  const isDragging = drag !== null;

  const updateDrag = (next: DragState | null) => {
    dragRef.current = next;
    setDrag(next);
  };

  const startDrag = (e: React.PointerEvent, kind: "folder" | "item", id: string) => {
    if (e.button !== 0) return;
    e.preventDefault();
    e.stopPropagation();
    const dragsSelection = (kind === "folder" ? checkedFolderIds : checkedItemIds).has(id);
    const folderIds = dragsSelection ? [...checkedFolderIds] : kind === "folder" ? [id] : [];
    const itemIds = dragsSelection ? [...checkedItemIds] : kind === "item" ? [id] : [];
    const count = folderIds.length + itemIds.length;
    const name =
      kind === "folder"
        ? sortedFolders.find((f) => f.id === id)?.name
        : sortedItems.find((it) => it.id === id)?.title;
    updateDrag({
      payload: {
        folderIds,
        itemIds,
        label: count > 1 ? t("gridNav.dragCount", { count }) : name ?? "",
      },
      x: e.clientX,
      y: e.clientY,
      target: null,
    });
  };

  const findDropTarget = (x: number, y: number, payload: DragPayload): DropTarget | null => {
    const hits = document
      .elementsFromPoint(x, y)
      .filter((el): el is HTMLElement => el instanceof HTMLElement);
    const half = (el: HTMLElement, axis: "x" | "y"): DropPosition => {
      const r = el.getBoundingClientRect();
      const before = axis === "x" ? x < r.left + r.width / 2 : y < r.top + r.height / 2;
      return before ? "before" : "after";
    };
    const folderHit = hits.find(
      (el) => el.dataset.gridFolder && !payload.folderIds.includes(el.dataset.gridFolder)
    );

    if (payload.itemIds.length === 0) {
      return folderHit
        ? {
            kind: "folder-order",
            folderId: folderHit.dataset.gridFolder!,
            position: half(folderHit, "x"),
          }
        : null;
    }

    // Rows inside an opened folder win over the folder tile around them.
    const itemHit = hits.find((el) => el.dataset.gridItem);
    if (itemHit) {
      const itemId = itemHit.dataset.gridItem!;
      if (payload.itemIds.includes(itemId)) return null;
      const folderId = itemHit.dataset.gridItemFolder ?? "";
      return {
        kind: "item-order",
        itemId,
        folderId,
        position: half(itemHit, folderId ? "y" : "x"),
      };
    }
    if (folderHit) return { kind: "folder-into", folderId: folderHit.dataset.gridFolder! };

    const leavesFolder = payload.itemIds.some((id) => !ungrouped.some((it) => it.id === id));
    return leavesFolder && hits.some((el) => el.dataset.gridTopLevel === "1")
      ? { kind: "top-level" }
      : null;
  };

  const commitDrop = ({ payload, target }: DragState) => {
    if (!target) return;
    void run(async () => {
      if (target.kind === "folder-order") {
        await board.moveFolders(payload.folderIds, target.folderId, target.position);
      } else if (target.kind === "item-order") {
        await board.moveItems(
          payload.itemIds,
          target.folderId,
          target.itemId,
          target.position
        );
      } else {
        await board.moveItems(
          payload.itemIds,
          target.kind === "folder-into" ? target.folderId : ""
        );
      }
    });
  };

  // Window listeners outlive renders during a drag, so they go through a ref.
  const dragHandlersRef = useRef({ findDropTarget, commitDrop });
  dragHandlersRef.current = { findDropTarget, commitDrop };

  useEffect(() => {
    if (!isDragging) return;
    const onMove = (e: PointerEvent) => {
      const current = dragRef.current;
      if (!current) return;
      updateDrag({
        payload: current.payload,
        x: e.clientX,
        y: e.clientY,
        target: dragHandlersRef.current.findDropTarget(
          e.clientX,
          e.clientY,
          current.payload
        ),
      });
    };
    const onUp = () => {
      const current = dragRef.current;
      updateDrag(null);
      if (current) dragHandlersRef.current.commitDrop(current);
    };
    const onCancel = () => updateDrag(null);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") updateDrag(null);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onCancel);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onCancel);
      window.removeEventListener("keydown", onKey);
    };
  }, [isDragging]);

  const target = drag?.target ?? null;
  const itemDropClass = (id: string) =>
    target?.kind === "item-order" && target.itemId === id
      ? `is-drop-${target.position}`
      : undefined;
  const folderDropClass = (id: string) => {
    if (target?.kind === "folder-into" && target.folderId === id) return "is-drop-into";
    return target?.kind === "folder-order" && target.folderId === id
      ? `is-drop-${target.position}`
      : undefined;
  };

  // Shared pieces ---------------------------------------------------------

  const renderDragHandle = (kind: "folder" | "item", id: string) => (
    <button
      type="button"
      className="snap-drag-triangle grid-nav-drag"
      tabIndex={-1}
      title={t("dir.dragHint")}
      aria-label={t("dir.dragHint")}
      onPointerDown={(e) => startDrag(e, kind, id)}
      onClick={stop}
      onDoubleClick={stop}
    />
  );

  const renderRenameButton = (kind: "folder" | "item", id: string, name: string) => {
    const label = kind === "folder" ? t("dir.renameFolder") : renameItemTitle;
    return (
      <button
        type="button"
        className="grid-nav-icon-btn"
        title={label}
        aria-label={label}
        onClick={(e) => {
          e.stopPropagation();
          setRenameTarget({ kind, id, name });
        }}
        onDoubleClick={stop}
      >
        <PencilIcon />
      </button>
    );
  };

  const renderCheckbox = (kind: "folder" | "item", id: string, name: string) => (
    <input
      type="checkbox"
      data-tick="row"
      className="grid-nav-checkbox"
      checked={(kind === "folder" ? checkedFolderIds : checkedItemIds).has(id)}
      aria-label={name}
      onClick={stop}
      onDoubleClick={stop}
      onChange={() =>
        onSelectionChange(
          kind === "folder"
            ? { itemIds: checkedItemIds, folderIds: toggled(checkedFolderIds, id) }
            : { itemIds: toggled(checkedItemIds, id), folderIds: checkedFolderIds }
        )
      }
    />
  );

  const openOnEnter = (open: () => void) => (e: React.KeyboardEvent) => {
    if (e.key === "Enter" && e.target === e.currentTarget) open();
  };

  // Cards -----------------------------------------------------------------

  const isItemActive = (id: string) => id === config.activeId || checkedItemIds.has(id);

  const renderItemCard = (item: T) => (
    <div
      key={item.id}
      data-grid-item={item.id}
      data-pick-id={`item:${item.id}`}
      tabIndex={0}
      className={cx(
        "panel grid-nav-card",
        isItemActive(item.id) && "is-active",
        drag?.payload.itemIds.includes(item.id) && "is-dragging",
        itemDropClass(item.id)
      )}
      onClick={() => selectOnlyItem(item.id)}
      onDoubleClick={() => onOpen(item.id)}
      onKeyDown={openOnEnter(() => onOpen(item.id))}
    >
      {renderDragHandle("item", item.id)}
      <div className="grid-nav-card-header">
        <div className="grid-nav-title-row">
          <strong className="grid-nav-card-title" title={item.title}>
            {item.title}
          </strong>
          {renderRenameButton("item", item.id, item.title)}
        </div>
        {item.badgeText && (
          <span className={item.badgeClass || "badge"}>{item.badgeText}</span>
        )}
        {renderCheckbox("item", item.id, item.title)}
      </div>
      {renderCardBody(item)}
      <div className="grid-nav-card-footer">
        <div className="grid-nav-tools">{renderItemTools?.(item)}</div>
        <div className="grid-nav-card-meta">{renderCardFooter(item)}</div>
      </div>
    </div>
  );

  const renderFolderRow = (item: T, folderId: string) => (
    <div
      key={item.id}
      data-grid-item={item.id}
      data-grid-item-folder={folderId}
      data-pick-id={`item:${item.id}`}
      tabIndex={0}
      className={cx(
        "grid-nav-row",
        isItemActive(item.id) && "is-active",
        drag?.payload.itemIds.includes(item.id) && "is-dragging",
        itemDropClass(item.id)
      )}
      onClick={() => selectOnlyItem(item.id)}
      onDoubleClick={() => onOpen(item.id)}
      onKeyDown={openOnEnter(() => onOpen(item.id))}
    >
      {renderDragHandle("item", item.id)}
      <div className="grid-nav-row-info">
        <div className="grid-nav-title-row">
          <span className="grid-nav-row-title" title={item.title}>
            {item.title}
          </span>
          {renderRenameButton("item", item.id, item.title)}
        </div>
        <span className="grid-nav-row-meta">{renderRowMeta(item)}</span>
      </div>
      {renderItemTools?.(item)}
      {renderCheckbox("item", item.id, item.title)}
    </div>
  );

  const renderFolderTile = (folder: FolderItem, shown: T[], total: number) => {
    const isOpen = openFolderIds.has(folder.id);
    const toggleOpen = () => setOpenFolderIds((prev) => toggled(prev, folder.id));
    const count = shown.length === total ? total : `${shown.length}/${total}`;
    const shell = {
      "data-grid-folder": folder.id,
      className: cx(
        "panel grid-nav-card",
        isOpen && "grid-nav-card--open",
        checkedFolderIds.has(folder.id) && "is-active",
        drag?.payload.folderIds.includes(folder.id) && "is-dragging",
        folderDropClass(folder.id)
      ),
    };

    if (isOpen) {
      return (
        <div key={folder.id} {...shell}>
          {renderDragHandle("folder", folder.id)}
          <div
            className="grid-nav-folder-bar"
            data-pick-id={`folder:${folder.id}`}
            onClick={() => selectOnlyFolder(folder.id)}
            onDoubleClick={toggleOpen}
          >
            <button
              type="button"
              className="grid-nav-icon-btn"
              title={t("gridNav.collapseFolder")}
              aria-label={t("gridNav.collapseFolder")}
              aria-expanded
              onClick={(e) => {
                e.stopPropagation();
                toggleOpen();
              }}
            >
              <svg width="12" height="12" viewBox="0 0 24 24" aria-hidden="true">
                <polygon points="4,7 20,7 12,18" fill="currentColor" />
              </svg>
            </button>
            <div className="grid-nav-title-row">
              <span className="grid-nav-folder-bar-title" title={folder.name}>
                {folder.name}
              </span>
              {renderRenameButton("folder", folder.id, folder.name)}
            </div>
            <span className="muted">{count}</span>
            {renderCheckbox("folder", folder.id, folder.name)}
          </div>
          <div className="grid-nav-folder-rows">
            {shown.length === 0 ? (
              <div className="muted grid-nav-folder-empty">
                {total > 0 ? t("gridNav.noMatch") : t("gridNav.emptyFolder")}
              </div>
            ) : (
              shown.map((item) => renderFolderRow(item, folder.id))
            )}
          </div>
        </div>
      );
    }

    return (
      <div
        key={folder.id}
        {...shell}
        data-pick-id={`folder:${folder.id}`}
        tabIndex={0}
        onClick={() => selectOnlyFolder(folder.id)}
        onDoubleClick={toggleOpen}
        onKeyDown={openOnEnter(toggleOpen)}
      >
        {renderDragHandle("folder", folder.id)}
        <div className="grid-nav-card-header">
          <svg
            className="grid-nav-folder-icon"
            width="32"
            height="26"
            viewBox="0 0 32 26"
            aria-hidden="true"
          >
            <path
              d="M1.5 3.5H12.5L15 6.5H30.5V24.5H1.5V3.5Z"
              fill="currentColor"
              fillOpacity="0.18"
              stroke="currentColor"
              strokeWidth="2"
            />
          </svg>
          {renderCheckbox("folder", folder.id, folder.name)}
        </div>
        <div className="grid-nav-title-row">
          <strong className="grid-nav-folder-name" title={folder.name}>
            {folder.name}
          </strong>
          {renderRenameButton("folder", folder.id, folder.name)}
        </div>
        <div className="grid-nav-card-footer grid-nav-card-footer--ruled">
          <span>{formatItemCount(count)}</span>
          <div className="grid-nav-card-meta">{renderFolderFooter?.(shown)}</div>
        </div>
      </div>
    );
  };

  // Filtering and grouping ------------------------------------------------

  const visible = (list: T[]) => (filter ? list.filter(filter.matchesItem) : list);
  const folderTiles = sortedFolders
    .map((folder) => {
      const all = itemsByFolder.get(folder.id) ?? [];
      return { folder, shown: visible(all), total: all.length };
    })
    .filter(
      ({ folder, shown }) => !filter || shown.length > 0 || filter.matchesFolder(folder)
    )
    .map(({ folder, shown, total }) => renderFolderTile(folder, shown, total));

  const topItems = visible(ungrouped);
  const groups = new Map<string, T[]>();
  if (groupBy) {
    for (const item of topItems) {
      const key = groupBy(item);
      groups.set(key, [...(groups.get(key) ?? []), item]);
    }
  }

  const renderGroup = (heading: string, cards: React.ReactNode[]) =>
    cards.length > 0 && (
      <section key={heading} className="grid-nav-group">
        <div className="grid-nav-group-heading">
          {heading} <span className="muted">({cards.length})</span>
        </div>
        <div className="grid-nav-grid" onClick={clearOnBackground}>
          {cards}
        </div>
      </section>
    );

  const shownItemCount = visible(sortedItems).length;
  const selectionText =
    checkedCount === 0
      ? t("gridNav.noneSelected")
      : t("gridNav.selected", {
          what: [
            checkedItemIds.size > 0 && formatItemCount(checkedItemIds.size),
            checkedFolderIds.size > 0 &&
              t("gridNav.folderCount", { count: checkedFolderIds.size }),
          ]
            .filter(Boolean)
            .join(" · "),
        });

  return (
    <section className="panel grid-nav-panel">
      <div className="panel-header-bar grid-nav-header">
        <div className="grid-nav-title-row">
          <h3>{config.title}</h3>
          <span className="badge">
            {filter
              ? `${shownItemCount}/${config.items.length}`
              : config.items.length}
          </span>
        </div>
        <div className="action-bar-nowrap">
          <button
            type="button"
            className="icon-btn-utility dir-new-folder-btn"
            title={t("dir.newFolder")}
            aria-label={t("dir.newFolder")}
            onClick={() => setCreatingFolder(true)}
          >
            <NewFolderIcon />
          </button>
          {config.onCreateItemClick && (
            <button
              type="button"
              className="icon-btn-utility"
              title={config.createItemTitle}
              aria-label={config.createItemTitle}
              onClick={config.onCreateItemClick}
            >
              +
            </button>
          )}
        </div>
      </div>

      {config.createFormNode}

      {filterBar && <div className="grid-nav-filter-bar">{filterBar}</div>}

      <div className="grid-nav-toolbar">
        <div className="grid-nav-selection">
          <span className={checkedCount > 0 ? "is-active" : undefined}>{selectionText}</span>
          {checkedCount > 0 && (
            <button type="button" className="grid-nav-btn" onClick={clearSelection}>
              {t("gridNav.clearSelection")}
            </button>
          )}
        </div>
        <div className="grid-nav-actions">
          {itemActions}
          <span className="grid-nav-divider" aria-hidden="true" />
          <button
            type="button"
            className="grid-nav-btn"
            disabled={checkedItemIds.size === 0 || busy}
            onClick={() => {
              setMoveTargetId(sortedFolders[0]?.id ?? "");
              setMoveOpen(true);
            }}
          >
            {t("gridNav.moveToFolder")}
          </button>
          {itemDangerActions}
          <button
            type="button"
            className="danger grid-nav-btn"
            disabled={!onlyFolder || busy}
            onClick={() => setDeleteTarget(onlyFolder)}
          >
            {t("dir.deleteFolder")}
          </button>
        </div>
      </div>

      {error && <div className="status-inline status-inline--error">{error}</div>}

      <div
        ref={dragPick}
        data-grid-top-level="1"
        className={cx("grid-nav-scroll", target?.kind === "top-level" && "is-drop-into")}
        onClick={clearOnBackground}
      >
        {folderTiles.length === 0 && topItems.length === 0 ? (
          <div className="muted">
            {filter && config.items.length > 0 ? t("gridNav.noMatch") : config.emptyText}
          </div>
        ) : groupBy ? (
          <>
            {renderGroup(t("gridNav.folders"), folderTiles)}
            {Array.from(groups, ([key, list]) => renderGroup(key, list.map(renderItemCard)))}
          </>
        ) : (
          <div className="grid-nav-grid" onClick={clearOnBackground}>
            {folderTiles}
            {topItems.map(renderItemCard)}
          </div>
        )}
      </div>

      {drag &&
        createPortal(
          <div
            className="dir-drag-ghost"
            style={{
              position: "fixed",
              left: drag.x + 12,
              top: drag.y + 12,
              pointerEvents: "none",
              zIndex: 300,
            }}
          >
            {drag.payload.label}
          </div>,
          document.body
        )}

      <RenameModal
        open={creatingFolder}
        title={t("dir.newFolder")}
        fieldLabel={t("dir.folderPlaceholder")}
        currentName=""
        onCancel={() => setCreatingFolder(false)}
        onConfirm={async (name) => {
          await board.createFolder(name);
          setCreatingFolder(false);
        }}
      />
      <RenameModal
        open={renameTarget !== null}
        title={renameTarget?.kind === "folder" ? t("dir.renameFolder") : renameItemTitle}
        currentName={renameTarget?.name ?? ""}
        onCancel={() => setRenameTarget(null)}
        onConfirm={async (name) => {
          if (!renameTarget) return;
          if (renameTarget.kind === "folder") await board.renameFolder(renameTarget.id, name);
          else await onRenameItem(renameTarget.id, name);
          setRenameTarget(null);
        }}
      />
      <ConfirmModal
        open={deleteTarget !== null}
        title={t("dir.deleteFolder")}
        message={t("dir.deleteFolderMsg")}
        detail={deleteTarget?.name}
        confirmLabel={t("common.delete")}
        onCancel={() => setDeleteTarget(null)}
        onConfirm={() => {
          const folder = deleteTarget;
          setDeleteTarget(null);
          if (folder) void run(() => board.deleteFolder(folder.id));
        }}
      />
      <ModalDialog
        open={moveOpen}
        title={t("gridNav.moveToFolder")}
        busy={moving}
        className="modal-dialog--narrow"
        onClose={() => setMoveOpen(false)}
        footer={
          <>
            <button type="button" disabled={moving} onClick={() => setMoveOpen(false)}>
              {t("common.cancel")}
            </button>
            <button
              type="button"
              className="primary"
              disabled={moving}
              onClick={async () => {
                setMoving(true);
                await run(() => board.moveItems([...checkedItemIds], moveTargetId));
                setMoving(false);
                setMoveOpen(false);
              }}
            >
              {t("common.confirm")}
            </button>
          </>
        }
      >
        <div className="grid-nav-move-list" role="radiogroup" aria-label={t("gridNav.moveToFolder")}>
          {[{ id: "", name: t("dir.ungrouped") }, ...sortedFolders].map((f) => (
            <button
              key={f.id}
              type="button"
              role="radio"
              aria-checked={moveTargetId === f.id}
              className={cx("grid-nav-move-option", moveTargetId === f.id && "is-active")}
              onClick={() => setMoveTargetId(f.id)}
            >
              {f.name}
            </button>
          ))}
        </div>
      </ModalDialog>
    </section>
  );
}
