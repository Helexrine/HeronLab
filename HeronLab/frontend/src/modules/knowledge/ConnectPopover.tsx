import React, { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import type { KnowledgeCard } from "../../api";
import { useI18n } from "../../i18n";

interface ConnectPopoverProps {
  source: KnowledgeCard;
  target: KnowledgeCard;
  at: { x: number; y: number };
  childBlockedReason?: string;
  parentBlockedReason?: string;
  onClose: () => void;
  onLinkRelated: () => Promise<void>;
  onCreateChildBranch: (branchTitle: string) => Promise<void>;
  onSetParent: () => void;
}

/** Minimalist 3-choice popover shown when connecting two cards in the same workspace. */
export const ConnectPopover: React.FC<ConnectPopoverProps> = ({
  source,
  target,
  at,
  childBlockedReason,
  parentBlockedReason,
  onClose,
  onLinkRelated,
  onCreateChildBranch,
  onSetParent,
}) => {
  const { t } = useI18n();
  const [step, setStep] = useState<"choice" | "name">("choice");
  const [title, setTitle] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [position, setPosition] = useState({ left: at.x, top: at.y });
  const ref = useRef<HTMLDivElement | null>(null);
  const busyRef = useRef(busy);
  busyRef.current = busy;
  const closeRef = useRef(onClose);
  closeRef.current = onClose;

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const { offsetWidth: w, offsetHeight: h } = el;
    setPosition({
      left: Math.max(8, Math.min(at.x, window.innerWidth - w - 8)),
      top: Math.max(8, Math.min(at.y, window.innerHeight - h - 8)),
    });
  }, [at, step]);

  useEffect(() => {
    const onOutside = (e: Event) => {
      if (!busyRef.current && !ref.current?.contains(e.target as Node)) closeRef.current();
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !busyRef.current) closeRef.current();
    };
    window.addEventListener("pointerdown", onOutside, true);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("pointerdown", onOutside, true);
      window.removeEventListener("keydown", onKey);
    };
  }, []);

  const trimmed = title.trim();
  const duplicate = trimmed ? source.branches.some((b) => b.title === trimmed) : false;

  const runRelated = async () => {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await onLinkRelated();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setBusy(false);
    }
  };

  const runCreateChild = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!trimmed || duplicate || busy) return;
    setBusy(true);
    setError("");
    try {
      await onCreateChildBranch(trimmed);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setBusy(false);
    }
  };

  return createPortal(
    <div
      ref={ref}
      className="more-menu kg-menu kg-connect-popover"
      role={step === "choice" ? "menu" : "dialog"}
      style={position}
      onPointerDown={(e) => e.stopPropagation()}
    >
      <div className="kg-connect-header muted">
        {source.title} → {target.title}
      </div>
      {step === "choice" ? (
        <>
          <button
            type="button"
            role="menuitem"
            className="more-menu-item"
            disabled={busy}
            onClick={() => void runRelated()}
          >
            {t("knowledge.connectRelated")}
          </button>
          <button
            type="button"
            role="menuitem"
            className="more-menu-item"
            disabled={busy || Boolean(childBlockedReason)}
            title={childBlockedReason || undefined}
            onClick={() => setStep("name")}
          >
            {t("knowledge.connectNewChildBranch")}
          </button>
          <button
            type="button"
            role="menuitem"
            className="more-menu-item"
            disabled={busy || Boolean(parentBlockedReason)}
            title={parentBlockedReason || undefined}
            onClick={() => {
              onClose();
              onSetParent();
            }}
          >
            {t("knowledge.connectSetParent")}
          </button>
          {error && <div className="status-inline status-inline--error kg-connect-error">{error}</div>}
        </>
      ) : (
        <form className="kg-connect-form" onSubmit={(e) => void runCreateChild(e)}>
          <label className="field">
            <span className="field-label">{t("knowledge.branchName")}</span>
            <input
              type="text"
              autoFocus
              placeholder={t("knowledge.branchExample")}
              value={title}
              disabled={busy}
              onChange={(e) => {
                setTitle(e.target.value);
                setError("");
              }}
            />
          </label>
          {duplicate && (
            <div className="status-inline status-inline--error">
              {t("knowledge.branchTaken", { title: trimmed })}
            </div>
          )}
          {error && <div className="status-inline status-inline--error">{error}</div>}
          <div className="kg-connect-actions">
            <button type="button" disabled={busy} onClick={() => setStep("choice")}>
              {t("knowledge.connectBack")}
            </button>
            <button type="submit" className="primary" disabled={busy || !trimmed || duplicate}>
              {t("knowledge.connectCreate")}
            </button>
          </div>
        </form>
      )}
    </div>,
    document.body
  );
};
