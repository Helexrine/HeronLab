import React, { useMemo, useRef, useState } from "react";
import type { VideoNotes, VideoNotesBlock } from "../../api";
import { MarkdownBody } from "../../components/MarkdownReader";
import { useI18n } from "../../i18n";
import { formatTime, localize, timedUrl } from "./messages";

type Unclear = VideoNotes["unclear"][number];
type Correction = VideoNotes["corrections"][number];

interface Mark {
  id: string;
  from: number;
  to: number;
  kind: "unclear" | "applied" | "reverted";
  title: string;
}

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

/** Text of one paragraph with its unclear and corrected words marked. */
const MarkedText: React.FC<{
  block: VideoNotesBlock;
  marks: Mark[];
  focused: string;
  onPick: (id: string) => void;
}> = ({ block, marks, focused, onPick }) => {
  const chars = useMemo(() => Array.from(block.text), [block.text]);
  const parts: React.ReactNode[] = [];
  let done = 0;
  for (const mark of [...marks].sort((a, b) => a.from - b.from)) {
    if (mark.from < done) continue;
    parts.push(chars.slice(done, mark.from).join(""));
    parts.push(
      <mark
        key={`${mark.id}-${mark.from}`}
        data-mark={mark.id}
        className={`vn-mark vn-mark--${mark.kind}${focused === mark.id ? " is-focused" : ""}`}
        title={mark.title}
        onClick={() => onPick(mark.id)}
      >
        {chars.slice(mark.from, mark.to).join("")}
      </mark>
    );
    done = mark.to;
  }
  parts.push(chars.slice(done).join(""));
  return <>{parts}</>;
};

export interface NotesViewProps {
  notes: VideoNotes;
  url: string;
  busy: boolean;
  onSettle: (item: Unclear, replacement: string | null) => void;
  onToggleCorrection: (item: Correction) => void;
}

/** The finished notes, next to everything a person should check in them. */
export const NotesView: React.FC<NotesViewProps> = ({
  notes,
  url,
  busy,
  onSettle,
  onToggleCorrection,
}) => {
  const { t } = useI18n();
  const [focused, setFocused] = useState("");
  const rootRef = useRef<HTMLDivElement | null>(null);
  const open = notes.unclear.filter((u) => u.status === "open");
  const isLecture = Boolean(notes.summary);

  const marks = useMemo(() => {
    const byBlock = new Map<string, Mark[]>();
    const add = (block: string, mark: Mark) =>
      byBlock.set(block, [...(byBlock.get(block) ?? []), mark]);
    const texts = new Map(
      notes.sections.flatMap((s) => s.blocks.map((b) => [b.id, b.text] as const))
    );
    for (const u of notes.unclear) {
      const text = texts.get(u.block) ?? "";
      const index = u.status === "open" ? text.indexOf(u.text) : -1;
      if (index < 0) continue;
      const from = Array.from(text.slice(0, index)).length;
      add(u.block, {
        id: u.id,
        from,
        to: from + Array.from(u.text).length,
        kind: "unclear",
        title: u.guess ? t("video.review.guess", { guess: u.guess }) : t("video.review.unclear"),
      });
    }
    for (const c of notes.corrections) {
      const applied = c.status === "applied";
      const length = Array.from(applied ? c.to : c.from).length;
      for (const place of c.places) {
        add(place.block, {
          id: c.id,
          from: place.at,
          to: place.at + length,
          kind: c.status,
          title: applied
            ? t("video.review.was", { text: c.from })
            : t("video.review.proposed", { text: c.to }),
        });
      }
    }
    return byBlock;
  }, [notes, t]);

  /** Shows the other side of a pair: the list entry for a word, or the word for an entry. */
  const show = (id: string, selector: string) => {
    setFocused(id);
    const element = rootRef.current?.querySelector(selector);
    element?.closest("details")?.setAttribute("open", "");
    element?.scrollIntoView({ block: "center", behavior: "smooth" });
  };
  const showInText = (id: string) => show(id, `[data-mark="${id}"]`);
  const showInList = (id: string) => show(id, `[data-review="${id}"]`);

  const paragraph = (block: VideoNotesBlock, withTime: boolean) => (
    <p key={block.id}>
      {withTime && <TimeLink url={url} seconds={block.start} />}
      <MarkedText
        block={block}
        marks={marks.get(block.id) ?? []}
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
        <h4>{t("video.review.unclearCount", { count: open.length })}</h4>
        {open.length === 0 && <p className="vn-hint">{t("video.review.noUnclear")}</p>}
        {open.map((item) => (
          <UnclearItem
            key={item.id}
            item={item}
            url={url}
            busy={busy}
            focused={focused === item.id}
            onShow={() => showInText(item.id)}
            onSettle={(replacement) => onSettle(item, replacement)}
          />
        ))}

        <h4>{t("video.review.correctionCount", { count: notes.corrections.length })}</h4>
        {notes.corrections.length === 0 && (
          <p className="vn-hint">{t("video.review.noCorrections")}</p>
        )}
        {isLecture && notes.corrections.length > 0 && (
          <p className="vn-hint">{t("video.review.fullTextOnly")}</p>
        )}
        {notes.corrections.map((item) => {
          const applied = item.status === "applied";
          return (
            <div
              key={item.id}
              data-review={item.id}
              className={`vn-review-item${focused === item.id ? " is-focused" : ""}`}
            >
              <div className="vn-review-row">
                <button type="button" className="vn-word" onClick={() => showInText(item.id)}>
                  <span className={applied ? "vn-old" : "vn-new"}>{item.from}</span>
                  {" → "}
                  <span className={applied ? "vn-new" : "vn-old"}>{item.to}</span>
                </button>
                <button
                  type="button"
                  className="vn-small-btn"
                  disabled={busy}
                  onClick={() => onToggleCorrection(item)}
                >
                  {t(applied ? "video.review.revert" : "video.review.apply")}
                </button>
              </div>
              <div className="vn-places">
                {item.places.map((place, i) => (
                  <TimeLink key={i} url={url} seconds={place.start} />
                ))}
              </div>
            </div>
          );
        })}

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

const UnclearItem: React.FC<{
  item: Unclear;
  url: string;
  busy: boolean;
  focused: boolean;
  onShow: () => void;
  onSettle: (replacement: string | null) => void;
}> = ({ item, url, busy, focused, onShow, onSettle }) => {
  const { t } = useI18n();
  const [value, setValue] = useState(item.guess);
  return (
    <form
      data-review={item.id}
      className={`vn-review-item${focused ? " is-focused" : ""}`}
      onSubmit={(e) => {
        e.preventDefault();
        onSettle(value);
      }}
    >
      <div className="vn-review-row">
        <button type="button" className="vn-word" onClick={onShow}>
          {item.text}
        </button>
        <TimeLink url={url} seconds={item.start} />
      </div>
      {item.reason && <div className="vn-hint">{item.reason}</div>}
      <div className="vn-review-row">
        <input
          type="text"
          aria-label={t("video.review.replacement", { text: item.text })}
          placeholder={t("video.review.replacementHint")}
          value={value}
          onChange={(e) => setValue(e.target.value)}
        />
        <button type="submit" className="vn-small-btn" disabled={busy || !value.trim()}>
          {t("video.review.replace")}
        </button>
        <button
          type="button"
          className="vn-small-btn"
          disabled={busy}
          onClick={() => onSettle(null)}
        >
          {t("video.review.keep")}
        </button>
      </div>
    </form>
  );
};
