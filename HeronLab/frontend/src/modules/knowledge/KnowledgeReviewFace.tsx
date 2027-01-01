import React, { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { knowledgeApi } from "./api";
import { MarkdownBody } from "../../components/MarkdownReader";
import { citationAt, PageImageModal, type PageRef } from "../../components/PageImage";
import { useI18n } from "../../i18n";
import type { ReviewFaceProps } from "../../moduleRegistry";
import "./knowledge.css";

/** A card recalled whole: its name first, then its text to compare with. */
export const KnowledgeReviewFace: React.FC<ReviewFaceProps> = ({ itemId, revealed }) => {
  const { lang, t } = useI18n();
  const [card, setCard] = useState<{ title: string; aliases: string[]; body: string } | null>(null);
  const [error, setError] = useState("");
  const [source, setSource] = useState<PageRef | null>(null);

  useEffect(() => {
    let cancelled = false;
    knowledgeApi
      .getKnowledgeCard(itemId)
      .then((res) => {
        if (!cancelled) setCard(res);
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(err instanceof Error ? err.message : String(err));
      });
    return () => {
      cancelled = true;
    };
  }, [itemId]);

  if (error) return <div className="status-inline status-inline--error">{error}</div>;
  if (!card) return <div className="muted">{t("common.loading")}</div>;

  return (
    <div
      className={`kg-review${revealed ? " is-revealed" : ""}`}
      onClickCapture={(e) => {
        const cited = citationAt(e);
        if (cited) setSource(cited);
      }}
    >
      <h2 className="kg-review-title">{card.title}</h2>
      {card.aliases.length > 0 && (
        <div className="muted">{card.aliases.join(lang === "zh" ? "、" : ", ")}</div>
      )}
      {revealed && <MarkdownBody className="kg-review-body" markdown={card.body} />}
      {source &&
        createPortal(<PageImageModal source={source} onClose={() => setSource(null)} />, document.body)}
    </div>
  );
};
