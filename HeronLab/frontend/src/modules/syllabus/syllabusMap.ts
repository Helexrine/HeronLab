/**
 * The syllabus as the map sees it: syllabus → part → topic → point → sub-point. Pure functions;
 * nothing here asks the server.
 */
import type { CoverageHit, SyllabusCoveragePoint, SyllabusDetail, SyllabusPoint } from "../../api";
import type { MapItem } from "../../components/framework/map/types";
import type { Translate } from "../../i18n";

export const SYLLABUS_ROOT = "syllabus";

/** Whether material is confirmed, only proposed, or missing. */
export interface PointState {
  tone: "good" | "warn" | "bad";
  /** Books with a confirmed mapping. */
  books: number;
  /** Mappings still to be confirmed. */
  pending: number;
}

export interface SyllabusMapData {
  /** The syllabus first, then everything below it, each above what it holds. */
  items: MapItem[];
  /** The exam point behind an item; the other items are only headings. */
  points: Map<string, SyllabusPoint>;
  /** Missing until the coverage is loaded. */
  coverage: Map<string, SyllabusCoveragePoint>;
}

export function evidenceOf(point: SyllabusCoveragePoint): CoverageHit[] {
  return point.books_evidence ?? point.covered_by ?? [];
}

export function pointState(evidence: CoverageHit[]): PointState {
  const statuses = evidence.map((hit) => hit.status ?? "suggested");
  const confirmed = evidence.filter((_, i) => statuses[i] === "confirmed");
  const books = new Set(confirmed.map((hit) => hit.workspace_id || hit.book_title)).size;
  const pending = statuses.filter((s) => s === "suggested" || s === "stale").length;
  return { tone: books > 0 ? "good" : pending > 0 ? "warn" : "bad", books, pending };
}

/** Old syllabuses have no `point_id`. */
const fallbackId = (p: SyllabusPoint) => `point:${p.part_code || ""}:${p.code}`;

const coverageKey = (p: SyllabusPoint) => p.point_id || fallbackId(p);

