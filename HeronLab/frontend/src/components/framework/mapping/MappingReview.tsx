import React, { useEffect, useLayoutEffect, useRef, useState } from "react";
import { picked as ticked, useDragPick } from "../useDragPick";
import type { Duplicate, DuplicateAction, ItemHome, RunItem } from "../../../api";
import { useMappingText } from "../../mappingText";
import { MarkdownBody } from "../../MarkdownReader";
import { ModalDialog } from "../../ModalDialog";
import { PageImageModal, type PageRef } from "../../PageImage";
import { ItemTextCheck } from "./ItemTextCheck";
import { ATTENTION_ID, AttentionView } from "./AttentionView";
import "../../mapping.css";

export { ATTENTION_ID };

/** What an item can belong to. */
export interface ReviewTarget {
  id: string;
  title: string;
  /** The target above it; empty for none. */
  parent: string;
  /** A heading in the list to move to. */
  group?: string;
}

export interface HomeChange {
  action: "approve" | "remove" | "set" | "drop" | "restore" | "reopen";
  numbers: number[];
  cids?: string[];
  cid?: string;
}

interface Props {
  /** Changes when other material is reviewed. */
  reviewId: string;
  items: RunItem[];
  /** Each after its parent. */
  targets: ReviewTarget[];
  /** The target whose items are shown, or ATTENTION_ID for the single-page view. */
  targetId: string;
  /** What a target is called, such as "card". */
  targetWord: string;
  /** Button label for moving an item to another target. */
  changeTargetLabel?: string;
  homes: Record<string, ItemHome>;
  /** Resolves to how many items could not be approved because their text is unchecked. */
  onHomes: (change: HomeChange) => Promise<number>;
  /** Without them there is no page for repeated items. */
  duplicates?: Duplicate[];
  /** Items the targets had before, which duplicates may name. */
  otherItems?: RunItem[];
  onDuplicates?: (ids: string[], action: DuplicateAction) => Promise<void>;
  /** When true, uncertain duplicates are expanded and counted as pending. */
  reviewUnsureDuplicates?: boolean;
  /** How much of what waits is certain, in the whole review, and how to confirm that. */
  byRule: number;
  onConfirmByRule: () => Promise<void>;
  /** Without it no new target can be made. */
  onNewTarget?: (title: string, numbers: number[]) => Promise<void>;
  /** The text of an item was checked: read the items again. */
  onTextChanged: () => Promise<void>;
  /** Shown below, such as the way to the next step. */
  children?: React.ReactNode;
}

type Dialog = { type: "move"; numbers: number[]; cids: string[] } | { type: "new"; numbers: number[] };

const toggled = <T,>(set: Set<T>, value: T) => {
  const next = new Set(set);
  if (!next.delete(value)) next.add(value);
  return next;
};

