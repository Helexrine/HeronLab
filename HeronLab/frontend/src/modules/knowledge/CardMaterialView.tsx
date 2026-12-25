import React, { useState } from "react";
import type { CardItemState, CardMaterial } from "../../api";
import { MarkdownBody } from "../../components/MarkdownReader";
import type { PageRef } from "../../components/PageImage";
import { useMappingText } from "../../components/mappingText";
import { useI18n } from "../../i18n";

const CHANGED: CardItemState[] = ["changed", "new", "gone"];
const BADGE: Record<CardItemState, string> = {
  written: "done",
  changed: "running",
  new: "running",
  unused: "",
  gone: "failed",
};

/** How many items are the reason that the text of a card is behind. */
export const changesOf = (counts: Pick<CardMaterial["counts"], "changed" | "new" | "gone">) =>
  counts.changed + counts.new + counts.gone;

interface Props {
  material: CardMaterial;
  busy: boolean;
  onUpdate: () => void;
  onSettle: () => void;
  onOpenPage: (page: PageRef) => void;
}

/** Every item a card has, from all books, and what its text has made of it. */
export const CardMaterialView: React.FC<Props> = ({ material, busy, onUpdate, onSettle, onOpenPage }) => {
  const { t } = useI18n();
  const mt = useMappingText();
  const [filter, setFilter] = useState("all");
  const { items, counts } = material;
  const books = [...new Map(items.map((i) => [i.workspace_id, i.book]))];
  const changed = changesOf(counts);
  const filters: [string, string, (i: CardMaterial["items"][number]) => boolean][] = [
    ["all", t("knowledge.material.all"), () => true],
    ...books.map(([id, title]): (typeof filters)[number] => [id, title, (i) => i.workspace_id === id]),
    ["unused", t("knowledge.material.unused"), (i) => i.state === "unused" || i.state === "new"],
    ["changed", t("knowledge.material.hasChanged"), (i) => CHANGED.includes(i.state)],
  ];
  const shown = items.filter((filters.find(([id]) => id === filter) ?? filters[0])[2]);
  const reasons = (["changed", "new", "gone"] as const)
    .filter((key) => counts[key])
    .map((key) => t(`knowledge.material.count_${key}`, { count: counts[key] }))
    .join("，");

  return (
    <div className="kg-reader-body kg-material">
      {(changed > 0 || counts.unused > 0) && (
        <div className="kg-material-bar">
          <span>
            {changed > 0 ? (
              <>
                <span className="badge running">{t("knowledge.material.changed")}</span>{" "}
                {t("knowledge.material.since", { reasons })}
              </>
            ) : (
              t("knowledge.material.left", { count: counts.unused })
            )}
          </span>
          <span className="kg-material-actions">
            {changed > 0 && (
              <button type="button" disabled={busy} onClick={onSettle}>
                {t("knowledge.material.settle")}
              </button>
            )}
            {counts.changed + counts.new + counts.unused > 0 && (
              <button type="button" className="primary" disabled={busy} onClick={onUpdate}>
                {t("knowledge.material.update")}
              </button>
            )}
          </span>
        </div>
      )}
      <div className="kg-material-filters" role="tablist">
        {filters.map(([id, label, matches]) => {
          const count = items.filter(matches).length;
          return count || id === "all" ? (
            <button
              key={id}
              type="button"
              role="tab"
              aria-selected={filter === id}
              className={filter === id ? "primary" : ""}
              onClick={() => setFilter(id)}
            >
              {label} {count}
            </button>
          ) : null;
        })}
      </div>
      <table>
        <thead>
          <tr>
            <th>{t("knowledge.material.kind")}</th>
            <th>{t("knowledge.material.item")}</th>
            <th>{t("knowledge.material.source")}</th>
            <th>{t("knowledge.material.inText")}</th>
          </tr>
        </thead>
        <tbody>
          {shown.map((item) => (
            <tr key={`${item.workspace_id}/${item.id}`}>
              <td>
                <span className="badge">{mt(`kind_${item.kind}` as "kind_fact")}</span>
              </td>
              <td>
                <MarkdownBody className="md-inline" markdown={item.text} />
              </td>
              <td>
                {item.page ? (
                  <button
                    type="button"
                    className="badge"
                    onClick={() =>
                      onOpenPage({ workspaceId: item.workspace_id, page: item.page, find: item.state === "gone" ? "" : item.text })
                    }
                  >
                    {item.short} p. {item.page}
                  </button>
                ) : (
                  <span className="badge">{item.short}</span>
                )}
              </td>
              <td>
                <span className={`badge ${BADGE[item.state]}`}>{t(`knowledge.material.state_${item.state}`)}</span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
};
