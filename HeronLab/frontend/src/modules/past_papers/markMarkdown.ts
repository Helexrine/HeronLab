import type { TextMark } from "../../components/framework/MarkedText";
import type { TextDoubt } from "../../components/framework/TextDoubtList";

/** Stretches a mark must not cut: formulas, pictures and tags. */
const WHOLE = /\$\$[\s\S]+?\$\$|(?<!\\)\$[^\n$]+?(?<!\\)\$|!\[[^\]]*\]\([^)]*\)|<\/?[A-Za-z][^<>]*>/g;
/** What starts a heading, list item or quote; a mark goes behind it. */
const PREFIX = /^\s*(?:#{1,6}\s+|[-*+]\s+|\d+[.)]\s+|>\s*)*/;

// Also the characters that formulas, code and tables are found by.
const attribute = (value: string) => value.replace(/[&<>"'$`|=\\\n]/g, (c) => `&#${c.charCodeAt(0)};`);

interface Span {
  from: number;
  to: number;
  ids: string[];
}

/**
 * Markdown with the doubtful places wrapped in `<mark>`. A doubt inside a formula marks the whole
 * formula, because a tag inside it would keep it from being typeset; in a table the cell is marked.
 */
export function markMarkdown(
  markdown: string,
  marks: TextMark[],
  doubts: TextDoubt[],
  look: (doubt: TextDoubt) => { className: string; title: string },
  focused: string
): string {
  // Offsets count code points; strings here count UTF-16 units.
  const units = [0];
  for (const char of markdown) units.push(units[units.length - 1] + char.length);
  const whole = Array.from(markdown.matchAll(WHOLE), (m) => ({
    from: m.index,
    to: m.index + m[0].length,
    tag: m[0].startsWith("<"),
  }));
  const byId = new Map(doubts.map((d) => [d.id, d]));

  const spans: Span[] = [];
  for (const mark of marks) {
    let from = units[mark.from];
    let to = units[mark.to];
    if (from === undefined || to === undefined || !byId.has(mark.id)) continue;
    for (const region of whole) {
      if (region.from < to && from < region.to) {
        from = Math.min(from, region.from);
        to = Math.max(to, region.to);
      }
    }
    const last = spans[spans.length - 1];
    if (last && from < last.to) {
      last.to = Math.max(last.to, to);
      last.ids.push(mark.id);
    } else {
      spans.push({ from, to, ids: [mark.id] });
    }
  }

  let result = "";
  let done = 0;
  for (const span of spans) {
    // One mark per line and table cell; tags stay outside.
    const cuts: [number, number][] = [];
    for (const region of whole) {
      if (region.tag && region.from >= span.from && region.to <= span.to) {
        cuts.push([region.from, region.to]);
      }
    }
    for (let i = span.from; i < span.to; i++) {
      const inside = whole.some((r) => r.from <= i && i < r.to);
      if (!inside && (markdown[i] === "\n" || markdown[i] === "|")) cuts.push([i, i + 1]);
    }
    cuts.sort((a, b) => a[0] - b[0]);
    cuts.push([span.to, span.to]);

    // An open doubt decides the look of a shared mark.
    const own = span.ids.map((id) => byId.get(id)!);
    const main = own.find((d) => !d.confident && !d.decision) ?? own[0];
    const { className, title } = look(main);
    const focus = span.ids.includes(focused) ? " is-focused" : "";
    const open = `<mark class="${className}${focus}" data-mark="${main.id}" data-marks="${span.ids.join(" ")}" title="${attribute(title)}">`;

    let start = span.from;
    for (const [cut, next] of cuts) {
      if (cut > start) {
        let at = start;
        if (at === 0 || markdown[at - 1] === "\n") {
          at += PREFIX.exec(markdown.slice(at, cut))![0].length;
        }
        if (markdown.slice(at, cut).trim()) {
          result += markdown.slice(done, at) + open + markdown.slice(at, cut) + "</mark>";
          done = cut;
        }
      }
      start = Math.max(start, next);
    }
  }
  return result + markdown.slice(done);
}
