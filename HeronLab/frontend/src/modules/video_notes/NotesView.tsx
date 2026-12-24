import React, { useRef, useState } from "react";
import type { VideoDoubt, VideoNotes, VideoNotesBlock } from "../../api";
import { MarkedText } from "../../components/framework/MarkedText";
import { TextDoubtList, type DoubtDecision } from "../../components/framework/TextDoubtList";
import { MarkdownBody } from "../../components/MarkdownReader";
import { useI18n } from "../../i18n";
import { formatTime, localize, timedUrl } from "./messages";

const summaryMarkdown = ({ thesis, points, quotes }: NonNullable<VideoNotes["summary"]>) =>
  [
    thesis,
    points.map((p, i) => `${i + 1}. **${p.title}**：${p.text}`).join("\n"),
    ...quotes.map((q) => `> ${q.text}`),
  ].join("\n\n");

export const TimeLink: React.FC<{ url: string; seconds: number }> = ({ url, seconds }) => {
  const { t } = useI18n();
  const label = formatTime(seconds);
  if (!url) return <span className="vn-time">{label}</span>;
  return (
    <a
      className="vn-time"
      href={timedUrl(url, seconds)}
      target="_blank"
      rel="noreferrer"
      title={t("video.openAt", { time: label })}
    >
      {label}
    </a>
  );
};

export interface NotesViewProps {
  notes: VideoNotes;
  url: string;
  busy: boolean;
  onDecide: (doubt: VideoDoubt, decision: DoubtDecision, custom?: string) => void;
  onDecideMany: (doubts: VideoDoubt[], decision: "accept" | "keep" | "") => void;
  onAcceptConfident: () => void;
}

/** The finished notes, next to everything a person should check in them. */
export const NotesView: React.FC<NotesViewProps> = ({
  notes,
  url,
  busy,
  onDecide,
  onDecideMany,
  onAcceptConfident,
}) => {
  const { t } = useI18n();
  const [focused, setFocused] = useState("");
  const rootRef = useRef<HTMLDivElement | null>(null);
  const isLecture = Boolean(notes.summary);

  /** Shows the other side of a pair: the list entry for a word, or the word for an entry. */
  const show = (id: string, selector: string) => {
    setFocused(id);
    const element = rootRef.current?.querySelector(selector);
    element?.closest("details")?.setAttribute("open", "");
    element?.scrollIntoView({ block: "center", behavior: "smooth" });
  };
  const showInText = (id: string) => show(id, `[data-mark="${id}"]`);
  const showInList = (id: string) => show(id, `[data-doubt="${id}"]`);

  const paragraph = (block: VideoNotesBlock, withTime: boolean) => (
    <p key={block.id}>
      {withTime && <TimeLink url={url} seconds={block.start} />}
      <MarkedText
        text={block.text}
        marks={block.marks}
        doubts={notes.doubts}
        focused={focused}
        onPick={showInList}
      />
    </p>
  );

  return (
    <div className="vn-split" ref={rootRef}>
      <article className="vn-article">
        {notes.summary && (
          <section>
            <h3>{t("video.notes.summary")}</h3>
            <MarkdownBody markdown={summaryMarkdown(notes.summary)} />
          </section>
        )}
        {notes.sections.map((section) => (
          <section key={section.id}>
            <h3>
              {section.title} <TimeLink url={url} seconds={section.start} />
            </h3>
            {isLecture ? (
              <MarkdownBody markdown={section.digest ?? ""} />
            ) : (
              section.blocks.map((block) => paragraph(block, false))
            )}
          </section>
        ))}
        {isLecture && (
          <details className="vn-full-text">
            <summary>{t("video.notes.fullText")}</summary>
            {notes.sections.flatMap((s) => s.blocks.map((block) => paragraph(block, true)))}
          </details>
        )}
      </article>

      <aside className="vn-review" aria-label={t("video.review.title")}>
        <TextDoubtList
          doubts={notes.doubts}
          busy={busy}
          focused={focused}
          onFocus={(doubt) => showInText(doubt.id)}
          onDecide={onDecide}
          onDecideMany={onDecideMany}
          onAcceptConfident={onAcceptConfident}
          confidentIsDone
          confidentHint={isLecture ? t("video.review.fullTextOnly") : undefined}
          renderSource={(doubt) =>
            (doubt.places.length ? doubt.places : [doubt]).map((place, i) => (
              <TimeLink key={i} url={url} seconds={place.start} />
            ))
          }
        />

        {notes.dropped.length > 0 && (
          <details>
            <summary>{t("video.review.dropped", { count: notes.dropped.length })}</summary>
            {notes.dropped.map((item, i) => (
              <div key={i} className="vn-review-item">
                <TimeLink url={url} seconds={item.start} /> {item.reason}
                {item.facts && <div className="vn-hint">{item.facts}</div>}
              </div>
            ))}
          </details>
        )}
        {notes.warnings.length > 0 && (
          <details>
            <summary>{t("video.review.warnings", { count: notes.warnings.length })}</summary>
            {notes.warnings.map((text, i) => (
              <div key={i} className="vn-review-item">
                {localize(text, t)}
              </div>
            ))}
          </details>
        )}
      </aside>
    </div>
  );
};
