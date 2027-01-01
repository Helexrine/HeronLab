import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { formerPlace } from "../../components/framework/place";
import {
  knowledgeApi,
  type KnowledgeCard,
  type KnowledgeGraph,
  type KnowledgeWorkspace,
  type MappingRunSummary,
} from "./api";
import { ConfirmModal } from "../../components/ConfirmModal";
import { MapFromButton } from "../../components/framework/materials/MapButtons";
import { PageHeader, type PageHeaderMenuItem } from "../../components/framework/PageHeader";
import type { StartMapping } from "../../components/framework/types";
import { useI18n } from "../../i18n";
import type { HeronModuleProps } from "../../moduleRegistry";
import { type CardDialog, CardDialogs, type CardLink, removeLink } from "./CardDialogs";
import {
  ItemMap,
  type CanvasBranchDrop,
  type InitialFloatingRequest,
  type ItemConnectEvent,
} from "../../components/framework/map/ItemMap";
import { KnowledgeSidebar } from "./KnowledgeSidebar";
import { type MapNode, type Pin, type RelatedDisplayMode, ROOT_KEY } from "../../components/framework/map/mapLayout";
import type { MapLabels } from "../../components/framework/map/types";
import type { ItemDrop } from "../../components/framework/map/useItemDrag";
import { isAbove, listedBy, toMapItem } from "./cardItems";
import { similarCards } from "./cardNames";
import { CardReader } from "./CardReader";
import { ChangeMark } from "./ChangeMark";
import { ConnectPopover } from "./ConnectPopover";
import { onCardRestored } from "./knowledgeUndo";
import { ReviewMark } from "./ReviewMark";
import { SplitCardDialog } from "./SplitCardDialog";
import { useCardText } from "./mapping/cardText";
import { MappingRecords } from "./mapping/MappingRecords";
import { MappingStart } from "./mapping/MappingStart";
import { MappingView } from "./mapping/MappingView";
import { useBranchReview } from "./useBranchReview";
import "./knowledge.css";

/** Kept from before the map was a framework, so what a user chose stays. */
const MAP_STORAGE_KEY = "heron.knowledge";

const NO_PINS = {};

