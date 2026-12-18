import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api, FolderItem } from "../../api";
import { useI18n } from "../../i18n";
import { clampSidebarWidth, WorkspaceSortMode } from "../../settings/appSettings";
import { ConfirmModal } from "../ConfirmModal";
import type { DirectoryItem, DirectorySidebarRegistration } from "./types";

export interface DirectorySidebarProps {
  config: DirectorySidebarRegistration | null;
  collapsed: boolean;
  width: number;
  onToggleCollapsed: () => void;
  onWidthChange: (w: number) => void;
}

type DragPayload =
  | { kind: "folder"; id: string; label: string }
  | { kind: "item"; id: string; label: string };

type DropTarget =
  | { kind: "folder"; id: string }
  | { kind: "item"; id: string }
  | { kind: "ungrouped" };

const COLLAPSED_SIDEBAR_WIDTH = 48;

const NewFolderIcon: React.FC = () => (
  <svg
    width="15"
    height="15"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="2.2"
    strokeLinecap="square"
    strokeLinejoin="miter"
    aria-hidden="true"
  >
    <path d="M3 6h7l2 2h9v11H3V6z" />
    <path d="M12 11v5M9.5 13.5h5" />
  </svg>
);

export const DirectorySidebar: React.FC<DirectorySidebarProps> = ({
  config,
  collapsed,
  width,
  onToggleCollapsed,
  onWidthChange,
}) => {
  const { t } = useI18n();

  // Hover-expanding mirrors LeftModuleRail unless explicitly disabled by module.
  const [hovered, setHovered] = useState(false);
  const hoverEnabled = !config?.disableHoverExpand;
  const effectiveCollapsed = collapsed && !(hoverEnabled && hovered);

  const [sortMenuOpen, setSortMenuOpen] = useState(false);
  const [newFolderOpen, setNewFolderOpen] = useState(false);
  const [newFolderName, setNewFolderName] = useState("");
  const [creatingFolder, setCreatingFolder] = useState(false);

  const [renamingFolderId, setRenamingFolderId] = useState<string | null>(null);
  const [renameValue, setRenameValue] = useState("");
  const [deleteTargetFolder, setDeleteTargetFolder] = useState<FolderItem | null>(
    null
  );

  const [draggingSplit, setDraggingSplit] = useState(false);
  const [dragPayload, setDragPayload] = useState<DragPayload | null>(null);
  const [dropTarget, setDropTarget] = useState<DropTarget | null>(null);
  const [ghostPos, setGhostPos] = useState<{ x: number; y: number } | null>(null);

  const sortRef = useRef<HTMLDivElement | null>(null);
  const sidebarRef = useRef<HTMLElement | null>(null);
  const dragRef = useRef<{
    payload: DragPayload;
    startX: number;
    startY: number;
    started: boolean;
  } | null>(null);
  const dropTargetRef = useRef<DropTarget | null>(null);

  useEffect(() => {
    if (!collapsed || !config) setHovered(false);
  }, [collapsed, config]);

  // Switching views hides one subtree (inert + visibility), so release focus
  // instead of keeping it trapped inside the invisible view.
  useEffect(() => {
    const active = document.activeElement;
    const sidebar = sidebarRef.current;
    if (!(active instanceof HTMLElement) || !sidebar?.contains(active)) return;
    const hiddenClass = effectiveCollapsed
      ? ".dir-sidebar-view--expanded"
      : ".dir-sidebar-view--collapsed";
    const hiddenView = sidebar.querySelector(hiddenClass);
    if (hiddenView?.contains(active)) active.blur();
  }, [effectiveCollapsed]);

  useEffect(() => {
    if (!sortMenuOpen) return;
    const onMouseDown = (e: MouseEvent) => {
      if (sortRef.current && !sortRef.current.contains(e.target as Node)) {
        setSortMenuOpen(false);
      }
    };
    window.addEventListener("mousedown", onMouseDown);
    return () => window.removeEventListener("mousedown", onMouseDown);
  }, [sortMenuOpen]);

  const sortedFolders = useMemo(() => {
    if (!config) return [];
    return [...config.folders].sort(
      (a, b) => a.sort_order - b.sort_order || a.name.localeCompare(b.name)
    );
  }, [config]);

  const sortedItems = useMemo(() => {
    if (!config) return [];
    const list = [...config.items];
    const mode = config.sortMode ?? "default";
    if (mode === "name") {
      list.sort((a, b) =>
        String(a.title || "").localeCompare(String(b.title || ""))
      );
    } else if (mode === "time") {
      list.sort((a, b) =>
        String(b.updatedAt || "").localeCompare(String(a.updatedAt || ""))
      );
    } else {
      list.sort((a, b) => a.sortOrder - b.sortOrder);
    }
    return list;
  }, [config]);

  const folderIdSet = useMemo(
    () => new Set(sortedFolders.map((f) => f.id)),
    [sortedFolders]
  );

  const itemsByFolder = useMemo(() => {
    const map = new Map<string, DirectoryItem[]>();
    for (const f of sortedFolders) {
      map.set(f.id, []);
    }
    const ungrouped: DirectoryItem[] = [];
    for (const item of sortedItems) {
      if (item.folderId && folderIdSet.has(item.folderId)) {
        map.get(item.folderId)!.push(item);
      } else {
        ungrouped.push(item);
      }
    }
    return { map, ungrouped };
  }, [sortedFolders, sortedItems, folderIdSet]);

  const buildItemOrdersFromBuckets = useCallback(
    (
      folderMap: Map<string, DirectoryItem[]>,
      ungroupedList: DirectoryItem[]
    ) => {
      const item_orders: Array<{
        id: string;
        folder_id: string;
        sort_order: number;
      }> = [];
      for (const f of sortedFolders) {
        const list = folderMap.get(f.id) || [];
        list.forEach((it, idx) => {
          item_orders.push({ id: it.id, folder_id: f.id, sort_order: idx });
        });
      }
      ungroupedList.forEach((it, idx) => {
        item_orders.push({ id: it.id, folder_id: "", sort_order: idx });
      });
      return item_orders;
    },
    [sortedFolders]
  );

  const commitDrop = useCallback(
    async (payload: DragPayload, target: DropTarget) => {
      if (!config) return;

      if (payload.kind === "folder") {
        if (target.kind !== "folder" || target.id === payload.id) return;
        const nextFolders = [...sortedFolders];
        const fromIdx = nextFolders.findIndex((f) => f.id === payload.id);
        const toIdx = nextFolders.findIndex((f) => f.id === target.id);
        if (fromIdx < 0 || toIdx < 0) return;

        const [moved] = nextFolders.splice(fromIdx, 1);
        nextFolders.splice(toIdx, 0, moved);

        const folder_orders = nextFolders.map((f, idx) => ({
          id: f.id,
          sort_order: idx,
        }));
        const item_orders = buildItemOrdersFromBuckets(
          itemsByFolder.map,
          itemsByFolder.ungrouped
        );
        await api.reorderFolders({
          module_type: config.moduleType,
          folder_orders,
          item_orders,
        });
        await config.onFoldersChanged();
        return;
      }

      // payload.kind === "item"
      if (target.kind === "item" && target.id === payload.id) return;

      const folderMap = new Map<string, DirectoryItem[]>();
      for (const f of sortedFolders) {
        folderMap.set(f.id, [...(itemsByFolder.map.get(f.id) || [])]);
      }
      const ungroupedList = [...itemsByFolder.ungrouped];

      let draggedItem: DirectoryItem | undefined;
      for (const f of sortedFolders) {
        const list = folderMap.get(f.id)!;
        const idx = list.findIndex((it) => it.id === payload.id);
        if (idx >= 0) {
          [draggedItem] = list.splice(idx, 1);
          break;
        }
      }
      if (!draggedItem) {
        const idx = ungroupedList.findIndex((it) => it.id === payload.id);
        if (idx >= 0) {
          [draggedItem] = ungroupedList.splice(idx, 1);
        }
      }
      if (!draggedItem) return;

      if (target.kind === "folder") {
        const destList = folderMap.get(target.id);
        if (!destList) return;
        destList.push(draggedItem);
      } else if (target.kind === "ungrouped") {
        ungroupedList.push(draggedItem);
      } else if (target.kind === "item") {
        let inserted = false;
        for (const f of sortedFolders) {
          const list = folderMap.get(f.id)!;
          const idx = list.findIndex((it) => it.id === target.id);
          if (idx >= 0) {
            list.splice(idx, 0, draggedItem);
            inserted = true;
            break;
          }
        }
        if (!inserted) {
          const idx = ungroupedList.findIndex((it) => it.id === target.id);
          if (idx >= 0) {
            ungroupedList.splice(idx, 0, draggedItem);
          } else {
            ungroupedList.push(draggedItem);
          }
        }
      }

      if (config.sortMode && config.sortMode !== "default" && config.onSortModeChange) {
        config.onSortModeChange("default");
      }

      const folder_orders = sortedFolders.map((f, idx) => ({
        id: f.id,
        sort_order: idx,
      }));
      const item_orders = buildItemOrdersFromBuckets(folderMap, ungroupedList);
      await api.reorderFolders({
        module_type: config.moduleType,
        folder_orders,
        item_orders,
      });
      await config.onFoldersChanged();
    },
    [config, sortedFolders, itemsByFolder, buildItemOrdersFromBuckets]
  );

  const hitTestDropTarget = useCallback(
    (clientX: number, clientY: number, payload: DragPayload): DropTarget | null => {
      const elements = document.elementsFromPoint(clientX, clientY);
      if (payload.kind === "folder") {
        for (const el of elements) {
          if (!(el instanceof HTMLElement)) continue;
          const fid = el.dataset.dirDropFolder;
          if (fid && fid !== payload.id) {
            return { kind: "folder", id: fid };
          }
        }
        return null;
      }

      // payload.kind === "item": prefer specific item, then folder, then ungrouped zone
      for (const el of elements) {
        if (!(el instanceof HTMLElement)) continue;
        const itemId = el.dataset.dirDropItem;
        if (itemId && itemId !== payload.id) {
          return { kind: "item", id: itemId };
        }
        const folderId = el.dataset.dirDropFolder;
        if (folderId) {
          return { kind: "folder", id: folderId };
        }
        if (el.dataset.dirDropUngrouped === "true") {
          return { kind: "ungrouped" };
        }
      }
      return null;
    },
    []
  );

  useEffect(() => {
    const handlePointerMove = (e: PointerEvent) => {
      const st = dragRef.current;
      if (!st) return;

      if (!st.started) {
        const dist = Math.hypot(e.clientX - st.startX, e.clientY - st.startY);
        if (dist < 4) return;
        st.started = true;
        setDragPayload(st.payload);
      }

      setGhostPos({ x: e.clientX, y: e.clientY });
      const nextTarget = hitTestDropTarget(e.clientX, e.clientY, st.payload);
      dropTargetRef.current = nextTarget;
      setDropTarget(nextTarget);
    };

    const handlePointerUp = () => {
      const st = dragRef.current;
      if (!st) return;
      const finalTarget = dropTargetRef.current;
      const didStart = st.started;
      const payload = st.payload;

      dragRef.current = null;
      dropTargetRef.current = null;
      setDragPayload(null);
      setDropTarget(null);
      setGhostPos(null);

      if (didStart && finalTarget) {
        void commitDrop(payload, finalTarget);
      }
    };

    window.addEventListener("pointermove", handlePointerMove);
    window.addEventListener("pointerup", handlePointerUp);
    window.addEventListener("pointercancel", handlePointerUp);
    return () => {
      window.removeEventListener("pointermove", handlePointerMove);
      window.removeEventListener("pointerup", handlePointerUp);
      window.removeEventListener("pointercancel", handlePointerUp);
    };
  }, [hitTestDropTarget, commitDrop]);

  if (!config) return null;

  const hoverExpanded = collapsed && hoverEnabled && hovered;
  const sortLabel = (mode: WorkspaceSortMode) => t(`textbook.sort.${mode}`);

  const startResize = (e: React.MouseEvent) => {
    e.preventDefault();
    const startX = e.clientX;
    const startW = sidebarRef.current?.getBoundingClientRect().width ?? width;
    setDraggingSplit(true);

    const onMove = (ev: MouseEvent) => {
      onWidthChange(clampSidebarWidth(startW + (ev.clientX - startX)));
    };
    const onUp = (ev: MouseEvent) => {
      onWidthChange(clampSidebarWidth(startW + (ev.clientX - startX)));
      setDraggingSplit(false);
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  };

  const handleToggleFolderCollapse = async (folder: FolderItem) => {
    try {
      await api.updateFolder(folder.id, { collapsed: !folder.collapsed });
      await config.onFoldersChanged();
    } catch {
      // ignore transient error
    }
  };

  const handleCreateFolder = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = newFolderName.trim();
    if (!trimmed || creatingFolder) return;
    setCreatingFolder(true);
    try {
      await api.createFolder({
        module_type: config.moduleType,
        name: trimmed,
      });
      setNewFolderName("");
      setNewFolderOpen(false);
      await config.onFoldersChanged();
    } finally {
      setCreatingFolder(false);
    }
  };

  const commitRenameFolder = async (folder: FolderItem) => {
    const trimmed = renameValue.trim();
    setRenamingFolderId(null);
    if (!trimmed || trimmed === folder.name) return;
    try {
      await api.updateFolder(folder.id, { name: trimmed });
      await config.onFoldersChanged();
    } catch {
      // ignore
    }
  };

  const handleConfirmDeleteFolder = async () => {
    if (!deleteTargetFolder) return;
    const target = deleteTargetFolder;
    setDeleteTargetFolder(null);
    try {
      await api.deleteFolder(target.id);
      await config.onFoldersChanged();
    } catch {
      // ignore
    }
  };

  const beginPointerDrag = (e: React.PointerEvent, payload: DragPayload) => {
    if (e.button !== 0) return;
    e.preventDefault();
    e.stopPropagation();
    dragRef.current = {
      payload,
      startX: e.clientX,
      startY: e.clientY,
      started: false,
    };
    dropTargetRef.current = null;
  };

  const renderItemCard = (item: DirectoryItem) => {
    const isActive = item.id === config.activeId;
    const isDraggingThis =
      dragPayload?.kind === "item" && dragPayload.id === item.id;
    const isDropOver =
      dropTarget?.kind === "item" && dropTarget.id === item.id;

    return (
      <div
        key={item.id}
        role="button"
        tabIndex={0}
        data-dir-drop-item={item.id}
        className={`ws-card ws-card--draggable ${isActive ? "active" : ""} ${
          isDraggingThis ? "is-dragging" : ""
        } ${isDropOver ? "is-drag-over" : ""}`}
        title={item.tooltip || item.title}
        onClick={() => config.onSelect(item.id)}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            config.onSelect(item.id);
          }
        }}
      >
        <div
          className="dir-drag-handle"
          title={t("dir.dragHint")}
          aria-label={t("dir.dragHint")}
          onPointerDown={(e) =>
            beginPointerDrag(e, { kind: "item", id: item.id, label: item.title })
          }
          onClick={(e) => e.stopPropagation()}
        />
        <div className="ws-card-body">
          <div className="ws-card-top">
            <span className="ws-card-title" title={item.title}>
              {item.title}
            </span>
            {item.badgeText && (
              <span className={item.badgeClass || "badge"}>{item.badgeText}</span>
            )}
          </div>
          {item.subtitle && (
            <div className="ws-card-path" title={item.tooltip || item.subtitle}>
              {item.subtitle}
            </div>
          )}
        </div>
      </div>
    );
  };

  const sidebarClassName = `dir-sidebar ${
    effectiveCollapsed ? "is-collapsed" : "is-expanded"
  } ${draggingSplit ? "is-resizing" : ""}`.trim();

  return (
    <>
      <aside
        className={sidebarClassName}
        ref={sidebarRef}
        style={{ width: effectiveCollapsed ? COLLAPSED_SIDEBAR_WIDTH : width }}
        onMouseEnter={() => {
          if (hoverEnabled) setHovered(true);
        }}
        onMouseLeave={() => setHovered(false)}
      >
        {/* Both layouts remain mounted under the same aside so the width
            transition cross-fades content instead of swapping DOM trees. The
            inactive view is inert, visibility-hidden and not hit-testable. */}
        <div
          className="dir-sidebar-view dir-sidebar-view--collapsed"
          aria-hidden={!effectiveCollapsed}
          inert={!effectiveCollapsed}
        >
          <button
            type="button"
            className="dir-collapse-btn"
            title={t("dir.expand")}
            aria-label={t("dir.expand")}
            aria-expanded={false}
            onClick={onToggleCollapsed}
          >
            <svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor" aria-hidden="true">
              <polygon points="7,4 18,12 7,20" />
            </svg>
          </button>

          <div className="dir-collapsed-list">
            {sortedFolders.map((folder) => {
              const children = itemsByFolder.map.get(folder.id) || [];
              const hasActiveChild = children.some(
                (it) => it.id === config.activeId
              );
              const squareActive = folder.collapsed && hasActiveChild;

              return (
                <React.Fragment key={folder.id}>
                  <button
                    type="button"
                    className={`dir-shape-square ${
                      squareActive ? "is-active" : ""
                    }`}
                    title={folder.name}
                    aria-label={folder.name}
                    aria-expanded={!folder.collapsed}
                    onClick={() => handleToggleFolderCollapse(folder)}
                  />
                  {!folder.collapsed &&
                    children.map((item) => (
                      <button
                        key={item.id}
                        type="button"
                        className={`dir-shape-circle ${
                          item.id === config.activeId ? "is-active" : ""
                        }`}
                        title={item.title}
                        aria-label={item.title}
                        onClick={() => config.onSelect(item.id)}
                      />
                    ))}
                </React.Fragment>
              );
            })}

            {itemsByFolder.ungrouped.map((item) => (
              <button
                key={item.id}
                type="button"
                className={`dir-shape-circle ${
                  item.id === config.activeId ? "is-active" : ""
                }`}
                title={item.title}
                aria-label={item.title}
                onClick={() => config.onSelect(item.id)}
              />
            ))}
          </div>
        </div>

        <div
          className="panel dir-panel dir-sidebar-view dir-sidebar-view--expanded"
          aria-hidden={effectiveCollapsed}
          inert={effectiveCollapsed}
        >
          <div className="panel-header-bar dir-header">
            <div className="dir-header-left">
              <button
                type="button"
                className="dir-collapse-btn"
                title={hoverExpanded ? t("dir.expand") : t("dir.collapse")}
                aria-label={hoverExpanded ? t("dir.expand") : t("dir.collapse")}
                aria-expanded={!hoverExpanded}
                onClick={() => {
                  setHovered(false);
                  onToggleCollapsed();
                }}
              >
                <svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor" aria-hidden="true">
                  {hoverExpanded ? (
                    <polygon points="7,4 18,12 7,20" />
                  ) : (
                    <polygon points="17,4 6,12 17,20" />
                  )}
                </svg>
              </button>
              <h3 className="dir-title">{config.title}</h3>
            </div>

            <div className="action-bar-nowrap">
              {config.onSortModeChange && (
                <div className="sort-split" ref={sortRef}>
                  <span className="sort-chip">
                    {sortLabel(config.sortMode ?? "default")}
                  </span>
                  <button
                    type="button"
                    className="sort-trigger-btn"
                    aria-label="Sort"
                    aria-expanded={sortMenuOpen}
                    onClick={() => setSortMenuOpen((o) => !o)}
                  >
                    ⇅
                  </button>
                  {sortMenuOpen && (
                    <div className="sort-menu" role="menu">
                      {(["default", "time", "name"] as WorkspaceSortMode[]).map(
                        (mode) => (
                          <button
                            key={mode}
                            type="button"
                            role="menuitem"
                            className={`sort-menu-item ${
                              (config.sortMode ?? "default") === mode
                                ? "active"
                                : ""
                            }`}
                            onClick={() => {
                              config.onSortModeChange!(mode);
                              setSortMenuOpen(false);
                            }}
                          >
                            {sortLabel(mode)}
                          </button>
                        )
                      )}
                    </div>
                  )}
                </div>
              )}

              <button
                type="button"
                className="icon-btn-utility dir-new-folder-btn"
                title={t("dir.newFolder")}
                aria-label={t("dir.newFolder")}
                onClick={() => setNewFolderOpen((o) => !o)}
              >
                <NewFolderIcon />
              </button>

              {config.onCreateItemClick && (
                <button
                  type="button"
                  className="icon-btn-utility"
                  title={config.createItemTitle || t("textbook.newWorkspace")}
                  aria-label={config.createItemTitle || t("textbook.newWorkspace")}
                  onClick={config.onCreateItemClick}
                >
                  +
                </button>
              )}
            </div>
          </div>

          {newFolderOpen && (
            <form
              className="ws-create-box dir-folder-create-form"
              onSubmit={handleCreateFolder}
            >
              <input
                type="text"
                placeholder={t("dir.folderPlaceholder")}
                value={newFolderName}
                onChange={(e) => setNewFolderName(e.target.value)}
                autoFocus
                required
              />
              <div className="row" style={{ justifyContent: "flex-end" }}>
                <button
                  type="button"
                  onClick={() => {
                    setNewFolderOpen(false);
                    setNewFolderName("");
                  }}
                >
                  {t("common.cancel")}
                </button>
                <button
                  type="submit"
                  className="primary"
                  disabled={creatingFolder}
                >
                  {t("common.save")}
                </button>
              </div>
            </form>
          )}

          {config.createFormNode}

          <div className="dir-body">
            {sortedFolders.length === 0 && sortedItems.length === 0 ? (
              <div className="muted dir-empty">{config.emptyText}</div>
            ) : (
              <>
                {sortedFolders.length > 0 && (
                  <div className="dir-folder-list">
                    {sortedFolders.map((folder) => {
                      const children = itemsByFolder.map.get(folder.id) || [];
                      const isDraggingThis =
                        dragPayload?.kind === "folder" &&
                        dragPayload.id === folder.id;
                      const isFolderDropOver =
                        dropTarget?.kind === "folder" &&
                        dropTarget.id === folder.id;
                      const isRenaming = renamingFolderId === folder.id;

                      return (
                        <div
                          key={folder.id}
                          data-dir-drop-folder={folder.id}
                          className={`dir-folder-card ${
                            folder.collapsed ? "is-collapsed" : ""
                          } ${isDraggingThis ? "is-dragging" : ""} ${
                            isFolderDropOver ? "is-drag-over" : ""
                          }`}
                        >
                          <div className="dir-folder-header">
                            <div
                              className="dir-drag-handle"
                              title={t("dir.dragHint")}
                              aria-label={t("dir.dragHint")}
                              onPointerDown={(e) =>
                                beginPointerDrag(e, {
                                  kind: "folder",
                                  id: folder.id,
                                  label: folder.name,
                                })
                              }
                            />

                            <button
                              type="button"
                              className="dir-folder-toggle"
                              aria-expanded={!folder.collapsed}
                              onClick={() => handleToggleFolderCollapse(folder)}
                            >
                              <svg viewBox="0 0 24 24" width="12" height="12" fill="currentColor" aria-hidden="true">
                                {folder.collapsed ? (
                                  <polygon points="7,4 18,12 7,20" />
                                ) : (
                                  <polygon points="4,7 20,7 12,18" />
                                )}
                              </svg>
                            </button>

                            {isRenaming ? (
                              <input
                                type="text"
                                className="dir-folder-rename-input"
                                value={renameValue}
                                autoFocus
                                onChange={(e) => setRenameValue(e.target.value)}
                                onBlur={() => commitRenameFolder(folder)}
                                onKeyDown={(e) => {
                                  if (e.key === "Enter") {
                                    e.preventDefault();
                                    commitRenameFolder(folder);
                                  } else if (e.key === "Escape") {
                                    setRenamingFolderId(null);
                                  }
                                }}
                              />
                            ) : (
                              <span
                                className="dir-folder-title"
                                title={folder.name}
                                onDoubleClick={() => {
                                  setRenamingFolderId(folder.id);
                                  setRenameValue(folder.name);
                                }}
                              >
                                {folder.name}
                              </span>
                            )}

                            <span className="dir-folder-count">
                              {children.length}
                            </span>

                            <div className="dir-folder-actions">
                              <button
                                type="button"
                                className="dir-folder-action-btn"
                                title={t("dir.renameFolder")}
                                aria-label={t("dir.renameFolder")}
                                onClick={() => {
                                  setRenamingFolderId(folder.id);
                                  setRenameValue(folder.name);
                                }}
                              >
                                ✎
                              </button>
                              <button
                                type="button"
                                className="dir-folder-action-btn is-danger"
                                title={t("dir.deleteFolder")}
                                aria-label={t("dir.deleteFolder")}
                                onClick={() => setDeleteTargetFolder(folder)}
                              >
                                ×
                              </button>
                            </div>
                          </div>

                          {!folder.collapsed && (
                            <div className="dir-folder-items">
                              {children.map((item) => renderItemCard(item))}
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}

                <div
                  data-dir-drop-ungrouped="true"
                  className={`dir-ungrouped-zone ${
                    dropTarget?.kind === "ungrouped" ? "is-drag-over" : ""
                  }`}
                >
                  {sortedFolders.length > 0 && (
                    <div className="dir-ungrouped-label">
                      {t("dir.ungrouped")}
                    </div>
                  )}
                  <div className="ws-list">
                    {itemsByFolder.ungrouped.map((item) => renderItemCard(item))}
                  </div>
                </div>
              </>
            )}
          </div>
        </div>
      </aside>

      {!effectiveCollapsed && (
        <div
          role="separator"
          aria-orientation="vertical"
          className={`split-resizer dir-sidebar-resizer ${
            draggingSplit ? "is-dragging" : ""
          }`}
          onMouseDown={startResize}
        />
      )}

      {dragPayload &&
        ghostPos &&
        createPortal(
          <div
            className="dir-drag-ghost"
            style={{
              position: "fixed",
              left: ghostPos.x + 12,
              top: ghostPos.y + 12,
              pointerEvents: "none",
              zIndex: 300,
            }}
          >
            {dragPayload.label}
          </div>,
          document.body
        )}

      <ConfirmModal
        open={Boolean(deleteTargetFolder)}
        title={t("dir.deleteFolder")}
        message={t("dir.deleteFolderMsg")}
        detail={deleteTargetFolder?.name}
        confirmLabel={t("common.delete")}
        onConfirm={handleConfirmDeleteFolder}
        onCancel={() => setDeleteTargetFolder(null)}
      />
    </>
  );
};
