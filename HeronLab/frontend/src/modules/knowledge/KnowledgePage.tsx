import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, type KnowledgeCard, type KnowledgeGraph } from "../../api";
import { ConfirmModal } from "../../components/ConfirmModal";
import { CustomSelect } from "../../components/CustomSelect";
import { PageHeader, type PageHeaderMenuItem } from "../../components/framework/PageHeader";
import { useI18n } from "../../i18n";
import type { HeronModuleProps } from "../../moduleRegistry";
import { type CardDialog, CardDialogs } from "./CardDialogs";
import { CardTable } from "./CardTable";
import { KnowledgeMap, type OpenCard } from "./KnowledgeMap";
import { listedBy, type MapNode, type Pin } from "./mapLayout";
import "./knowledge.css";

const LAST_CARD_KEY = "heron.knowledge.lastCard.v1";

const NO_PINS = {};

interface Place {
  cardId: string;
  expanded: Set<string>;
}

/** Cards without a card above them come first: they are the entrances to the graph. */
function entrancesFirst(cards: KnowledgeCard[]): KnowledgeCard[] {
  const listed = listedBy(cards, "child");
  return [...cards.filter((c) => !listed.has(c.id)), ...cards.filter((c) => listed.has(c.id))];
}

function readLastCard(): string {
  try {
    return window.localStorage.getItem(LAST_CARD_KEY) || "";
  } catch {
    return "";
  }
}

