import React, { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  api,
  type KnowledgeCard,
  type KnowledgeWorkspace,
} from "../../api";
import { ConfirmModal } from "../../components/ConfirmModal";
import { ModalDialog } from "../../components/ModalDialog";
import { CustomSelect } from "../../components/CustomSelect";
import { SidebarFrame } from "../../components/framework/SidebarFrame";
import { SidebarGroup } from "../../components/framework/SidebarGroup";
import { SidebarRow } from "../../components/framework/SidebarRow";
import { SidebarViewSwitch } from "../../components/framework/SidebarViewSwitch";
import { ItemMenu, PopupMenu } from "../../components/framework/map/ItemMenu";
import { ItemOutline } from "../../components/framework/map/ItemOutline";
import type { PlaceRef } from "../../components/framework/map/outlineData";
import { searchItems } from "../../components/framework/map/search";
import type { MapItem, MapLabels, TextHit } from "../../components/framework/map/types";
import { type ItemDrop, useItemDrag } from "../../components/framework/map/useItemDrag";
import { MoreMenu, type PageHeaderMenuItem } from "../../components/framework/PageHeader";
import { useI18n } from "../../i18n";
import { toMapItem } from "./cardItems";
import "./knowledge.css";

const SIDEBAR_MODE_KEY = "heron.knowledge.sidebarMode";
type SidebarMode = "drilldown" | "nested";

export interface KnowledgeSidebarProps {
  workspaces: KnowledgeWorkspace[];
  activeWorkspaceId: string;
  onSelectWorkspace: (workspaceId: string) => void;
  onRefreshWorkspaces: () => Promise<void>;
  cards: KnowledgeCard[];
  centerId?: string;
  previousId?: string;
  labels: MapLabels;
  storageKey?: string;
  onEnter: (id: string) => void;
  itemMenu?: (id: string, place?: PlaceRef, lowerId?: string) => PageHeaderMenuItem[];
  branchMenu?: (id: string, branchId: string) => PageHeaderMenuItem[];
  onAdd?: (id: string, branchId?: string) => void;
  onCreate?: () => void;
  onCreateCard: (workspaceId?: string) => void;
  onCreateBranch?: (itemId: string) => void;
  onDrop?: (drop: ItemDrop) => void;
  onMoveCardToWorkspace?: (cardId: string, targetWorkspaceId: string) => Promise<void>;
  similar?: string[][];
  searchTexts?: (query: string) => Promise<TextHit[]>;
  collapsed: boolean;
  width: number;
  onToggleCollapsed: () => void;
  onWidthChange: (width: number) => void;
  onOpenArchive?: () => void;
}

