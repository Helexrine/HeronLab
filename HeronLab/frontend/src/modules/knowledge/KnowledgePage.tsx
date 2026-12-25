import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { formerPlace } from "../../components/framework/place";
import { api, type KnowledgeCard, type KnowledgeGraph, type MappingRunSummary, type SuggestedLink } from "../../api";
import { ConfirmModal } from "../../components/ConfirmModal";
import { MapFromButton } from "../../components/framework/materials/MapButtons";
import { PageHeader, type PageHeaderMenuItem } from "../../components/framework/PageHeader";
import type { StartMapping } from "../../components/framework/types";
import { useI18n } from "../../i18n";
import type { HeronModuleProps } from "../../moduleRegistry";
import { type CardDialog, CardDialogs, type CardLink, removeLink } from "./CardDialogs";
import { ItemMap } from "../../components/framework/map/ItemMap";
import { ItemOutline } from "../../components/framework/map/ItemOutline";
import { type MapNode, type Pin, ROOT_KEY } from "../../components/framework/map/mapLayout";
import type { MapLabels } from "../../components/framework/map/types";
import type { ItemDrop } from "../../components/framework/map/useItemDrag";
import { listedBy, toMapItem } from "./cardItems";
import { similarCards } from "./cardNames";
import { CardReader } from "./CardReader";
import { ChangeMark } from "./ChangeMark";
import { onCardRestored, onLinksUndone } from "./knowledgeUndo";
import { LinkSuggestions } from "./LinkSuggestions";
import { ReviewMark } from "./ReviewMark";
import { useCardText } from "./mapping/cardText";
import { MappingRecords } from "./mapping/MappingRecords";
import { MappingStart } from "./mapping/MappingStart";
import { MappingView } from "./mapping/MappingView";
import "./knowledge.css";

/** Kept from before the map was a framework, so what a user chose stays. */
const MAP_STORAGE_KEY = "heron.knowledge";

const NO_PINS = {};

/** Where a node is, as far as its menu and the bin need to know. */
type NodePlace = Partial<Pick<MapNode, "branch" | "key" | "lowerId">>;

/** A card whose text is open at one place of the map. */
interface OpenCard {
  key: string;
  cardId: string;
  body: string;
  draft?: string;
}

interface Place {
  cardId: string;
  expanded: Set<string>;
}

function marksOf(card: KnowledgeCard, behind: boolean): React.ReactNode {
  if (card.review !== "active" && !behind) return undefined;
  return (
    <>
      {card.review === "active" && <ReviewMark />}
      {behind && <ChangeMark />}
    </>
  );
}

const nextTick = () => new Promise((resolve) => window.setTimeout(resolve));

/** Cards without a card above them come first: they are the entrances to the graph. */
function entrancesFirst(cards: KnowledgeCard[]): KnowledgeCard[] {
  const listed = listedBy(cards, "child");
  return [...cards.filter((c) => !listed.has(c.id)), ...cards.filter((c) => listed.has(c.id))];
}

