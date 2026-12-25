import React, { useEffect, useRef, useState } from "react";
import { useDragPick } from "../useDragPick";
import type { MaterialContainer, MaterialKind, MaterialSource, MaterialUnit } from "../../../api";
import { useI18n } from "../../../i18n";
import { useMappingText } from "../../mappingText";

export interface BookGroup {
  id: string;
  name: string;
  /** Its place among the folders of that page. */
  order: number;
}

/** A container with its contents. */
export interface Book {
  source: MaterialKind;
  container: MaterialContainer;
  /** The folder it is in on its own page. */
  group?: BookGroup;
  units: MaterialUnit[];
}

export const unitId = (source: MaterialKind, container: string, key: string) =>
  `${source.module}/${source.kind}/${container}/${key}`;

/** The units and everything below them, in order. */
export const unitsOf = (units: MaterialUnit[]): MaterialUnit[] => units.flatMap((u) => [u, ...unitsOf(u.children)]);

const CLOSED_KEY = "heron.mappingTree.closed";
const UNGROUPED = "ungrouped";

function readClosed(): Set<string> {
  try {
    return new Set(JSON.parse(localStorage.getItem(CLOSED_KEY) || "[]"));
  } catch {
    return new Set();
  }
}

interface Props {
  sources: { source: MaterialSource; name: string }[];
  books: Book[];
  /** The container to show first, unfolded. */
  openAt?: string;
  picked: Set<string>;
  onPick: (ids: string[], on: boolean) => void;
  /** What the target has to say about a unit, such as how much of it is mapped. */
  noteOf?: (book: Book, unit: MaterialUnit) => string;
}

