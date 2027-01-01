import type { TextDoubt } from "../components/framework/TextDoubtList";
import type { MaterialItem, MaterialKind } from "./materials";

export interface RunItem extends MaterialItem {
  n: number;
  /** An unsure reading waits for the user; the item cannot be approved before that. */
  blocked: boolean;
  doubts: (TextDoubt & { page?: number })[];
  source: MaterialKind;
  key: string;
  workspace_id: string;
  book: string;
  short: string;
  /** Only what the mapping remembers is left of it: it can be rejected but not approved. */
  gone?: boolean;
}

export interface ItemHome {
  cids: string[];
  confident: boolean;
  approved: boolean;
  reason: string;
  dropped: boolean;
  /** With these, every target of an item is approved or rejected on its own. */
  approved_cids?: string[];
  stale_cids?: string[];
  rejected_cids?: string[];
  confident_cids?: string[];
  /** Approved without the user: for the whole item, or by target. */
  auto?: boolean;
  auto_cids?: string[];
  /** What the model said about a target, by target. */
  notes?: Record<string, string>;
}

export type DuplicateAction = "approve" | "reject" | "same" | "differs" | "reopen";

export interface Duplicate {
  id: string;
  ns: number[];
  type: "same" | "differs";
  confident: boolean;
  note: string;
  status: "" | "approved" | "rejected";
  /** Approved without the user. */
  auto?: boolean;
  /** With items the card had before this pass. */
  cross?: boolean;
}
