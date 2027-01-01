import React, { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { knowledgeApi, type KnowledgeCard, type KnowledgeWorkspace } from "./api";
import { ConfirmModal } from "../../components/ConfirmModal";
import { ModalDialog } from "../../components/ModalDialog";
import { CustomSelect } from "../../components/CustomSelect";
import { SidebarFrame } from "../../components/framework/SidebarFrame";
import { SidebarRow } from "../../components/framework/SidebarRow";
import { ItemMenu } from "../../components/framework/map/ItemMenu";
import { ItemOutline } from "../../components/framework/map/ItemOutline";
import type { PlaceRef } from "../../components/framework/map/outlineData";
import { searchItems } from "../../components/framework/map/search";
import type { MapItem, MapLabels, TextHit } from "../../components/framework/map/types";
import { type ItemDrop, useItemDrag } from "../../components/framework/map/useItemDrag";
import { MoreMenu, type PageHeaderMenuItem } from "../../components/framework/PageHeader";
import { useI18n } from "../../i18n";
import { toMapItem } from "./cardItems";
import "./knowledge.css";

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
  markOf?: (cardId: string) => React.ReactNode;
  searchTexts?: (query: string) => Promise<TextHit[]>;
  collapsed: boolean;
  width: number;
  hoverExpand?: boolean;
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
  markOf,
  searchTexts,
  collapsed,
  width,
  hoverExpand = true,
  onToggleCollapsed,
  onWidthChange,
  onOpenArchive,
}) => {
  const { t } = useI18n();

  const [drilledWsId, setDrilledWsId] = useState<string | null>(activeWorkspaceId || "default");
  const userBrowsingAllWs = useRef(false);
  const [query, setQuery] = useState("");
  const [inTexts, setInTexts] = useState<{ query: string; hits: TextHit[] }>({ query: "", hits: [] });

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
    () =>
      cards.map((c) => ({
        ...toMapItem(c, activeWorkspaceId, workspaceTitleById),
        mark: markOf?.(c.id),
      })),
    [cards, activeWorkspaceId, workspaceTitleById, markOf]
  );

  const byId = useMemo(() => new Map(mapItems.map((c) => [c.id, c])), [mapItems]);

  const { drag, start, wasDragged, canTake } = useItemDrag(byId, listRef, (drop) => {
    onDrop?.(drop);
  });
  const press = onDrop ? start : undefined;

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
      const created = await knowledgeApi.createKnowledgeWorkspace({
        title,
        subject: newWsSubject.trim() || undefined,
      });
      await onRefreshWorkspaces();
      setCreateWsOpen(false);
      setNewWsTitle("");
      setNewWsSubject("");
      userBrowsingAllWs.current = false;
      setDrilledWsId(created.id);
      onSelectWorkspace(created.id);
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
      await knowledgeApi.updateKnowledgeWorkspace(renamingWs.id, {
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
      await knowledgeApi.deleteKnowledgeWorkspace(deletingWs.id);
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
      await knowledgeApi.setDefaultKnowledgeWorkspace(workspaceId);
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
        await knowledgeApi.moveKnowledgeCard(movingCard.id, targetMoveWsId);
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
        mark={item.mark}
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

  // Cards for drilled workspace (or all cards if single workspace)
  const drilledWorkspaceCards = useMemo(() => {
    if (!currentDrilledWs) return mapItems;
    const wsCards = cards.filter(
      (c) => !c.workspace_id || c.workspace_id === currentDrilledWs.id
    );
    return wsCards.map((c) => ({
      ...toMapItem(c, activeWorkspaceId, workspaceTitleById),
      mark: markOf?.(c.id),
    }));
  }, [cards, currentDrilledWs, activeWorkspaceId, workspaceTitleById, mapItems, markOf]);

  const drilldownHeader = currentDrilledWs ? (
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

    </>
  );

  const archiveFooter = onOpenArchive ? (
    <button type="button" className="dir-archive-link" onClick={onOpenArchive}>
      {t("modules.tab.archived")}
    </button>
  ) : undefined;

  // Inside a workspace: render ItemOutline with the drilldown back bar
  if (currentDrilledWs) {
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
          hoverExpand={hoverExpand}
          onToggleCollapsed={onToggleCollapsed}
          onWidthChange={onWidthChange}
          footer={archiveFooter}
        />
        {renderModals()}
      </>
    );
  }

  // All Workspaces view
  return (
    <>
      <SidebarFrame
        title={t("knowledge.workspaces")}
        collapsed={collapsed}
        width={width}
        hoverExpand={hoverExpand}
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
        </div>
        <div className="side-list kg-outline" ref={listRef}>
          {query.trim() ? renderSearchResults() : renderDrilldownWorkspaceList()}
        </div>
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