/** Nothing gets a home, or counts as repeated, before it is approved here. */
export const MappingReview: React.FC<Props> = ({
  reviewId,
  items,
  targets,
  targetId: cid,
  targetWord,
  changeTargetLabel,
  homes: assignments,
  onHomes,
  duplicates: groups = [],
  otherItems = [],
  onDuplicates,
  reviewUnsureDuplicates = false,
  byRule,
  onConfirmByRule,
  onNewTarget,
  onTextChanged,
  children,
}) => {
  const mt = useMappingText();
  const [tab, setTab] = useState<"homes" | "dups">("homes");
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [pickedDups, setPickedDups] = useState<Set<string>>(new Set());
  const [dialog, setDialog] = useState<Dialog | null>(null);
  const [title, setTitle] = useState("");
  const [checking, setChecking] = useState(0);
  const [skipped, setSkipped] = useState(0);
  const [source, setSource] = useState<PageRef | null>(null);
  const [query, setQuery] = useState("");
  const [showRejected, setShowRejected] = useState(false);
  const [onlyAuto, setOnlyAuto] = useState(false);

  const titles = Object.fromEntries(targets.map((t) => [t.id, t.title]));
  const byNumber = new Map([...items, ...otherItems].map((i) => [i.n, i]));
  const home = (n: number) => assignments[String(n)];
  const autoHere = (n: number) => home(n).auto_cids?.includes(cid) ?? Boolean(home(n).auto);
  const all = items.filter((i) => home(i.n)?.cids.includes(cid));
  const allDups = groups.filter((d) => d.ns.some((n) => home(n)?.cids.includes(cid)));
  const autoCount = (tab === "homes" ? all.filter((i) => autoHere(i.n)) : allDups.filter((d) => d.auto)).length;
  // Once the last one is taken back, everything is shown again.
  const filtered = onlyAuto && autoCount > 0;
  const mine = filtered && tab === "homes" ? all.filter((i) => autoHere(i.n)) : all;
  const dups = filtered && tab === "dups" ? allDups.filter((d) => d.auto) : allDups;
  const loose = items.filter((i) => home(i.n) && !home(i.n).cids.length);

  // Where every target has its own state, these are about the one shown.
  const perTarget = (n: number) => Boolean(home(n)?.approved_cids);
  const approvedHere = (n: number) => home(n).approved_cids?.includes(cid) ?? home(n).approved;
  const sureHere = (n: number) => home(n).confident_cids?.includes(cid) ?? home(n).confident;
  const rejected = items.filter((i) => home(i.n)?.rejected_cids?.includes(cid));

  const ready = (i: RunItem) => sureHere(i.n) && !approvedHere(i.n) && !i.blocked && !i.gone;
  // What the model was sure about starts out selected, unless its text is unchecked.
  useEffect(() => {
    setPicked(new Set(mine.filter(ready).map((i) => i.n)));
    setPickedDups(new Set(dups.filter((d) => d.confident && !d.status).map((d) => d.id)));
    setChecking(0);
    setSkipped(0);
    setShowRejected(false);
    setOnlyAuto(false);
  }, [cid, reviewId]);
  // Checking a text can settle other items too: they are selected, or no longer, together
  // with the new text.
  const blocked = items.filter((i) => i.blocked).map((i) => i.n);
  const wasBlocked = useRef(blocked);
  useLayoutEffect(() => {
    const before = wasBlocked.current;
    wasBlocked.current = blocked;
    setPicked((old) => {
      const next = new Set([...old].filter((n) => before.includes(n) || !blocked.includes(n)));
      mine.filter((i) => before.includes(i.n) && ready(i)).forEach((i) => next.add(i.n));
      return next;
    });
    setSkipped(0);
  }, [blocked.join()]);

  const openPages = (item: RunItem) =>
    item.page > 0 ? (
      <button type="button" className="badge" onClick={() => setSource({ workspaceId: item.workspace_id, page: item.page })}>
        {item.short} {item.page}
      </button>
    ) : (
      <span className="badge">{item.short}</span>
    );
  /** Opens the doubts about an item's text; an unsure one has to be settled first. */
  const textCheck = (item: RunItem) =>
    item.doubts.length > 0 && (
      <button
        type="button"
        className={`badge ${item.blocked ? "running" : ""}`}
        aria-expanded={checking === item.n}
        onClick={() => setChecking((n) => (n === item.n ? 0 : item.n))}
      >
        {mt(checking === item.n ? "closeCheck" : item.blocked ? "checkFirst" : "seeChanges")}
      </button>
    );
  const checkRow = (item: RunItem, columns: number) =>
    checking === item.n && (
      <tr>
        <td colSpan={columns}>
          <ItemTextCheck item={item} onChanged={onTextChanged} />
        </td>
      </tr>
    );
  const selected = mine.filter((i) => picked.has(i.n)).map((i) => i.n);
  const selectedDups = dups.filter((d) => pickedDups.has(d.id)).map((d) => d.id);
  const selectedGroups = dups.filter((d) => pickedDups.has(d.id));
  const approvable = mine.filter(
    (i) => picked.has(i.n) && !i.blocked && !i.gone && !(perTarget(i.n) && approvedHere(i.n) && !autoHere(i.n))
  );
  const reopenable = mine.filter((i) => picked.has(i.n) && approvedHere(i.n)).map((i) => i.n);
  const homes = async (change: HomeChange) => setSkipped(await onHomes(change));
  const duplicates = (ids: string[], action: DuplicateAction) =>
    void onDuplicates?.(ids, action);

  const autoFilter = autoCount > 0 && (
    <label className="map-row">
      <input
        type="checkbox"
        data-tick="single"
        checked={filtered}
        onChange={() => {
          setOnlyAuto(!filtered);
          setPicked(new Set());
          setPickedDups(new Set());
        }}
      />
      {mt("onlyAuto", { count: autoCount })}
    </label>
  );

  const pickHomes = useDragPick((ids, on) => setPicked((old) => ticked(old, ids.map(Number), on)));
  const pickDups = useDragPick((ids, on) => setPickedDups((old) => ticked(old, ids, on)));
  const pickTargets = useDragPick((ids, on) =>
    setDialog((old) => old?.type === "move" ? { ...old, cids: [...ticked(new Set(old.cids), ids, on)] } : old)
  );

  const duplicateBox = (d: Duplicate) => (
    <div key={d.id} className="map-box" data-pick-id={d.id}>
      <div className="map-spread">
        <label className="map-row">
          <input
            type="checkbox"
            data-tick="row"
            checked={pickedDups.has(d.id)}
            disabled={Boolean(d.status) && !d.auto}
            onChange={() => setPickedDups((s) => toggled(s, d.id))}
          />
          <span className={`badge ${d.type === "same" ? "done" : "running"}`}>{mt(d.type)}</span>
          <span className="muted">{d.note || mt(d.type === "same" ? "sameHint" : "differsHint")}</span>
          {d.status && (
            <span className="badge">{mt(d.auto ? "auto" : d.status === "approved" ? "approved" : "rejected")}</span>
          )}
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
                {otherItems.includes(item) && <span className="badge">{mt("hadBefore")}</span>}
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
      {cid === ATTENTION_ID ? (
        <AttentionView
          items={items}
          targets={targets}
          targetWord={targetWord}
          changeTargetLabel={changeTargetLabel || mt("changeHome")}
          homes={assignments}
          duplicates={groups}
          otherItems={otherItems}
          reviewUnsureDuplicates={reviewUnsureDuplicates}
          byRule={byRule}
          skipped={skipped}
          onHomes={homes}
          onDuplicates={onDuplicates ? duplicates : undefined}
          onConfirmByRule={onConfirmByRule}
          onOpenMove={(numbers, cids) => setDialog({ type: "move", numbers, cids })}
          onOpenNew={
            onNewTarget
              ? (numbers) => {
                  setTitle("");
                  setDialog({ type: "new", numbers });
                }
              : undefined
          }
          onOpenPage={setSource}
          onTextChanged={onTextChanged}
        />
      ) : (
      <>
      <div className="panel">
        {byRule > 0 && (
          <div className="map-spread map-box">
            <span>{mt("byRuleHint", { count: byRule })}</span>
            <button type="button" onClick={() => void onConfirmByRule().then(() => setPicked(new Set()))}>
              {mt("byRule", { count: byRule })}
            </button>
          </div>
        )}
        <div className="map-row">
          <button type="button" className={tab === "homes" ? "primary" : ""} onClick={() => setTab("homes")}>
            {mt("homes", { count: all.length })}
          </button>
          {onDuplicates && (
            <button type="button" className={tab === "dups" ? "primary" : ""} onClick={() => setTab("dups")}>
              {mt("dups", { count: allDups.length })}
            </button>
          )}
          {autoFilter}
        </div>

        {tab === "homes" ? (
          <>
            <div className="map-spread">
              <label className="map-row">
                <input
                  type="checkbox"
                  data-tick="single"
                  checked={mine.length > 0 && selected.length === mine.length}
                  onChange={() =>
                    setPicked(selected.length === mine.length ? new Set() : new Set(mine.map((i) => i.n)))
                  }
                />
                <strong>{mt("selectAll")}</strong>
                <span className="muted">
                  {mt("homesHint", { title: titles[cid] ?? "", selected: selected.length, count: mine.length })}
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
                {(filtered || reopenable.length > 0) && (
                  <button
                    type="button"
                    disabled={!reopenable.length}
                    onClick={() =>
                      void homes({ action: "reopen", numbers: reopenable, cid }).then(() => setPicked(new Set()))
                    }
                  >
                    {mt("reopen", { count: reopenable.length })}
                  </button>
                )}
                <button
                  type="button"
                  className="primary"
                  disabled={!approvable.length}
                  onClick={() =>
                    void homes({
                      action: "approve",
                      numbers: mine.filter((i) => picked.has(i.n) && !i.gone).map((i) => i.n),
                      cid,
                    }).then(() => setPicked(new Set()))
                  }
                >
                  {mt(filtered ? "confirm" : "approve", { count: approvable.length })}
                </button>
              </div>
            </div>
            {skipped > 0 && <div className="status-inline">{mt("skipped", { count: skipped })}</div>}
            <div ref={pickHomes}>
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
                  <React.Fragment key={item.n}>
                    <tr data-pick-id={item.n} className={checking === item.n ? "is-selected" : ""}>
                      <td>
                        <input
                          type="checkbox"
                          data-tick="row"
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
                        {home(item.n).notes?.[cid] && <div className="muted">{home(item.n).notes?.[cid]}</div>}
                        <div className="map-row">
                          {approvedHere(item.n) && (
                            <span className="badge done">{mt(autoHere(item.n) ? "auto" : "approved")}</span>
                          )}
                          {home(item.n).stale_cids?.includes(cid) && (
                            <span className="badge running">{mt("outdated")}</span>
                          )}
                          {item.gone && <span className="badge running">{mt("gone")}</span>}
                          {textCheck(item)}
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
                        {!item.gone && (
                          <button
                            type="button"
                            onClick={() => setDialog({ type: "move", numbers: [item.n], cids: home(item.n).cids })}
                          >
                            {mt("changeHome")}
                          </button>
                        )}
                      </td>
                    </tr>
                    {checkRow(item, 6)}
                  </React.Fragment>
                ))}
              </tbody>
            </table>
            </div>
            {rejected.length > 0 && (
              <>
                <button type="button" aria-expanded={showRejected} onClick={() => setShowRejected((v) => !v)}>
                  {showRejected ? "▾" : "▸"} {mt("rejectedCount", { count: rejected.length })}
                </button>
                {showRejected &&
                  rejected.map((item) => (
                    <div key={item.n} className="map-spread map-box">
                      <MarkdownBody className="md-inline" markdown={item.text} />
                      <button type="button" onClick={() => void homes({ action: "restore", numbers: [item.n], cid })}>
                        {mt("restore")}
                      </button>
                    </div>
                  ))}
              </>
            )}
          </>
        ) : (
          <>
            <div className="map-spread">
              <label className="map-row">
                <input
                  type="checkbox"
                  data-tick="single"
                  checked={dups.length > 0 && selectedDups.length === dups.length}
                  onChange={() =>
                    setPickedDups(selectedDups.length === dups.length ? new Set() : new Set(dups.map((d) => d.id)))
                  }
                />
                <strong>{mt("selectAll")}</strong>
                <span className="muted">{mt("dupHint", { count: dups.length, selected: selectedDups.length })}</span>
              </label>
              <div className="map-row">
                {selectedGroups.some((d) => d.auto) && (
                  <button
                    type="button"
                    onClick={() => {
                      duplicates(selectedGroups.filter((d) => d.auto).map((d) => d.id), "reopen");
                      setPickedDups(new Set());
                    }}
                  >
                    {mt("reopen", { count: selectedGroups.filter((d) => d.auto).length })}
                  </button>
                )}
                <button
                  type="button"
                  className="primary"
                  disabled={!selectedDups.length}
                  onClick={() => {
                    duplicates(selectedDups, "approve");
                    setPickedDups(new Set());
                  }}
                >
                  {mt(filtered ? "confirm" : "approve", { count: selectedDups.length })}
                </button>
              </div>
            </div>
            <div ref={pickDups}>
              {dups.length ? dups.map(duplicateBox) : <div className="muted">{mt("noDups")}</div>}
            </div>
          </>
        )}
      </div>

      {loose.length > 0 && (
        <div className="panel">
          <h3>{mt("unassigned", { count: loose.length })}</h3>
          <table>
            <tbody>
              {loose.map((item) => (
                <React.Fragment key={item.n}>
                  <tr className={checking === item.n ? "is-selected" : ""}>
                    <td>
                      <MarkdownBody className="md-inline" markdown={item.text} />
                      {item.gone && <span className="badge running">{mt("gone")}</span>}
                      {textCheck(item)}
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
                            {!item.gone && (
                              <button type="button" onClick={() => setDialog({ type: "move", numbers: [item.n], cids: [] })}>
                                {mt("moveTo")}
                              </button>
                            )}
                            {onNewTarget && (
                              <button
                                type="button"
                                onClick={() => {
                                  setTitle("");
                                  setDialog({ type: "new", numbers: [item.n] });
                                }}
                              >
                                {mt("newTarget", { target: targetWord })}
                              </button>
                            )}
                            <button type="button" onClick={() => void homes({ action: "drop", numbers: [item.n] })}>
                              {mt("drop")}
                            </button>
                          </>
                        )}
                      </div>
                    </td>
                  </tr>
                  {checkRow(item, 4)}
                </React.Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}
      </>
      )}

      {children}

      {dialog && (
        <ModalDialog
          open
          className="modal-dialog--narrow"
          title={dialog.type === "move" ? mt("changeHome") : mt("newTarget", { target: targetWord })}
          onClose={() => {
            setDialog(null);
            setQuery("");
          }}
          footer={
            <button
              type="button"
              className="primary"
              disabled={dialog.type === "move" ? !dialog.cids.length : !title.trim()}
              onClick={() => {
                setDialog(null);
                setQuery("");
                if (dialog.type === "move") {
                  void homes({ action: "set", numbers: dialog.numbers, cids: dialog.cids });
                } else {
                  void onNewTarget?.(title, dialog.numbers);
                }
              }}
            >
              {mt("apply")}
            </button>
          }
        >
          {dialog.type === "move" ? (
            <>
              {targets.length > 12 && (
                <input
                  type="text"
                  className="map-tree-search"
                  autoFocus
                  placeholder={mt("findTarget")}
                  aria-label={mt("findTarget")}
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                />
              )}
              <div className="map-targets" ref={pickTargets}>
                {targets
                  .filter((t) => t.title.toLowerCase().includes(query.trim().toLowerCase()))
                  .map((t, i, shown) => (
                    <React.Fragment key={t.id}>
                      {t.group && t.group !== shown[i - 1]?.group && <div className="map-side-group muted">{t.group}</div>}
                      <label className="map-row" data-pick-id={t.id}>
                        <input
                          type="checkbox"
                          data-tick="row"
                          checked={dialog.cids.includes(t.id)}
                          onChange={() =>
                            setDialog({
                              ...dialog,
                              cids: dialog.cids.includes(t.id)
                                ? dialog.cids.filter((x) => x !== t.id)
                                : [...dialog.cids, t.id],
                            })
                          }
                        />
                        {t.title}
                      </label>
                    </React.Fragment>
                  ))}
              </div>
            </>
          ) : (
            <input
              type="text"
              autoFocus
              placeholder={mt("targetName", { target: targetWord })}
              value={title}
              onChange={(e) => setTitle(e.target.value)}
            />
          )}
        </ModalDialog>
      )}
      <PageImageModal source={source} onClose={() => setSource(null)} />
    </>
  );
};
