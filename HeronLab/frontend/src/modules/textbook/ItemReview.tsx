import React, { useEffect, useState } from "react";
import { api, type Correction, type SectionItems } from "../../api";
import { useMappingText } from "../../components/mappingText";
import { MarkdownBody } from "../../components/MarkdownReader";
import { PageImage } from "../../components/PageImage";

interface Props {
  workspaceId: string;
  sectionKey: string;
  onClose: () => void;
}

/** Recognition doubts of one section, beside the original page. */
export const ItemReview: React.FC<Props> = ({ workspaceId, sectionKey, onClose }) => {
  const mt = useMappingText();
  const [data, setData] = useState<SectionItems | null>(null);
  const [page, setPage] = useState(0);
  const [selected, setSelected] = useState("");
  const [editing, setEditing] = useState<{ id: string; text: string } | null>(null);
  const [error, setError] = useState("");

  const run = async (action: () => Promise<SectionItems>) => {
    try {
      setData(await action());
      setError("");
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  useEffect(() => {
    void run(async () => {
      const next = await api.getSectionItems(workspaceId, sectionKey);
      const first = next.corrections.find((c) => !c.decision);
      setPage(first?.page ?? next.page_start);
      setSelected(first?.id ?? "");
      return next;
    });
  }, [workspaceId, sectionKey]);

  if (!data) return <div className="panel muted">{error || "…"}</div>;

  const pending = data.corrections.filter((c) => !c.decision);
  const sure = pending.filter((c) => c.confident).length;
  const find = data.corrections.find((c) => c.id === selected && c.page === page)?.from ?? "";
  const decide = (c: Correction, decision: string, custom = "") => {
    setEditing(null);
    void run(() => api.decideCorrection(workspaceId, sectionKey, c.id, decision, custom));
  };
  const decided = { accept: mt("accepted"), keep: mt("kept"), custom: mt("edited"), "": "" };

  return (
    <>
      <div className="panel">
        <div className="map-spread">
          <div>
            <h2>{mt("checkTitle", { title: data.title })}</h2>
            <div className="muted">
              {mt("checkMeta", {
                pages: `${data.page_start}–${data.page_end}`,
                count: data.items.length,
                pending: pending.length,
              })}
            </div>
          </div>
          <div className="map-row">
            <button type="button" onClick={onClose}>
              {mt("backToSections")}
            </button>
            <button
              type="button"
              className="primary"
              disabled={!sure}
              onClick={() => void run(() => api.acceptConfident(workspaceId, sectionKey))}
            >
              {mt("acceptSure", { count: sure })}
            </button>
          </div>
        </div>
        {error && <div className="status-inline status-inline--error">{error}</div>}
      </div>
      <div className="map-cols">
        <div className="panel">
          <h3>{mt("pageImage")}</h3>
          <PageImage workspaceId={workspaceId} page={page} find={find} onPage={setPage} />
        </div>
        <div className="panel">
          <h3>{mt("errors", { count: data.corrections.length })}</h3>
          {data.corrections.length === 0 && <div className="muted">{mt("noErrors")}</div>}
          {data.corrections.map((c) => (
            <div
              key={c.id}
              className={`map-box ${c.id === selected ? "is-selected" : ""}`}
              onClick={() => {
                setSelected(c.id);
                setPage(c.page);
              }}
            >
              <div className="map-spread">
                <div className="map-row">
                  <span className="map-old">{c.from}</span>→
                  <span className="map-new">{c.decision === "custom" ? c.custom : c.to}</span>
                </div>
                <span className={`badge ${c.decision ? "" : c.confident ? "done" : "running"}`}>
                  {c.decision ? decided[c.decision] : mt(c.confident ? "sure" : "unsure")}
                </span>
              </div>
              <div className="muted">
                {mt("pageNo", { page: c.page })} · {c.reason}
              </div>
              {editing?.id === c.id ? (
                <div className="map-row">
                  <input
                    type="text"
                    autoFocus
                    value={editing.text}
                    onChange={(e) => setEditing({ id: c.id, text: e.target.value })}
                  />
                  <button type="button" disabled={!editing.text.trim()} onClick={() => decide(c, "custom", editing.text)}>
                    {mt("apply")}
                  </button>
                </div>
              ) : (
                <div className="map-row">
                  <button type="button" onClick={() => decide(c, "accept")}>
                    {mt("accept")}
                  </button>
                  <button type="button" onClick={() => decide(c, "keep")}>
                    {mt("keep")}
                  </button>
                  <button type="button" onClick={() => setEditing({ id: c.id, text: c.custom || c.to })}>
                    {mt("own")}
                  </button>
                </div>
              )}
            </div>
          ))}
          <h3>{mt("items")}</h3>
          <table>
            <tbody>
              {data.items.map((item) => (
                <tr key={item.id} onClick={() => setPage(item.page)}>
                  <td style={{ width: 70 }}>
                    <span className="badge">{mt(`kind_${item.kind}` as "kind_fact")}</span>
                  </td>
                  <td>
                    <MarkdownBody className="md-inline" markdown={item.text} />
                  </td>
                  <td style={{ width: 90 }}>
                    <span className={`badge ${item.flagged ? "running" : ""}`}>p. {item.page}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </>
  );
};
