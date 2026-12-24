import { useCallback, useEffect, useMemo, useState } from "react";
import { api, type ModuleAttentionStatus } from "../../api";

const REFRESH_INTERVAL_MS = 10 * 60 * 1000;

export interface ModuleAttentionState {
  statuses: ModuleAttentionStatus[];
  /** Pending counts by module id, for the navigation badges. */
  badges: Record<string, number>;
  refresh: () => Promise<void>;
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
      refresh,
      statuses,
      badges: Object.fromEntries(
        statuses.filter((s) => s.count > 0).map((s) => [s.module_id, s.count])
      ),
    };
  }, [fetched, hiddenModules, refresh]);
}
