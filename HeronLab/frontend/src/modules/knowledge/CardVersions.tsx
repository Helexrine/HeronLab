import React, { useState } from "react";
import type { CardVersion } from "../../api";
import { MarkdownBody } from "../../components/MarkdownReader";
import { useI18n } from "../../i18n";

interface Props {
  versions: CardVersion[];
  busy: boolean;
  onRestore: (id: string) => void;
}

/** The texts a card had before; the one it has now is kept when another comes back. */
export const CardVersions: React.FC<Props> = ({ versions, busy, onRestore }) => {
  const { t } = useI18n();
  const [picked, setPicked] = useState("");
  const current = versions.find((v) => v.id === picked) ?? versions[0];
  if (!current) return <div className="kg-reader-body muted">{t("knowledge.versions.none")}</div>;
  return (
    <div className="kg-reader-body">
      <div className="kg-material-bar">
        <span className="kg-material-filters" role="tablist">
          {versions.map((v) => (
            <button
              key={v.id}
              type="button"
              role="tab"
              aria-selected={v === current}
              className={v === current ? "primary" : ""}
              onClick={() => setPicked(v.id)}
            >
              {new Date(v.created_at).toLocaleString()}
            </button>
          ))}
        </span>
        <button type="button" disabled={busy} title={t("knowledge.versions.hint")} onClick={() => onRestore(current.id)}>
          {t("knowledge.versions.restore")}
        </button>
      </div>
      <MarkdownBody markdown={current.body} />
    </div>
  );
};
