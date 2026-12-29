import { req, jsonBody } from "./client";
import type { TextDoubt } from "../components/framework/TextDoubtList";
import type { JobRecord } from "./global";
import type { MaterialItem, MaterialKind, MaterialUnitRef } from "./textbook";

export interface KnowledgeCard {
  id: string;
  title: string;
  aliases: string[];
  has_body: boolean;
  is_sample: boolean;
  /** Null when the card was never added to review. */
  review: "active" | "paused" | null;
  /** `child` lists cards one level below this one, `related` cards without a level. */
  branches: { id: string; title: string; kind: "child" | "related"; card_ids: string[] }[];
  workspace_id?: string;
}

export interface KnowledgeWorkspace {
  id: string;
  slug: string;
  title: string;
  subject: string;
  folder_id: string;
  sort_order: number;
  is_default: number | boolean;
  created_at: string;
  updated_at: string;
  card_count?: number;
}

/** Offset of a dragged node from the node it hangs on, and on which side of it. */

export type KnowledgePin = readonly [dx: number, dy: number, side: "right" | "left" | "down" | "up"];

export interface KnowledgeGraph {
  cards: KnowledgeCard[];
  /** Dragged nodes: centre card, then path of the node, then its offset. */
  positions: Record<string, Record<string, KnowledgePin>>;
  workspaces?: KnowledgeWorkspace[];
  active_workspace_id?: string;
}

export interface KnowledgePlacement {
  owner_id: string;
  /** An existing card, or a title that names an existing or a new one. */
  card_id?: string;
  title?: string;
  /** An existing branch, or a title for a new one. */
  branch_id?: string;
  branch_title?: string;
  kind?: "child" | "related";
  /** Moves the card out of this branch. */
  from_branch_id?: string;
  workspace_id?: string;
}

export interface KnowledgeTextHit {
  card_id: string;
  before: string;
  match: string;
  after: string;
  count: number;
}

export interface KnowledgeMergeDedupParent {
  parent_id: string;
  parent_title: string;
  removed_branch_id: string;
  removed_branch_title: string;
  removed_kind: "child" | "related";
  removed_from: "source" | "target";
  kept_branch_id: string;
  kept_branch_title: string;
  kept_kind: "child" | "related";
}

export interface KnowledgeMergeDedupChild {
  card_id: string;
  card_title: string;
  removed_branch_id: string;
  removed_branch_title: string;
  removed_kind: "child" | "related";
  removed_from: "source" | "target";
  kept_branch_id: string;
  kept_branch_title: string;
  kept_kind: "child" | "related";
}

export interface KnowledgeMergeRenamedBranch {
  branch_id: string;
  old_title: string;
  new_title: string;
  kind: "child" | "related";
  conflict_branch_id: string;
  conflict_kind: string;
}

export interface KnowledgeMergeSummary {
  text_action: "concatenated" | "kept_target" | "kept_source" | "both_empty";
  merged_aliases: string[];
  transferred_branches: number;
  deduped_parent_branches: KnowledgeMergeDedupParent[];
  deduped_child_items: KnowledgeMergeDedupChild[];
  renamed_branches: KnowledgeMergeRenamedBranch[];
  migrated_mappings: number;
  deduplicated_mappings: number;
  preserved_versions_count: number;
  warnings?: string[];
}

/** What question sets belong to: one subject of an exam board, a workbook, a topic. */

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

export interface RunCard {
  cid: string;
  title: string;
  aliases: string[];
  parent: string;
  existing_id: string;
  existing_title: string;
  as_new: boolean;
  covers: string;
  ns: number[];
  include: boolean;
  card_id: string;
}

export interface RunCardView extends RunCard {
  body: string;
  draft: null | {
    md: string;
    model: string;
    written: "" | "replace" | "append" | "keep";
    read?: boolean;
    edited?: boolean;
    rendered: string;
    unused: RunItem[];
    unsupported: string[];
    /** Items on the card that the draft was not written from; 0 while the card has no text. */
    outside: number;
    /** Different values for one quantity: how many are shown side by side, and which are not. */
    differs: { shown: number; missing: number[][] };
    /** The draft adds to the text the card has, instead of being a text of its own. */
    update: boolean;
  } & Partial<DraftUpdate>;
}

/** What a draft that adds to a text would do to it, and what the program checked. */

