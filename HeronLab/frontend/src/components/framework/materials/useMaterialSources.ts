import { useEffect, useMemo, useState } from "react";
import { api, type MaterialSource } from "../../../api";
import { type IsTabVisible, useMaterialModules } from "./useMaterialModules";

/** The sources a target module accepts, of modules that are switched on; null while loading. */
export function useMaterialSources(target: string, isTabVisible?: IsTabVisible): MaterialSource[] | null {
  const modules = useMaterialModules(isTabVisible);
  const [all, setAll] = useState<MaterialSource[] | null>(null);
  useEffect(() => {
    let cancelled = false;
    api.listMaterialSources().then(
      (list) => !cancelled && setAll(list),
      () => !cancelled && setAll([])
    );
    return () => {
      cancelled = true;
    };
  }, []);
  return useMemo(() => {
    if (!all || !modules.length) return null;
    const accepts = modules.find((m) => m.id === target)?.mapping_target?.accepts ?? [];
    return all.filter((s) => accepts.includes(s.kind) && modules.some((m) => m.id === s.module));
  }, [all, modules, target]);
}