export const KnowledgeSidebar: React.FC<KnowledgeSidebarProps> = ({
  workspaces,
  activeWorkspaceId,
  onSelectWorkspace,
  onRefreshWorkspaces,
  cards,
  centerId,
  previousId,
  labels,
  storageKey,
  onEnter,
  itemMenu,
  branchMenu,
  onAdd,
  onCreateCard,
  onCreateBranch,
  onDrop,
  onMoveCardToWorkspace,
  similar,
  searchTexts,
  collapsed,
  width,
  onToggleCollapsed,
  onWidthChange,
  onOpenArchive,
}) => {
  const { t } = useI18n();

  const [mode, setMode] = useState<SidebarMode>(() => {
    try {
      const saved = localStorage.getItem(SIDEBAR_MODE_KEY);
      if (saved === "drilldown" || saved === "nested") return saved;
    } catch {
      // Ignore
    }
    return "drilldown";
  });

  const [drilledWsId, setDrilledWsId] = useState<string | null>(activeWorkspaceId || "default");
  const userBrowsingAllWs = useRef(false);
  const [closedWsIds, setClosedWsIds] = useState<Set<string>>(() => new Set());
  const [closedGroupKeys, setClosedGroupKeys] = useState<Set<string>>(() => new Set());
  const [query, setQuery] = useState("");
  const [inTexts, setInTexts] = useState<{ query: string; hits: TextHit[] }>({ query: "", hits: [] });
  const [choice, setChoice] = useState<{ drop: ItemDrop; x: number; y: number } | null>(null);

  // Dialog states
  const [createWsOpen, setCreateWsOpen] = useState(false);
  const [newWsTitle, setNewWsTitle] = useState("");
  const [newWsSubject, setNewWsSubject] = useState("");
  const [savingWs, setSavingWs] = useState(false);

  const [renamingWs, setRenamingWs] = useState<KnowledgeWorkspace | null>(null);
  const [renameTitle, setRenameTitle] = useState("");
  const [renameSubject, setNewRenameSubject] = useState("");

  const [deletingWs, setDeletingWs] = useState<KnowledgeWorkspace | null>(null);

  const [movingCard, setMovingCard] = useState<KnowledgeCard | null>(null);
  const [targetMoveWsId, setTargetMoveWsId] = useState("");
  const [moving, setMoving] = useState(false);

  const [actionError, setActionError] = useState("");

  const listRef = useRef<HTMLDivElement | null>(null);
  const searchRef = useRef(searchTexts);
  searchRef.current = searchTexts;

  const handleModeChange = (newMode: SidebarMode) => {
    setMode(newMode);
    try {
      localStorage.setItem(SIDEBAR_MODE_KEY, newMode);
    } catch {
      // Ignore
    }
  };

  // Keep drilledWsId initialized and synced with activeWorkspaceId unless user explicitly navigated to all
  useEffect(() => {
    if (activeWorkspaceId && !userBrowsingAllWs.current) {
      setDrilledWsId(activeWorkspaceId);
    }
  }, [activeWorkspaceId]);

  // Full-text search debouncing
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
  }, [query, cards]);

  const workspaceTitleById = useMemo(() => {
    const map = new Map<string, string>();
    for (const ws of workspaces) {
      map.set(ws.id, ws.title);
    }
    return map;
  }, [workspaces]);

  const cardById = useMemo(() => new Map(cards.map((c) => [c.id, c])), [cards]);

  const mapItems = useMemo(
    () => cards.map((c) => toMapItem(c, activeWorkspaceId, workspaceTitleById)),
    [cards, activeWorkspaceId, workspaceTitleById]
  );

  const byId = useMemo(() => new Map(mapItems.map((c) => [c.id, c])), [mapItems]);

  const { drag, start, wasDragged, canTake } = useItemDrag(byId, listRef, (drop, at) => {
    if (drop.fromBranchId && at) setChoice({ drop, ...at });
    else onDrop?.(drop);
  });
  const press = onDrop ? start : undefined;

  const toggleGroupOpen = (key: string) => {
    setClosedGroupKeys((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  const toggleWsOpen = (wsId: string) => {
    setClosedWsIds((prev) => {
      const next = new Set(prev);
      if (next.has(wsId)) next.delete(wsId);
      else next.add(wsId);
      return next;
    });
  };

  const currentDrilledWs = useMemo(() => {
    if (!drilledWsId) return null;
    return (
      workspaces.find((w) => w.id === drilledWsId) ||
      workspaces.find((w) => w.id === activeWorkspaceId) ||
      workspaces[0] ||
      null
    );
  }, [workspaces, drilledWsId, activeWorkspaceId]);

  const handleCardClick = (cardId: string) => {
    if (wasDragged()) return;
    onEnter(cardId);
  };

  // Workspace actions
  const handleCreateWorkspace = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    const title = newWsTitle.trim();
    if (!title) return;
    setSavingWs(true);
    setActionError("");
    try {
      const created = await api.createKnowledgeWorkspace({
        title,
        subject: newWsSubject.trim() || undefined,
      });
      await onRefreshWorkspaces();
      setCreateWsOpen(false);
      setNewWsTitle("");
      setNewWsSubject("");
      if (mode === "drilldown") {
        userBrowsingAllWs.current = false;
        setDrilledWsId(created.id);
        onSelectWorkspace(created.id);
      } else {
        setClosedWsIds((prev) => {
          const next = new Set(prev);
          next.delete(created.id);
          return next;
        });
      }
    } catch (err) {
      setActionError(err instanceof Error ? err.message : String(err));
    } finally {
      setSavingWs(false);
    }
  };

  const handleRenameWorkspace = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    if (!renamingWs) return;
    const title = renameTitle.trim();
    if (!title) return;
    setSavingWs(true);
    setActionError("");
    try {
      await api.updateKnowledgeWorkspace(renamingWs.id, {
        title,
        subject: renameSubject.trim(),
      });
      await onRefreshWorkspaces();
      setRenamingWs(null);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : String(err));
    } finally {
      setSavingWs(false);
    }
  };

  const handleDeleteWorkspace = async () => {
    if (!deletingWs) return;
    setActionError("");
    try {
      await api.deleteKnowledgeWorkspace(deletingWs.id);
      await onRefreshWorkspaces();
      setDeletingWs(null);
      if (drilledWsId === deletingWs.id) {
        userBrowsingAllWs.current = true;
        setDrilledWsId(null);
      }
    } catch (err) {
      setActionError(err instanceof Error ? err.message : String(err));
    }
  };

  const handleSetDefaultWorkspace = async (workspaceId: string) => {
    try {
      await api.setDefaultKnowledgeWorkspace(workspaceId);
      await onRefreshWorkspaces();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : String(err));
    }
  };

  const handleMoveCardSubmit = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    if (!movingCard || !targetMoveWsId || targetMoveWsId === movingCard.workspace_id) return;
    setMoving(true);
    setActionError("");
    try {
      if (onMoveCardToWorkspace) {
        await onMoveCardToWorkspace(movingCard.id, targetMoveWsId);
      } else {
        await api.moveKnowledgeCard(movingCard.id, targetMoveWsId);
        await onRefreshWorkspaces();
      }
      setMovingCard(null);
      setTargetMoveWsId("");
    } catch (err) {
      setActionError(err instanceof Error ? err.message : String(err));
    } finally {
      setMoving(false);
    }
  };

  // Wrapped item menu that adds "Move to Workspace"
  const wrappedItemMenu = (cardId: string, place?: PlaceRef, lowerId?: string): PageHeaderMenuItem[] => {
    const items: PageHeaderMenuItem[] = itemMenu ? itemMenu(cardId, place, lowerId) : [];
    const card = cardById.get(cardId);
    if (card && workspaces.length > 1) {
      return [
        ...items,
        {
          id: `move-${card.id}`,
          label: t("knowledge.workspace.moveTo"),
          onSelect: () => {
            setMovingCard(card);
            const otherWs = workspaces.find((w) => w.id !== card.workspace_id);
            setTargetMoveWsId(otherWs?.id || "");
          },
        },
      ];
    }
    return items;
  };

  // Workspace context menu
  const getWorkspaceMenu = (ws: KnowledgeWorkspace): PageHeaderMenuItem[] => [
    {
      id: `rename-ws-${ws.id}`,
      label: t("knowledge.workspace.rename"),
      onSelect: () => {
        setRenamingWs(ws);
        setRenameTitle(ws.title);
        setNewRenameSubject(ws.subject || "");
      },
    },
    ...(!ws.is_default
      ? [
          {
            id: `set-default-ws-${ws.id}`,
            label: t("knowledge.workspace.setDefault"),
            onSelect: () => void handleSetDefaultWorkspace(ws.id),
          },
        ]
      : []),
    {
      id: `delete-ws-${ws.id}`,
      label: t("knowledge.workspace.delete"),
      danger: true,
      onSelect: () => setDeletingWs(ws),
    },
  ];

  const dropProps = (
    key: string,
    ownerId: string,
    branchId?: string,
    kind: "child" | "related" = "child"
  ) =>
    onDrop
      ? {
          "data-key": key,
          "data-owner": ownerId,
          "data-branch": branchId,
          "data-branch-kind": kind,
          className: `${drag?.targetKey === key ? "is-drag-over" : ""} ${
            drag && !canTake(ownerId, drag.item, kind) ? "is-blocked" : ""
          }`,
        }
      : { className: "" };

  const renderCardRow = (
    item: MapItem,
    rowKey: string,
    place?: PlaceRef,
    meta?: React.ReactNode
  ) => {
    const isSelected = item.id === centerId;
    const card = cardById.get(item.id);
    const menuItems = card ? wrappedItemMenu(card.id, place) : [];
    const props = dropProps(rowKey, item.id);

    return (
      <SidebarRow
        key={rowKey}
        {...props}
        data-outline-card={item.title}
        title={item.title}
        selected={isSelected}
        meta={meta}
        onClick={() => handleCardClick(item.id)}
        onPress={press && ((e) => press(e, item, place))}
        actions={
          menuItems.length > 0 ? (
            <ItemMenu label={t("map.manage", { title: item.title })} items={menuItems} />
          ) : undefined
        }
      />
    );
  };

  const renderCardTreeItem = (
    item: MapItem,
    itemKey: string,
    place?: PlaceRef,
    ancestors: Set<string> = new Set()
  ): React.ReactNode => {
    const hasBranches = item.branches.length > 0;
    if (!hasBranches || ancestors.has(item.id)) {
      return renderCardRow(item, itemKey, place);
    }

    const nextAncestors = new Set(ancestors);
    nextAncestors.add(item.id);

    const open = !closedGroupKeys.has(itemKey);
    const isSelected = item.id === centerId;
    const card = cardById.get(item.id);
    const menuItems = card ? wrappedItemMenu(card.id, place) : [];
    const props = dropProps(itemKey, item.id);

    return (
      <SidebarGroup
        key={itemKey}
        level="group"
        title={item.title}
        count={item.branches.reduce((sum, b) => sum + b.itemIds.length, 0)}
        open={open}
        selected={isSelected}
        onToggle={() => toggleGroupOpen(itemKey)}
        onOpen={() => handleCardClick(item.id)}
        onPress={press && ((e) => press(e, item, place))}
        headerProps={{
          ...props,
          "data-outline-card": item.title,
        }}
        actions={
          menuItems.length > 0 ? (
            <ItemMenu label={t("map.manage", { title: item.title })} items={menuItems} />
          ) : undefined
        }
        buttons={
          onAdd ? (
            <button
              type="button"
              className="icon-btn-utility"
              title={t("knowledge.addTitle", { title: item.title })}
              aria-label={t("knowledge.addTitle", { title: item.title })}
              onClick={(e) => {
                e.stopPropagation();
                onAdd(item.id);
              }}
            >
              +
            </button>
          ) : undefined
        }
      >
        {open &&
          item.branches.map((b) => (
            <SidebarGroup
              key={`${itemKey}/br/${b.id}`}
              title={b.title}
              count={b.itemIds.length}
              note={b.kind === "related" ? t("knowledge.kindRelated") : undefined}
              open={!closedGroupKeys.has(`${itemKey}/br/${b.id}`)}
              onToggle={() => toggleGroupOpen(`${itemKey}/br/${b.id}`)}
              headerProps={{
                ...dropProps(`${itemKey}/br/${b.id}`, item.id, b.id, b.kind),
                "data-outline-branch": b.title,
              }}
              actions={
                branchMenu ? (
                  <MoreMenu items={branchMenu(item.id, b.id)} />
                ) : undefined
              }
            >
              {!closedGroupKeys.has(`${itemKey}/br/${b.id}`) &&
                b.itemIds.map((childId) => {
                  const childItem = byId.get(childId);
                  if (!childItem) return null;
                  const childPlace = { id: b.id, ownerId: item.id };
                  const childKey = `${itemKey}/br/${b.id}/${childId}`;
                  if (b.kind === "related" || nextAncestors.has(childId)) {
                    return renderCardRow(childItem, childKey, childPlace);
                  }
                  return renderCardTreeItem(childItem, childKey, childPlace, nextAncestors);
                })}
            </SidebarGroup>
          ))}
      </SidebarGroup>
    );
  };

  const renderWorkspaceCardTree = (workspaceId: string, prefix = "") => {
    const wsCards = cards.filter((c) => !c.workspace_id || c.workspace_id === workspaceId);
    if (wsCards.length === 0) {
      return (
        <div className="dir-empty muted kg-outline-empty" style={{ padding: "16px 8px" }}>
          <div>{t("knowledge.workspace.empty")}</div>
          <div style={{ marginTop: 8 }}>
            <button
              type="button"
              className="btn-secondary"
              style={{ fontSize: 12, padding: "2px 8px" }}
              onClick={() => onCreateCard(workspaceId)}
            >
              + {t("knowledge.newCard")}
            </button>
          </div>
        </div>
      );
    }

    const wsMapItems = wsCards.map((c) => byId.get(c.id) || toMapItem(c));
    const childIdSet = new Set(
      wsMapItems.flatMap((i) =>
        i.branches.filter((b) => b.kind === "child").flatMap((b) => b.itemIds)
      )
    );
    const rootCards = wsMapItems.filter((i) => !childIdSet.has(i.id));
    const displayRoots = rootCards.length > 0 ? rootCards : wsMapItems;

    return (
      <>
        {displayRoots.map((item) =>
          renderCardTreeItem(item, `${prefix}card/${item.id}`)
        )}
      </>
    );
  };

  // Search hits rendering
  const renderSearchResults = () => {
    const found = searchItems(mapItems, query);
    const rows = found.map((item) =>
      renderCardRow(
        item,
        `found/${item.id}`,
        undefined,
        item.eyebrow ? <span className="kg-node-eyebrow">{item.eyebrow}</span> : undefined
      )
    );

    if (!searchTexts || inTexts.query !== query) return rows;
    const named = new Set(found.map((item) => item.id));
    const hits = inTexts.hits.flatMap((hit) => {
      const item = byId.get(hit.id);
      return item && !named.has(item.id) ? [{ item, hit }] : [];
    });

    return (
      <>
        {rows.length > 0 ? rows : <div className="side-found-note muted">{t("map.noNameMatch")}</div>}
        {hits.length > 0 && (
          <>
            <div className="side-found-note muted">{t("map.inTexts", { count: hits.length })}</div>
            {hits.map(({ item, hit }) =>
              renderCardRow(
                item,
                `text/${item.id}`,
                undefined,
                <span className="side-found-text">
                  {hit.before}
                  <mark>{hit.match}</mark>
                  {hit.after}
                </span>
              )
            )}
          </>
        )}
      </>
    );
  };

  // Render Workspaces List for Drilldown Mode (All Workspaces view)
  const renderDrilldownWorkspaceList = () => {
    const q = query.trim().toLowerCase();
    const filtered = q
      ? workspaces.filter(
          (w) =>
            w.title.toLowerCase().includes(q) ||
            (w.subject && w.subject.toLowerCase().includes(q))
        )
      : workspaces;

    return (
      <div className="side-list">
        {filtered.map((ws) => {
          const cardCount = ws.card_count ?? cards.filter((c) => c.workspace_id === ws.id).length;
          return (
            <SidebarRow
              key={ws.id}
              title={ws.title}
              selected={ws.id === activeWorkspaceId}
              mark={
                ws.is_default ? (
                  <span className="side-badge">{t("knowledge.workspace.default")}</span>
                ) : undefined
              }
              meta={`${cardCount} ${t("knowledge.material.item")}`}
              onClick={() => {
                userBrowsingAllWs.current = false;
                setDrilledWsId(ws.id);
                onSelectWorkspace(ws.id);
              }}
              actions={<MoreMenu items={getWorkspaceMenu(ws)} label={t("knowledge.workspace")} />}
            />
          );
        })}
      </div>
    );
  };

  // Render Nested Mode List
  const renderNestedWorkspaceList = () => {
    return (
      <>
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

        <div className="side-list kg-outline" ref={listRef}>
          {query.trim() ? (
            renderSearchResults()
          ) : (
            workspaces.map((ws) => {
              const wsCardCount =
                ws.card_count ?? cards.filter((c) => c.workspace_id === ws.id).length;
              const open = !closedWsIds.has(ws.id);

              return (
                <SidebarGroup
                  key={ws.id}
                  level="folder"
                  title={ws.title}
                  count={wsCardCount}
                  note={ws.is_default ? t("knowledge.workspace.default") : undefined}
                  open={open}
                  selected={ws.id === activeWorkspaceId}
                  onOpen={() => onSelectWorkspace(ws.id)}
                  onToggle={() => toggleWsOpen(ws.id)}
                  headerProps={{
                    "data-outline-workspace": ws.title,
                    onDoubleClick: (e) => {
                      const target = e.target as HTMLElement;
                      if (
                        target.closest(".side-group-caret, button.icon-btn-utility, .more-menu-wrap")
                      ) {
                        return;
                      }
                      toggleWsOpen(ws.id);
                    },
                  }}
                  actions={<MoreMenu items={getWorkspaceMenu(ws)} label={t("knowledge.workspace")} />}
                  buttons={
                    <button
                      type="button"
                      className="icon-btn-utility"
                      title={t("knowledge.newCard")}
                      aria-label={t("knowledge.newCard")}
                      onClick={(e) => {
                        e.stopPropagation();
                        onCreateCard(ws.id);
                      }}
                    >
                      +
                    </button>
                  }
                >
                  {open && renderWorkspaceCardTree(ws.id, `nested/${ws.id}/`)}
                </SidebarGroup>
              );
            })
          )}
        </div>
      </>
    );
  };

  // Cards for drilled workspace (or all cards if single workspace)
  const drilledWorkspaceCards = useMemo(() => {
    if (!currentDrilledWs) return mapItems;
    const wsCards = cards.filter(
      (c) => !c.workspace_id || c.workspace_id === currentDrilledWs.id
    );
    return wsCards.map((c) => toMapItem(c, activeWorkspaceId, workspaceTitleById));
  }, [cards, currentDrilledWs, activeWorkspaceId, workspaceTitleById, mapItems]);

  const drilldownHeader = currentDrilledWs ? (
    <>
      <div className="side-filters">
        <SidebarViewSwitch
          label={t("knowledge.workspace")}
          value={mode}
          options={[
            { value: "drilldown", label: t("knowledge.workspaceMode.drilldown") },
            { value: "nested", label: t("knowledge.workspaceMode.nested") },
          ]}
          onChange={handleModeChange}
        />
      </div>
      <div className="side-drilldown-bar">
        <button
          type="button"
          className="side-drilldown-back"
          onClick={() => {
            userBrowsingAllWs.current = true;
            setDrilledWsId(null);
          }}
        >
          ‹ {t("knowledge.workspace.backToAll")}
        </button>
        <div style={{ display: "flex", alignItems: "center", gap: 4 }}>
          <span style={{ fontSize: 12, fontWeight: 600 }}>{currentDrilledWs.title}</span>
          <MoreMenu items={getWorkspaceMenu(currentDrilledWs)} label={t("knowledge.workspace")} />
        </div>
      </div>
    </>
  ) : undefined;

  // Render Modals
  const renderModals = () => (
    <>
      {/* Create Workspace Modal */}
      {createWsOpen && (
        <ModalDialog
          open
          title={t("knowledge.workspace.new")}
          className="modal-dialog--narrow"
          onClose={() => setCreateWsOpen(false)}
        >
          <form className="kg-form" onSubmit={(e) => void handleCreateWorkspace(e)}>
            <label className="field-label">
              <span>{t("knowledge.workspace.title")}</span>
              <input
                type="text"
                className="text-input"
                autoFocus
                value={newWsTitle}
                onChange={(e) => setNewWsTitle(e.target.value)}
                required
              />
            </label>
            <label className="field-label">
              <span>{t("knowledge.workspace.subject")}</span>
              <input
                type="text"
                className="text-input"
                value={newWsSubject}
                onChange={(e) => setNewWsSubject(e.target.value)}
              />
            </label>
            {actionError && <div className="notice notice--error">{actionError}</div>}
            <div className="modal-actions">
              <button type="button" className="btn-secondary" onClick={() => setCreateWsOpen(false)}>
                {t("common.cancel")}
              </button>
              <button type="submit" className="btn-primary" disabled={savingWs || !newWsTitle.trim()}>
                {t("common.confirm")}
              </button>
            </div>
          </form>
        </ModalDialog>
      )}

      {/* Rename Workspace Modal */}
      {renamingWs && (
        <ModalDialog
          open
          title={t("knowledge.workspace.rename")}
          className="modal-dialog--narrow"
          onClose={() => setRenamingWs(null)}
        >
          <form className="kg-form" onSubmit={(e) => void handleRenameWorkspace(e)}>
            <label className="field-label">
              <span>{t("knowledge.workspace.title")}</span>
              <input
                type="text"
                className="text-input"
                autoFocus
                value={renameTitle}
                onChange={(e) => setRenameTitle(e.target.value)}
                required
              />
            </label>
            <label className="field-label">
              <span>{t("knowledge.workspace.subject")}</span>
              <input
                type="text"
                className="text-input"
                value={renameSubject}
                onChange={(e) => setNewRenameSubject(e.target.value)}
              />
            </label>
            {actionError && <div className="notice notice--error">{actionError}</div>}
            <div className="modal-actions">
              <button type="button" className="btn-secondary" onClick={() => setRenamingWs(null)}>
                {t("common.cancel")}
              </button>
              <button type="submit" className="btn-primary" disabled={savingWs || !renameTitle.trim()}>
                {t("common.save")}
              </button>
            </div>
          </form>
        </ModalDialog>
      )}

      {/* Delete Workspace Confirmation */}
      {deletingWs && (
        <ConfirmModal
          open
          title={t("knowledge.workspace.delete")}
          message={t("knowledge.workspace.deleteMessage", { title: deletingWs.title })}
          confirmLabel={t("common.delete")}
          danger
          onCancel={() => setDeletingWs(null)}
          onConfirm={handleDeleteWorkspace}
        />
      )}

      {/* Move Card to Workspace Modal */}
      {movingCard && (
        <ModalDialog
          open
          title={t("knowledge.workspace.moveCard")}
          className="modal-dialog--narrow"
          onClose={() => setMovingCard(null)}
        >
          <div className="kg-form">
            <p style={{ margin: 0, fontSize: 13 }}>
              {t("knowledge.moveTitle", { title: movingCard.title })}
            </p>
            <label className="field-label">
              <span>{t("knowledge.workspace")}</span>
              <CustomSelect
                ariaLabel={t("knowledge.workspace")}
                value={targetMoveWsId}
                options={workspaces
                  .filter((w) => w.id !== movingCard.workspace_id)
                  .map((w) => ({ value: w.id, label: w.title }))}
                onChange={(v) => setTargetMoveWsId(v)}
              />
            </label>
            {actionError && <div className="notice notice--error">{actionError}</div>}
            <div className="modal-actions">
              <button type="button" className="btn-secondary" onClick={() => setMovingCard(null)}>
                {t("common.cancel")}
              </button>
              <button
                type="button"
                className="btn-primary"
                disabled={moving || !targetMoveWsId}
                onClick={() => void handleMoveCardSubmit()}
              >
                {t("common.confirm")}
              </button>
            </div>
          </div>
        </ModalDialog>
      )}

      {/* Drop Choice Popup for Nested Mode */}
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

  const archiveFooter = onOpenArchive ? (
    <button type="button" className="dir-archive-link" onClick={onOpenArchive}>
      {t("modules.tab.archived")}
    </button>
  ) : undefined;

  // If in drilldown mode and looking into a workspace, render ItemOutline with the drilldownHeader!
  if (mode === "drilldown" && currentDrilledWs) {
    return (
      <>
        <ItemOutline
          items={drilledWorkspaceCards}
          centerId={centerId || ""}
          previousId={previousId}
          labels={labels}
          storageKey={storageKey || "heron.knowledge"}
          onEnter={onEnter}
          header={drilldownHeader}
          itemMenu={wrappedItemMenu}
          branchMenu={branchMenu}
          onAdd={onAdd}
          onCreate={() => onCreateCard(currentDrilledWs.id)}
          onCreateBranch={onCreateBranch}
          onDrop={onDrop}
          similar={similar}
          searchTexts={searchTexts}
          collapsed={collapsed}
          width={width}
          onToggleCollapsed={onToggleCollapsed}
          onWidthChange={onWidthChange}
          footer={archiveFooter}
        />
        {renderModals()}
      </>
    );
  }

  // Drilldown All Workspaces view or Nested Mode view
  return (
    <>
      <SidebarFrame
        title={t("knowledge.workspaces")}
        collapsed={collapsed}
        width={width}
        onToggleCollapsed={onToggleCollapsed}
        onWidthChange={onWidthChange}
        actions={
          <button
            type="button"
            className="icon-btn-utility"
            title={t("knowledge.workspace.new")}
            aria-label={t("knowledge.workspace.new")}
            onClick={() => setCreateWsOpen(true)}
          >
            +
          </button>
        }
      >
        <div className="side-filters">
          <SidebarViewSwitch
            label={t("knowledge.workspace")}
            value={mode}
            options={[
              { value: "drilldown", label: t("knowledge.workspaceMode.drilldown") },
              { value: "nested", label: t("knowledge.workspaceMode.nested") },
            ]}
            onChange={handleModeChange}
          />
        </div>

        {mode === "drilldown" ? (
          <>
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
            <div className="side-list kg-outline" ref={listRef}>
              {query.trim() ? renderSearchResults() : renderDrilldownWorkspaceList()}
            </div>
          </>
        ) : (
          renderNestedWorkspaceList()
        )}
        {archiveFooter}
      </SidebarFrame>

      {drag &&
        createPortal(
          <div
            className="dir-drag-ghost kg-drag-label"
            style={{ left: drag.x + 12, top: drag.y + 12 }}
          >
            {drag.item.title}
          </div>,
          document.body
        )}

      {renderModals()}
    </>
  );
};
