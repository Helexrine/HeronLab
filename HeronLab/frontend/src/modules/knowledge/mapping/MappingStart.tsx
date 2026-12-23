import React, { useEffect, useRef, useState } from "react";
import { api, type BookSection, type MappingRunSummary } from "../../../api";
import { useMappingText } from "../../../components/mappingText";
import { ModalDialog } from "../../../components/ModalDialog";

interface Book {
  id: string;
  title: string;
  sections: BookSection[];
}

interface Props {
  onClose: () => void;
  onOpen: (runId: string) => void;
}

const wait = (ms: number) => new Promise((resolve) => window.setTimeout(resolve, ms));

/** Which sections of which books to map; earlier passes can be taken up again. */
export const MappingStart: React.FC<Props> = ({ onClose, onOpen }) => {
  const mt = useMappingText();
  const [books, setBooks] = useState<Book[]>([]);
  const [runs, setRuns] = useState<MappingRunSummary[]>([]);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const alive = useRef(true);

  const load = async () => {
    const workspaces = await api.listWorkspaces();
    const loaded = await Promise.all(
      workspaces.map(async (w: { id: string; title: string }) => ({
        id: w.id,
        title: w.title,
        sections: (await api.listSections(w.id)).filter((s) => s.has_text),
      }))
    );
    setBooks(loaded.filter((b) => b.sections.length));
    setRuns(await api.listMappingRuns());
  };

  useEffect(() => {
    alive.current = true;
    load().catch((e) => setError(e instanceof Error ? e.message : String(e)));
    return () => {
      alive.current = false;
    };
  }, []);

  const id = (book: Book, s: BookSection) => `${book.id}/${s.key}`;
  const chosen = books.flatMap((book) =>
    book.sections.filter((s) => picked.has(id(book, s))).map((s) => ({ book, section: s }))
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
      <div style={{ maxHeight: "50vh", overflow: "auto" }}>
        <table>
          {books.map((book) => (
            <tbody key={book.id}>
              <tr>
                <th />
                <th colSpan={2}>{book.title}</th>
              </tr>
              {book.sections.map((s) => (
                <tr key={s.key}>
                  <td style={{ width: 36 }}>
                    <input
                      type="checkbox"
                      aria-label={`${book.title} ${s.code} ${s.title}`}
                      checked={picked.has(id(book, s))}
                      onChange={() =>
                        setPicked((old) => {
                          const next = new Set(old);
                          if (!next.delete(id(book, s))) next.add(id(book, s));
                          return next;
                        })
                      }
                    />
                  </td>
                  <td>
                    {s.code} {s.title} <span className="muted">p. {s.page_start}</span>
                  </td>
                  <td>
                    {s.item_count ? (
                      <span className="map-row">
                        <span className="badge done">{mt("extracted", { count: s.item_count })}</span>
                        {s.pending > 0 && <span className="badge running">{mt("toCheck", { count: s.pending })}</span>}
                      </span>
                    ) : (
                      <span className="badge">{mt("notExtracted")}</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          ))}
        </table>
      </div>
    </ModalDialog>
  );
};
