import React, { useEffect, useLayoutEffect, useRef, useState } from "react";
import { api, type MappingRun } from "../../../api";
import { useMappingText } from "../../../components/mappingText";
import { MarkdownBody } from "../../../components/MarkdownReader";
import { citationAt, PageImageModal, type PageRef } from "../../../components/PageImage";

interface Props {
  run: MappingRun;
  cid: string;
  busy: boolean;
  act: (action: () => Promise<MappingRun>) => Promise<void>;
  onWrite: (feedback: string) => void;
}

/** Outlines unsupported numbers where they stand in plain text. */
function mark(root: HTMLElement, values: string[]) {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const nodes: Text[] = [];
  while (walker.nextNode()) {
    const node = walker.currentNode as Text;
    if (!node.parentElement?.closest("a, .katex, mark")) nodes.push(node);
  }
  for (const node of nodes) {
    for (const value of values) {
      const at = node.data.indexOf(value);
      if (at < 0) continue;
      const range = document.createRange();
      range.setStart(node, at);
      range.setEnd(node, at + value.length);
      const box = document.createElement("mark");
      box.className = "map-bad";
      range.surroundContents(box);
      break;
    }
  }
}

/** Step 4: the draft beside the card's present text; the card changes only when asked to. */
export const DraftStep: React.FC<Props> = ({ run, cid, busy, act, onWrite }) => {
  const mt = useMappingText();
  const [editing, setEditing] = useState<string | null>(null);
  const [rewriting, setRewriting] = useState(false);
  const [feedback, setFeedback] = useState("");
  const [source, setSource] = useState<PageRef | null>(null);
  const draftRef = useRef<HTMLDivElement | null>(null);
  const card = run.cards.find((c) => c.cid === cid);
  const draft = card?.draft;

  useEffect(() => {
    setEditing(null);
    setRewriting(false);
    setFeedback("");
  }, [cid]);
  useLayoutEffect(() => {
    if (draftRef.current && draft) mark(draftRef.current, draft.unsupported);
  });

  if (!card) return null;
  const approved = Object.values(run.assignments).some((h) => h.approved && h.cids.includes(cid));
  const decide = (mode: "replace" | "append" | "keep") => void act(() => api.decideRunDraft(run.id, cid, mode));

  if (!draft) {
    return (
      <div className="panel">
        <h3>{card.title}</h3>
        {!approved && <p className="muted">{mt("noApproved")}</p>}
        <button type="button" className="primary" disabled={!approved || busy} onClick={() => onWrite("")}>
          {mt("writeText")}
        </button>
      </div>
    );
  }

  return (
    <div className="panel" onClickCapture={(e) => setSource((old) => citationAt(e) ?? old)}>
      <div className="map-spread">
        <h3>{card.title}</h3>
        <div className="map-row">
          {draft.unsupported.length > 0 && (
            <span className="badge failed">{mt("unsupportedCount", { count: draft.unsupported.length })}</span>
          )}
          {draft.unused.length > 0 && (
            <span className="badge running">{mt("unusedCount", { count: draft.unused.length })}</span>
          )}
          <button type="button" disabled={busy} onClick={() => setRewriting((v) => !v)}>
            {mt("rewrite")}
          </button>
        </div>
      </div>
      {rewriting && (
        <div className="map-row">
          <input
            type="text"
            autoFocus
            style={{ flex: 1 }}
            placeholder={mt("rewriteHint")}
            value={feedback}
            onChange={(e) => setFeedback(e.target.value)}
          />
          <button
            type="button"
            disabled={busy}
            onClick={() => {
              setRewriting(false);
              onWrite(feedback);
            }}
          >
            {mt("apply")}
          </button>
        </div>
      )}
      <div className="map-cols">
        <div className="map-box">
          <div className="muted">{mt("currentText")}</div>
          {card.body.trim() ? <MarkdownBody markdown={card.body} /> : <p className="muted">{mt("emptyText")}</p>}
        </div>
        <div className="map-box">
          <div className="map-spread">
            <span className="muted">
              {mt("draft")} · {mt("draftHint")}
            </span>
            {editing === null ? (
              <button type="button" disabled={Boolean(draft.written)} onClick={() => setEditing(draft.md)}>
                {mt("editDraft")}
              </button>
            ) : (
              <button
                type="button"
                onClick={() => {
                  const text = editing;
                  setEditing(null);
                  void act(() => api.editRunDraft(run.id, cid, text));
                }}
              >
                {mt("doneEditing")}
              </button>
            )}
          </div>
          {editing === null ? (
            // A new node for every text, so that the outlines never linger in an updated one.
            <div ref={draftRef} key={draft.rendered}>
              <MarkdownBody markdown={draft.rendered} />
            </div>
          ) : (
            <textarea rows={18} autoFocus value={editing} onChange={(e) => setEditing(e.target.value)} />
          )}
        </div>
      </div>
      {(draft.unsupported.length > 0 || draft.unused.length > 0) && (
        <div className="map-box">
          <strong>{mt("attention")}</strong>
          {draft.unsupported.map((value) => (
            <div key={value}>{mt("unsupportedHint", { value })}</div>
          ))}
          {draft.unused.length > 0 && (
            <div className="muted">
              {mt("unused")}
              {draft.unused.map((i) => `#${i.n} ${i.text} (${i.short} ${i.page})`).join("；")}
            </div>
          )}
        </div>
      )}
      <div className="map-spread">
        <span className="muted">
          {draft.written ? mt(`written_${draft.written}`) : mt("beforeWrite")}
        </span>
        {!draft.written && editing === null && (
          <div className="map-row">
            {card.body.trim() ? (
              <>
                <button type="button" onClick={() => decide("keep")}>
                  {mt("keepCurrent")}
                </button>
                <button type="button" onClick={() => decide("append")}>
                  {mt("appendText")}
                </button>
                <button type="button" className="primary" onClick={() => decide("replace")}>
                  {mt("replaceText")}
                </button>
              </>
            ) : (
              <button type="button" className="primary" onClick={() => decide("replace")}>
                {mt("writeCard")}
              </button>
            )}
          </div>
        )}
      </div>
      <PageImageModal source={source} onClose={() => setSource(null)} />
    </div>
  );
};
