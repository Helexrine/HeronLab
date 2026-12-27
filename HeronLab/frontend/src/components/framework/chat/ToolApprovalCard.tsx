import React, { useMemo, useState } from "react";
import type { ApprovalDiff, ApprovalOperation, ApprovalRiskLevel } from "../../../api";
import { useI18n } from "../../../i18n";
import type { ApprovalMeta } from "./chatFormatters";

interface DiffLine {
  kind: "ctx" | "add" | "del";
  text: string;
}

const MAX_LCS_CELLS = 250_000;

function computeLineDiff(beforeText: string, afterText: string): DiffLine[] {
  if (beforeText === afterText) return [];
  const a = beforeText.split("\n");
  const b = afterText.split("\n");
  if (a.length * b.length > MAX_LCS_CELLS) {
    return [
      ...a.map((text): DiffLine => ({ kind: "del", text })),
      ...b.map((text): DiffLine => ({ kind: "add", text })),
    ];
  }
  const m = a.length;
  const n = b.length;
  const dp: Int32Array[] = Array.from({ length: m + 1 }, () => new Int32Array(n + 1));
  for (let i = m - 1; i >= 0; i -= 1) {
    for (let j = n - 1; j >= 0; j -= 1) {
      if (a[i] === b[j]) {
        dp[i][j] = dp[i + 1][j + 1] + 1;
      } else {
        dp[i][j] = Math.max(dp[i + 1][j], dp[i][j + 1]);
      }
    }
  }
  const lines: DiffLine[] = [];
  let i = 0;
  let j = 0;
  while (i < m && j < n) {
    if (a[i] === b[j]) {
      lines.push({ kind: "ctx", text: a[i] });
      i += 1;
      j += 1;
    } else if (dp[i + 1][j] >= dp[i][j + 1]) {
      lines.push({ kind: "del", text: a[i] });
      i += 1;
    } else {
      lines.push({ kind: "add", text: b[j] });
      j += 1;
    }
  }
  while (i < m) {
    lines.push({ kind: "del", text: a[i] });
    i += 1;
  }
  while (j < n) {
    lines.push({ kind: "add", text: b[j] });
    j += 1;
  }
  return lines;
}

function formatOperation(op: ApprovalOperation | string): { text: string; risk?: ApprovalRiskLevel } {
  if (typeof op === "string") return { text: op };
  const parts: string[] = [];
  if (op.label) parts.push(String(op.label));
  else if (op.action) parts.push(String(op.action));
  if (op.target && !parts.includes(String(op.target))) parts.push(String(op.target));
  if (op.summary) parts.push(String(op.summary));
  return {
    text: parts.length > 0 ? parts.join(" · ") : JSON.stringify(op),
    risk: op.risk,
  };
}

const RISK_LABEL_KEYS: Record<
  ApprovalRiskLevel,
  | "agent.approval.risk.normal"
  | "agent.approval.risk.cross_workspace"
  | "agent.approval.risk.destructive"
  | "agent.approval.risk.locked_override"
> = {
  normal: "agent.approval.risk.normal",
  cross_workspace: "agent.approval.risk.cross_workspace",
  destructive: "agent.approval.risk.destructive",
  locked_override: "agent.approval.risk.locked_override",
};

const DiffBlock: React.FC<{ diff: ApprovalDiff; index: number }> = ({ diff, index }) => {
  const { t } = useI18n();
  const beforeText = diff.before ?? diff.old_text ?? "";
  const afterText = diff.after ?? diff.new_text ?? "";
  const heading = diff.title || diff.path || `#${index + 1}`;
  const lines = useMemo(() => computeLineDiff(beforeText, afterText), [beforeText, afterText]);

  return (
    <div className="chat-diff-block">
      <div className="chat-diff-head">{heading}</div>
      {lines.length === 0 ? (
        <div className="chat-diff-empty muted">{t("agent.approval.diffEmpty")}</div>
      ) : (
        <pre className="chat-diff-lines">
          {lines.map((line, idx) => (
            <div key={idx} className={`chat-diff-line chat-diff-line--${line.kind}`}>
              <span className="chat-diff-sigil">
                {line.kind === "add" ? "+" : line.kind === "del" ? "-" : " "}
              </span>
              <span className="chat-diff-text">{line.text || " "}</span>
            </div>
          ))}
        </pre>
      )}
    </div>
  );
};

export interface ToolApprovalCardProps {
  approvalId: string;
  toolName: string;
  approvalMeta?: ApprovalMeta;
  onApprove: (approvalId: string, approved: boolean, reason?: string) => void;
}

