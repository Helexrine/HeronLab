import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, type KnowledgeCard } from "../../api";
import { ConfirmModal } from "../../components/ConfirmModal";
import { CustomSelect } from "../../components/CustomSelect";
import { PageHeader, type PageHeaderMenuItem } from "../../components/framework/PageHeader";
import { useI18n } from "../../i18n";
import type { HeronModuleProps } from "../../moduleRegistry";
import { KnowledgeMap, type OpenCard } from "./KnowledgeMap";
import { listedBy } from "./mapLayout";
import "./knowledge.css";

const LAST_CARD_KEY = "heron.knowledge.lastCard.v1";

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
  const [place, setPlace] = useState<Place | null>(null);
  const [history, setHistory] = useState<Place[]>([]);
  const [openCard, setOpenCard] = useState<OpenCard | null>(null);
  const [confirmRemove, setConfirmRemove] = useState(false);
  const [msg, setMsg] = useState("");
  const openRequestRef = useRef(0);
  const savingRef = useRef<Promise<void>>(Promise.resolve());
  const draftsRef = useRef(new Map<string, string>());

  const byId = useMemo(() => new Map((cards || []).map((c) => [c.id, c])), [cards]);
  const ordered = useMemo(() => entrancesFirst(cards || []), [cards]);
  const showError = useCallback((message: string) => setMsg(`Error: ${message}`), []);

  const reload = useCallback(async () => {
    try {
      setCards((await api.getKnowledgeGraph()).cards);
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
            <CustomSelect
              className="kg-picker"
              ariaLabel={t("knowledge.goToCard")}
              value={center.id}
              options={ordered.map((c) => ({ value: c.id, label: c.title }))}
              onChange={enter}
            />
          )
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
            openCard={openCard}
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
          <button type="button" onClick={() => void changeSample(api.addKnowledgeSample)}>
            {t("knowledge.addSample")}
          </button>
        </div>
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