export interface DraftUpdate {
  /** The text it was written for. */
  before: string;
  segments: { kind: "same" | "cited" | "added" | "changed" | "removed"; markdown: string; before: string }[];
  /** The sources of the text so far, and the labels of those that would be gone. */
  kept: { total: number; lost: string[] };
  added: { total: number; used: number };
  /** Items that read differently now, in statements the draft left as they were. */
  changed_left: (RunItem & { was: string })[];
  books: { book: string; total: number; new: number; same: number }[];
  /** The text was changed since, so the draft cannot be written. */
  outdated: boolean;
}

export type CardItemState = "written" | "changed" | "new" | "unused" | "gone";

export interface CardMaterial {
  items: {
    id: string;
    workspace_id: string;
    book: string;
    short: string;
    kind: string;
    page: number;
    text: string;
    state: CardItemState;
  }[];
  counts: Record<CardItemState, number>;
}

export interface CardVersion {
  id: string;
  body: string;
  created_at: string;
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

export type DuplicateAction = "approve" | "reject" | "same" | "differs" | "reopen";

export interface MappingRun {
  id: string;
  /** After approving: the items left out because their text is unchecked. */
  skipped?: number;
  sections: { workspace_id: string; book: string; key: string; code: string; title: string; count: number }[];
  chat: { role: "ai" | "user"; text: string; cards?: RunCard[]; applied?: boolean | null }[];
  confirmed: boolean;
  assigned: boolean;
  assignments: Record<string, ItemHome>;
  duplicates: Duplicate[];
  items: RunItem[];
  /** Items the cards had before, which repeats refer to. */
  others: RunItem[];
  /** Set for a pass that only brings the text of one card up to date. */
  update_of: string;
  missing: number;
  /** How much of what waits is certain enough to be confirmed by the rule. */
  by_rule: number;
  cards: RunCardView[];
}

export interface MappingRunSummary {
  id: string;
  created_at: string;
  sections: string[];
  confirmed: boolean;
  items: number;
  cards: number;
  assigned: boolean;
  /** Items with a proposed home that nobody approved yet. */
  waiting: number;
  drafts: number;
  written: number;
  /** The card, if the pass only brings its text up to date. */
  update_of: string;
  /** The model and time of the last call of each step; empty for passes from before this was kept. */
  steps: Partial<Record<"card" | "assign" | "draft", { model: string; seconds: number }>>;
}

export interface KnowledgeAgentGuardrails {
  cross_workspace_search_enabled: boolean;
  cross_workspace_search_limit: number;
  cross_workspace_read_mode: "capped_auto" | "always_ask" | "disabled";
  cross_workspace_read_max_cards: number;
  cross_workspace_read_max_chars: number;
  cross_workspace_write_mode: "ask" | "disabled" | "auto";
  material_search_limit: number;
  material_read_max_chars: number;
  focus_max_open_cards: number;
}

export const DEFAULT_KNOWLEDGE_AGENT_GUARDRAILS: KnowledgeAgentGuardrails = {
  cross_workspace_search_enabled: true,
  cross_workspace_search_limit: 10,
  cross_workspace_read_mode: "capped_auto",
  cross_workspace_read_max_cards: 3,
  cross_workspace_read_max_chars: 4000,
  cross_workspace_write_mode: "ask",
  material_search_limit: 12,
  material_read_max_chars: 4000,
  focus_max_open_cards: 4,
};

export interface MappingSettings {
  settings: Record<string, string | boolean | number | Record<string, unknown>> & {
    book_names?: Record<string, string>;
    agent_guardrails?: Partial<KnowledgeAgentGuardrails>;
  };
  defaults: Record<"card" | "assign" | "draft", string>;
  /** The books on the cards; `short` is what citations call them. */
  books: { id: string; title: string; short: string }[];
}

const MAPPING_API = "/api/knowledge/mapping";
const runUrl = (id: string) => `${MAPPING_API}/runs/${encodeURIComponent(id)}`;

export const knowledgeApi = {
  getMappingSettings: () => req<MappingSettings>(`${MAPPING_API}/settings`),
  saveMappingSettings: (
    patch: Record<
      string,
      string | boolean | number | Record<string, string> | Partial<KnowledgeAgentGuardrails>
    >
  ) => req<MappingSettings>(`${MAPPING_API}/settings`, jsonBody("PUT", patch)),
  listMappingRuns: () => req<MappingRunSummary[]>(`${MAPPING_API}/runs`),
  createMappingRun: (sections: MaterialUnitRef[]) =>
    req<{ run_id: string }>(`${MAPPING_API}/runs`, jsonBody("POST", { sections })),
  getMappingRun: (id: string) => req<MappingRun>(runUrl(id)),
  deleteMappingRun: (id: string) => req<{ deleted: boolean }>(runUrl(id), { method: "DELETE" }),
  proposeRunCards: (id: string) => req<JobRecord>(`${runUrl(id)}/cards/propose`, { method: "POST" }),
  saveRunCards: (id: string, cards: RunCard[]) =>
    req<MappingRun>(`${runUrl(id)}/cards`, jsonBody("PUT", { cards })),
  sendRunChat: (id: string, message: string) =>
    req<JobRecord>(`${runUrl(id)}/chat`, jsonBody("POST", { message })),
  decideRunChat: (id: string, index: number, apply: boolean) =>
    req<MappingRun>(`${runUrl(id)}/chat/${index}`, jsonBody("POST", { apply })),
  confirmRunCards: (id: string) => req<{ run: MappingRun }>(`${runUrl(id)}/confirm`, { method: "POST" }),
  assignRunItems: (id: string) => req<JobRecord>(`${runUrl(id)}/assign`, { method: "POST" }),
  changeRunHomes: (
    id: string,
    body: { action: "approve" | "remove" | "set" | "drop" | "restore" | "reopen"; numbers: number[]; cids?: string[]; cid?: string }
  ) => req<MappingRun>(`${runUrl(id)}/homes`, jsonBody("POST", body)),
  addRunCard: (id: string, title: string, numbers: number[]) =>
    req<MappingRun>(`${runUrl(id)}/new-card`, jsonBody("POST", { title, numbers })),
  changeRunDuplicates: (id: string, ids: string[], action: DuplicateAction) =>
    req<MappingRun>(`${runUrl(id)}/duplicates`, jsonBody("POST", { ids, action })),
  confirmRunByRule: (id: string) => req<MappingRun>(`${runUrl(id)}/confirm-by-rule`, { method: "POST" }),
  writeRunDraft: (id: string, cid: string, feedback = "") =>
    req<JobRecord>(`${runUrl(id)}/drafts/${cid}`, jsonBody("POST", { feedback })),
  writeRunDraftsBatch: (
    id: string,
    body: { cids?: string[]; feedback?: string; only_missing?: boolean } = {}
  ) => req<JobRecord>(`${runUrl(id)}/drafts/write-batch`, jsonBody("POST", body)),
  applyManyDrafts: (id: string, cids: string[]) =>
    req<MappingRun & { written_count: number; skipped_existing: string[] }>(
      `${runUrl(id)}/drafts/apply-many`,
      jsonBody("POST", { cids })
    ),
  editRunDraft: (id: string, cid: string, markdown: string) =>
    req<MappingRun>(`${runUrl(id)}/drafts/${cid}`, jsonBody("PUT", { markdown })),
  markDraftRead: (id: string, cid: string) =>
    req<MappingRun>(`${runUrl(id)}/drafts/${cid}/read`, { method: "POST" }),
  decideRunDraft: (id: string, cid: string, mode: "replace" | "append" | "keep") =>
    req<MappingRun>(`${runUrl(id)}/drafts/${cid}/write`, jsonBody("POST", { mode })),
  getKnowledgeGraph: () => req<KnowledgeGraph>("/api/knowledge/graph"),
  getKnowledgeCard: (cardId: string) =>
    req<{ id: string; title: string; aliases: string[]; body: string }>(
      `/api/knowledge/cards/${encodeURIComponent(cardId)}`
    ),
  setKnowledgeCardReview: (cardId: string, action: "add" | "pause") =>
    req<KnowledgeGraph>(
      `/api/knowledge/cards/${encodeURIComponent(cardId)}/review`,
      jsonBody("POST", { action })
    ),
  addKnowledgeBranchToReview: (branchId: string) =>
    req<{ added: string[]; without_text: number; graph: KnowledgeGraph }>(
      `/api/knowledge/branches/${encodeURIComponent(branchId)}/review`,
      { method: "POST" }
    ),
  pauseKnowledgeReviews: (cardIds: string[]) =>
    req<KnowledgeGraph>("/api/knowledge/review/pause", jsonBody("POST", { card_ids: cardIds })),
  getMaterialChanges: () =>
    req<Record<string, Pick<CardMaterial["counts"], "changed" | "new" | "gone">>>("/api/knowledge/material-changes"),
  getCardMaterial: (cardId: string) =>
    req<CardMaterial>(`/api/knowledge/cards/${encodeURIComponent(cardId)}/material`),
  settleCardMaterial: (cardId: string) =>
    req<CardMaterial>(`/api/knowledge/cards/${encodeURIComponent(cardId)}/material/settle`, { method: "POST" }),
  updateCardText: (cardId: string) =>
    req<{ run_id: string }>(`${MAPPING_API}/cards/${encodeURIComponent(cardId)}/update`, { method: "POST" }),
  listCardVersions: (cardId: string) =>
    req<CardVersion[]>(`/api/knowledge/cards/${encodeURIComponent(cardId)}/versions`),
  restoreCardVersion: (cardId: string, versionId: string) =>
    req<{ body: string }>(
      `/api/knowledge/cards/${encodeURIComponent(cardId)}/versions/${encodeURIComponent(versionId)}/restore`,
      { method: "POST" }
    ),
  searchKnowledgeTexts: (q: string) =>
    req<KnowledgeTextHit[]>(`/api/knowledge/search?q=${encodeURIComponent(q)}`),
  getKnowledgeCardBody: (cardId: string) =>
    req<{ body: string }>(`/api/knowledge/cards/${encodeURIComponent(cardId)}/body`),
  saveKnowledgeCardBody: (cardId: string, body: string, expectedBody?: string) =>
    req<{ body: string }>(`/api/knowledge/cards/${encodeURIComponent(cardId)}/body`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(
        expectedBody !== undefined ? { body, expected_body: expectedBody } : { body }
      ),
    }),
  createKnowledgeCard: (title: string, workspace_id?: string) =>
    req<KnowledgeGraph & { card_id: string }>(
      "/api/knowledge/cards",
      jsonBody("POST", { title, workspace_id })
    ),
  listKnowledgeWorkspaces: () => req<KnowledgeWorkspace[]>("/api/knowledge/workspaces"),
  getKnowledgeWorkspace: (workspaceId: string) =>
    req<KnowledgeWorkspace>(`/api/knowledge/workspaces/${encodeURIComponent(workspaceId)}`),
  createKnowledgeWorkspace: (payload: { title: string; slug?: string; subject?: string; folder_id?: string }) =>
    req<KnowledgeWorkspace>("/api/knowledge/workspaces", jsonBody("POST", payload)),
  updateKnowledgeWorkspace: (
    workspaceId: string,
    payload: {
      title?: string;
      slug?: string;
      subject?: string;
      folder_id?: string;
      sort_order?: number;
      is_default?: boolean;
    }
  ) =>
    req<KnowledgeWorkspace>(
      `/api/knowledge/workspaces/${encodeURIComponent(workspaceId)}`,
      jsonBody("PATCH", payload)
    ),
  deleteKnowledgeWorkspace: (workspaceId: string) =>
    req<{ deleted: boolean; workspace_id: string; archived_to: string }>(
      `/api/knowledge/workspaces/${encodeURIComponent(workspaceId)}`,
      { method: "DELETE" }
    ),
  setDefaultKnowledgeWorkspace: (workspaceId: string) =>
    req<KnowledgeWorkspace>(
      `/api/knowledge/workspaces/${encodeURIComponent(workspaceId)}`,
      jsonBody("PATCH", { is_default: true })
    ),
  moveKnowledgeCard: (cardId: string, targetWorkspaceId: string) =>
    req<KnowledgeGraph>(
      `/api/knowledge/cards/${encodeURIComponent(cardId)}/move`,
      jsonBody("POST", { target_workspace_id: targetWorkspaceId })
    ),
  moveKnowledgeCardsBulk: (cardIds: string[], targetWorkspaceId: string) =>
    req<KnowledgeGraph>(
      `/api/knowledge/workspaces/${encodeURIComponent(targetWorkspaceId)}/cards/move`,
      jsonBody("POST", { card_ids: cardIds })
    ),
  renameKnowledgeCard: (cardId: string, title: string, aliases: string[]) =>
    req<KnowledgeGraph>(
      `/api/knowledge/cards/${encodeURIComponent(cardId)}`,
      jsonBody("PATCH", { title, aliases })
    ),
  deleteKnowledgeCard: (cardId: string) =>
    req<KnowledgeGraph & { undo_token: string }>(`/api/knowledge/cards/${encodeURIComponent(cardId)}`, {
      method: "DELETE",
    }),
  restoreKnowledgeCard: (undoToken: string) =>
    req<KnowledgeGraph>("/api/knowledge/cards/restore", jsonBody("POST", { undo_token: undoToken })),
  mergeKnowledgeCard: (cardId: string, into: string) =>
    req<KnowledgeGraph & { merge_summary?: KnowledgeMergeSummary }>(
      `/api/knowledge/cards/${encodeURIComponent(cardId)}/merge`,
      jsonBody("POST", { into })
    ),
  placeKnowledgeCard: (placement: KnowledgePlacement) =>
    req<KnowledgeGraph & { card_id: string }>(
      "/api/knowledge/placements",
      jsonBody("POST", placement)
    ),
  createKnowledgeBranch: (cardId: string, title: string, kind: "child" | "related" = "child") =>
    req<KnowledgeGraph & { branch_id: string }>(
      `/api/knowledge/cards/${encodeURIComponent(cardId)}/branches`,
      jsonBody("POST", { title, kind })
    ),
  updateKnowledgeBranch: (branchId: string, patch: { title?: string; kind?: "child" | "related" }) =>
    req<KnowledgeGraph>(
      `/api/knowledge/branches/${encodeURIComponent(branchId)}`,
      jsonBody("PATCH", patch)
    ),
  reorderKnowledgeBranches: (cardId: string, branchIds: string[]) =>
    req<KnowledgeGraph>(
      `/api/knowledge/cards/${encodeURIComponent(cardId)}/branches/order`,
      jsonBody("PUT", { branch_ids: branchIds })
    ),
  renameKnowledgeBranch: (branchId: string, title: string) =>
    req<KnowledgeGraph>(
      `/api/knowledge/branches/${encodeURIComponent(branchId)}`,
      jsonBody("PATCH", { title })
    ),
  deleteKnowledgeBranch: (branchId: string) =>
    req<KnowledgeGraph>(`/api/knowledge/branches/${encodeURIComponent(branchId)}`, {
      method: "DELETE",
    }),
  removeFromKnowledgeBranch: (branchId: string, cardId: string) =>
    req<KnowledgeGraph>(
      `/api/knowledge/branches/${encodeURIComponent(branchId)}/cards/${encodeURIComponent(cardId)}`,
      { method: "DELETE" }
    ),
  saveKnowledgePosition: (centerId: string, nodeKey: string, [dx, dy, side]: KnowledgePin) =>
    req<{ saved: boolean }>(
      `/api/knowledge/cards/${encodeURIComponent(centerId)}/positions`,
      jsonBody("PUT", { node_key: nodeKey, dx, dy, side })
    ),
  resetKnowledgePositions: (centerId: string, keepSides = true) =>
    req<KnowledgeGraph>(
      `/api/knowledge/cards/${encodeURIComponent(centerId)}/positions${keepSides ? "?keep_sides=1" : ""}`,
      { method: "DELETE" }
    ),
  addKnowledgeSample: () =>
    req<{ created: number }>("/api/knowledge/sample", { method: "POST" }),
  removeKnowledgeSample: () =>
    req<{ deleted: number }>("/api/knowledge/sample", { method: "DELETE" }),
  uploadCardAsset: async (cardId: string, file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return req<{ filename: string; url: string }>(
      `/api/knowledge/cards/${encodeURIComponent(cardId)}/assets`,
      { method: "POST", body: fd }
    );
  },
  cropCardAsset: (cardId: string, crop: { workspace_id: string; page: number; rect: number[] }) =>
    req<{ filename: string; url: string; book_short: string; citation: string }>(
      `/api/knowledge/cards/${encodeURIComponent(cardId)}/assets`,
      jsonBody("POST", crop)
    ),
  splitCardPreview: (cardId: string, mode: "headings" | "ai" | "manual", runId?: string) =>
    req<SplitPreviewResult>(
      `/api/knowledge/cards/${encodeURIComponent(cardId)}/split/preview`,
      jsonBody("POST", { mode, run_id: runId })
    ),
  splitCardApply: (cardId: string, payload: SplitApplyPayload, runId?: string) =>
    req<{ card_id: string; children: { id: string; title: string }[]; ok: boolean }>(
      `/api/knowledge/cards/${encodeURIComponent(cardId)}/split/apply`,
      jsonBody("POST", { ...payload, run_id: runId })
    ),
  renameRunCard: (runId: string, cid: string, title: string) =>
    req<MappingRun>(
      `/api/knowledge/mapping/runs/${encodeURIComponent(runId)}/cards/${encodeURIComponent(cid)}/rename`,
      jsonBody("POST", { title })
    ),
};

export interface SplitChildPreview {
  temp_id: string;
  title: string;
  body: string;
  items: number[];
  name_conflict?: boolean;
}

export interface SplitPreviewResult {
  card_id: string;
  card_title: string;
  source_body?: string;
  parent_summary: string;
  parent_items: number[];
  children: SplitChildPreview[];
  all_items: { n: number; text: string; short: string; page: number; workspace_id?: string; id?: string }[];
}

export interface SplitApplyPayload {
  parent_summary: string;
  parent_items: number[];
  children: {
    title: string;
    body: string;
    items: number[];
  }[];
  branch_title?: string;
}