export const KnowledgePage: React.FC<HeronModuleProps> = ({ reloadToken }) => {
  const { t } = useI18n();
  const [cards, setCards] = useState<KnowledgeCard[] | null>(null);
  const [positions, setPositions] = useState<KnowledgeGraph["positions"]>({});
  const [place, setPlace] = useState<Place | null>(null);
  const [history, setHistory] = useState<Place[]>([]);
  const [openCard, setOpenCard] = useState<OpenCard | null>(null);
  const [confirmRemove, setConfirmRemove] = useState(false);
  const [dialog, setDialog] = useState<CardDialog | null>(null);
  const [showTable, setShowTable] = useState(false);
  const [msg, setMsg] = useState("");
  const openRequestRef = useRef(0);
  const savingRef = useRef<Promise<void>>(Promise.resolve());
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

  const closeReader = useCallback(() => {
    openRequestRef.current += 1;
    setOpenCard(null);
  }, []);

  const openReader = useCallback(
    async (key: string, cardId: string) => {
      const request = ++openRequestRef.current;
      try {
        await savingRef.current;
        const { body } = await api.getKnowledgeCardBody(cardId);
        if (request === openRequestRef.current) {
          setOpenCard({ key, cardId, body, draft: draftsRef.current.get(cardId) });
        }
      } catch (err) {
        showError(err instanceof Error ? err.message : String(err));
      }
    },
    [showError]
  );

  const goTo = useCallback(
    (next: Place) => {
      closeReader();
      setMsg("");
      setPlace(next);
      try {
        window.localStorage.setItem(LAST_CARD_KEY, next.cardId);
      } catch {
        // ignore storage errors
      }
    },
    [closeReader]
  );

  // Keep a valid centre card after loading, and after cards were removed.
  useEffect(() => {
    if (!cards || (place && byId.has(place.cardId))) return;
    closeReader();
    setHistory([]);
    const last = readLastCard();
    const start = byId.get(last) || ordered[0];
    setPlace(start ? { cardId: start.id, expanded: new Set() } : null);
  }, [cards, place, byId, ordered, closeReader]);

  const enter = (cardId: string) => {
    setShowTable(false);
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
    // The open card may sit below the node being collapsed.
    if (openCard && (openCard.key === key || openCard.key.startsWith(`${key}/`))) closeReader();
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
  const showAdded = (branchId: string | undefined, nodeKey: string | undefined) => {
    if (!nodeKey || !branchId) return;
    setPlace((p) => p && { ...p, expanded: new Set([...p.expanded, nodeKey, `${nodeKey}/${branchId}`]) });
  };

  const change = async <T extends KnowledgeGraph>(action: () => Promise<T>): Promise<T> => {
    closeReader();
    // Closing the reader saves its text; the change must come after that.
    await new Promise((resolve) => window.setTimeout(resolve));
    await savingRef.current;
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
    if (node.card && node.branch) setDialog({ type: "trash", card: node.card, branchId: node.branch.id });
    else if (node.card) setDialog({ type: "delete", card: node.card });
    else if (node.branch && owner) {
      setDialog({ type: "deleteBranch", card: owner, branchId: node.branch.id });
    }
  };

  const takeOut = async (card: KnowledgeCard, branchId: string, branchTitle: string) => {
    try {
      await change(() => api.removeFromKnowledgeBranch(branchId, card.id));
      setMsg(t("knowledge.takenOut", { title: card.title, branch: branchTitle }));
    } catch (err) {
      showError(err instanceof Error ? err.message : String(err));
    }
  };

  const cardMenu = (card: KnowledgeCard, node?: MapNode): PageHeaderMenuItem[] => {
    const branchId = node?.branch?.id;
    const branch = node?.branch && byId.get(node.branch.ownerId)?.branches.find((b) => b.id === branchId);
    const nodeKey = node?.isParent ? undefined : node?.key;
    return [
      {
        id: "add",
        label: t("knowledge.addCard"),
        onSelect: () => setDialog({ type: "add", card, nodeKey }),
      },
      { id: "names", label: t("knowledge.names"), onSelect: () => setDialog({ type: "names", card }) },
      ...(branch
        ? [
            {
              id: "move",
              label: t("knowledge.moveTo"),
              onSelect: () => setDialog({ type: "move", card, fromBranchId: branch.id }),
            },
            {
              id: "take-out",
              label: t("knowledge.takeOut", { branch: branch.title }),
              onSelect: () => void takeOut(card, branch.id, branch.title),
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
    const branchId = node.branch.id;
    return [
      {
        id: "add",
        label: t("knowledge.addCard"),
        onSelect: () =>
          setDialog({ type: "add", card, branchId, nodeKey: node.key.slice(0, node.key.lastIndexOf("/")) }),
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
      id: "new-card",
      label: t("knowledge.newCard"),
      onSelect: () => setDialog({ type: "create" }),
    },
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

  return (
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
          center && (
            <>
              <div className="md-mode-group" role="tablist">
                {([false, true] as const).map((table) => (
                  <button
                    key={String(table)}
                    type="button"
                    role="tab"
                    aria-selected={showTable === table}
                    className={`md-mode-btn ${showTable === table ? "active" : ""}`}
                    onClick={() => {
                      closeReader();
                      setShowTable(table);
                    }}
                  >
                    {t(table ? "knowledge.viewTable" : "knowledge.viewMap")}
                  </button>
                ))}
              </div>
              <CustomSelect
                className="kg-picker"
                ariaLabel={t("knowledge.goToCard")}
                value={center.id}
                options={ordered.map((c) => ({ value: c.id, label: c.title }))}
                onChange={enter}
              />
            </>
          )
        }
        menuItems={center ? menuItems : []}
        msg={msg}
      />
      {center && showTable ? (
        <div className="panel kg-map-panel">
          <CardTable cards={ordered} menuFor={(card) => cardMenu(card)} onEnter={enter} />
        </div>
      ) : place && center ? (
        <div className="panel kg-map-panel">
          <KnowledgeMap
            cards={byId}
            centerId={place.cardId}
            expanded={place.expanded}
            openCard={openCard}
            menuFor={nodeMenu}
            pins={positions[place.cardId] || NO_PINS}
            onPin={(key, offset) => void pin(place.cardId, key, offset)}
            onResetPins={() => void resetPins(place.cardId)}
            onTrash={trash}
            onToggle={toggle}
            onEnter={enter}
            onOpen={(key, cardId) => void openReader(key, cardId)}
            onClose={closeReader}
            onSaving={(done) => {
              savingRef.current = done;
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
      {dialog && (
        <CardDialogs
          dialog={dialog}
          cards={byId}
          onClose={() => setDialog(null)}
          onChange={change}
          onCreated={(cardId) => {
            setShowTable(false);
            setHistory((h) => (place ? [...h, place] : h));
            goTo({ cardId, expanded: new Set() });
          }}
          onAdded={showAdded}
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
  );
};