/** Ids are used in node paths, which are split at "/". */
const inPath = (text: string) => text.replace(/\//g, "∕");

interface PointNode {
  id: string;
  point: SyllabusPoint;
  parent?: PointNode;
  subs: PointNode[];
}

/**
 * Hangs each point on the point its `parent_code` names, within one part. A link that would
 * close a circle is left out, so no point can get lost.
 */
function nest(nodes: PointNode[]) {
  const byCode = new Map<string, PointNode>();
  for (const node of nodes) if (!byCode.has(node.point.code)) byCode.set(node.point.code, node);
  for (const node of nodes) {
    const parent = node.point.parent_code ? byCode.get(node.point.parent_code) : undefined;
    let above = parent;
    while (above && above !== node) above = above.parent;
    if (parent && !above) {
      node.parent = parent;
      parent.subs.push(node);
    }
  }
}

/** `routePartIds` are the parts of the chosen route; empty shows all of them. */
export function buildSyllabusMap(
  detail: Pick<SyllabusDetail, "title" | "parts" | "points">,
  coverage: { points: SyllabusCoveragePoint[] } | null,
  routePartIds: string[],
  t: Translate
): SyllabusMapData {
  const allParts = detail.parts ?? [];
  const known = new Set(allParts.map((p) => p.id));
  const parts = routePartIds.length > 0 ? allParts.filter((p) => routePartIds.includes(p.id)) : allParts;
  const covered = new Map((coverage?.points ?? []).map((p) => [coverageKey(p), p]));
  const points = new Map<string, SyllabusPoint>();
  const states = new Map<string, PointState>();

  const groups = parts.map((part) => ({
    id: part.id,
    title: [part.part_code, part.title].filter(Boolean).join(" · "),
    points: detail.points.filter((p) => p.part_id === part.id),
  }));
  // Points that belong to no part, as in syllabuses without parts, keep a place of their own.
  const rest = detail.points.filter((p) => !p.part_id || !known.has(p.part_id));
  if (rest.length > 0) groups.push({ id: "", title: t("syllabus.map.uncategorized"), points: rest });
  const shown = groups.filter((g) => g.points.length > 0);

  const taken = new Set<string>();
  const uniqueId = (wanted: string) => {
    let id = inPath(wanted);
    for (let n = 2; taken.has(id); n++) id = `${inPath(wanted)}#${n}`;
    taken.add(id);
    return id;
  };

  const heading = (id: string, title: string, label: string, children: MapItem[]): MapItem => {
    const item: MapItem = {
      id,
      title,
      hasBody: false,
      branches: children.length
        ? [{ id: `b:${id}`, title: label, kind: "child", itemIds: children.map((c) => c.id) }]
        : [],
    };
    return item;
  };

  const items: MapItem[] = [];
  /** Puts an item before everything it holds, and returns it. */
  const add = (make: () => MapItem) => {
    const at = items.length;
    const item = make();
    items.splice(at, 0, item);
    return item;
  };

  const groupBadge = (ids: string[]): MapItem["badge"] => {
    if (!coverage) return undefined;
    const counted = ids.filter((id) => states.has(id));
    const gaps = counted.filter((id) => states.get(id)!.tone === "bad").length;
    return { text: t("syllabus.map.group", { total: ids.length, gaps }), tone: "plain" };
  };

  const pointItem = (node: PointNode, under: string[]): MapItem =>
    add(() => {
      under.push(node.id);
      const subs = node.subs.map((sub) => pointItem(sub, under));
      const item = heading(
        node.id,
        `${node.point.code} ${node.point.title}`.trim(),
        t("syllabus.map.subPoints"),
        subs
      );
      item.hasBody = true;
      const hit = covered.get(coverageKey(node.point));
      if (hit) {
        const state = pointState(evidenceOf(hit));
        states.set(node.id, state);
        const waiting = t("syllabus.map.pending", { count: state.pending });
        const text =
          state.tone === "bad"
            ? t("syllabus.map.noMaterial")
            : state.tone === "warn"
              ? waiting
              : [t("syllabus.map.books", { count: state.books }), state.pending > 0 && waiting]
                  .filter(Boolean)
                  .join(" · ");
        item.badge = { text, tone: state.tone };
      }
      return item;
    });

  /** The topics of one part, each with its points. */
  const topicItems = (partId: string, list: SyllabusPoint[], under: string[]): MapItem[] => {
    const nodes: PointNode[] = list.map((point) => {
      const id = uniqueId(point.point_id || fallbackId(point));
      points.set(id, point);
      return { id, point, subs: [] };
    });
    nest(nodes);
    const topics = new Map<string, { title: string; roots: PointNode[] }>();
    for (const node of nodes) {
      if (node.parent) continue;
      const { topic_code: code = "", topic_title: title = "" } = node.point;
      const key = code || title;
      const topic = topics.get(key) ?? {
        title: [code, title].filter(Boolean).join(" ") || t("syllabus.map.uncategorized"),
        roots: [],
      };
      topic.roots.push(node);
      topics.set(key, topic);
    }
    return [...topics].map(([key, topic]) =>
      add(() => {
        const own: string[] = [];
        const children = topic.roots.map((node) => pointItem(node, own));
        under.push(...own);
        const item = heading(
          uniqueId(`topic:${partId}:${key}`),
          topic.title,
          t("syllabus.map.points"),
          children
        );
        item.badge = groupBadge(own);
        return item;
      })
    );
  };

  add(() => {
    const all: string[] = [];
    // A single part would only be one more step to click through.
    if (shown.length <= 1) {
      const topics = shown.flatMap((g) => topicItems(g.id, g.points, all));
      return heading(SYLLABUS_ROOT, detail.title, t("syllabus.map.topics"), topics);
    }
    const partItems = shown.map((group) =>
      add(() => {
        const own: string[] = [];
        const topics = topicItems(group.id, group.points, own);
        all.push(...own);
        const item = heading(
          uniqueId(`part:${group.id}`),
          group.title,
          t("syllabus.map.topics"),
          topics
        );
        item.badge = groupBadge(own);
        return item;
      })
    );
    return heading(SYLLABUS_ROOT, detail.title, t("syllabus.map.parts"), partItems);
  });

  return { items, points, coverage: covered };
}

/** Counts the points of an item and below it, by the same rule as their colours. */
export function summarize(data: SyllabusMapData, itemId: string) {
  const byId = new Map(data.items.map((i) => [i.id, i]));
  const found = new Set([itemId]);
  const counts = { total: 0, confirmed: 0, pending: 0, gaps: 0 };
  for (const id of found) {
    byId.get(id)?.branches.forEach((b) => b.itemIds.forEach((child) => found.add(child)));
    if (!data.points.has(id)) continue;
    counts.total += 1;
    const tone = byId.get(id)?.badge?.tone;
    if (tone === "good") counts.confirmed += 1;
    if (tone === "warn") counts.pending += 1;
    if (tone === "bad") counts.gaps += 1;
  }
  return counts;
}

/** The point an item stands for, with its evidence once the coverage is loaded. */
export function coverageOf(data: SyllabusMapData, itemId: string): SyllabusCoveragePoint | undefined {
  const point = data.points.get(itemId);
  return point && data.coverage.get(coverageKey(point));
}
