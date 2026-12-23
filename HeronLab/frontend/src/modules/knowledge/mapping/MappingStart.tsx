import React, { useEffect, useRef, useState } from "react";
import { api, type MappingRunSummary } from "../../../api";
import { useMappingText } from "../../../components/mappingText";
import { ModalDialog } from "../../../components/ModalDialog";
import { BookTree, sectionId, type Book, type BookGroup } from "./BookTree";

interface Props {
  onClose: () => void;
  onOpen: (runId: string) => void;
}

const wait = (ms: number) => new Promise((resolve) => window.setTimeout(resolve, ms));

/** Which sections of which books to map; earlier passes can be taken up again. */
export const MappingStart: React.FC<Props> = ({ onClose, onOpen }) => {
  const mt = useMappingText();
  const [books, setBooks] = useState<Book[]>([]);
  const [groups, setGroups] = useState<BookGroup[]>([]);
  const [runs, setRuns] = useState<MappingRunSummary[]>([]);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const alive = useRef(true);

  const load = async () => {
    const [workspaces, folders] = await Promise.all([api.listWorkspaces(), api.listFolders("textbook")]);
    setGroups(folders);
    const loaded = await Promise.all(
      workspaces.map(async (w: { id: string; title: string; folder_id?: string }) => ({
        id: w.id,
        title: w.title,
        folderId: w.folder_id || "",
        chapters: (await api.getWorkspace(w.id)).toc || [],
        sections: await api.listSections(w.id),
      }))
    );
    setBooks(loaded.filter((b) => b.sections.some((x) => x.has_text) || b.chapters.some((c: { recognized?: boolean }) => c.recognized === false)));
    setRuns(await api.listMappingRuns());
  };

  useEffect(() => {
    alive.current = true;
    load().catch((e) => setError(e instanceof Error ? e.message : String(e)));
    return () => {
      alive.current = false;
    };
  }, []);

  const chosen = books.flatMap((book) =>
    book.sections.filter((s) => picked.has(sectionId(book, s))).map((s) => ({ book, section: s }))
  );
  const items = chosen.reduce((sum, c) => sum + c.section.item_count, 0);

  /** Waits for an extraction job; fails when the job does. */
  const finished = async (jobId: string, workspaceId: string) => {
    for (;;) {
      await wait(1000);
      if (!alive.current) return false;
      const job = (await api.listJobs(workspaceId)).find((j) => j.id === jobId);
      if (!job || job.status === "done") return true;
      if (job.status === "failed" || job.status === "cancelled") throw new Error(job.error || job.message);
    }
  };

  const start = async () => {
    setError("");
    try {
      for (const book of books) {
        const keys = chosen.filter((c) => c.book === book && !c.section.item_count).map((c) => c.section.key);
        if (!keys.length) continue;
        setBusy(`${mt("extracting")} ${book.title}`);
        const job = await api.extractSections(book.id, keys);
        if (!(await finished(job.id, book.id))) return;
      }
      const run = await api.createMappingRun(chosen.map((c) => ({ workspace_id: c.book.id, key: c.section.key })));
      onOpen(run.run_id);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setBusy("");
      await load().catch(() => undefined);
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
            onClick={() => void start()}
          >
            {mt("listCards")}
          </button>
        </>
      }
    >
      {runs.length > 0 && (
        <div className="map-box">
          <strong>{mt("resume")}</strong>
          {runs.map((run) => (
            <div key={run.id} className="map-spread">
              <span className="muted">
                {run.created_at.slice(0, 10)} · {run.sections.join(" · ")}
              </span>
              <span className="map-row">
                <button type="button" onClick={() => onOpen(run.id)}>
                  {mt("openRun")}
                </button>
                <button
                  type="button"
                  title={mt("forgetHint")}
                  onClick={() =>
                    void api.deleteMappingRun(run.id).then(() => setRuns((r) => r.filter((x) => x.id !== run.id)))
                  }
                >
                  {mt("forget")}
                </button>
              </span>
            </div>
          ))}
        </div>
      )}
      <p className="muted">{mt("startHint")}</p>
      {error && <div className="status-inline status-inline--error">{error}</div>}
      <BookTree
        groups={groups}
        books={books}
        picked={picked}
        onPick={(ids, on) =>
          setPicked((old) => {
            const next = new Set(old);
            ids.forEach((one) => (on ? next.add(one) : next.delete(one)));
            return next;
          })
        }
      />
    </ModalDialog>
  );
};
