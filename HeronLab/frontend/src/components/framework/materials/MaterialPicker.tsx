import React, { useEffect, useRef, useState } from "react";
import { api, type MaterialSource, type MaterialUnitRef } from "../../../api";
import { useMappingText } from "../../mappingText";
import { ModalDialog } from "../../ModalDialog";
import type { StartMapping } from "../types";
import { type Book, MaterialTree, unitId, unitsOf } from "./MaterialTree";
import { type IsTabVisible, useModuleName } from "./useMaterialModules";
import { useMaterialSources } from "./useMaterialSources";
import "../../mapping.css";

interface Props {
  /** The module that maps the material. */
  target: string;
  /** Opens at this material with its units ticked; if it names none, everything that is prepared. */
  start?: StartMapping | null;
  isTabVisible?: IsTabVisible;
  confirmLabel: string;
  /** Everything chosen is prepared by then. A failure is shown here and the choice stays. */
  onConfirm: (units: MaterialUnitRef[]) => Promise<void>;
  onClose: () => void;
  /** Shown above the material, such as earlier reviews to go on with. */
  children?: React.ReactNode;
}

const wait = (ms: number) => new Promise((resolve) => window.setTimeout(resolve, ms));
const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

async function loadBooks(source: MaterialSource): Promise<Book[]> {
  const { groups, containers } = await api.listMaterialContainers(source);
  const folders = groups.map((group, order) => ({ ...group, order }));
  const books = await Promise.all(
    containers.map(async (container) => ({
      source,
      container,
      group: folders.find((g) => g.id === container.folder_id),
      units: await api.listMaterialUnits(source, container.id),
    }))
  );
  return books.filter((b) => unitsOf(b.units).some((u) => u.key || u.state === "unavailable"));
}

/** Which units of which material to map; what is not prepared yet is prepared first. */
export const MaterialPicker: React.FC<Props> = ({
  target,
  start,
  isTabVisible,
  confirmLabel,
  onConfirm,
  onClose,
  children,
}) => {
  const mt = useMappingText();
  const nameOf = useModuleName();
  const sources = useMaterialSources(target, isTabVisible);
  const [books, setBooks] = useState<Book[]>([]);
  const [picked, setPicked] = useState<Set<string>>(
    () => new Set(start?.unitKeys.map((key) => unitId(start, start.containerId, key)))
  );
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const alive = useRef(true);

  const load = async (from: MaterialSource[]) => {
    const loaded = (await Promise.all(from.map(loadBooks))).flat();
    if (alive.current) setBooks(loaded);
    return loaded;
  };

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);
  useEffect(() => {
    if (!sources) return;
    load(sources)
      .then((loaded) => {
        const book = loaded.find((b) => b.container.id === start?.containerId);
        if (!book || start?.unitKeys.length) return;
        const ready = unitsOf(book.units).filter((u) => u.key && u.state === "ready");
        setPicked(new Set(ready.map((u) => unitId(book.source, book.container.id, u.key))));
      })
      .catch((e) => setError(message(e)));
  }, [sources]);

  const chosen = books.flatMap((book) =>
    unitsOf(book.units)
      .filter((unit) => unit.key && picked.has(unitId(book.source, book.container.id, unit.key)))
      .map((unit) => ({ book, unit }))
  );
  const items = chosen.reduce((sum, c) => sum + c.unit.item_count, 0);

  /** Waits for a job; false if the picker was closed meanwhile. */
  const finished = async (jobId: string): Promise<boolean> => {
    for (;;) {
      await wait(1000);
      if (!alive.current) return false;
      const job = await api.getJob(jobId);
      if (job.status === "done") return true;
      if (job.status === "failed" || job.status === "cancelled") throw new Error(job.error || job.message);
    }
  };

  const confirm = async () => {
    setError("");
    setBusy("…");
    try {
      for (const book of books) {
        const keys = chosen.filter((c) => c.book === book && c.unit.state === "not_prepared").map((c) => c.unit.key);
        if (!keys.length) continue;
        setBusy(`${mt("extracting")} ${book.container.title}`);
        const job = await api.prepareMaterial(book.source, book.container.id, keys);
        if (!(await finished(job.id))) return;
      }
      await onConfirm(
        chosen.map(({ book, unit }) => ({
          module: book.source.module,
          kind: book.source.kind,
          workspace_id: book.container.id,
          key: unit.key,
        }))
      );
    } catch (e) {
      if (!alive.current) return;
      setError(message(e));
      setBusy("");
      if (sources) await load(sources).catch(() => undefined);
    }
  };

  return (
    <ModalDialog
      open
      title={mt("fromBooks")}
      onClose={onClose}
      footer={
        <>
          <span className="muted">{busy || mt("selected", { count: chosen.length, items })}</span>
          <button type="button" onClick={onClose}>
            ×
          </button>
          <button
            type="button"
            className="primary"
            disabled={!chosen.length || Boolean(busy)}
            onClick={() => void confirm()}
          >
            {confirmLabel}
          </button>
        </>
      }
    >
      {children}
      <p className="muted">{mt("startHint")}</p>
      {error && <div className="status-inline status-inline--error">{error}</div>}
      {books.length > 0 && (
        <MaterialTree
          sources={(sources ?? []).map((source) => ({ source, name: nameOf({ id: source.module }) }))}
          books={books}
          openAt={start?.containerId}
          picked={picked}
          onPick={(ids, on) =>
            setPicked((old) => {
              const next = new Set(old);
              ids.forEach((one) => (on ? next.add(one) : next.delete(one)));
              return next;
            })
          }
        />
      )}
    </ModalDialog>
  );
};
