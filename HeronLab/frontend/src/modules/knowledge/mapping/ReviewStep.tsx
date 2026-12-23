import React, { useEffect, useState } from "react";
import { api, type Duplicate, type MappingRun, type RunItem } from "../../../api";
import { useMappingText } from "../../../components/mappingText";
import { MarkdownBody } from "../../../components/MarkdownReader";
import { ModalDialog } from "../../../components/ModalDialog";
import { PageImageModal, type PageRef } from "../../../components/PageImage";

interface Props {
  run: MappingRun;
  cid: string;
  act: (action: () => Promise<MappingRun>) => Promise<void>;
  onNext: () => void;
}

type Dialog = { type: "move"; numbers: number[]; cids: string[] } | { type: "new"; numbers: number[] };

const toggled = <T,>(set: Set<T>, value: T) => {
  const next = new Set(set);
  if (!next.delete(value)) next.add(value);
  return next;
};

/** Step 3: nothing gets a home, or counts as repeated, before it is approved here. */
export const ReviewStep: React.FC<Props> = ({ run, cid, act, onNext }) => {
  const mt = useMappingText();
  const [tab, setTab] = useState<"homes" | "dups">("homes");
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [pickedDups, setPickedDups] = useState<Set<string>>(new Set());
  const [dialog, setDialog] = useState<Dialog | null>(null);
  const [title, setTitle] = useState("");
  const [source, setSource] = useState<PageRef | null>(null);

  const card = run.cards.find((c) => c.cid === cid);
  const titles = Object.fromEntries(run.cards.map((c) => [c.cid, c.title]));
  const byNumber = new Map(run.items.map((i) => [i.n, i]));
  const home = (n: number) => run.assignments[String(n)];
  const mine = run.items.filter((i) => home(i.n)?.cids.includes(cid));
  const dups = run.duplicates.filter((d) => d.ns.some((n) => home(n)?.cids.includes(cid)));
  const loose = run.items.filter((i) => home(i.n) && !home(i.n).cids.length);

  // What the model was sure about starts out selected.
  useEffect(() => {
    setPicked(new Set(mine.filter((i) => home(i.n).confident && !home(i.n).approved).map((i) => i.n)));
    setPickedDups(new Set(dups.filter((d) => d.confident && !d.status).map((d) => d.id)));
  }, [cid, run.id, run.assigned]);

  const openPages = (item: RunItem) => (
    <button type="button" className="badge" onClick={() => setSource({ workspaceId: item.workspace_id, page: item.page })}>
      {item.short} {item.page}
    </button>
  );
  const selected = mine.filter((i) => picked.has(i.n)).map((i) => i.n);
  const selectedDups = dups.filter((d) => pickedDups.has(d.id)).map((d) => d.id);
  const homes = (body: Parameters<typeof api.changeRunHomes>[1]) => act(() => api.changeRunHomes(run.id, body));
  const duplicates = (ids: string[], action: "approve" | "reject" | "same" | "differs") =>
    void act(() => api.changeRunDuplicates(run.id, ids, action));

  const duplicateBox = (d: Duplicate) => (
    <div key={d.id} className="map-box">
      <div className="map-spread">
        <label className="map-row">
          <input
            type="checkbox"
            checked={pickedDups.has(d.id)}
            disabled={Boolean(d.status)}
            onChange={() => setPickedDups((s) => toggled(s, d.id))}
          />
          <span className={`badge ${d.type === "same" ? "done" : "running"}`}>{mt(d.type)}</span>
          <span className="muted">{d.note || mt(d.type === "same" ? "sameHint" : "differsHint")}</span>
          {d.status && <span className="badge">{mt(d.status === "approved" ? "approved" : "rejected")}</span>}
        </label>
        <div className="map-row">
          <button type="button" onClick={() => duplicates([d.id], "reject")}>
            {mt("notDup")}
          </button>
          <button type="button" onClick={() => duplicates([d.id], d.type === "same" ? "differs" : "same")}>
            {mt(d.type === "same" ? "makeDiffers" : "makeSame")}
          </button>
        </div>
      </div>
      <div className="map-cols">
        {d.ns.map((n) => {
          const item = byNumber.get(n);
          return item ? (
            <div key={n} className="map-box">
              <div className="map-row">
                <strong>{item.book}</strong>
                {openPages(item)}
                {item.flagged && <span className="badge running">{mt("flagged")}</span>}
              </div>
              <MarkdownBody className="md-inline" markdown={item.text} />
            </div>
          ) : null;
        })}
      </div>
    </div>
  );

  return (
    <>
      <div className="panel">
        <div className="map-row">
          <button type="button" className={tab === "homes" ? "primary" : ""} onClick={() => setTab("homes")}>
            {mt("homes", { count: mine.length })}
          </button>
          <button type="button" className={tab === "dups" ? "primary" : ""} onClick={() => setTab("dups")}>
            {mt("dups", { count: dups.length })}
          </button>
        </div>

        {tab === "homes" ? (
          <>
            <div className="map-spread">
              <label className="map-row">
                <input
                  type="checkbox"
                  checked={mine.length > 0 && selected.length === mine.length}
                  onChange={() =>
                    setPicked(selected.length === mine.length ? new Set() : new Set(mine.map((i) => i.n)))
                  }
                />
                <strong>{mt("selectAll")}</strong>
                <span className="muted">
                  {mt("homesHint", { title: card?.title ?? "", selected: selected.length, count: mine.length })}
                </span>
              </label>
              <div className="map-row">
                <button
                  type="button"
                  disabled={!selected.length}
                  onClick={() => void homes({ action: "remove", numbers: selected, cid })}
                >
                  {mt("moveOut")}
                </button>
                <button
                  type="button"
                  className="primary"
                  disabled={!selected.length}
                  onClick={() => void homes({ action: "approve", numbers: selected }).then(() => setPicked(new Set()))}
                >
                  {mt("approve", { count: selected.length })}
                </button>
              </div>
            </div>
            <table>
              <thead>
                <tr>
                  <th style={{ width: 36 }} />
                  <th style={{ width: 70 }}>{mt("type")}</th>
                  <th>{mt("item")}</th>
                  <th style={{ width: 80 }}>{mt("source")}</th>
                  <th>{mt("alsoIn")}</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {mine.map((item) => (
                  <tr key={item.n}>
                    <td>
                      <input
                        type="checkbox"
                        aria-label={item.text}
                        checked={picked.has(item.n)}
                        onChange={() => setPicked((s) => toggled(s, item.n))}
                      />
                    </td>
                    <td>
                      <span className="badge">{mt(`kind_${item.kind}` as "kind_fact")}</span>
                    </td>
                    <td>
                      <MarkdownBody className="md-inline" markdown={item.text} />
                      <div className="map-row">
                        {home(item.n).approved && <span className="badge done">{mt("approved")}</span>}
                        {item.flagged && <span className="badge running">{mt("flagged")}</span>}
                      </div>
                    </td>
                    <td>{openPages(item)}</td>
                    <td className="muted">
                      {home(item.n)
                        .cids.filter((c) => c !== cid)
                        .map((c) => titles[c])
                        .join(", ")}
                    </td>
                    <td>
                      <button
                        type="button"
                        onClick={() => setDialog({ type: "move", numbers: [item.n], cids: home(item.n).cids })}
                      >
                        {mt("changeHome")}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        ) : (
          <>
            <div className="map-spread">
              <label className="map-row">
                <input
                  type="checkbox"
                  checked={dups.length > 0 && selectedDups.length === dups.length}
                  onChange={() =>
                    setPickedDups(selectedDups.length === dups.length ? new Set() : new Set(dups.map((d) => d.id)))
                  }
                />
                <strong>{mt("selectAll")}</strong>
                <span className="muted">{mt("dupHint", { count: dups.length, selected: selectedDups.length })}</span>
              </label>
              <button
                type="button"
                className="primary"
                disabled={!selectedDups.length}
                onClick={() => {
                  duplicates(selectedDups, "approve");
                  setPickedDups(new Set());
                }}
              >
                {mt("approve", { count: selectedDups.length })}
              </button>
            </div>
            {dups.length ? dups.map(duplicateBox) : <div className="muted">{mt("noDups")}</div>}
          </>
        )}
      </div>

      {loose.length > 0 && (
        <div className="panel">
          <h3>{mt("unassigned", { count: loose.length })}</h3>
          <table>
            <tbody>
              {loose.map((item) => (
                <tr key={item.n}>
                  <td>
                    <MarkdownBody className="md-inline" markdown={item.text} />
                  </td>
                  <td style={{ width: 80 }}>{openPages(item)}</td>
                  <td className="muted">{home(item.n).dropped ? mt("dropped") : home(item.n).reason}</td>
                  <td>
                    <div className="map-row">
                      {home(item.n).dropped ? (
                        <button type="button" onClick={() => void homes({ action: "restore", numbers: [item.n] })}>
                          {mt("restore")}
                        </button>
                      ) : (
                        <>
                          <button type="button" onClick={() => setDialog({ type: "move", numbers: [item.n], cids: [] })}>
                            {mt("moveTo")}
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setTitle("");
                              setDialog({ type: "new", numbers: [item.n] });
                            }}
                          >
                            {mt("newCard")}
                          </button>
                          <button type="button" onClick={() => void homes({ action: "drop", numbers: [item.n] })}>
                            {mt("drop")}
                          </button>
                        </>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="map-row" style={{ justifyContent: "flex-end" }}>
        <button type="button" className="primary" onClick={onNext}>
          {mt("next")}
        </button>
      </div>

      {dialog && (
        <ModalDialog
          open
          className="modal-dialog--narrow"
          title={mt(dialog.type === "move" ? "changeHome" : "newCard")}
          onClose={() => setDialog(null)}
          footer={
            <button
              type="button"
              className="primary"
              disabled={dialog.type === "move" ? !dialog.cids.length : !title.trim()}
              onClick={() => {
                setDialog(null);
                if (dialog.type === "move") {
                  void homes({ action: "set", numbers: dialog.numbers, cids: dialog.cids });
                } else {
                  void act(() => api.addRunCard(run.id, title, dialog.numbers));
                }
              }}
            >
              {mt("apply")}
            </button>
          }
        >
          {dialog.type === "move" ? (
            run.cards
              .filter((c) => c.include && c.card_id)
              .map((c) => (
                <label key={c.cid} className="map-row">
                  <input
                    type="checkbox"
                    checked={dialog.cids.includes(c.cid)}
                    onChange={() =>
                      setDialog({
                        ...dialog,
                        cids: dialog.cids.includes(c.cid)
                          ? dialog.cids.filter((x) => x !== c.cid)
                          : [...dialog.cids, c.cid],
                      })
                    }
                  />
                  {c.title}
                </label>
              ))
          ) : (
            <input type="text" autoFocus placeholder={mt("newTitle")} value={title} onChange={(e) => setTitle(e.target.value)} />
          )}
        </ModalDialog>
      )}
      <PageImageModal source={source} onClose={() => setSource(null)} />
    </>
  );
};
