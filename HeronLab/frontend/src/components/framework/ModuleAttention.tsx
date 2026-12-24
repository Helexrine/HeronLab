import React, { useCallback, useEffect, useMemo, useState } from "react";
import { api, type ModuleAttentionStatus } from "../../api";
import { useI18n } from "../../i18n";
import type { HeronTabModule } from "../../moduleRegistry";

const REFRESH_INTERVAL_MS = 10 * 60 * 1000;

export interface ModuleAttentionState {
  statuses: ModuleAttentionStatus[];
  /** Pending counts by module id, for the navigation badges. */
  badges: Record<string, number>;
}

/** A count made of other modules' items leaves out those that are switched off. */
function withoutHidden(
  status: ModuleAttentionStatus,
  hidden: string[]
): ModuleAttentionStatus {
  const off = hidden.reduce((sum, id) => sum + (status.parts?.[id] ?? 0), 0);
  return off > 0 ? { ...status, count: Math.max(0, status.count - off) } : status;
}

/** Polls the pending work that modules declare in their backend manifests. */
export function useModuleAttention(
  reloadToken: number,
  hiddenModules: string[]
): ModuleAttentionState {
  const [fetched, setStatuses] = useState<ModuleAttentionStatus[]>([]);

  const refresh = useCallback(async () => {
    try {
      setStatuses(await api.listModuleAttention());
    } catch {
      // ignore transient errors
    }
  }, []);

  useEffect(() => {
    const onRefresh = () => void refresh();
    onRefresh();
    window.addEventListener("heron:workspace-mutated", onRefresh);
    window.addEventListener("heron:settings-updated", onRefresh);
    window.addEventListener("focus", onRefresh);
    const timer = window.setInterval(onRefresh, REFRESH_INTERVAL_MS);
    return () => {
      window.removeEventListener("heron:workspace-mutated", onRefresh);
      window.removeEventListener("heron:settings-updated", onRefresh);
      window.removeEventListener("focus", onRefresh);
      window.clearInterval(timer);
    };
  }, [refresh, reloadToken]);

  return useMemo(() => {
    const statuses = fetched.map((s) => withoutHidden(s, hiddenModules));
    return {
      statuses,
      badges: Object.fromEntries(
        statuses.filter((s) => s.count > 0).map((s) => [s.module_id, s.count])
      ),
    };
  }, [fetched, hiddenModules]);
}

export interface ModuleAttentionBarProps {
  tabs: HeronTabModule[];
  activeTab: string;
  attention: ModuleAttentionState;
  onSelectTab: (tabId: string) => void;
}

/** Reminds about pending work in visible modules other than the open one. */
export const ModuleAttentionBar: React.FC<ModuleAttentionBarProps> = ({
  tabs,
  activeTab,
  attention,
  onSelectTab,
}) => {
  const { t } = useI18n();
  const [dismissed, setDismissed] = useState<Set<string>>(() => new Set());

  const reminders = tabs.flatMap((tab) => {
    if (!tab.attention || tab.id === activeTab || dismissed.has(tab.id)) return [];
    const status = attention.statuses.find((s) => s.module_id === tab.id);
    if (!status?.remind || status.count <= 0) return [];
    return [{ id: tab.id, texts: tab.attention, count: status.count }];
  });
  if (reminders.length === 0) return null;

  return (
    <div className="global-notice-bar" role="status" aria-live="polite">
      {reminders.map(({ id, texts, count }) => (
        <div key={id} className="global-notice-item status-waiting_approval">
          <span className="session-run-dot status-waiting_approval" aria-hidden="true" />
          <span className="global-notice-text">{t(texts.textKey, { count })}</span>
          <div className="global-notice-actions">
            <button
              type="button"
              className="global-notice-view-btn"
              onClick={() => onSelectTab(id)}
            >
              {t(texts.actionKey)}
            </button>
            <button
              type="button"
              className="global-notice-close-btn"
              aria-label={t("common.close")}
              title={t("common.close")}
              onClick={() => setDismissed((prev) => new Set(prev).add(id))}
            >
              ×
            </button>
          </div>
        </div>
      ))}
    </div>
  );
};
