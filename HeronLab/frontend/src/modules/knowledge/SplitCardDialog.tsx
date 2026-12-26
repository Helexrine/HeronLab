import React, { useEffect, useState } from "react";
import { api, type SplitChildPreview, type SplitPreviewResult } from "../../api";
import { ModalDialog } from "../../components/ModalDialog";
import { useI18n } from "../../i18n";

interface SplitCardDialogProps {
  cardId: string;
  cardTitle: string;
  runId?: string;
  open: boolean;
  onClose: () => void;
  onApplied?: (result: { card_id: string; children: { id: string; title: string }[] }) => void;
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
  const [mode, setMode] = useState<"headings" | "ai">("headings");
  const [loading, setLoading] = useState(false);
  const [applying, setApplying] = useState(false);
  const [error, setError] = useState("");
  const [parentSummary, setParentSummary] = useState("");
  const [parentItems, setParentItems] = useState<number[]>([]);
  const [children, setChildren] = useState<SplitChildPreview[]>([]);
  const [allItems, setAllItems] = useState<{ n: number; text: string; short: string; page: number }[]>([]);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setLoading(true);
    setError("");

    api
      .splitCardPreview(cardId, mode, runId)
      .then((res: SplitPreviewResult) => {
        if (cancelled) return;
        setParentSummary(res.parent_summary || "");
        setParentItems(res.parent_items || []);
        setChildren(res.children || []);
        setAllItems(res.all_items || []);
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
  }, [cardId, mode, runId, open]);

  if (!open) return null;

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
    if (children.length <= 1) return;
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
      const res = await api.splitCardApply(
        cardId,
        {
          parent_summary: parentSummary,
          parent_items: parentItems,
          children: children.map((c) => ({
            title: c.title.trim(),
            body: c.body,
            items: c.items,
          })),
        },
        runId
      );
      onApplied?.(res);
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
      onClose={onClose}
    >
      <div className="kg-split-dialog">
        <div className="kg-split-mode-bar">
          <div className="md-mode-group" role="tablist">
            <button
              type="button"
              role="tab"
              aria-selected={mode === "headings"}
              className={`md-mode-btn ${mode === "headings" ? "active" : ""}`}
              onClick={() => setMode("headings")}
              disabled={loading || applying}
            >
              {t("knowledge.splitModeHeadings")}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={mode === "ai"}
              className={`md-mode-btn ${mode === "ai" ? "active" : ""}`}
              onClick={() => setMode("ai")}
              disabled={loading || applying}
            >
              {t("knowledge.splitModeAi")}
            </button>
          </div>
          {loading && <span className="muted">…</span>}
        </div>

        {error && <div className="kg-split-error">{error}</div>}

        <div className="kg-split-section">
          <label className="kg-split-label">
            <strong>{t("knowledge.parentOverview")}</strong>
            <textarea
              className="kg-split-textarea"
              rows={4}
              value={parentSummary}
              disabled={loading || applying}
              onChange={(e) => setParentSummary(e.target.value)}
            />
          </label>
        </div>

        <div className="kg-split-section">
          <div className="kg-split-header-row">
            <strong>{t("knowledge.childCards")} ({children.length})</strong>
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
                    onChange={(e) => handleUpdateChild(child.temp_id, { title: e.target.value, name_conflict: false })}
                    placeholder={t("knowledge.cardName")}
                  />
                  {children.length > 1 && (
                    <button
                      type="button"
                      className="kg-reader-btn"
                      onClick={() => handleDeleteChild(child.temp_id)}
                      disabled={loading || applying}
                      title={t("knowledge.deleteChild")}
                    >
                      ×
                    </button>
                  )}
                </div>

                <textarea
                  className="kg-split-child-textarea"
                  rows={4}
                  value={child.body}
                  disabled={loading || applying}
                  onChange={(e) => handleUpdateChild(child.temp_id, { body: e.target.value })}
                  placeholder={t("knowledge.emptyCard")}
                />

                {allItems.length > 0 && (
                  <div className="kg-split-items-row">
                    <span className="muted" style={{ fontSize: 12 }}>{t("knowledge.material")}:</span>
                    {allItems.map((item) => {
                      const assigned = child.items.includes(item.n);
                      return (
                        <button
                          key={item.n}
                          type="button"
                          className={`kg-split-item-pill ${assigned ? "active" : ""}`}
                          onClick={() => handleToggleItemAssignment(child.temp_id, item.n)}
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
          <div className="kg-split-validation-msg">
            {validationErrors[0]}
          </div>
        )}

        <div className="kg-split-footer">
          <button type="button" onClick={onClose} disabled={applying}>
            {t("knowledge.cancel")}
          </button>
          <button
            type="button"
            className="primary"
            onClick={handleApply}
            disabled={loading || applying || validationErrors.length > 0}
          >
            {applying ? t("knowledge.splitApplying") : t("knowledge.confirmSplit")}
          </button>
        </div>
      </div>
    </ModalDialog>
  );
};
