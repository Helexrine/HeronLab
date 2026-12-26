import type { ReactNode } from "react";

/** One entry of a map and its outline. The framework knows nothing else about a module's content. */
export interface MapItem {
  id: string;
  title: string;
  /** Other names, for the search and the hint of a row. */
  aliases?: string[];
  /** Named groups of other items. `child` entries are below the item, `related` ones only linked. */
  branches: { id: string; title: string; kind: "child" | "related"; itemIds: string[] }[];
  /** Whether there is content to open. */
  hasBody: boolean;
  /** A second line on the node; `good`, `warn` and `bad` also colour its left edge. */
  badge?: { text: string; tone: "good" | "warn" | "bad" | "plain" };
  /** A small icon of the module's own, shown on the node and on the row. */
  mark?: ReactNode;
  /** A line of grey text above the title, indicating context or group. */
  eyebrow?: string;
}

/** The module's own words for its items. */
export interface MapLabels {
  /** The outline's view of the item in the centre, next to "all". */
  current: string;
  /** Heading of the items above the one in the centre. */
  upper: string;
  /** Heading of the items that link to the centre without being above it. */
  linkedFrom: string;
  noneBelow: string;
  noMatch: string;
  /** The choice of the filter that hides nothing, and the name of that filter. */
  allItems: string;
  scope: string;
  /** Needed with `onAdd`. */
  addItem?: string;
  /** Needed with `onCreate`. */
  newItem?: string;
  /** Needed with `onCreateBranch`. */
  newBranch?: string;
  /** Needed with `onDrop`: keeping a dragged item at its old place as well. */
  alsoHere?: string;
}

/** An item with the searched words in its text, and the words around them. */
export interface TextHit {
  id: string;
  before: string;
  match: string;
  after: string;
}
