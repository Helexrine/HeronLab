import React, { useState } from "react";
import { useDragPick } from "../../../components/framework/useDragPick";
import type { MappingRun, RunCard } from "../../../api";
import { CustomSelect } from "../../../components/CustomSelect";
import { useCardText } from "./cardText";

interface Props {
  run: MappingRun;
  busy: boolean;
  onSave: (cards: RunCard[]) => void;
  onChat: (message: string) => void;
  onDecide: (index: number, apply: boolean) => void;
  onConfirm: () => void;
}

/** The cards as a tree, each after its parent, with their depth. */
export function cardTree<T extends RunCard>(cards: T[]): { card: T; depth: number }[] {
  const ids = new Set(cards.map((c) => c.cid));
  const result: { card: T; depth: number }[] = [];
  const add = (parent: string, depth: number) => {
    for (const card of cards) {
      if ((ids.has(card.parent) ? card.parent : "") !== parent) continue;
      result.push({ card, depth });
      add(card.cid, depth + 1);
    }
  };
  add("", 0);
  return result;
}

function isBelow(cards: RunCard[], cid: string, above: string): boolean {
  let current = cards.find((c) => c.cid === cid);
  for (let i = 0; current && i <= cards.length; i++) {
    if (current.cid === above) return true;
    current = cards.find((c) => c.cid === current!.parent);
  }
  return false;
}