/** Source, group, book, chapter, section: folded to chapters until opened or searched. */
export const MaterialTree: React.FC<Props> = ({ sources, books, openAt, picked, onPick, noteOf }) => {
  const mt = useMappingText();
  const { lang } = useI18n();
  const wording = (pair: [string, string]) => pair[lang === "zh" ? 0 : 1];
  const sourceOf = (book: Book) =>
    sources.find((s) => s.source.module === book.source.module && s.source.kind === book.source.kind)?.source;
  // One container can be listed by several sources, each folded on its own.
  const foldId = (book: Book) => (sources.length > 1 ? `${book.source.kind}/${book.container.id}` : book.container.id);
  const [query, setQuery] = useState("");
  const [toggled, setToggled] = useState<Set<string>>(new Set());
  const wanted = query.trim().toLowerCase();
  // Groups and books put away stay away the next time.
  const [closed, setClosed] = useState<Set<string>>(() => {
    const next = readClosed();
    books
      .filter((b) => b.container.id === openAt)
      .forEach((b) => [foldId(b), b.group?.id ?? UNGROUPED].forEach((id) => next.delete(id)));
    return next;
  });
  const first = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    // Not returned: newer browsers answer with a promise, which is no cleanup.
    first.current?.scrollIntoView({ block: "start" });
  }, []);

  const fold = (id: string) =>
    setClosed((old) => {
      const next = new Set(old);
      if (!next.delete(id)) next.add(id);
      localStorage.setItem(CLOSED_KEY, JSON.stringify([...next]));
      return next;
    });
  const toggle = (id: string) =>
    setToggled((old) => {
      const next = new Set(old);
      if (!next.delete(id)) next.add(id);
      return next;
    });

  const found = (unit: MaterialUnit): boolean =>
    unit.label.toLowerCase().includes(wanted) || unit.children.some(found);

  const row = (book: Book, unit: MaterialUnit, id: string, depth: number, shownByParent: boolean): React.ReactNode => {
    const hit = !wanted || unit.label.toLowerCase().includes(wanted);
    if (wanted && !shownByParent && !found(unit)) return null;
    const below = Boolean(wanted) && unit.children.some(found);
    const open = below !== toggled.has(id);
    // The units a tick on this row stands for.
    const ids = unitsOf([unit])
      .filter((u) => u.key)
      .map((u) => unitId(book.source, book.container.id, u.key));
    const on = ids.filter((one) => picked.has(one)).length;
    const source = sourceOf(book);
    const note = unit.key ? noteOf?.(book, unit) : "";
    return (
      <React.Fragment key={id}>
        <div
          className="map-tree-row"
          style={{ paddingLeft: depth * 22 }}
          // A box ticks the unit of the row, not what is folded below it.
          data-pick-id={unit.key ? unitId(book.source, book.container.id, unit.key) : undefined}
        >
          {unit.children.length ? (
            <button type="button" className="map-tree-fold" aria-expanded={open} aria-label={unit.label} onClick={() => toggle(id)}>
              {open ? "▾" : "▸"}
            </button>
          ) : (
            <span className="map-tree-fold" />
          )}
          <input
            type="checkbox"
            data-tick="row"
            aria-label={`${book.container.title} ${unit.label}`}
            disabled={!ids.length}
            checked={ids.length > 0 && on === ids.length}
            ref={(box) => {
              if (box) box.indeterminate = on > 0 && on < ids.length;
            }}
            onChange={() => onPick(ids, on < ids.length)}
          />
          <span className="map-tree-label">
            {unit.label} {unit.page > 0 && <span className="muted">p. {unit.page}</span>}
          </span>
          {note && <span className="badge">{note}</span>}
          {unit.item_count > 0 ? (
            <>
              <span className="badge done">
                {mt(source?.can_prepare ? "extracted" : "nItems", { count: unit.item_count })}
              </span>
              {unit.pending > 0 && <span className="badge running">{mt("toCheck", { count: unit.pending })}</span>}
            </>
          ) : unit.state === "unavailable" && !ids.length ? (
            <span className="badge">{(source && wording(source.unavailable_label)) || mt("unread")}</span>
          ) : (
            !unit.children.length && ids.length > 0 && <span className="badge">{mt("notExtracted")}</span>
          )}
        </div>
        {open &&
          unit.children.map((child, i) =>
            row(book, child, `${id}/${i}`, depth + 1, Boolean(wanted) && (shownByParent || hit))
          )}
      </React.Fragment>
    );
  };

  const heading = (className: string, id: string, label: string, open: boolean) => (
    <button type="button" className={className} aria-expanded={open} onClick={() => fold(id)}>
      <span className="map-tree-fold" aria-hidden="true">{open ? "▾" : "▸"}</span>
      {label}
    </button>
  );

  const bookRows = (book: Book) => {
    const { id, title } = book.container;
    const open = Boolean(wanted) || !closed.has(foldId(book));
    return (
      <div key={id} ref={id === openAt ? first : undefined}>
        {heading("map-tree-book", foldId(book), title, open)}
        {open && book.units.map((unit, i) => row(book, unit, `${id}/${i}`, 1, false))}
      </div>
    );
  };

  const sourceRows = (members: Book[]) => {
    const groups = new Map<string, BookGroup>();
    members.forEach((b) => b.group && groups.set(b.group.id, b.group));
    // Without any group the books stand on their own.
    if (!groups.size) return members.map(bookRows);
    const ordered = [...groups.values()].sort((a, b) => a.order - b.order);
    return [...ordered, { id: UNGROUPED, name: mt("ungrouped") }].map((group) => {
      const inside = members.filter((b) => (b.group?.id ?? UNGROUPED) === group.id);
      if (!inside.length) return null;
      const open = Boolean(wanted) || !closed.has(group.id);
      return (
        <React.Fragment key={group.id}>
          {heading("map-tree-group", group.id, group.name, open)}
          {open && inside.map(bookRows)}
        </React.Fragment>
      );
    });
  };

  const dragPick = useDragPick(onPick);
  const shown = books.filter((b) => !wanted || b.units.some(found));
  return (
    <>
      <input
        type="text"
        className="map-tree-search"
        placeholder={mt("findSection")}
        aria-label={mt("findSection")}
        value={query}
        onChange={(e) => {
          setQuery(e.target.value);
          setToggled(new Set());
        }}
      />
      <div className="map-tree" ref={dragPick}>
        {sources.map(({ source, name }) => {
          const id = `${source.module}/${source.kind}`;
          const members = shown.filter((b) => b.source.module === source.module && b.source.kind === source.kind);
          if (!members.length) return null;
          return (
            <div key={id}>
              {/* A single source needs no heading of its own. */}
              {sources.length > 1 && <h4 className="map-tree-source">{wording(source.label) || name}</h4>}
              {wording(source.hint) && <div className="muted map-tree-hint">{wording(source.hint)}</div>}
              {sourceRows(members)}
            </div>
          );
        })}
      </div>
    </>
  );
};
