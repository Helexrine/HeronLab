import React, { useMemo, useState } from "react";
import type { BookSection } from "../../../api";
import { useMappingText } from "../../../components/mappingText";

export interface Chapter {
  chapter_no: string;
  title: string;
  start_page: number;
  end_page: number;
  /** Only false for a chapter of a book read chapter by chapter that is not read yet. */
  recognized?: boolean;
}

export interface Book {
  id: string;
  title: string;
  chapters: Chapter[];
  sections: BookSection[];
}

interface Node {
  id: string;
  label: string;
  page: number;
  section?: BookSection;
  unread?: boolean;
  children: Node[];
}

export const sectionId = (book: Book, s: BookSection) => `${book.id}/${s.key}`;

/** Sections nested by their heading level. */
function nest(book: Book, sections: BookSection[]): Node[] {
  const roots: Node[] = [];
  const open: { level: number; node: Node }[] = [];
  for (const s of sections) {
    const node: Node = {
      id: sectionId(book, s),
      label: `${s.code} ${s.title}`.trim(),
      page: s.page_start,
      section: s,
      children: [],
    };
    while (open.length && open[open.length - 1].level >= s.level) open.pop();
    (open.length ? open[open.length - 1].node.children : roots).push(node);
    open.push({ level: s.level, node });
  }
  return roots;
}

/** Chapters from the book's contents, its sections inside; without contents, the headings alone. */
export function bookNodes(book: Book): Node[] {
  const placed = new Set<BookSection>();
  const chapters: Node[] = book.chapters.map((chapter, index) => {
    const inside = book.sections.filter(
      (s) => !placed.has(s) && s.page_start >= chapter.start_page && s.page_start <= chapter.end_page
    );
    inside.forEach((s) => placed.add(s));
    // The chapter's own heading stands for the chapter row instead of repeating below it.
    const own = inside[0]?.level === 0 ? inside[0] : undefined;
    return {
      id: own ? sectionId(book, own) : `${book.id}/chapter/${index}`,
      label: `${chapter.chapter_no} ${chapter.title}`,
      page: chapter.start_page,
      section: own,
      unread: chapter.recognized === false,
      children: nest(book, own ? inside.slice(1) : inside),
    };
  });
  const rest = nest(book, book.sections.filter((s) => !placed.has(s)));
  return [...chapters, ...rest].sort((a, b) => a.page - b.page);
}

/** The sections a tick on this row stands for. */
function leaves(node: Node): string[] {
  const own = node.section?.has_text ? [node.id] : [];
  return own.concat(node.children.flatMap(leaves));
}

interface Props {
  books: Book[];
  picked: Set<string>;
  onPick: (ids: string[], on: boolean) => void;
}

/** Book, chapter, section: folded to chapters until opened or searched. */
export const BookTree: React.FC<Props> = ({ books, picked, onPick }) => {
  const mt = useMappingText();
  const [query, setQuery] = useState("");
  const [toggled, setToggled] = useState<Set<string>>(new Set());
  const trees = useMemo(() => books.map((book) => ({ book, nodes: bookNodes(book) })), [books]);
  const wanted = query.trim().toLowerCase();

  const found = (node: Node): boolean =>
    node.label.toLowerCase().includes(wanted) || node.children.some(found);

  const toggle = (id: string) =>
    setToggled((old) => {
      const next = new Set(old);
      if (!next.delete(id)) next.add(id);
      return next;
    });

  const row = (book: Book, node: Node, depth: number, shownByParent: boolean): React.ReactNode => {
    const hit = !wanted || node.label.toLowerCase().includes(wanted);
    if (wanted && !shownByParent && !found(node)) return null;
    const below = Boolean(wanted) && node.children.some(found);
    const open = below !== toggled.has(node.id);
    const ids = leaves(node);
    const on = ids.filter((id) => picked.has(id)).length;
    const items = node.section?.item_count || 0;
    return (
      <React.Fragment key={node.id}>
        <div className="map-tree-row" style={{ paddingLeft: depth * 22 }}>
          {node.children.length ? (
            <button type="button" className="map-tree-fold" aria-expanded={open} aria-label={node.label} onClick={() => toggle(node.id)}>
              {open ? "▾" : "▸"}
            </button>
          ) : (
            <span className="map-tree-fold" />
          )}
          <input
            type="checkbox"
            aria-label={`${book.title} ${node.label}`}
            disabled={!ids.length}
            checked={ids.length > 0 && on === ids.length}
            ref={(box) => {
              if (box) box.indeterminate = on > 0 && on < ids.length;
            }}
            onChange={() => onPick(ids, on < ids.length)}
          />
          <span className="map-tree-label">
            {node.label} <span className="muted">p. {node.page}</span>
          </span>
          {items > 0 ? (
            <>
              <span className="badge done">{mt("extracted", { count: items })}</span>
              {node.section!.pending > 0 && (
                <span className="badge running">{mt("toCheck", { count: node.section!.pending })}</span>
              )}
            </>
          ) : node.unread && !ids.length ? (
            <span className="badge">{mt("unread")}</span>
          ) : (
            !node.children.length && ids.length > 0 && <span className="badge">{mt("notExtracted")}</span>
          )}
        </div>
        {open && node.children.map((child) => row(book, child, depth + 1, Boolean(wanted) && (shownByParent || hit)))}
      </React.Fragment>
    );
  };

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
      <div className="map-tree">
        {trees.filter(({ nodes }) => !wanted || nodes.some(found)).map(({ book, nodes }) => (
          <React.Fragment key={book.id}>
            <div className="map-tree-book">{book.title}</div>
            {nodes.map((node) => row(book, node, 0, false))}
          </React.Fragment>
        ))}
      </div>
    </>
  );
};