/** Step 2: the card list, edited by hand or by talking to the model, before anything is created. */
export const CardListStep: React.FC<Props> = ({ run, busy, onSave, onChat, onDecide, onConfirm }) => {
  const mt = useCardText();
  const [selected, setSelected] = useState<string[]>([]);
  const [naming, setNaming] = useState<{ kind: "rename" | "split" | "add"; text: string } | null>(null);
  const [message, setMessage] = useState("");
  const cards: RunCard[] = run.cards;
  const tree = cardTree(cards);
  const current = cards.find((c) => c.cid === selected[selected.length - 1]);
  const locked = run.confirmed || busy;

  const patch = (cid: string, change: Partial<RunCard>) =>
    onSave(cards.map((c) => (c.cid === cid ? { ...c, ...change } : c)));

  const dragPick = useDragPick((ids, include) =>
    onSave(cards.map((c) => (ids.includes(c.cid) ? { ...c, include } : c)))
  );

  const newCard = (title: string, parent: string): RunCard => ({
    cid: `u${Date.now().toString(36)}`,
    title,
    parent,
    aliases: [],
    existing_id: "",
    existing_title: "",
    as_new: false,
    covers: "",
    ns: [],
    include: true,
    card_id: "",
  });

  const applyName = () => {
    const title = naming?.text.trim();
    if (!naming || !title) return;
    if (naming.kind === "rename" && current) patch(current.cid, { title });
    if (naming.kind === "split" && current) onSave([...cards, newCard(title, current.parent)]);
    if (naming.kind === "add") onSave([...cards, newCard(title, current?.cid ?? "")]);
    setNaming(null);
  };

  const merge = () => {
    const [keep, ...rest] = selected;
    const target = cards.find((c) => c.cid === keep);
    if (!target || !rest.length) return;
    const gone = cards.filter((c) => rest.includes(c.cid));
    // Cards below a merged one move below the one that stays.
    const next = cards
      .filter((c) => !rest.includes(c.cid))
      .map((c) => (rest.includes(c.parent) ? { ...c, parent: c.cid === keep ? "" : keep } : c))
      .map((c) =>
        c.cid === keep
          ? {
              ...c,
              ns: [...new Set([...c.ns, ...gone.flatMap((g) => g.ns)])],
              aliases: [...new Set([...c.aliases, ...gone.flatMap((g) => [g.title, ...g.aliases])])],
            }
          : c
      );
    setSelected([keep]);
    onSave(next);
  };

  const sources = (card: RunCard) => {
    const found = new Set<string>();
    for (const item of run.items) {
      if (!card.ns.includes(item.n)) continue;
      const ref = run.sections.find((s) => s.workspace_id === item.workspace_id && s.key === item.key);
      if (ref) found.add(`${item.short} ${ref.code || ref.title}`);
    }
    return [...found].join(" · ") || "—";
  };

  const unplaced = run.items.filter((i) => !cards.some((c) => c.include && c.ns.includes(i.n))).length;
  const included = cards.filter((c) => c.include);
  const merged = included.filter((c) => c.existing_id && !c.as_new).length;

  return (
    <div className="map-split">
      <div className="panel">
        <div className="map-spread">
          <h3>{mt("suggested")}</h3>
          <div className="map-row">
            <button type="button" disabled={locked || selected.length < 2} onClick={merge}>
              {mt("mergeSelected")}
            </button>
            <button type="button" disabled={locked} onClick={() => setNaming({ kind: "add", text: "" })}>
              {mt("addCard")}
            </button>
          </div>
        </div>
        <div ref={dragPick}>
        <table>
          <thead>
            <tr>
              <th style={{ width: 36 }} />
              <th
                onDragOver={(e) => e.preventDefault()}
                onDrop={(e) => patch(e.dataTransfer.getData("text/plain"), { parent: "" })}
              >
                {mt("cardColumn")}
              </th>
              <th>{mt("handling")}</th>
              <th>{mt("sourceSections")}</th>
              <th style={{ width: 60 }}>{mt("count")}</th>
            </tr>
          </thead>
          <tbody>
            {tree.map(({ card, depth }) => (
              <tr
                key={card.cid}
                data-pick-id={card.cid}
                className={selected.includes(card.cid) ? "is-selected" : ""}
                draggable={!locked}
                onDragStart={(e) => e.dataTransfer.setData("text/plain", card.cid)}
                onDragOver={(e) => e.preventDefault()}
                onDrop={(e) => {
                  const moved = e.dataTransfer.getData("text/plain");
                  if (moved && !isBelow(cards, card.cid, moved)) patch(moved, { parent: card.cid });
                }}
                onClick={() =>
                  setSelected((old) =>
                    old.includes(card.cid) ? old.filter((c) => c !== card.cid) : [...old, card.cid]
                  )
                }
              >
                <td onClick={(e) => e.stopPropagation()}>
                  <input
                    type="checkbox"
                    data-tick="row"
                    aria-label={card.title}
                    disabled={locked}
                    checked={card.include}
                    onChange={() => patch(card.cid, { include: !card.include })}
                  />
                </td>
                <td style={{ paddingLeft: 8 + depth * 24 }}>
                  <strong>{card.title}</strong>
                </td>
                <td>
                  {card.existing_id && !card.as_new ? (
                    <span className="badge done">
                      {mt(card.ns.length ? "mergeInto" : "existing", { title: card.existing_title })}
                    </span>
                  ) : (
                    <span className="badge running">{mt("isNew")}</span>
                  )}
                </td>
                <td className="muted">{sources(card)}</td>
                <td>{card.ns.length || "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
        </div>

        {naming && (
          <div className="map-row">
            <input
              type="text"
              autoFocus
              placeholder={mt("newTitle")}
              value={naming.text}
              onChange={(e) => setNaming({ ...naming, text: e.target.value })}
              onKeyDown={(e) => {
                if (e.key === "Enter") applyName();
                if (e.key === "Escape") setNaming(null);
              }}
            />
            <button type="button" onClick={applyName}>
              {mt("apply")}
            </button>
          </div>
        )}

        {current && !locked && (
          <div className="map-box">
            <div className="map-spread">
              <strong>{current.title}</strong>
              <div className="map-row">
                <button type="button" onClick={() => setNaming({ kind: "rename", text: current.title })}>
                  {mt("rename")}
                </button>
                <button type="button" onClick={() => setNaming({ kind: "split", text: "" })}>
                  {mt("split")}
                </button>
                <CustomSelect
                  compact
                  ariaLabel={mt("changeParent")}
                  value={cards.some((c) => c.cid === current.parent) ? current.parent : ""}
                  options={[
                    { value: "", label: mt("topLevel") },
                    ...cards
                      .filter((c) => !isBelow(cards, c.cid, current.cid))
                      .map((c) => ({ value: c.cid, label: c.title })),
                  ]}
                  onChange={(parent) => patch(current.cid, { parent })}
                />
                {current.existing_id && (
                  <button type="button" onClick={() => patch(current.cid, { as_new: true })}>
                    {mt("makeNew")}
                  </button>
                )}
              </div>
            </div>
            <div className="muted">
              {mt("aliases")}：{current.aliases.join("、") || "—"} · {mt("covers")}：{current.covers || "—"}
            </div>
          </div>
        )}

        <div className="map-spread">
          <span className="muted">{mt("unplaced", { count: unplaced })}</span>
          <button type="button" className="primary" disabled={locked || !included.length} onClick={onConfirm}>
            {mt("confirmList", { created: included.length - merged, merged })}
          </button>
        </div>
      </div>

      <div className="panel map-chat">
        <h3>{mt("discuss")}</h3>
        {run.chat.map((entry, i) => (
          <div key={i} className={`map-box ${entry.role === "user" ? "is-selected" : ""}`}>
            {entry.text}
            {entry.cards &&
              (entry.applied === null && !run.confirmed ? (
                <div className="map-row">
                  <button type="button" disabled={busy} onClick={() => onDecide(i, true)}>
                    {mt("applyChange")}
                  </button>
                  <button type="button" disabled={busy} onClick={() => onDecide(i, false)}>
                    {mt("dontChange")}
                  </button>
                </div>
              ) : (
                <div className="muted">{mt(entry.applied ? "applied" : "discarded")}</div>
              ))}
          </div>
        ))}
        <form
          className="map-row"
          onSubmit={(e) => {
            e.preventDefault();
            if (!message.trim()) return;
            onChat(message);
            setMessage("");
          }}
        >
          <input
            type="text"
            aria-label={mt("discuss")}
            placeholder={mt("discussPlaceholder")}
            value={message}
            disabled={locked}
            onChange={(e) => setMessage(e.target.value)}
          />
          <button type="submit" disabled={locked || !message.trim()}>
            {mt("send")}
          </button>
        </form>
      </div>
    </div>
  );
};
