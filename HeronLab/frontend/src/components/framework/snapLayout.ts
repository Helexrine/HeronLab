import type { SnapColumnSpec, SnapRow } from "./types";

/** One block in a column. `size` is its height relative to its neighbours. */
export interface SnapPane {
  id: string;
  size: number;
}

export type SnapSide = "left" | "right";

export interface SnapSplitRow {
  type: "split";
  left: SnapPane[];
  right: SnapPane[];
  /** Width of the left column as a fraction of the row. */
  leftShare: number;
}

/** A row as SnapBoard renders and stores it. */
export type SnapLayoutRow = { type: "full"; id: string } | SnapSplitRow;

export type SnapDropTarget =
  | {
      kind: "block";
      targetId: string;
      zone: SnapSide | "center";
      placement?: "above" | "below";
    }
  | { kind: "edge"; edge: "top" | "bottom" };

const EVEN_SHARE = 0.5;

const fullRow = (id: string): SnapLayoutRow => ({ type: "full", id });

const positive = (value: unknown, fallback: number) =>
  typeof value === "number" && Number.isFinite(value) && value > 0 ? value : fallback;

/** Turns a split row with an empty column into full rows. */
function settleRow(row: SnapLayoutRow): SnapLayoutRow[] {
  if (row.type === "full" || (row.left.length > 0 && row.right.length > 0)) return [row];
  return [...row.left, ...row.right].map((pane) => fullRow(pane.id));
}

/**
 * Reads stored or default rows against the current block ids, so that every
 * block appears exactly once. Also reads layouts stored before columns could
 * hold several blocks, where `left` and `right` were plain ids.
 */
export function normalizeRows(
  rows: readonly (SnapRow | SnapLayoutRow)[],
  blockIds: string[],
  defaultRows: SnapRow[]
): SnapLayoutRow[] {
  const missing = new Set(blockIds);
  const take = (id: unknown): id is string => typeof id === "string" && missing.delete(id);

  const readColumn = (column: SnapColumnSpec): SnapPane[] => {
    const panes: SnapPane[] = [];
    for (const entry of Array.isArray(column) ? column : [column]) {
      const id = typeof entry === "string" ? entry : entry?.id;
      const size = typeof entry === "string" ? 1 : positive(entry?.size, 1);
      if (take(id)) panes.push({ id, size });
    }
    return panes;
  };

  const result: SnapLayoutRow[] = [];
  for (const row of rows.length > 0 ? rows : defaultRows) {
    if (row?.type === "full") {
      if (take(row.id)) result.push(fullRow(row.id));
    } else if (row?.type === "split") {
      const share = positive(row.leftShare, EVEN_SHARE);
      result.push(
        ...settleRow({
          type: "split",
          left: readColumn(row.left),
          right: readColumn(row.right),
          leftShare: share < 1 ? share : EVEN_SHARE,
        })
      );
    }
  }
  return [...result, ...[...missing].map(fullRow)];
}

const sideOf = (row: SnapSplitRow, id: string): SnapSide | null =>
  row.left.some((p) => p.id === id) ? "left" : row.right.some((p) => p.id === id) ? "right" : null;

/** Moves a block to a drop target. No block is ever duplicated or lost. */
export function applySnapDrop(
  rows: SnapLayoutRow[],
  draggedId: string,
  target: SnapDropTarget
): SnapLayoutRow[] {
  if (target.kind === "block" && target.targetId === draggedId) return rows;

  // Emptied columns stay until the end: dropping back into the same row needs them.
  const rest = rows
    .filter((row) => row.type === "split" || row.id !== draggedId)
    .map((row) =>
      row.type === "full"
        ? row
        : {
            ...row,
            left: row.left.filter((p) => p.id !== draggedId),
            right: row.right.filter((p) => p.id !== draggedId),
          }
    );

  if (target.kind === "edge") {
    const settled = rest.flatMap(settleRow);
    return target.edge === "top"
      ? [fullRow(draggedId), ...settled]
      : [...settled, fullRow(draggedId)];
  }

  const { targetId, zone, placement = "below" } = target;
  const index = rest.findIndex((row) =>
    row.type === "full" ? row.id === targetId : sideOf(row, targetId) !== null
  );
  if (index < 0) return rows;

  const place = (row: SnapLayoutRow): SnapLayoutRow[] => {
    if (row.type === "full") {
      if (zone === "center") {
        return placement === "above" ? [fullRow(draggedId), row] : [row, fullRow(draggedId)];
      }
      const dragged = [{ id: draggedId, size: 1 }];
      const other = [{ id: targetId, size: 1 }];
      return [
        {
          type: "split",
          left: zone === "left" ? dragged : other,
          right: zone === "left" ? other : dragged,
          leftShare: EVEN_SHARE,
        },
      ];
    }

    const side = sideOf(row, targetId) as SnapSide;
    const column = row[side];
    const previous = rows.find(
      (r): r is SnapSplitRow => r.type === "split" && sideOf(r, targetId) !== null
    );

    if (zone === "center") {
      const size =
        previous?.[side].find((p) => p.id === draggedId)?.size ??
        column.reduce((sum, p) => sum + p.size, 0) / column.length;
      const at = column.findIndex((p) => p.id === targetId) + (placement === "above" ? 0 : 1);
      return [
        {
          ...row,
          [side]: [...column.slice(0, at), { id: draggedId, size }, ...column.slice(at)],
        },
      ];
    }

    const opposite: SnapSide = side === "left" ? "right" : "left";
    // The block is already in the column that it was dropped towards.
    if (zone === opposite && previous && sideOf(previous, draggedId) === opposite) {
      return [previous];
    }
    // Swapping the two columns keeps each one's width; otherwise the blocks of
    // the replaced column move to rows of their own below.
    const displaced = row[opposite];
    const dragged = [{ id: draggedId, size: 1 }];
    return [
      {
        type: "split",
        left: zone === "left" ? dragged : column,
        right: zone === "left" ? column : dragged,
        leftShare: displaced.length === 0 ? 1 - row.leftShare : EVEN_SHARE,
      },
      ...displaced.map((pane) => fullRow(pane.id)),
    ];
  };

  return rest.flatMap((row, i) => (i === index ? place(row) : [row])).flatMap(settleRow);
}
