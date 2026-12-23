import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, type KnowledgeCard, type KnowledgeGraph } from "../../api";
import { ConfirmModal } from "../../components/ConfirmModal";
import { useMappingText } from "../../components/mappingText";
import { PageHeader, type PageHeaderMenuItem } from "../../components/framework/PageHeader";
import { useI18n } from "../../i18n";
import type { HeronModuleProps } from "../../moduleRegistry";
import { type CardDialog, CardDialogs, type CardLink, removeLink } from "./CardDialogs";
import { onCardRestored } from "./knowledgeUndo";
import { CardOutline } from "./CardOutline";
import { KnowledgeMap, type OpenCard } from "./KnowledgeMap";
import { MappingStart } from "./mapping/MappingStart";
import { MappingView } from "./mapping/MappingView";
import { listedBy, type MapNode, type Pin } from "./mapLayout";
import type { CardDrop } from "./useCardDrag";
import "./knowledge.css";

const LAST_CARD_KEY = "heron.knowledge.lastCard.v1";

const NO_PINS = {};

/** Where a node is, as far as its menu and the bin need to know. */
type NodePlace = Partial<Pick<MapNode, "branch" | "key" | "lowerId">>;

interface Place {
  cardId: string;
  expanded: Set<string>;
}

const nextTick = () => new Promise((resolve) => window.setTimeout(resolve));

/** Cards without a card above them come first: they are the entrances to the graph. */
function entrancesFirst(cards: KnowledgeCard[]): KnowledgeCard[] {
  const listed = listedBy(cards, "child");
  return [...cards.filter((c) => !listed.has(c.id)), ...cards.filter((c) => listed.has(c.id))];
}

function readStored(key: string): string {
  try {
    return window.localStorage.getItem(key) || "";
  } catch {
    return "";
  }
}

function store(key: string, value: string) {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    // ignore storage errors
  }
}

export const KnowledgePage: React.FC<HeronModuleProps> = ({
  reloadToken,
  settings,
  onUpdateSettings,
  initialWorkspaceId,
  onConsumeInitialWorkspace,
  reviewAvailable = false,
}) => {
  const { t } = useI18n();
  const mt = useMappingText();
  const [startingMapping, setStartingMapping] = useState(false);
  const [runId, setRunId] = useState("");
  const [cards, setCards] = useState<KnowledgeCard[] | null>(null);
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
  const showError = useCallback((message: string) => setMsg(`Error: ${message}`), []);

  const reload = useCallback(async () => {
    try {
      const graph = await api.getKnowledgeGraph();
      setCards(graph.cards);
      setPositions(graph.positions);
    } catch (err) {
      setCards((prev) => prev || []);
      showError(err instanceof Error ? err.message : String(err));
    }
  }, [showError]);

  useEffect(() => {
    void reload();
  }, [reload, reloadToken]);

  useEffect(() => onCardRestored(() => void reload()), [reload]);

  // Other pages ask for the mapping dialog by jumping here with "mapping".
  useEffect(() => {
    if (initialWorkspaceId !== "mapping") return;
    setStartingMapping(true);
    onConsumeInitialWorkspace?.();
  }, [initialWorkspaceId, onConsumeInitialWorkspace]);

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
      store(LAST_CARD_KEY, next.cardId);
    },
    [closeAll]
  );

  // "item:<id>" comes from another page asking to see one card.
  useEffect(() => {
    if (!initialWorkspaceId?.startsWith("item:") || !cards || !place) return;
    const cardId = initialWorkspaceId.slice("item:".length);
    if (byId.has(cardId)) goTo({ cardId, expanded: new Set() });
    onConsumeInitialWorkspace?.();
  }, [initialWorkspaceId, cards, place, byId, goTo, onConsumeInitialWorkspace]);

  // Keep a valid centre card after loading, and after cards were removed.
  useEffect(() => {
    if (!cards || (place && byId.has(place.cardId))) return;
    closeAll();
    setHistory([]);
    const last = readStored(LAST_CARD_KEY);
    const start = byId.get(last) || ordered[0];
    setPlace(start ? { cardId: start.id, expanded: new Set() } : null);
  }, [cards, place, byId, ordered, closeAll]);

  const enter = (cardId: string) => {
    if (!place || cardId === place.cardId) return;
    setHistory((h) => [...h, place]);
    goTo({ cardId, expanded: new Set() });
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
    if (node.card) {
      const link = linkOf(node.card, node);
      setDialog(link ? { type: "trash", card: node.card, link } : { type: "delete", card: node.card });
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
  const drop = async ({ card, fromBranchId, ownerId, branchId }: CardDrop) => {
    const owner = byId.get(ownerId);
    if (!owner) return;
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
    if (node.card) return cardMenu(node.card, node);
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
        settings={settings}
        onUpdateSettings={onUpdateSettings}
        onClose={() => {
          setRunId("");
          void reload();
        }}
      />
    );
  }

  return (
    <>
      {place && center && (
        <CardOutline
          cards={ordered}
          centerId={center.id}
          previousId={previous?.cardId}
          cardMenu={(card, branch, lowerId) => cardMenu(card, { branch, lowerId })}
          branchMenu={branchMenu}
          onAdd={(card, branchId) => setDialog({ type: "add", card, branchId })}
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
          title={center?.title || t("knowledge.title")}
          meta={center ? [t("knowledge.title")] : []}
          back={
            previousTitle
              ? { label: t("knowledge.backTo", { title: previousTitle }), onClick: goBack }
              : undefined
          }
          actions={
            <button type="button" onClick={() => setStartingMapping(true)}>
              {mt("fromBooks")}
            </button>
          }
          menuItems={center ? menuItems : []}
          msg={msg}
        />
        {place && center ? (
          <div className="panel kg-map-panel">
            <KnowledgeMap
              cards={byId}
              centerId={place.cardId}
              expanded={place.expanded}
              openCards={openCards}
              readerTools={reviewAvailable ? readerTools : undefined}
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
              onSaving={(cardId, done) => {
                savingRef.current.set(cardId, done);
              }}
              onSaved={(cardId, body) => {
                draftsRef.current.delete(cardId);
                setCards(
                  (list) =>
                    list &&
                    list.map((c) =>
                      c.id === cardId ? { ...c, has_body: Boolean(body.trim()), is_sample: false } : c
                    )
                );
              }}
              onSaveFailed={(cardId, body, message) => {
                draftsRef.current.set(cardId, body);
                showError(message);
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
              <button type="button" onClick={() => void changeSample(api.addKnowledgeSample)}>
                {t("knowledge.addSample")}
              </button>
            </div>
          </div>
        )}
        {startingMapping && (
          <MappingStart
            onClose={() => setStartingMapping(false)}
            onOpen={(id) => {
              closeAll();
              setStartingMapping(false);
              setRunId(id);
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