/** Where a node is, as far as its menu and the bin need to know. */
type NodePlace = {
  branch?: { id: string; ownerId: string };
  key?: string;
  lowerId?: string;
  isDirectRelated?: boolean;
};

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
  onActiveWorkspaceChange,
  onOpenArchive,
  reviewAvailable = false,
}) => {
  const { t } = useI18n();
  const [startingMapping, setStartingMapping] = useState<StartMapping | "open" | null>(null);
  const mt = useCardText();
  const [runId, setRunId] = useState(() => kept.read("run", ""));
  const [view, setView] = useState<"map" | "records">(() => kept.read("view", "map"));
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
  const [connectEvent, setConnectEvent] = useState<ItemConnectEvent | null>(null);
  const [splitCard, setSplitCard] = useState<KnowledgeCard | null>(null);
  const [pendingFloating, setPendingFloating] = useState<InitialFloatingRequest | null>(null);
  const [relatedDisplayMode, setRelatedDisplayMode] = useState<RelatedDisplayMode>("auto");
  const [relatedCollapseThreshold, setRelatedCollapseThreshold] = useState(6);
  const [readerHeaderStyle, setReaderHeaderStyle] = useState<"two-row" | "single-row">("two-row");
  const [msg, setMsg] = useState("");
  const openRequestRef = useRef(0);
  const savingRef = useRef(new Map<string, Promise<void>>());
  const draftsRef = useRef(new Map<string, string>());
  const [workspaces, setWorkspaces] = useState<KnowledgeWorkspace[]>([]);
  const [activeWorkspaceId, setActiveWorkspaceId] = useState<string>(() =>
    initialWorkspaceId && !initialWorkspaceId.startsWith("item:") ? initialWorkspaceId : ""
  );

  const workspaceTitleById = useMemo(
    () => new Map(workspaces.map((w) => [w.id, w.title])),
    [workspaces]
  );

  const byId = useMemo(() => new Map((cards || []).map((c) => [c.id, c])), [cards]);
  const center = place ? byId.get(place.cardId) : undefined;
  const canvasWorkspaceId = center?.workspace_id || activeWorkspaceId;
  const ordered = useMemo(() => entrancesFirst(cards || []), [cards]);
  const items = useMemo(
    () =>
      new Map(
        (cards || []).map((c) => [
          c.id,
          {
            ...toMapItem(c, canvasWorkspaceId, workspaceTitleById),
            mark: marksOf(c, behind.has(c.id)),
          },
        ])
      ),
    [cards, behind, canvasWorkspaceId, workspaceTitleById]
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
      newBranch: t("knowledge.createBranch"),
      alsoHere: t("knowledge.alsoHere"),
    }),
    [t]
  );
  const showError = useCallback((message: string) => setMsg(`Error: ${message}`), []);

  const applyDisplaySettings = useCallback((raw: Record<string, unknown>) => {
    const mode = raw.related_display_mode;
    if (mode === "auto" || mode === "direct" || mode === "branch") {
      setRelatedDisplayMode(mode);
    }
    const thresh = Number(raw.related_collapse_threshold);
    if (Number.isFinite(thresh) && thresh >= 1) {
      setRelatedCollapseThreshold(Math.max(1, Math.min(50, Math.round(thresh))));
    }
    const header = raw.reader_header_style;
    if (header === "two-row" || header === "single-row") {
      setReaderHeaderStyle(header);
    }
  }, []);

  const loadDisplaySettings = useCallback(() => {
    knowledgeApi.getMappingSettings().then(
      (res) => applyDisplaySettings(res.settings),
      () => undefined
    );
  }, [applyDisplaySettings]);

  const loadChanges = useCallback(() => {
    knowledgeApi.getMaterialChanges().then((changes) => setBehind(new Set(Object.keys(changes))), () => undefined);
  }, []);

  const reload = useCallback(async () => {
    loadChanges();
    loadDisplaySettings();
    try {
      const graph = await knowledgeApi.getKnowledgeGraph();
      setCards(graph.cards);
      setPositions(graph.positions);
      if (graph.workspaces) {
        setWorkspaces(graph.workspaces);
        setActiveWorkspaceId((prev) => {
          if (prev && graph.workspaces?.some((w) => w.id === prev)) return prev;
          const def = graph.workspaces?.find((w) => w.is_default);
          return def ? def.id : graph.workspaces?.[0]?.id || "";
        });
      }
    } catch (err) {
      setCards((prev) => prev || []);
      showError(err instanceof Error ? err.message : String(err));
    }
  }, [showError, loadChanges, loadDisplaySettings]);

  const openCardsRef = useRef(openCards);
  openCardsRef.current = openCards;
  const placeRef = useRef(place);
  placeRef.current = place;
  const historyRef = useRef(history);
  historyRef.current = history;
  const activeWsIdRef = useRef(activeWorkspaceId);
  activeWsIdRef.current = activeWorkspaceId;

  const activeWorkspace = useMemo(
    () => workspaces.find((w) => w.id === activeWorkspaceId) || null,
    [workspaces, activeWorkspaceId]
  );
  const activeWsTitle = activeWorkspace?.title || "";
  const activeWsFolderId = activeWorkspace?.folder_id || "";
  const centerCardId = center?.id || "";
  const openCardIdsKey = openCards.map((c) => c.cardId).join(",");

  useEffect(() => {
    if (!onActiveWorkspaceChange) return;
    if (!activeWorkspaceId) {
      onActiveWorkspaceChange(null);
      return;
    }
    const openCardIds = openCardIdsKey ? openCardIdsKey.split(",").filter(Boolean) : [];
    onActiveWorkspaceChange({
      moduleType: "knowledge",
      workspaceId: activeWorkspaceId,
      workspaceTitle: activeWsTitle || activeWorkspaceId,
      folderId: activeWsFolderId || undefined,
      uiContext: {
        view,
        center_card_id: centerCardId || undefined,
        open_card_ids: openCardIds,
      },
    });
  }, [onActiveWorkspaceChange, activeWorkspaceId, activeWsTitle, activeWsFolderId, view, centerCardId, openCardIdsKey]);

  useEffect(() => {
    return () => onActiveWorkspaceChange?.(null);
  }, [onActiveWorkspaceChange]);

  useEffect(() => {
    const onSettingsUpdated = (ev: Event) => {
      const detail = (ev as CustomEvent<Record<string, unknown>>).detail;
      if (detail) applyDisplaySettings(detail);
      else loadDisplaySettings();
    };
    window.addEventListener("heron:knowledge-settings-updated", onSettingsUpdated);
    return () => window.removeEventListener("heron:knowledge-settings-updated", onSettingsUpdated);
  }, [applyDisplaySettings, loadDisplaySettings]);

  useEffect(() => {
    const onWorkspaceMutated = (ev: Event) => {
      const detail = (ev as CustomEvent<{ moduleType?: string; source?: string }>).detail;
      if (detail?.moduleType !== "knowledge" || detail?.source === "review-toggle") return;
      loadChanges();
      loadDisplaySettings();
      void (async () => {
        try {
          const graph = await knowledgeApi.getKnowledgeGraph();
          setCards(graph.cards);
          setPositions(graph.positions);
          if (graph.workspaces) {
            setWorkspaces(graph.workspaces);
            setActiveWorkspaceId((prev) => {
              if (prev && graph.workspaces?.some((w) => w.id === prev)) return prev;
              const def = graph.workspaces?.find((w) => w.is_default);
              return def ? def.id : graph.workspaces?.[0]?.id || "";
            });
          }
          const cardMap = new Map(graph.cards.map((c) => [c.id, c]));
          const curOpen = openCardsRef.current;
          if (curOpen.length > 0) {
            const refreshed = await Promise.all(
              curOpen.map(async (oc) => {
                if (!cardMap.has(oc.cardId)) return null;
                try {
                  const { body } = await knowledgeApi.getKnowledgeCardBody(oc.cardId);
                  return { cardId: oc.cardId, body };
                } catch {
                  return { cardId: oc.cardId, body: oc.body };
                }
              })
            );
            const bodyByCardId = new Map(
              refreshed.filter((x): x is { cardId: string; body: string } => x !== null).map((x) => [x.cardId, x.body])
            );
            setOpenCards((prev) =>
              prev
                .filter((oc) => bodyByCardId.has(oc.cardId))
                .map((oc) => ({
                  ...oc,
                  body: bodyByCardId.get(oc.cardId)!,
                  draft: draftsRef.current.get(oc.cardId) ?? oc.draft,
                }))
            );
          }
          const curPlace = placeRef.current;
          if (curPlace && !cardMap.has(curPlace.cardId)) {
            const prevHistory = historyRef.current;
            let fallback: Place | null = null;
            for (let i = prevHistory.length - 1; i >= 0; i -= 1) {
              if (cardMap.has(prevHistory[i].cardId)) {
                fallback = prevHistory[i];
                break;
              }
            }
            if (!fallback) {
              const targetWs = activeWsIdRef.current;
              const orderedNext = entrancesFirst(graph.cards);
              const inWs = orderedNext.find((c) => c.workspace_id === targetWs);
              const pick = inWs || orderedNext[0];
              fallback = pick ? { cardId: pick.id, expanded: new Set() } : null;
            }
            setPlace(fallback);
          }
        } catch (err) {
          showError(err instanceof Error ? err.message : String(err));
        }
      })();
    };
    window.addEventListener("heron:workspace-mutated", onWorkspaceMutated);
    return () => window.removeEventListener("heron:workspace-mutated", onWorkspaceMutated);
  }, [loadChanges, loadDisplaySettings, showError]);

  useEffect(() => {
    void reload();
  }, [reload, reloadToken]);

  useEffect(() => onCardRestored(() => void reload()), [reload]);

  const loadRuns = useCallback(() => {
    knowledgeApi.listMappingRuns().then(setRuns, () => undefined);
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
    (next: "map" | "records") => {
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
        const { body } = await knowledgeApi.getKnowledgeCardBody(cardId);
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

  useEffect(() => {
    if (!initialWorkspaceId || initialWorkspaceId.startsWith("item:") || workspaces.length === 0) return;
    if (workspaces.some((w) => w.id === initialWorkspaceId)) {
      setActiveWorkspaceId(initialWorkspaceId);
      onConsumeInitialWorkspace?.();
    }
  }, [initialWorkspaceId, workspaces, onConsumeInitialWorkspace]);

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
    setPendingFloating(null);
    setHistory((h) => [...h, place]);
    goTo({ cardId, expanded: new Set() });
  };

  const enterAsParentTarget = (parentCardId: string, childCardId: string) => {
    if (!parentCardId || parentCardId === childCardId) return;
    setHistory((h) => (place ? [...h, place] : h));
    setPendingFloating({ centerId: parentCardId, itemId: childCardId, token: Date.now() });
    goTo({ cardId: parentCardId, expanded: new Set() });
  };

  const goBack = () => {
    const previous = [...history];
    let target = previous.pop();
    while (target && !byId.has(target.cardId)) target = previous.pop();
    setPendingFloating(null);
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
    if (result.workspaces) {
      setWorkspaces(result.workspaces);
    }
    return result;
  };

  const pin = async (centerId: string, key: string, offset: Pin) => {
    setPositions((all) => ({ ...all, [centerId]: { ...all[centerId], [key]: offset } }));
    try {
      await knowledgeApi.saveKnowledgePosition(centerId, key, offset);
    } catch (err) {
      showError(err instanceof Error ? err.message : String(err));
    }
  };

  const resetPins = async (centerId: string) => {
    try {
      setPositions((await knowledgeApi.resetKnowledgePositions(centerId)).positions);
    } catch (err) {
      showError(err instanceof Error ? err.message : String(err));
    }
  };

  const trash = (node: MapNode) => {
    const owner = node.branch && byId.get(node.branch.ownerId);
    const nodeCard = node.item && byId.get(node.item.id);
    if (nodeCard) {
      const link = linkOf(nodeCard, {
        branch: node.branch,
        key: node.key,
        lowerId: node.lowerId,
        isDirectRelated: node.isDirectRelated,
      });
      setDialog(link ? { type: "trash", card: nodeCard, link } : { type: "delete", card: nodeCard });
    } else if (node.branch && owner) {
      setDialog({ type: "deleteBranch", card: owner, branchId: node.branch.id });
    }
  };

  const buildRelatedPair = (other: KnowledgeCard) => {
    if (!center || center.id === other.id) return undefined;
    const defaultTitle = t("knowledge.defaultRelatedBranch");
    const removals: { branchId: string; cardId: string; pruneIfEmpty: boolean }[] = [];
    for (const b of center.branches) {
      if (b.kind === "related" && b.card_ids.includes(other.id)) {
        removals.push({
          branchId: b.id,
          cardId: other.id,
          pruneIfEmpty: b.title === defaultTitle && b.card_ids.length === 1,
        });
      }
    }
    for (const b of other.branches) {
      if (b.kind === "related" && b.card_ids.includes(center.id)) {
        removals.push({
          branchId: b.id,
          cardId: center.id,
          pruneIfEmpty: b.title === defaultTitle && b.card_ids.length === 1,
        });
      }
    }
    return removals.length > 0 ? { center, other, removals } : undefined;
  };

  /** What taking a node out ends: its place in a branch, a parent edge, or a symmetric related link. */
  const linkOf = (card: KnowledgeCard, node?: NodePlace): CardLink | undefined => {
    const { lowerId, branch, isDirectRelated, key } = node || {};
    if (isDirectRelated || (key && key.includes("/linked-from/") && !branch)) {
      const relatedPair = buildRelatedPair(card);
      if (relatedPair) {
        return { lower: card, upper: relatedPair.center, branches: [], relatedPair };
      }
    }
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
        knowledgeApi.placeKnowledgeCard({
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

  /** Drops an item from outline or temp card directly onto a canvas branch box. */
  const dropToCanvasBranch = async ({ itemId, ownerId, branchId, branchKey }: CanvasBranchDrop) => {
    try {
      await change(() =>
        knowledgeApi.placeKnowledgeCard({
          owner_id: ownerId,
          card_id: itemId,
          branch_id: branchId,
        })
      );
      setPlace((p) => p && { ...p, expanded: new Set([...p.expanded, branchKey]) });
    } catch (err) {
      showError(err instanceof Error ? err.message : String(err));
    }
  };

  const switchBranchKind = async (
    card: KnowledgeCard,
    branch: KnowledgeCard["branches"][number]
  ) => {
    const nextKind = branch.kind === "child" ? "related" : "child";
    if (nextKind === "child" && branch.card_ids.some((id) => isAbove(byId, id, card.id))) {
      showError(t("knowledge.switchChildCycle"));
      return;
    }
    try {
      await change(() => knowledgeApi.updateKnowledgeBranch(branch.id, { kind: nextKind }));
    } catch (err) {
      showError(err instanceof Error ? err.message : String(err));
    }
  };

  const moveBranch = async (card: KnowledgeCard, branchId: string, delta: -1 | 1) => {
    const ids = card.branches.map((b) => b.id);
    const idx = ids.indexOf(branchId);
    const nextIdx = idx + delta;
    if (idx < 0 || nextIdx < 0 || nextIdx >= ids.length) return;
    [ids[idx], ids[nextIdx]] = [ids[nextIdx], ids[idx]];
    try {
      await change(() => knowledgeApi.reorderKnowledgeBranches(card.id, ids));
    } catch (err) {
      showError(err instanceof Error ? err.message : String(err));
    }
  };

  const countSymmetricRelated = (card: KnowledgeCard, extraId?: string) => {
    const seen = new Set<string>();
    for (const b of card.branches) {
      if (b.kind === "related") b.card_ids.forEach((id) => id !== card.id && seen.add(id));
    }
    for (const c of cards || []) {
      if (c.id === card.id) continue;
      if (c.branches.some((b) => b.kind === "related" && b.card_ids.includes(card.id))) {
        seen.add(c.id);
      }
    }
    if (extraId && extraId !== card.id) seen.add(extraId);
    return seen.size;
  };

  const linkRelated = async (
    source: KnowledgeCard,
    target: KnowledgeCard,
    sourceKey: string,
    suggestedPin?: Pin
  ) => {
    const isTargetCenter = Boolean(place?.cardId && target.id === place.cardId);
    const owner = isTargetCenter ? target : source;
    const other = isTargetCenter ? source : target;
    const ownerKey = isTargetCenter ? ROOT_KEY : sourceKey;

    const alreadyLinked =
      owner.branches.some((b) => b.kind === "related" && b.card_ids.includes(other.id)) ||
      other.branches.some((b) => b.kind === "related" && b.card_ids.includes(owner.id));

    const defaultTitle = t("knowledge.defaultRelatedBranch");
    const exactRelated = owner.branches.find(
      (b) => b.title === defaultTitle && b.kind === "related"
    );
    const titleTakenByChild = owner.branches.some(
      (b) => b.title === defaultTitle && b.kind !== "related"
    );
    const fallbackRelated = titleTakenByChild
      ? owner.branches.find((b) => b.kind === "related")
      : undefined;
    let branchTitle = defaultTitle;
    if (titleTakenByChild && !fallbackRelated) {
      let n = 2;
      while (owner.branches.some((b) => b.title === `${defaultTitle} ${n}`)) n += 1;
      branchTitle = `${defaultTitle} ${n}`;
    }
    const existing = exactRelated ?? fallbackRelated;

    let graph: KnowledgeGraph | null = null;
    if (!alreadyLinked) {
      graph = await change(() =>
        knowledgeApi.placeKnowledgeCard({
          owner_id: owner.id,
          card_id: other.id,
          ...(existing ? { branch_id: existing.id } : { branch_title: branchTitle, kind: "related" }),
        })
      );
    }

    const totalRelatedAfter = countSymmetricRelated(owner, other.id);
    const useDirect =
      owner.id === place?.cardId &&
      (relatedDisplayMode === "direct" ||
        (relatedDisplayMode === "auto" && totalRelatedAfter <= relatedCollapseThreshold));

    if (useDirect && suggestedPin) {
      await pin(owner.id, `${ROOT_KEY}/related/${other.id}`, suggestedPin);
    } else if (!useDirect && graph && !ownerKey.startsWith("temp/")) {
      const updatedOwner = graph.cards.find((c) => c.id === owner.id);
      const usedBranch =
        updatedOwner?.branches.find((b) => b.id === existing?.id) ??
        updatedOwner?.branches.find((b) => b.title === branchTitle);
      if (usedBranch) {
        setPlace(
          (p) => p && { ...p, expanded: new Set([...p.expanded, ownerKey, `${ownerKey}/${usedBranch.id}`]) }
        );
      }
    }
  };

  const linkNewChildBranch = async (
    source: KnowledgeCard,
    target: KnowledgeCard,
    sourceKey: string,
    branchTitle: string
  ) => {
    const graph = await change(() =>
      knowledgeApi.placeKnowledgeCard({
        owner_id: source.id,
        card_id: target.id,
        branch_title: branchTitle,
        kind: "child",
      })
    );
    if (!sourceKey.startsWith("temp/")) {
      const updatedSource = graph.cards.find((c) => c.id === source.id);
      const created = updatedSource?.branches.find((b) => b.title === branchTitle);
      if (created) {
        setPlace(
          (p) => p && { ...p, expanded: new Set([...p.expanded, sourceKey, `${sourceKey}/${created.id}`]) }
        );
      }
    }
  };

  const handleConnect = async (event: ItemConnectEvent) => {
    const source = byId.get(event.sourceId);
    const target = byId.get(event.targetId);
    if (!source || !target) return;
    if (event.crossGroup) {
      try {
        await linkRelated(source, target, event.sourceKey, event.suggestedPin);
        if (event.targetKey.startsWith("temp/")) event.dismissTemp(event.targetKey);
        if (event.sourceKey.startsWith("temp/")) event.dismissTemp(event.sourceKey);
      } catch (err) {
        showError(err instanceof Error ? err.message : String(err));
      }
      return;
    }
    setConnectEvent(event);
  };

  const setReview = async (card: KnowledgeCard, action: "add" | "pause") => {
    try {
      // A text still being typed decides whether the card can be added.
      await Promise.all(savingRef.current.values());
      await change(() => knowledgeApi.setKnowledgeCardReview(card.id, action));
      window.dispatchEvent(
        new CustomEvent("heron:workspace-mutated", {
          detail: { moduleType: "knowledge", source: "review-toggle" },
        })
      );
    } catch (err) {
      showError(err instanceof Error ? err.message : String(err));
    }
  };

  const applyGraph = useCallback((graph: KnowledgeGraph) => {
    setCards(graph.cards);
    setPositions(graph.positions);
  }, []);
  const settleTexts = useCallback(() => Promise.all(savingRef.current.values()), []);
  const branchReviewItem = useBranchReview({
    byId,
    apply: applyGraph,
    reload,
    settle: settleTexts,
    onMessage: setMsg,
  });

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
      {
        id: "new-branch",
        label: t("knowledge.newBranch"),
        onSelect: () => setDialog({ type: "newBranch", card, onAdded: nodeKey ? showAdded(nodeKey) : undefined }),
      },
      ...(reviewAvailable ? [reviewItem(card)] : []),
      {
        id: "split",
        label: t("knowledge.split"),
        disabled: !card.has_body,
        onSelect: () => setSplitCard(card),
      },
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
              label: link.relatedPair
                ? t("knowledge.unlinkRelated", { title: link.relatedPair.center.title })
                : branch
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
    if (nodeCard) {
      return cardMenu(nodeCard, {
        branch: node.branch,
        key: node.key,
        lowerId: node.lowerId,
        isDirectRelated: node.isDirectRelated,
      });
    }
    const card = node.branch && byId.get(node.branch.ownerId);
    if (!node.branch || !card) return [];
    return branchMenu(card, node.branch.id, node.key.slice(0, node.key.lastIndexOf("/")));
  };

  const branchMenu = (card: KnowledgeCard, branchId: string, ownerKey?: string): PageHeaderMenuItem[] => {
    const idx = card.branches.findIndex((b) => b.id === branchId);
    const branch = idx >= 0 ? card.branches[idx] : undefined;
    return [
      {
        id: "add",
        label: t("knowledge.addCard"),
        onSelect: () =>
          setDialog({ type: "add", card, branchId, onAdded: ownerKey ? showAdded(ownerKey) : undefined }),
      },
      ...(reviewAvailable ? [branchReviewItem(card, branchId)] : []),
      {
        id: "rename",
        label: t("knowledge.renameBranch"),
        onSelect: () => setDialog({ type: "renameBranch", card, branchId }),
      },
      ...(branch
        ? [
            {
              id: "switch-kind",
              label: t(
                branch.kind === "child" ? "knowledge.switchToRelated" : "knowledge.switchToChild"
              ),
              onSelect: () => void switchBranchKind(card, branch),
            },
          ]
        : []),
      ...(card.branches.length > 1
        ? [
            {
              id: "move-up",
              label: t("knowledge.branchMoveUp"),
              disabled: idx <= 0,
              onSelect: () => void moveBranch(card, branchId, -1),
            },
            {
              id: "move-down",
              label: t("knowledge.branchMoveDown"),
              disabled: idx >= card.branches.length - 1,
              onSelect: () => void moveBranch(card, branchId, 1),
            },
          ]
        : []),
      {
        id: "delete",
        label: t("knowledge.deleteBranch"),
        danger: true,
        onSelect: () => setDialog({ type: "deleteBranch", card, branchId }),
      },
    ];
  };

  const renderCard = (node: MapNode, actions: { onHeight: (height: number, width?: number) => void; onClose: () => void }) => {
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
        headerStyle={readerHeaderStyle}
        reviewAction={reviewAvailable && byId.has(cardId) ? reviewItem(byId.get(cardId)!) : undefined}
        onEnter={node.key === ROOT_KEY ? undefined : () => enter(cardId)}
        onClose={actions.onClose}
        onHeightChange={actions.onHeight}
        onSaving={(done) => {
          savingRef.current.set(cardId, done);
        }}
        onSaved={(body) => {
          if (draftsRef.current.get(cardId) === body) {
            draftsRef.current.delete(cardId);
          }
          setOpenCards((all) =>
            all.map((c) =>
              c.cardId === cardId ? { ...c, body, draft: draftsRef.current.get(cardId) } : c
            )
          );
          setCards(
            (list) =>
              list &&
              list.map((c) =>
                c.id === cardId ? { ...c, has_body: Boolean(body.trim()), is_sample: false } : c
              )
          );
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
        onSplitApplied={(parentSummary) => {
          draftsRef.current.delete(cardId);
          setOpenCards((all) =>
            all.map((c) => (c.cardId === cardId ? { ...c, body: parentSummary, draft: undefined } : c))
          );
          void reload();
        }}
        onDraftChange={(nextDraft) => {
          if (nextDraft === undefined) {
            draftsRef.current.delete(cardId);
          } else {
            draftsRef.current.set(cardId, nextDraft);
          }
          setOpenCards((all) =>
            all.map((c) => (c.cardId === cardId ? { ...c, draft: nextDraft } : c))
          );
        }}
        expandSide={node.side === "left" ? "left" : "right"}
        onError={showError}
      />
    );
  };

  if (!cards) return <div className="panel muted">{t("common.loading")}</div>;

  const previous = history[history.length - 1];
  const previousTitle = previous && byId.get(previous.cardId)?.title;
  const menuItems: PageHeaderMenuItem[] = [
    {
      id: "add-sample",
      label: t("knowledge.addSample"),
      onSelect: () => void changeSample(knowledgeApi.addKnowledgeSample),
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
      {view === "map" && (
        <KnowledgeSidebar
          workspaces={workspaces}
          activeWorkspaceId={activeWorkspaceId}
          onSelectWorkspace={setActiveWorkspaceId}
          cards={cards || []}
          centerId={center?.id}
          previousId={previous?.cardId}
          storageKey={MAP_STORAGE_KEY}
          onOpenArchive={onOpenArchive}
          labels={labels}
          onEnter={enter}
          onCreate={() => setDialog({ type: "create", workspaceId: activeWorkspaceId })}
          onCreateCard={(wsId) => setDialog({ type: "create", workspaceId: wsId || activeWorkspaceId })}
          onRefreshWorkspaces={reload}
          onMoveCardToWorkspace={async (cardId, wsId) => {
            await change(() => knowledgeApi.moveKnowledgeCard(cardId, wsId));
          }}
          itemMenu={(id, branch, lowerId) => cardMenu(byId.get(id)!, { branch, lowerId })}
          branchMenu={(id, branchId) => branchMenu(byId.get(id)!, branchId)}
          onAdd={(id, branchId) => setDialog({ type: "add", card: byId.get(id)!, branchId })}
          onCreateBranch={(id) => {
            const card = byId.get(id);
            if (card) setDialog({ type: "newBranch", card });
          }}
          onDrop={(dropped) => void drop(dropped)}
          similar={similar}
          markOf={(id) => items.get(id)?.mark}
          searchTexts={async (query) =>
            (await knowledgeApi.searchKnowledgeTexts(query)).map(({ card_id, ...hit }) => ({ id: card_id, ...hit }))
          }
          collapsed={settings.directorySidebarCollapsed}
          width={settings.sidebarWidth}
          hoverExpand={settings.directorySidebarHoverExpand}
          onToggleCollapsed={() =>
            onUpdateSettings({ directorySidebarCollapsed: !settings.directorySidebarCollapsed })
          }
          onWidthChange={(sidebarWidth) => onUpdateSettings({ sidebarWidth })}
        />
      )}
      <div className="kg-page">
        <PageHeader
          title={view === "map" ? center?.title || t("knowledge.title") : mt("records")}
          meta={view === "records" || center ? [t("knowledge.title")] : []}
          back={
            view === "map" && previousTitle
              ? { label: t("knowledge.backTo", { title: previousTitle }), onClick: goBack }
              : undefined
          }
          actions={
            <>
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
              onDropToBranch={(d) => void dropToCanvasBranch(d)}
              onSetParent={(parentId) => {
                if (place) enterAsParentTarget(parentId, place.cardId);
              }}
              initialFloating={pendingFloating}
              onConnect={(ev) => void handleConnect(ev)}
              relatedDisplayMode={relatedDisplayMode}
              relatedCollapseThreshold={relatedCollapseThreshold}
              isCrossGroup={(sourceId, targetId) => {
                const s = byId.get(sourceId);
                const t = byId.get(targetId);
                return Boolean(s?.workspace_id && t?.workspace_id && s.workspace_id !== t.workspace_id);
              }}
            />
          </div>
        ) : (
          <div className="panel kg-empty">
            <p>{t("knowledge.empty")}</p>
            <div className="action-bar-nowrap">
              <button type="button" className="primary" onClick={() => setDialog({ type: "create" })}>
                {t("knowledge.newCard")}
              </button>
              <button type="button" onClick={() => void changeSample(knowledgeApi.addKnowledgeSample)}>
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
            onMessage={setMsg}
            onCreated={(cardId) => {
              setHistory((h) => (place ? [...h, place] : h));
              goTo({ cardId, expanded: new Set() });
            }}
          />
        )}
        {splitCard && (
          <SplitCardDialog
            cardId={splitCard.id}
            cardTitle={splitCard.title}
            open={Boolean(splitCard)}
            onClose={() => setSplitCard(null)}
            onApplied={(res) => {
              setOpenCards((all) =>
                all.map((c) => (c.cardId === res.card_id ? { ...c, body: res.parent_summary, draft: undefined } : c))
              );
              void reload();
            }}
          />
        )}
        {connectEvent && (() => {
          const source = byId.get(connectEvent.sourceId);
          const target = byId.get(connectEvent.targetId);
          if (!source || !target) return null;
          const childBlockedReason = isAbove(byId, target.id, source.id)
            ? t("knowledge.alreadyAbove", { upper: target.title, lower: source.title })
            : "";
          const parentBlockedReason = isAbove(byId, source.id, target.id)
            ? t("knowledge.alreadyAbove", { upper: source.title, lower: target.title })
            : "";
          return (
            <ConnectPopover
              source={source}
              target={target}
              at={connectEvent.at}
              childBlockedReason={childBlockedReason}
              parentBlockedReason={parentBlockedReason}
              onClose={() => setConnectEvent(null)}
              onLinkRelated={async () => {
                await linkRelated(source, target, connectEvent.sourceKey, connectEvent.suggestedPin);
                if (connectEvent.targetKey.startsWith("temp/")) {
                  connectEvent.dismissTemp(connectEvent.targetKey);
                }
                if (connectEvent.sourceKey.startsWith("temp/")) {
                  connectEvent.dismissTemp(connectEvent.sourceKey);
                }
              }}
              onCreateChildBranch={async (branchTitle) => {
                await linkNewChildBranch(source, target, connectEvent.sourceKey, branchTitle);
                if (
                  connectEvent.targetKey.startsWith("temp/") &&
                  !connectEvent.sourceKey.startsWith("temp/")
                ) {
                  connectEvent.dismissTemp(connectEvent.targetKey);
                } else if (
                  connectEvent.sourceKey.startsWith("temp/") &&
                  target.id === place?.cardId
                ) {
                  connectEvent.dismissTemp(connectEvent.sourceKey);
                }
              }}
              onSetParent={() => {
                enterAsParentTarget(target.id, source.id);
              }}
            />
          );
        })()}
        <ConfirmModal
          open={confirmRemove}
          danger
          title={t("knowledge.removeSample")}
          message={t("knowledge.removeSampleMessage")}
          confirmLabel={t("common.remove")}
          onCancel={() => setConfirmRemove(false)}
          onConfirm={() => {
            setConfirmRemove(false);
            void changeSample(knowledgeApi.removeKnowledgeSample);
          }}
        />
      </div>
    </>
  );
};
