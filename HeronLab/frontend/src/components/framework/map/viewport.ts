import type { MapNode, Rect } from "./mapLayout";

export interface Viewport {
  x: number;
  y: number;
  scale: number;
}

export interface Size {
  width: number;
  height: number;
}

export const MIN_SCALE = 0.25;
export const MAX_SCALE = 2.5;
/** Below this, node titles are hard to read, so automatic moves stop here. */
const MIN_AUTO_SCALE = 0.55;
const MARGIN = 28;

const clamp = (value: number, min: number, max: number) =>
  Math.min(max, Math.max(min, value));

function scaleToFit(rect: Rect, size: Size): number {
  return Math.min(
    (size.width - MARGIN * 2) / rect.width,
    (size.height - MARGIN * 2) / rect.height
  );
}

/** Centres a rectangle without zooming. */
export function centerRect(rect: Rect, size: Size, scale: number): Viewport {
  return {
    scale,
    x: size.width / 2 - (rect.x + rect.width / 2) * scale,
    y: size.height / 2 - (rect.y + rect.height / 2) * scale,
  };
}

/** Centres a rectangle, as large as it fits up to `maxScale`. */
export function fitRect(rect: Rect, size: Size, maxScale: number): Viewport {
  return centerRect(rect, size, clamp(scaleToFit(rect, size), MIN_SCALE, maxScale));
}

export function zoomAt(view: Viewport, factor: number, px: number, py: number): Viewport {
  const scale = clamp(view.scale * factor, MIN_SCALE, MAX_SCALE);
  const ratio = scale / view.scale;
  return { scale, x: px - (px - view.x) * ratio, y: py - (py - view.y) * ratio };
}

/** Moves the view so that a layout change leaves the used node where it was on screen. */
export function keepInPlace(view: Viewport, before: MapNode, after: MapNode): Viewport {
  const from = innerEdge(before);
  const to = innerEdge(after);
  return {
    scale: view.scale,
    x: view.x + (from.x - to.x) * view.scale,
    y: view.y + (from.y - to.y) * view.scale,
  };
}

/** The point where a node meets its line; it stays put when the node changes size. */
function innerEdge({ x, y, width, height, side }: MapNode): { x: number; y: number } {
  if (side === "right") return { x, y: y + height / 2 };
  if (side === "left") return { x: x + width, y: y + height / 2 };
  return { x: x + width / 2, y: side === "down" ? y : y + height };
}

/** The smallest move, with a zoom out if needed and allowed, that brings a rectangle into view. */
export function reveal(view: Viewport, rect: Rect, size: Size, mayZoom: boolean): Viewport {
  const wanted = mayZoom
    ? clamp(scaleToFit(rect, size), Math.min(MIN_AUTO_SCALE, view.scale), view.scale)
    : view.scale;
  const next = zoomAt(
    view,
    wanted / view.scale,
    view.x + rect.x * view.scale,
    view.y + (rect.y + rect.height / 2) * view.scale
  );
  const shift = (start: number, length: number, room: number) => {
    const max = room - MARGIN - length;
    // Too long to fit: show its beginning.
    return max < MARGIN ? MARGIN - start : clamp(start, MARGIN, max) - start;
  };
  next.x += shift(next.x + rect.x * next.scale, rect.width * next.scale, size.width);
  next.y += shift(next.y + rect.y * next.scale, rect.height * next.scale, size.height);
  return next;
}
