import React, { useState } from "react";
import type { AddedLink, KnowledgeCard, SuggestedLink } from "../../api";
import { picked, useDragPick } from "../../components/framework/useDragPick";
import { useI18n } from "../../i18n";
import { offerDisconnect, offerSuggestAgain } from "./knowledgeUndo";

const keyOf = (link: SuggestedLink) => `${link.from_id}|${link.to_id}`;

interface Props {
  links: SuggestedLink[];
  cards: Map<string, KnowledgeCard>;
  onConnect: (pairs: SuggestedLink[]) => Promise<AddedLink[]>;
  onDismiss: (pairs: SuggestedLink[]) => Promise<void>;
  onError: (message: string) => void;
}

/** Cards that name each other in their texts and are not connected; all ticked to begin with. */
export const LinkSuggestions: React.FC<Props> = ({ links, cards, onConnect, onDismiss, onError }) => {
  const { t } = useI18n();
  /** What the user took the tick off; a suggestion that appears later starts ticked. */
  const [unticked, setUnticked] = useState<Set<string>>(() => new Set());
  const [busy, setBusy] = useState(false);
  const dragPick = useDragPick((ids, checked) => setUnticked((before) => picked(before, ids, !checked)));

  const shown = links.filter((l) => cards.has(l.from_id) && cards.has(l.to_id));
  const chosen = shown.filter((l) => !unticked.has(keyOf(l)));
  if (!shown.length) return <div className="panel muted">{t("knowledge.links.none")}</div>;

  const act = async (action: () => Promise<void>) => {
    setBusy(true);
    try {
      await action();
    } catch (err) {
      onError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };
  const tick = (keys: string[], checked: boolean) => setUnticked((before) => picked(before, keys, !checked));
  const title = (id: string) => cards.get(id)!.title;

  return (
    <div className="panel kg-suggest">
      <div className="kg-suggest-bar">
        <span className="muted">{t("knowledge.links.note")}</span>
        <div>
          <button
            type="button"
            disabled={busy || !chosen.length}
            onClick={() =>
              void act(async () => {
                await onDismiss(chosen);
                offerSuggestAgain(t, chosen);
              })
            }
          >
            {t("knowledge.links.dismiss")}
          </button>
          <button
            type="button"
            className="primary"
            disabled={busy || !chosen.length}
            onClick={() => void act(async () => offerDisconnect(t, await onConnect(chosen)))}
          >
            {t("knowledge.links.connect", { count: chosen.length })}
          </button>
        </div>
      </div>
      <div ref={dragPick}>
        <table>
          <thead>
            <tr>
              <th>
                <input
                  type="checkbox"
                  data-tick="single"
                  aria-label={t("knowledge.links.selectAll")}
                  checked={chosen.length === shown.length}
                  ref={(box) => {
                    if (box) box.indeterminate = chosen.length > 0 && chosen.length < shown.length;
                  }}
                  onChange={(e) => tick(shown.map(keyOf), e.target.checked)}
                />
              </th>
              <th>{t("knowledge.links.pair")}</th>
              <th>{t("knowledge.links.why")}</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((link) => {
              const pair = `${title(link.from_id)} — ${title(link.to_id)}`;
              return (
                <tr key={keyOf(link)} data-pick-id={keyOf(link)}>
                  <td>
                    <input
                      type="checkbox"
                      data-tick="row"
                      aria-label={t("knowledge.links.selectPair", { pair })}
                      checked={!unticked.has(keyOf(link))}
                      onChange={(e) => tick([keyOf(link)], e.target.checked)}
                    />
                  </td>
                  <td>
                    <strong>{pair}</strong>
                  </td>
                  <td className="muted">
                    {link.mutual
                      ? t("knowledge.links.mutual")
                      : t("knowledge.links.times", { title: title(link.from_id), count: link.count })}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
};
