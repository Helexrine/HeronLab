import React, { useEffect, useState } from "react";
import { textbookApi, type SectionItems } from "./api";
import { TextDoubtList } from "../../components/framework/TextDoubtList";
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
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const run = async (action: () => Promise<SectionItems>) => {
    setBusy(true);
    try {
      setData(await action());
      setError("");
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    void run(async () => {
      const next = await textbookApi.getSectionItems(workspaceId, sectionKey);
      const open = next.corrections.filter((c) => !c.decision);
      const first = open.find((c) => !c.confident) ?? open[0];
      setPage(first?.page ?? next.page_start);
      setSelected(first?.id ?? "");
      return next;
    });
  }, [workspaceId, sectionKey]);

  if (!data) return <div className="panel muted">{error || "…"}</div>;

  const pending = data.corrections.filter((c) => !c.decision);
  const find = data.corrections.find((c) => c.id === selected && c.page === page)?.from ?? "";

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
          {data.corrections.length === 0 ? (
            <div className="muted">{mt("noErrors")}</div>
          ) : (
            <TextDoubtList
              doubts={data.corrections}
              busy={busy}
              focused={selected}
              onFocus={(c) => {
                setSelected(c.id);
                setPage(c.page);
              }}
              onDecide={(c, decision, custom) =>
                void run(() => textbookApi.decideCorrection(workspaceId, sectionKey, c.id, decision, custom))
              }
              onDecideMany={(chosen, decision) =>
                void run(() =>
                  textbookApi.decideCorrections(workspaceId, sectionKey, chosen.map((c) => c.id), decision)
                )
              }
              onAcceptConfident={() => void run(() => textbookApi.acceptConfident(workspaceId, sectionKey))}
              renderSource={(c) => mt("pageNo", { page: c.page })}
            />
          )}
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
