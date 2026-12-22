import React, { useMemo, useState } from "react";
import type { KnowledgeCard } from "../../api";
import type { PageHeaderMenuItem } from "../../components/framework/PageHeader";
import { useI18n } from "../../i18n";
import { CardMenu } from "./CardMenu";
import { searchCards, similarCards } from "./cardNames";
import { listedBy } from "./mapLayout";

type Filter = "all" | "top" | "empty" | "similar";

interface CardTableProps {
  cards: KnowledgeCard[];
  menuFor: (card: KnowledgeCard) => PageHeaderMenuItem[];
  onEnter: (cardId: string) => void;
}

/** Every card in one list, for finding cards and cleaning up. */
export const CardTable: React.FC<CardTableProps> = ({ cards, menuFor, onEnter }) => {
  const { t } = useI18n();
  const [filter, setFilter] = useState<Filter>("all");
  const [query, setQuery] = useState("");
  const parents = useMemo(() => listedBy(cards, "child"), [cards]);
  const groups = useMemo<Record<Filter, KnowledgeCard[]>>(
    () => ({
      all: cards,
      top: cards.filter((c) => !parents.has(c.id)),
      empty: cards.filter((c) => !c.has_body && c.branches.every((b) => b.card_ids.length === 0)),
      similar: [...new Set(similarCards(cards).flat())],
    }),
    [cards, parents]
  );
  const shown = searchCards(groups[filter], query);
  const labels: Record<Filter, string> = {
    all: t("knowledge.filterAll"),
    top: t("knowledge.filterTop"),
    empty: t("knowledge.filterEmpty"),
    similar: t("knowledge.filterSimilar"),
  };

  return (
    <div className="kg-table">
      <div className="kg-table-bar">
        <input
          type="text"
          placeholder={t("knowledge.search")}
          aria-label={t("knowledge.search")}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <div className="md-mode-group" role="group" aria-label={t("knowledge.filter")}>
          {(Object.keys(labels) as Filter[]).map((id) => (
            <button
              key={id}
              type="button"
              aria-pressed={filter === id}
              className={`md-mode-btn ${filter === id ? "active" : ""}`}
              onClick={() => setFilter(id)}
            >
              {labels[id]} {groups[id].length}
            </button>
          ))}
        </div>
      </div>
      {filter === "similar" && <p className="muted">{t("knowledge.similarHint")}</p>}
      {shown.length === 0 ? (
        <p className="muted">{t("knowledge.noMatch")}</p>
      ) : (
        <div className="kg-table-scroll">
          <table>
            <thead>
              <tr>
                <th>{t("knowledge.card")}</th>
                <th>{t("knowledge.parents")}</th>
                <th>{t("knowledge.childCount")}</th>
                <th>{t("knowledge.text")}</th>
                <th aria-label={t("common.moreActions")} />
              </tr>
            </thead>
            <tbody>
              {shown.map((card) => (
                <tr key={card.id}>
                  <td>
                    <button type="button" className="kg-table-name" onClick={() => onEnter(card.id)}>
                      {card.title}
                    </button>
                    {card.aliases.length > 0 && (
                      <span className="muted">{card.aliases.join("、")}</span>
                    )}
                  </td>
                  <td>{(parents.get(card.id) || []).map((c) => c.title).join("、")}</td>
                  <td>
                    {new Set(card.branches.filter((b) => b.kind === "child").flatMap((b) => b.card_ids)).size}
                  </td>
                  <td>{t(card.has_body ? "knowledge.hasText" : "knowledge.noText")}</td>
                  <td>
                    <CardMenu
                      className="kg-table-menu"
                      label={t("knowledge.manage", { title: card.title })}
                      items={menuFor(card)}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
};