/** Structured approval card with risk banner, warnings, operations, collapsible diff, and deny reason. */
export const ToolApprovalCard: React.FC<ToolApprovalCardProps> = ({
  approvalId,
  toolName,
  approvalMeta,
  onApprove,
}) => {
  const { t } = useI18n();
  const [diffOpen, setDiffOpen] = useState(false);
  const [detailsOpen, setDetailsOpen] = useState(false);
  const [reasonOpen, setReasonOpen] = useState(false);
  const [reasonText, setReasonText] = useState("");

  const effectiveToolName = approvalMeta?.toolName || toolName;
  const isCommand = effectiveToolName === "run_command";
  const riskLevel: ApprovalRiskLevel = approvalMeta?.riskLevel || "normal";
  const approvalTitle =
    approvalMeta?.title ||
    (isCommand ? t("agent.awaitingApproval") : t("agent.awaitingToolApproval"));
  const approvalSummary = approvalMeta?.summary || "";
  const commandText =
    approvalMeta?.command ||
    (typeof approvalMeta?.details?.command === "string" ? approvalMeta.details.command : "");
  const cwdText =
    approvalMeta?.cwd ||
    (typeof approvalMeta?.details?.cwd === "string" ? approvalMeta.details.cwd : "");
  const warnings = approvalMeta?.warnings || [];
  const operations = approvalMeta?.operations || [];
  const diffs = approvalMeta?.diffs || [];
  const hasDetails =
    !isCommand &&
    operations.length === 0 &&
    diffs.length === 0 &&
    Boolean(approvalMeta?.details && Object.keys(approvalMeta.details).length > 0);

  const submitDenyReason = () => {
    const clean = reasonText.trim();
    onApprove(approvalId, false, clean || undefined);
    setReasonOpen(false);
    setReasonText("");
  };

  return (
    <div
      className={`chat-approval-card chat-approval-card--${riskLevel}`}
      data-risk-level={riskLevel}
    >
      <div className="chat-approval-banner">
        <span className={`chat-approval-risk-badge chat-approval-risk--${riskLevel}`}>
          {t(RISK_LABEL_KEYS[riskLevel])}
        </span>
        <span className="chat-approval-hint">{approvalTitle}</span>
      </div>

      <div className="chat-approval-body">
        {isCommand && commandText ? (
          <div className="chat-approval-command">
            <pre className="chat-approval-command-text">{commandText}</pre>
            {cwdText && <div className="chat-approval-cwd muted">{cwdText}</div>}
          </div>
        ) : (
          approvalSummary && <div className="chat-approval-summary">{approvalSummary}</div>
        )}

        {warnings.length > 0 && (
          <ul className="chat-approval-warnings" aria-label={t("agent.approval.warnings")}>
            {warnings.map((w, idx) => (
              <li key={idx}>{w}</li>
            ))}
          </ul>
        )}

        {operations.length > 0 && (
          <div className="chat-approval-ops-wrap">
            <div className="chat-approval-section-label">{t("agent.approval.operations")}</div>
            <ul className="chat-approval-ops">
              {operations.map((op, idx) => {
                const formatted = formatOperation(op);
                return (
                  <li key={idx} className="chat-approval-op-item">
                    {formatted.risk && formatted.risk !== "normal" && (
                      <span className={`chat-approval-op-risk chat-approval-risk--${formatted.risk}`}>
                        {t(RISK_LABEL_KEYS[formatted.risk])}
                      </span>
                    )}
                    <span>{formatted.text}</span>
                  </li>
                );
              })}
            </ul>
          </div>
        )}

        {diffs.length > 0 && (
          <div className="chat-approval-diff-wrap">
            <button
              type="button"
              className="chat-approval-collapse-btn"
              aria-expanded={diffOpen}
              onClick={() => setDiffOpen((v) => !v)}
            >
              <span className="chat-caret">{diffOpen ? "▾" : "▸"}</span>
              <span>
                {t(diffOpen ? "agent.approval.diffHide" : "agent.approval.diffShow", {
                  count: diffs.length,
                })}
              </span>
            </button>
            {diffOpen && (
              <div className="chat-approval-diff-list">
                {diffs.map((diff, idx) => (
                  <DiffBlock key={idx} diff={diff} index={idx} />
                ))}
              </div>
            )}
          </div>
        )}

        {hasDetails && (
          <div className="chat-approval-details-wrap">
            <button
              type="button"
              className="chat-approval-collapse-btn"
              aria-expanded={detailsOpen}
              onClick={() => setDetailsOpen((v) => !v)}
            >
              <span className="chat-caret">{detailsOpen ? "▾" : "▸"}</span>
              <span>
                {t(detailsOpen ? "agent.approval.detailsHide" : "agent.approval.detailsShow")}
              </span>
            </button>
            {detailsOpen && (
              <pre className="chat-approval-details">
                {JSON.stringify(approvalMeta?.details, null, 2)}
              </pre>
            )}
          </div>
        )}

        {reasonOpen && (
          <div className="chat-approval-reason-row">
            <input
              type="text"
              className="chat-approval-reason-input"
              placeholder={t("agent.approval.reasonPlaceholder")}
              value={reasonText}
              onChange={(e) => setReasonText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  submitDenyReason();
                } else if (e.key === "Escape") {
                  setReasonOpen(false);
                }
              }}
              autoFocus
            />
            <button type="button" className="danger" onClick={submitDenyReason}>
              {t("agent.approval.sendDenyReason")}
            </button>
            <button
              type="button"
              onClick={() => {
                setReasonOpen(false);
                setReasonText("");
              }}
            >
              {t("agent.approval.cancelReason")}
            </button>
          </div>
        )}
      </div>

      <div className="chat-approval-actions">
        <button type="button" className="primary" onClick={() => onApprove(approvalId, true)}>
          {t("agent.approveCmd")}
        </button>
        <button type="button" className="danger" onClick={() => onApprove(approvalId, false)}>
          {t("agent.denyCmd")}
        </button>
        {!reasonOpen && (
          <button type="button" onClick={() => setReasonOpen(true)}>
            {t("agent.approval.denyWithReason")}
          </button>
        )}
      </div>
    </div>
  );
};