export const KnowledgePage: React.FC<HeronModuleProps> = ({
  place: kept,
  reloadToken,
  settings,
  onUpdateSettings,
  isTabVisible,
  startMapping,
  onConsumeStartMapping,
  initialWorkspaceId,
  onConsumeInitialWorkspace,
  reviewAvailable = false,
}) => {
  const { t } = useI18n();
  const [startingMapping, setStartingMapping] = useState<StartMapping | "open" | null>(null);
  const mt = useCardText();
  const [runId, setRunId] = useState(() => kept.read("run", ""));
  const [view, setView] = useState<"map" | "records" | "links">(() => kept.read("view", "map"));
  const [links, setLinks] = useState<SuggestedLink[]>([]);
  const [runs, setRuns] = useState<MappingRunSummary[]>([]);
  const [cards, setCards] = useState<KnowledgeCard[] | null>(null);
  /** Cards whose text is behind their material. */
  const [behind, setBehind] = useState<Set<string>>(() => new Set());
  const [positions, setPositions] = useState<KnowledgeGraph["positions"]>({});
  const [place, setPlace] = useState<Place | null>(null);
  const [history, setHistory] = useState<Place[]>([]);
  const [openCards, setOpenCards] = useState<OpenCard[]>([]);
  const [confirmRemove, setConfirmRemove] = useState(false);
  const [dialog, setDialog] = useState<CardDialog | null>(null);
  const [msg, setMsg] = useState("");
  const openRequestRef = useRef(0);
  const savingRef = useRef(new Map<string, Promise<void>>());
  const draftsRef = useRef(new Map<string, string>());

  const byId = useMemo(() => new Map((cards || []).map((c) => [c.id, c])), [cards]);
  const ordered = useMemo(() => entrancesFirst(cards || []), [cards]);
  const items = useMemo(
    () =>
      new Map(
        (cards || []).map((c) => [
          c.id,
          { ...toMapItem(c), mark: marksOf(c, behind.has(c.id)) },
        ])
      ),
    [cards, behind]
  );
  const orderedItems = useMemo(() => ordered.map((c) => items.get(c.id)!), [ordered, items]);
  const similar = useMemo(() => similarCards(ordered).map((g) => g.map((c) => c.id)), [ordered]);
  const openItems = useMemo(() => openCards.map((c) => ({ key: c.key, id: c.cardId })), [openCards]);
  const labels = useMemo<MapLabels>(
    () => ({
      current: t("knowledge.view.current"),
      upper: t("knowledge.upper"),
      linkedFrom: t("knowledge.linkedFrom"),
      noneBelow: t("knowledge.noneBelow"),
      noMatch: t("knowledge.noMatch"),
      allItems: t("knowledge.filter.allCards"),
      scope: t("knowledge.filter.scope"),
      addItem: t("knowledge.addCard"),
      newItem: t("knowledge.newCard"),
      alsoHere: t("knowledge.alsoHere"),
    }),
    [t]
  );
  const showError = useCallback((message: string) => setMsg(`Error: ${message}`), []);

  const loadChanges = useCallback(() => {
    api.getMaterialChanges().then((changes) => setBehind(new Set(Object.keys(changes))), () => undefined);
  }, []);

  const loadLinks = useCallback(() => {
    api.getSuggestedLinks().then(setLinks, () => undefined);
  }, []);

  const reload = useCallback(async () => {
    loadChanges();
    loadLinks();
    try {
      const graph = await api.getKnowledgeGraph();
      setCards(graph.cards);
      setPositions(graph.positions);
    } catch (err) {
      setCards((prev) => prev || []);
      showError(err instanceof Error ? err.message : String(err));
    }
  }, [showError, loadChanges, loadLinks]);

  useEffect(() => {
    void reload();
  }, [reload, reloadToken]);

  useEffect(() => onCardRestored(() => void reload()), [reload]);
  useEffect(() => onLinksUndone(() => void reload()), [reload]);

  const loadRuns = useCallback(() => {
    api.listMappingRuns().then(setRuns, () => undefined);
  }, []);
  useEffect(() => {
    if (!runId) loadRuns();
  }, [runId, loadRuns, reloadToken]);

  /** Shows a pass, at a step or else where it was left; an empty id closes it. */
  const showRun = useCallback(
    (id: string, step?: number) => {
      if (step) kept.write("step", step, id);
      kept.write("run", id);
      setRunId(id);
    },
    [kept]
  );
  const showView = useCallback(
    (next: "map" | "records" | "links") => {
      kept.write("view", next);
      setView(next);
    },
    [kept]
  );

  useEffect(() => {
    if (!startMapping) return;
    showRun("");
    setStartingMapping(startMapping);
    onConsumeStartMapping?.();
  }, [startMapping, onConsumeStartMapping, showRun]);

  const closeAll = useCallback(() => {
    openRequestRef.current += 1;
    setOpenCards((open) => (open.length > 0 ? [] : open));
  }, []);

  const openReader = useCallback(
    async (key: string, cardId: string) => {
      const request = openRequestRef.current;
      // One card can be shown in several places, but its text is open in one of them only.
      setOpenCards((open) => open.filter((c) => c.cardId !== cardId));
      try {
        await nextTick();
        await savingRef.current.get(cardId);
        const { body } = await api.getKnowledgeCardBody(cardId);
        if (request === openRequestRef.current) {
          const opened = { key, cardId, body, draft: draftsRef.current.get(cardId) };
          setOpenCards((open) => [...open.filter((c) => c.cardId !== cardId), opened]);
        }
      } catch (err) {
        showError(err instanceof Error ? err.message : String(err));
      }
    },
    [showError]
  );

  const goTo = useCallback(
    (next: Place) => {
      closeAll();
      setMsg("");
      setPlace(next);
      kept.write("item", next.cardId);
    },
    [closeAll, kept]
  );

  // "item:<id>" comes from another page asking to see one card.
  useEffect(() => {
    if (!initialWorkspaceId?.startsWith("item:") || !cards || !place) return;
    const cardId = initialWorkspaceId.slice("item:".length);
    if (byId.has(cardId)) {
      showRun("");
      showView("map");
      goTo({ cardId, expanded: new Set() });
    }
    onConsumeInitialWorkspace?.();
  }, [initialWorkspaceId, cards, place, byId, goTo, showRun, showView, onConsumeInitialWorkspace]);

  // Keep a valid centre card after loading, and after cards were removed.
  useEffect(() => {
    if (!cards || (place && byId.has(place.cardId))) return;
    closeAll();
    setHistory([]);
    const last = kept.read("item", formerPlace("heron.knowledge.lastCard.v1"));
    const start = byId.get(last) || ordered[0];
    setPlace(start ? { cardId: start.id, expanded: new Set() } : null);
  }, [cards, place, byId, ordered, closeAll, kept]);

  const enter = (cardId: string) => {
    if (!place || cardId === place.cardId) return;
    setHistory((h) => [...h, place]);
    goTo({ cardId, expanded: new Set() });
  };

  /** Follows a card name in a text: to that card, with its text open. */
  const openNamed = (cardId: string) => {
    const card = byId.get(cardId);
    if (!card) return;
    enter(cardId);
    if (card.has_body) void openReader(ROOT_KEY, cardId);
  };

  const goBack = () => {
    const previous = [...history];
    let target = previous.pop();
    while (target && !byId.has(target.cardId)) target = previous.pop();
    setHistory(previous);
    if (target) goTo(target);
  };

  const toggle = (key: string) => {
    // Open cards below the node being collapsed.
    if (place?.expanded.has(key)) {
      setOpenCards((open) => open.filter((c) => !c.key.startsWith(`${key}/`)));
    }
    setPlace((p) => {
      if (!p) return p;
      const expanded = new Set(p.expanded);
      if (!expanded.delete(key)) expanded.add(key);
      return { ...p, expanded };
    });
  };

  const changeSample = async (action: () => Promise<unknown>) => {
    try {
      await action();
      setMsg("");
      await reload();
    } catch (err) {
      showError(err instanceof Error ? err.message : String(err));
    }
  };

  /** Expands the branch that now lists a new card. */
  const showAdded = (nodeKey: string) => (branchId: string) => {
    setPlace((p) => p && { ...p, expanded: new Set([...p.expanded, nodeKey, `${nodeKey}/${branchId}`]) });
  };

  const change = async <T extends KnowledgeGraph>(action: () => Promise<T>, closeText = false): Promise<T> => {
    if (closeText) {
      closeAll();
      // Closing saves the texts; the change must come after that.
      await nextTick();
      await Promise.all(savingRef.current.values());
    }
    const result = await action();
    setMsg("");
    setCards(result.cards);
    setPositions(result.positions);
    loadLinks();
    return result;
  };

  const pin = async (centerId: string, key: string, offset: Pin) => {
    setPositions((all) => ({ ...all, [centerId]: { ...all[centerId], [key]: offset } }));
    try {
      await api.saveKnowledgePosition(centerId, key, offset);
    } catch (err) {
      showError(err instanceof Error ? err.message : String(err));
    }
  };

  const resetPins = async (centerId: string) => {
    try {
      setPositions((await api.resetKnowledgePositions(centerId)).positions);
    } catch (err) {
      showError(err instanceof Error ? err.message : String(err));
    }
  };

  const trash = (node: MapNode) => {
    const owner = node.branch && byId.get(node.branch.ownerId);
    const nodeCard = node.item && byId.get(node.item.id);
    if (nodeCard) {
      const link = linkOf(nodeCard, node);
      setDialog(link ? { type: "trash", card: nodeCard, link } : { type: "delete", card: nodeCard });
    } else if (node.branch && owner) {
      setDialog({ type: "deleteBranch", card: owner, branchId: node.branch.id });
    }
  };

  /** What taking a node out ends: its place in a branch, or for a card above, that of the card below it. */
  const linkOf = (card: KnowledgeCard, node?: NodePlace): CardLink | undefined => {
    const { lowerId, branch } = node || {};
    const lower = lowerId ? byId.get(lowerId) : card;
    const upper = lowerId ? card : branch && byId.get(branch.ownerId);
    const branches = upper?.branches.filter((b) =>
      lowerId ? b.kind === "child" && b.card_ids.includes(lowerId) : b.id === branch?.id
    );
    return lower && upper && branches?.length ? { lower, upper, branches } : undefined;
  };

  const takeOut = async (link: CardLink) => {
    try {
      await change(() => removeLink(link));
      setMsg(t("knowledge.takenOut", { title: link.lower.title, upper: link.upper.title }));
    } catch (err) {
      showError(err instanceof Error ? err.message : String(err));
    }
  };

  /** Files a card dragged in the outline. */
  const drop = async ({ itemId, fromBranchId, ownerId, branchId }: ItemDrop) => {
    const card = byId.get(itemId);
    const owner = byId.get(ownerId);
    if (!card || !owner) return;
    if (!branchId) {
      setDialog({ type: "move", card, fromBranchId, toTitle: owner.title });
      return;
    }
    try {
      await change(() =>
        api.placeKnowledgeCard({
          owner_id: ownerId,
          card_id: card.id,
          branch_id: branchId,
          ...(fromBranchId ? { from_branch_id: fromBranchId } : {}),
        })
      );
    } catch (err) {
      showError(err instanceof Error ? err.message : String(err));
    }
  };

  const setReview = async (card: KnowledgeCard, action: "add" | "pause") => {
    try {
      // A text still being typed decides whether the card can be added.
      await Promise.all(savingRef.current.values());
      await change(() => api.setKnowledgeCardReview(card.id, action));
      window.dispatchEvent(
        new CustomEvent("heron:workspace-mutated", { detail: { moduleType: "knowledge" } })
      );
    } catch (err) {
      showError(err instanceof Error ? err.message : String(err));
    }
  };

  const reviewItem = (card: KnowledgeCard): PageHeaderMenuItem => {
    const on = card.review === "active";
    return {
      id: "review",
      label: t(on ? "knowledge.review.pause" : "knowledge.review.add"),
      disabled: !on && !card.has_body,
      title: !on && !card.has_body ? t("knowledge.review.needText") : undefined,
      onSelect: () => void setReview(card, on ? "pause" : "add"),
    };
  };

  const readerTools = (card: KnowledgeCard) => {
    const item = reviewItem(card);
    return (
      <button
        type="button"
        className="kg-reader-btn"
        disabled={item.disabled}
        title={item.title}
        onClick={item.onSelect}
      >
        {item.label}
      </button>
    );
  };

  const cardMenu = (
    card: KnowledgeCard,
    node?: NodePlace
  ): PageHeaderMenuItem[] => {
    const link = linkOf(card, node);
    const branchId = node?.branch?.id;
    const branch = node?.branch && byId.get(node.branch.ownerId)?.branches.find((b) => b.id === branchId);
    const nodeKey = node?.lowerId ? undefined : node?.key;
    return [
      {
        id: "add",
        label: t("knowledge.addCard"),
        onSelect: () => setDialog({ type: "add", card, onAdded: nodeKey ? showAdded(nodeKey) : undefined }),
      },
      ...(reviewAvailable ? [reviewItem(card)] : []),
      { id: "names", label: t("knowledge.names"), onSelect: () => setDialog({ type: "names", card }) },
      ...(branch
        ? [
            {
              id: "move",
              label: t("knowledge.moveTo"),
              onSelect: () => setDialog({ type: "move", card, fromBranchId: branch.id }),
            },
          ]
        : []),
      ...(link
        ? [
            {
              id: "take-out",
              label: branch
                ? t("knowledge.takeOut", { branch: branch.title })
                : t("knowledge.takeLowerOut", { lower: link.lower.title }),
              onSelect: () => void takeOut(link),
            },
          ]
        : []),
      { id: "merge", label: t("knowledge.mergeWith"), onSelect: () => setDialog({ type: "merge", card }) },
      {
        id: "delete",
        label: t("knowledge.deleteCard"),
        danger: true,
        onSelect: () => setDialog({ type: "delete", card }),
      },
    ];
  };

  const nodeMenu = (node: MapNode): PageHeaderMenuItem[] => {
    const nodeCard = node.item && byId.get(node.item.id);
    if (nodeCard) return cardMenu(nodeCard, node);
    const card = node.branch && byId.get(node.branch.ownerId);
    if (!node.branch || !card) return [];
    return branchMenu(card, node.branch.id, node.key.slice(0, node.key.lastIndexOf("/")));
  };

  const branchMenu = (card: KnowledgeCard, branchId: string, ownerKey?: string): PageHeaderMenuItem[] => {
    return [
      {
        id: "add",
        label: t("knowledge.addCard"),
        onSelect: () =>
          setDialog({ type: "add", card, branchId, onAdded: ownerKey ? showAdded(ownerKey) : undefined }),
      },
      {
        id: "rename",
        label: t("knowledge.renameBranch"),
        onSelect: () => setDialog({ type: "renameBranch", card, branchId }),
      },
      {
        id: "delete",
        label: t("knowledge.deleteBranch"),
        danger: true,
        onSelect: () => setDialog({ type: "deleteBranch", card, branchId }),
      },
    ];
  };

  const renderCard = (node: MapNode, actions: { onHeight: (height: number) => void; onClose: () => void }) => {
    const open = openCards.find((c) => c.key === node.key);
    if (!open) return null;
    const { key, cardId } = open;
    return (
      <CardReader
        key={key + cardId}
        cardId={cardId}
        title={node.title}
        savedBody={open.body}
        draft={open.draft}
        tools={reviewAvailable && byId.has(cardId) ? readerTools(byId.get(cardId)!) : undefined}
        onEnter={node.key === ROOT_KEY ? undefined : () => enter(cardId)}
        onClose={actions.onClose}
        onOpenCard={openNamed}
        onHeightChange={actions.onHeight}
        onSaving={(done) => {
          savingRef.current.set(cardId, done);
        }}
        onSaved={(body) => {
          draftsRef.current.delete(cardId);
          setCards(
            (list) =>
              list &&
              list.map((c) =>
                c.id === cardId ? { ...c, has_body: Boolean(body.trim()), is_sample: false } : c
              )
          );
          loadLinks();
        }}
        onSaveFailed={(body, message) => {
          draftsRef.current.set(cardId, body);
          showError(message);
        }}
        onUpdateStarted={(id) => {
          closeAll();
          showRun(id, 4);
        }}
        onMaterialSettled={loadChanges}
        onError={showError}
      />
    );
  };

  if (!cards) return <div className="panel muted">{t("common.loading")}</div>;

  const center = place ? byId.get(place.cardId) : undefined;
  const previous = history[history.length - 1];
  const previousTitle = previous && byId.get(previous.cardId)?.title;
  const menuItems: PageHeaderMenuItem[] = [
    {
      id: "add-sample",
      label: t("knowledge.addSample"),
      onSelect: () => void changeSample(api.addKnowledgeSample),
    },
    ...(cards.some((c) => c.is_sample)
      ? [
          {
            id: "remove-sample",
            label: t("knowledge.removeSample"),
            danger: true,
            onSelect: () => setConfirmRemove(true),
          },
        ]
      : []),
  ];

  if (runId) {
    return (
      <MappingView
        runId={runId}
        place={kept}
        isTabVisible={isTabVisible}
        settings={settings}
        onUpdateSettings={onUpdateSettings}
        onClose={() => {
          showRun("");
          void reload();
        }}
      />
    );
  }

  return (
    <>
      {view === "map" && place && center && (
        <ItemOutline
          items={orderedItems}
          centerId={center.id}
          previousId={previous?.cardId}
          labels={labels}
          storageKey={MAP_STORAGE_KEY}
          similar={similar}
          searchTexts={async (query) =>
            (await api.searchKnowledgeTexts(query)).map(({ card_id, ...hit }) => ({ id: card_id, ...hit }))
          }
          itemMenu={(id, branch, lowerId) => cardMenu(byId.get(id)!, { branch, lowerId })}
          branchMenu={(id, branchId) => branchMenu(byId.get(id)!, branchId)}
          onAdd={(id, branchId) => setDialog({ type: "add", card: byId.get(id)!, branchId })}
          onEnter={enter}
          onDrop={(dropped) => void drop(dropped)}
          onCreate={() => setDialog({ type: "create" })}
          collapsed={settings.directorySidebarCollapsed}
          width={settings.sidebarWidth}
          onToggleCollapsed={() =>
            onUpdateSettings({ directorySidebarCollapsed: !settings.directorySidebarCollapsed })
          }
          onWidthChange={(sidebarWidth) => onUpdateSettings({ sidebarWidth })}
        />
      )}
      <div className="kg-page">
        <PageHeader
          title={
            view === "map"
              ? center?.title || t("knowledge.title")
              : view === "records"
                ? mt("records")
                : `${t("knowledge.links")} ${links.length}`
          }
          meta={view !== "map" || center ? [t("knowledge.title")] : []}
          back={
            view === "map" && previousTitle
              ? { label: t("knowledge.backTo", { title: previousTitle }), onClick: goBack }
              : undefined
          }
          actions={
            <>
              {view === "map" && links.length > 0 && (
                <button type="button" onClick={() => showView("links")}>
                  {t("knowledge.links")} {links.length}
                </button>
              )}
              <button type="button" onClick={() => showView(view === "map" ? "records" : "map")}>
                {view === "map" ? `${mt("records")}${runs.length ? ` ${runs.length}` : ""}` : mt("mapView")}
              </button>
              <MapFromButton module="knowledge" isTabVisible={isTabVisible} onClick={() => setStartingMapping("open")} />
            </>
          }
          menuItems={view === "map" && center ? menuItems : []}
          msg={msg}
        />
        {view === "records" ? (
          <MappingRecords
            runs={runs}
            onOpen={(id, step) => {
              closeAll();
              showRun(id, step);
            }}
            onForgotten={loadRuns}
          />
        ) : view === "links" ? (
          <LinkSuggestions
            links={links}
            cards={byId}
            onConnect={async (pairs) => (await change(() => api.connectCards(pairs, t("knowledge.links.branch")), true)).added}
            onDismiss={async (pairs) => setLinks(await api.dismissLinks(pairs))}
            onError={showError}
          />
        ) : place && center ? (
          <div className="panel kg-map-panel">
            <ItemMap
              items={items}
              centerId={place.cardId}
              expanded={place.expanded}
              labels={labels}
              storageKey={MAP_STORAGE_KEY}
              openItems={openItems}
              renderOpen={renderCard}
              menuFor={nodeMenu}
              pins={positions[place.cardId] || NO_PINS}
              onPin={(key, offset) => void pin(place.cardId, key, offset)}
              onResetPins={() => void resetPins(place.cardId)}
              onTrash={trash}
              onToggle={toggle}
              onEnter={enter}
              onOpen={(key, cardId) => void openReader(key, cardId)}
              onClose={(key) => setOpenCards((open) => open.filter((c) => c.key !== key))}
              onCloseAll={closeAll}
            />
          </div>
        ) : (
          <div className="panel kg-empty">
            <p>{t("knowledge.empty")}</p>
            <div className="action-bar-nowrap">
              <button type="button" className="primary" onClick={() => setDialog({ type: "create" })}>
                {t("knowledge.newCard")}
              </button>
              <button type="button" onClick={() => void changeSample(api.addKnowledgeSample)}>
                {t("knowledge.addSample")}
              </button>
            </div>
          </div>
        )}
        {startingMapping && (
          <MappingStart
            start={startingMapping === "open" ? null : startingMapping}
            isTabVisible={isTabVisible}
            onClose={() => setStartingMapping(null)}
            onOpen={(id) => {
              closeAll();
              setStartingMapping(null);
              showRun(id);
            }}
          />
        )}
        {dialog && (
          <CardDialogs
            dialog={dialog}
            cards={byId}
            onClose={() => setDialog(null)}
            onChange={change}
            onCreated={(cardId) => {
              setHistory((h) => (place ? [...h, place] : h));
              goTo({ cardId, expanded: new Set() });
            }}
          />
        )}
        <ConfirmModal
          open={confirmRemove}
          danger
          title={t("knowledge.removeSample")}
          message={t("knowledge.removeSampleMessage")}
          confirmLabel={t("common.remove")}
          onCancel={() => setConfirmRemove(false)}
          onConfirm={() => {
            setConfirmRemove(false);
            void changeSample(api.removeKnowledgeSample);
          }}
        />
      </div>
    </>
  );
};
