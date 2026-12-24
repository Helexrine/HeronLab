import React, { useState } from "react";
import { api, type RunItem } from "../../../api";
import { useMappingText } from "../../mappingText";
import { PageImage } from "../../PageImage";
import { TextDoubtList } from "../TextDoubtList";

type ItemDoubt = RunItem["doubts"][number];

/** The doubts about one item's text beside the original page. Decisions are kept by the material itself. */
export const ItemTextCheck: React.FC<{ item: RunItem; onChanged: () => Promise<void> }> = ({ item, onChanged }) => {
  const mt = useMappingText();
  const pageOf = (doubt?: ItemDoubt) => doubt?.page ?? item.page;
  const [focused, setFocused] = useState(() => (item.doubts.find((d) => !d.confident && !d.decision) ?? item.doubts[0])?.id ?? "");
  const doubt = item.doubts.find((d) => d.id === focused);
  const [page, setPage] = useState(pageOf(doubt));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const decide = async (chosen: ItemDoubt[], decision: string, custom?: string) => {
    setBusy(true);
    setError("");
    try {
      for (const one of chosen) await api.decideMaterialDoubt(item, one.id, decision, custom);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
    await onChanged();
    setBusy(false);
  };

  return (
    <div className={page > 0 ? "map-cols" : ""}>
      {page > 0 && (
        <PageImage
          workspaceId={item.workspace_id}
          page={page}
          find={page === pageOf(doubt) ? doubt?.from : ""}
          onPage={setPage}
        />
      )}
      <div>
        {error && <div className="status-inline status-inline--error">{error}</div>}
        <TextDoubtList
          doubts={item.doubts}
          busy={busy}
          focused={focused}
          onFocus={(d) => {
            setFocused(d.id);
            setPage(pageOf(d));
          }}
          onDecide={(d, decision, custom) => void decide([d], decision, custom)}
          onDecideMany={(chosen, decision) => void decide(chosen, decision)}
          onAcceptConfident={() => void decide(item.doubts.filter((d) => d.confident && !d.decision), "accept")}
          renderSource={(d) => (pageOf(d) > 0 ? mt("pageNo", { page: pageOf(d) }) : "")}
          confidentIsDone
        />
      </div>
    </div>
  );
};
