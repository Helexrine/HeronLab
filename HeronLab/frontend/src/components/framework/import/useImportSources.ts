import { useEffect, useState } from "react";
import { api, type ImportSourceState } from "../../../api";

/** Which sources of a module are switched on, and what each has brought in. */
export function useImportSources(module: string) {
  const [states, setStates] = useState<ImportSourceState[] | null>(null);
  const [error, setError] = useState("");

  const take = (request: Promise<{ sources: ImportSourceState[] }>) =>
    request
      .then((data) => {
        setStates(data.sources);
        setError("");
      })
      .catch((err) => setError(err instanceof Error ? err.message : String(err)));

  useEffect(() => {
    void take(api.listImportSources(module));
  }, [module]);

  return {
    /** Null until they are known. */
    states,
    error,
    setEnabled: (id: string, enabled: boolean) => take(api.setImportSource(module, id, enabled)),
  };
}
