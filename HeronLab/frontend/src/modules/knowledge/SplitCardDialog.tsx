import React, { useEffect, useMemo, useState } from "react";
import { knowledgeApi, type SplitChildPreview, type SplitPreviewResult } from "./api";
import { MarkdownBody } from "../../components/MarkdownReader";
import { ModalDialog } from "../../components/ModalDialog";
import { useI18n } from "../../i18n";
import {
  deriveSectionsFromCuts,
  splitMarkdownBlocks,
  suggestHeadingCuts,
} from "./markdownBlocks";

interface SplitCardDialogProps {
  cardId: string;
  cardTitle: string;
  runId?: string;
  open: boolean;
  onClose: () => void;
  onApplied?: (result: {
    card_id: string;
    children: { id: string; title: string }[];
    parent_summary: string;
  }) => void;
}

export const SplitCardDialog: React.FC<SplitCardDialogProps> = ({
  cardId,
  cardTitle,
  runId,
  open,
  onClose,
  onApplied,
}) => {
  const { t } = useI18n();
  const [loading, setLoading] = useState(false);
  const [applying, setApplying] = useState(false);
  const [error, setError] = useState("");
  const [sourceBody, setSourceBody] = useState("");
  const [cuts, setCuts] = useState<number[]>([]);
  const [parentSummary, setParentSummary] = useState("");
  const [parentItems, setParentItems] = useState<number[]>([]);
  const [children, setChildren] = useState<SplitChildPreview[]>([]);
  const [allItems, setAllItems] = useState<
    { n: number; text: string; short: string; page: number }[]
  >([]);

  const blocks = useMemo(() => splitMarkdownBlocks(sourceBody), [sourceBody]);
  const headingCuts = useMemo(() => suggestHeadingCuts(blocks), [blocks]);

  const applyCuts = (
    nextCuts: number[],
    nextBlocks: string[],
    nextItems: { n: number }[]
  ) => {
    const clean = [...new Set(nextCuts.filter((c) => c >= 0 && c < nextBlocks.length))].sort(
      (a, b) => a - b
    );
    setCuts(clean);
    const derived = deriveSectionsFromCuts(nextBlocks, clean, nextItems);
    setParentSummary(derived.parentSummary);
    setParentItems(derived.parentItems);
    setChildren(derived.children);
  };

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setLoading(true);
    setError("");

    knowledgeApi
      .splitCardPreview(cardId, "manual", runId)
      .then((res: SplitPreviewResult) => {
        if (cancelled) return;
        const body = res.source_body ?? "";
        const items = res.all_items || [];
        const parsedBlocks = splitMarkdownBlocks(body);
        const suggested = suggestHeadingCuts(parsedBlocks);
        setSourceBody(body);
        setAllItems(items);
        if (res.children && res.children.length > 0) {
          setCuts(suggested);
          setParentSummary(res.parent_summary || "");
          setParentItems(res.parent_items || []);
          setChildren(res.children);
        } else {
          setCuts(suggested);
          const derived = deriveSectionsFromCuts(parsedBlocks, suggested, items);
          setParentSummary(derived.parentSummary || res.parent_summary || "");
          setParentItems(derived.parentItems);
          setChildren(derived.children);
        }
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : String(err));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [cardId, runId, open]);

  if (!open) return null;

  const handleToggleCut = (blockIdx: number) => {
    const next = cuts.includes(blockIdx)
      ? cuts.filter((c) => c !== blockIdx)
      : [...cuts, blockIdx];
    applyCuts(next, blocks, allItems);
  };

  const handleAddChild = () => {
    const nextIdx = children.length + 1;
    setChildren([
      ...children,
      {
        temp_id: `child_${Date.now()}_${nextIdx}`,
        title: `Section ${nextIdx}`,
        body: "",
        items: [],
      },
    ]);
  };

  const handleDeleteChild = (tempId: string) => {
    setChildren(children.filter((c) => c.temp_id !== tempId));
  };

  const handleUpdateChild = (tempId: string, patch: Partial<SplitChildPreview>) => {
    setChildren(
      children.map((c) => (c.temp_id === tempId ? { ...c, ...patch } : c))
    );
  };

  const handleToggleItemAssignment = (childTempId: string, itemN: number) => {
    setChildren(
      children.map((c) => {
        if (c.temp_id === childTempId) {
          const has = c.items.includes(itemN);
          return {
            ...c,
            items: has ? c.items.filter((n) => n !== itemN) : [...c.items, itemN],
          };
        }
        return c;
      })
    );
  };

  const validationErrors: string[] = [];
  if (children.length === 0) {
    validationErrors.push(t("knowledge.addChild"));
  }
  const childTitles = new Set<string>();
  for (const child of children) {
    const cleanTitle = child.title.trim();
    if (!cleanTitle) {
      validationErrors.push(t("knowledge.emptyTitle"));
      break;
    }
    const norm = cleanTitle.toLowerCase();
    if (childTitles.has(norm)) {
      validationErrors.push(t("knowledge.titleConflict", { title: cleanTitle }));
      break;
    }
    childTitles.add(norm);
    if (child.name_conflict) {
      validationErrors.push(t("knowledge.titleConflict", { title: cleanTitle }));
    }
  }

  const handleApply = async () => {
    if (validationErrors.length > 0) return;
    setApplying(true);
    setError("");
    try {
      const assigned = new Set(children.flatMap((c) => c.items));
      const finalParentItems =
        allItems.length > 0
          ? allItems.map((it) => it.n).filter((n) => !assigned.has(n))
          : parentItems;
      const res = await knowledgeApi.splitCardApply(
        cardId,
        {
          parent_summary: parentSummary,
          parent_items: finalParentItems,
          children: children.map((c) => ({
            title: c.title.trim(),
            body: c.body,
            items: c.items,
          })),
        },
        runId
      );
      onApplied?.({ ...res, parent_summary: parentSummary });
      onClose();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setApplying(false);
    }
  };

  return (
    <ModalDialog
      open={open}
      title={t("knowledge.splitTitle", { title: cardTitle })}
      className="kg-split-modal"
      busy={applying}
      onClose={onClose}
    >
      <div className="kg-split-dialog">
        {error && <div className="kg-split-error">{error}</div>}
        {loading && <div className="muted">{t("common.loading")}</div>}

        {blocks.length > 0 && (
          <div className="kg-split-section">
            <div className="kg-split-header-row">
              <div>
                <strong>{t("knowledge.splitSource")}</strong>
                <span className="muted kg-split-hint">{t("knowledge.splitCutHint")}</span>
              </div>
              <div className="kg-split-mode-bar">
                {headingCuts.length > 0 && (
                  <button
                    type="button"
                    className="kg-reader-btn"
                    disabled={loading || applying}
                    onClick={() => applyCuts(headingCuts, blocks, allItems)}
                  >
                    {t("knowledge.splitByHeadings")}
                  </button>
                )}
                {cuts.length > 0 && (
                  <button
                    type="button"
                    className="kg-reader-btn"
                    disabled={loading || applying}
                    onClick={() => applyCuts([], blocks, allItems)}
                  >
                    {t("knowledge.clearCuts")}
                  </button>
                )}
              </div>
            </div>
            <div className="kg-split-source-blocks">
              {blocks.map((block, idx) => {
                const isCut = cuts.includes(idx);
                return (
                  <React.Fragment key={`${idx}-${block.slice(0, 12)}`}>
                    {idx > 0 && (
                      <button
                        type="button"
                        className={`kg-split-cut-btn ${isCut ? "is-active" : ""}`}
                        data-split-cut={idx}
                        aria-pressed={isCut}
                        disabled={loading || applying}
                        onClick={() => handleToggleCut(idx)}
                      >
                        <span>{isCut ? "—" : "+"}</span>
                      </button>
                    )}
                    <div className="kg-split-block">
                      <MarkdownBody className="kg-split-block-md" markdown={block} />
                    </div>
                  </React.Fragment>
                );
              })}
            </div>
          </div>
        )}

        <div className="kg-split-section">
          <div className="kg-split-header-row">
            <strong>{t("knowledge.splitResult")}</strong>
          </div>
          <label className="kg-split-label">
            <span>{t("knowledge.splitParentOverview")}</span>
            <textarea
              className="kg-split-textarea"
              rows={3}
              value={parentSummary}
              disabled={loading || applying}
              onChange={(e) => setParentSummary(e.target.value)}
            />
          </label>
        </div>

        <div className="kg-split-section">
          <div className="kg-split-header-row">
            <strong>
              {t("knowledge.childCards")} ({children.length})
            </strong>
            <button
              type="button"
              className="kg-reader-btn"
              onClick={handleAddChild}
              disabled={loading || applying}
            >
              + {t("knowledge.addChild")}
            </button>
          </div>

          <div className="kg-split-children-list">
            {children.map((child, idx) => (
              <div key={child.temp_id} className="kg-split-child-card">
                <div className="kg-split-child-header">
                  <span className="muted">#{idx + 1}</span>
                  <input
                    type="text"
                    className="kg-split-title-input"
                    value={child.title}
                    disabled={loading || applying}
                    onChange={(e) =>
                      handleUpdateChild(child.temp_id, {
                        title: e.target.value,
                        name_conflict: false,
                      })
                    }
                    placeholder={t("knowledge.cardName")}
                  />
                  <button
                    type="button"
                    className="kg-reader-btn"
                    onClick={() => handleDeleteChild(child.temp_id)}
                    disabled={loading || applying}
                    title={t("knowledge.deleteChild")}
                    aria-label={t("knowledge.deleteChild")}
                  >
                    ×
                  </button>
                </div>

                <textarea
                  className="kg-split-child-textarea"
                  rows={4}
                  value={child.body}
                  disabled={loading || applying}
                  onChange={(e) =>
                    handleUpdateChild(child.temp_id, { body: e.target.value })
                  }
                  placeholder={t("knowledge.emptyCard")}
                />

                {allItems.length > 0 && (
                  <div className="kg-split-items-row">
                    <span className="muted kg-split-items-label">
                      {t("knowledge.material")}:
                    </span>
                    {allItems.map((item) => {
                      const assigned = child.items.includes(item.n);
                      return (
                        <button
                          key={item.n}
                          type="button"
                          className={`kg-split-item-pill ${assigned ? "active" : ""}`}
                          onClick={() =>
                            handleToggleItemAssignment(child.temp_id, item.n)
                          }
                          disabled={loading || applying}
                          title={item.text}
                        >
                          #{item.n}
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>

        {validationErrors.length > 0 && (
          <div className="kg-split-validation-msg">{validationErrors[0]}</div>
        )}

        <div className="kg-split-footer">
          <button type="button" onClick={onClose} disabled={applying}>
            {t("knowledge.cancel")}
          </button>
          <button
            type="button"
            className="primary"
            onClick={() => void handleApply()}
            disabled={loading || applying || validationErrors.length > 0}
          >
            {applying ? t("knowledge.splitApplying") : t("knowledge.confirmSplit")}
          </button>
        </div>
      </div>
    </ModalDialog>
  );
};
