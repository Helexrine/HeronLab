import { useCallback, useEffect, useMemo, useState } from "react";
import { api, type ManagedModuleSummary } from "../../../api";
import { useI18n, type TranslationKey } from "../../../i18n";

export type IsTabVisible = (tabId: string) => boolean;

let known: Promise<ManagedModuleSummary[]> | null = null;

/** The modules that offer or map material and are switched on. What they declare does not change while running. */
export function useMaterialModules(isTabVisible?: IsTabVisible): ManagedModuleSummary[] {
  const [modules, setModules] = useState<ManagedModuleSummary[]>([]);
  useEffect(() => {
    let cancelled = false;
    known ??= api.listManagedModules();
    known.then(
      (list) => !cancelled && setModules(list.filter((m) => m.materials.length || m.mapping_target)),
      () => {
        known = null;
      }
    );
    return () => {
      cancelled = true;
    };
  }, []);
  return useMemo(() => modules.filter((m) => isTabVisible?.(m.id) ?? true), [modules, isTabVisible]);
}

/** The name a module has in the navigation. */
export function useModuleName() {
  const { t } = useI18n();
  return useCallback(
    (module: { id: string; name?: string }) => t(`tab.${module.id}` as TranslationKey) || module.name || module.id,
    [t]
  );
}
