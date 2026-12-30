import { req, jsonBody } from "./client";
import type { JobRecord } from "./global";
import type { ReviewState } from "./review";

export interface QuizDimensionSpec {
  key: string;
  label: string;
}

export type QuizPlayModeId =
  | "sequential_card"
  | "list_fill"
  | "visual_grid_match"
  | "visual_grid_recall"
  | "flash";

export type QuizFlagReason =
  | "name_visible"
  | "mechanism"
  | "bad_crop"
  | "wrong_reaction"
  | "other";

export interface QuizFlashState {
  item_id: string;
  last_result: "" | "known" | "unknown";
  seen_count: number;
  last_reviewed_at: string;
  flagged: boolean;
  reasons: QuizFlagReason[];
  note: string;
  flagged_at: string;
}

export interface QuizFlashExport {
  name: string;
  path: string;
}

export interface QuizToolSettings {
  default_shuffle: boolean;
  auto_advance_on_locate_correct: boolean;
  default_visual_play_mode?: QuizPlayModeId;
  sequential_max_retries?: number;
  allow_fuzzy_spelling?: boolean;
}

export interface QuizDeckSummary {
  id: string;
  slug: string;
  title: string;
  description: string;
  question_type: string;
  source_type: string;
  source_ref: string;
  version: number;
  workspace_path: string;
  folder_id?: string;
  sort_order?: number;
  tags: string[];
  meta?: Record<string, unknown>;
  status: string;
  dimensions?: QuizDimensionSpec[];
  item_count: number;
  /** Any item has a picture or a chemical structure. */
  has_visual?: boolean;
  /** Items currently under review, and those whose review is paused. */
  review_count?: number;
  paused_count?: number;
  attempt_count?: number;
  last_attempt_at?: string;
  created_at: string;
  updated_at: string;
}

export interface QuizItemRecord {
  id: string;
  deck_id: string;
  section_title: string;
  section_order: number;
  item_order: number;
  prompt: string;
  answer_canonical: string;
  aliases: string[];
  payload: Record<string, unknown>;
  asset_ref: string;
  card_id: string;
  has_card: boolean;
  review?: ReviewState | null;
  created_at?: string;
  updated_at?: string;
}

export interface QuizAnswerCheckResult {
  correct: boolean;
  matched_answer: string;
  normalized_input: string;
  expected_canonical: string;
  match_type: "exact" | "alias" | "fuzzy" | "ambiguous" | "none";
  similarity: number;
  feedback: string;
  item_id: string;
  deck_id: string;
  aliases: string[];
  card_id: string;
  has_card: boolean;
  explanation: string;
  dimension_key?: string | null;
  review: ReviewState | null;
}

export interface QuizAttemptRecord {
  id: string;
  deck_id: string;
  mode: string;
  score: number;
  total: number;
  duration_sec: number;
  detail: Record<string, unknown>;
  created_at: string;
}

export interface QuizValidationIssue {
  level: "error" | "warning";
  path: string;
  code: string;
  message: string;
}

export interface QuizValidationResult {
  valid: boolean;
  errors: QuizValidationIssue[];
  warnings: QuizValidationIssue[];
  summary: Record<string, unknown>;
}

export interface QuizIngestionResult {
  mode: "draft" | "commit";
  status: string;
  deck_id: string;
  slug: string;
  version: number;
  draft_id: string;
  audit_id: string;
  items_imported: number;
  cards_upserted: number;
  cards_linked: number;
  warnings: QuizValidationIssue[];
}

export interface QuizDraftRecord {
  id: string;
  source_type: string;
  title: string;
  payload: Record<string, unknown>;
  warnings: QuizValidationIssue[];
  status: "pending" | "committed" | "discarded";
  created_at: string;
  updated_at: string;
}

export interface QuizMatchInputResult {
  item_id?: string;
  item?: QuizItemRecord | null;
  item_ids?: string[];
  matched_item_ids?: string[];
  matched_items?: Array<QuizItemRecord | { id?: string; item_id?: string } | string>;
  matches?: Array<{ id?: string; item_id?: string; [key: string]: unknown }>;
  has_longer?: boolean;
  [key: string]: unknown;
}

export interface QuizImporterDraftResult {
  draft_id: string;
  status?: string;
  title?: string;
  item_count?: number;
  items_imported?: number;
  items_count?: number;
  cards_upserted?: number;
  cards_linked?: number;
  cards_count?: number;
  pages_processed?: number;
  ocr_used?: boolean;
  parser?: string;
  has_svg?: boolean;
  missing_pictures?: number;
  warnings?: Array<string | QuizValidationIssue | { path?: string; message?: string }>;
  summary?: Record<string, unknown>;
}

export interface QuizPrivateCard {
  id: string;
  card_type: "word" | "country" | "generic";
  canonical_name: string;
  disambiguation_hint: string;
  structured: Record<string, unknown>;
  body_md: string;
  aliases: Array<{ alias_raw: string; alias_norm: string; priority: number }>;
  created_at: string;
  updated_at: string;
}

const flashUrl = (deckId: string, rest = "") =>
  `/api/modules/quiz/decks/${encodeURIComponent(deckId)}/flash${rest}`;

export const quizApi = {
  listQuizFlashStates: (deckId: string) =>
    req<{ states: QuizFlashState[] }>(flashUrl(deckId)),
  recordQuizFlashResult: (deckId: string, itemId: string, result: "known" | "unknown") =>
    req<QuizFlashState>(
      flashUrl(deckId, "/result"),
      jsonBody("POST", { item_id: itemId, result })
    ),
  flagQuizFlashItem: (deckId: string, itemId: string, reasons: QuizFlagReason[], note: string) =>
    req<QuizFlashState>(
      flashUrl(deckId, "/flag"),
      jsonBody("POST", { item_id: itemId, reasons, note })
    ),
  unflagQuizFlashItem: (deckId: string, itemId: string) =>
    req<QuizFlashState>(flashUrl(deckId, `/flag/${encodeURIComponent(itemId)}`), {
      method: "DELETE",
    }),
  listQuizFlashExports: (deckId: string) =>
    req<{ exports: QuizFlashExport[] }>(flashUrl(deckId, "/exports")),
  exportQuizFlagged: (deckId: string) =>
    req<{ name: string; path: string; count: number }>(flashUrl(deckId, "/exports"), {
      method: "POST",
    }),
  openQuizFlashExport: (deckId: string, name: string) =>
    req<{ opened: boolean }>(flashUrl(deckId, "/exports/open"), jsonBody("POST", { name })),
  applyQuizFlashFixes: (deckId: string, name: string) =>
    req<{ updated: number; skipped: number; backup: string | null }>(
      flashUrl(deckId, "/exports/apply"),
      jsonBody("POST", { name })
    ),
  getQuizSettings: () => req<QuizToolSettings>("/api/modules/quiz/settings"),
  updateQuizSettings: (body: Partial<QuizToolSettings>) =>
    req<QuizToolSettings>("/api/modules/quiz/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  listQuizDecks: () => req<QuizDeckSummary[]>("/api/modules/quiz/decks"),
  getQuizDeck: (deckId: string) =>
    req<QuizDeckSummary>(`/api/modules/quiz/decks/${encodeURIComponent(deckId)}`),
  moveQuizDecks: (deckIds: string[], folderId: string) =>
    req<{ moved: number; deck_ids: string[]; folder_id: string }>(
      "/api/modules/quiz/decks/move",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ deck_ids: deckIds, folder_id: folderId }),
      }
    ),
  batchArchiveQuizDecks: (deckIds: string[]) =>
    req<{
      archived_count: number;
      archived: Array<{ id: string; archived_to: string }>;
      not_found: string[];
      errors: Array<{ id: string; error: string }>;
    }>("/api/modules/quiz/decks/batch-archive", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ deck_ids: deckIds }),
    }),
  createQuizDeck: (body: {
    title: string;
    description?: string;
    question_type?: string;
    tags?: string[];
    meta?: Record<string, unknown>;
  }) =>
    req<QuizDeckSummary>("/api/modules/quiz/decks", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  updateQuizDeck: (
    deckId: string,
    body: {
      title?: string;
      description?: string;
      tags?: string[];
      meta?: Record<string, unknown>;
    }
  ) =>
    req<QuizDeckSummary>(`/api/modules/quiz/decks/${encodeURIComponent(deckId)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  deleteQuizDeck: (deckId: string) =>
    req<{ deleted: boolean; id: string; archived_to: string }>(
      `/api/modules/quiz/decks/${encodeURIComponent(deckId)}`,
      { method: "DELETE" }
    ),
  exportQuizDeck: (deckId: string, includeCards = true) =>
    req<Record<string, unknown>>(
      `/api/modules/quiz/decks/${encodeURIComponent(deckId)}/export?include_cards=${includeCards ? "true" : "false"}`
    ),
  listQuizDeckItems: (deckId: string) =>
    req<{ deck_id: string; items: QuizItemRecord[]; dimensions?: QuizDimensionSpec[] }>(
      `/api/modules/quiz/decks/${encodeURIComponent(deckId)}/items`
    ),
  createQuizDeckItem: (
    deckId: string,
    body: {
      section_title?: string;
      section_order?: number;
      item_order?: number;
      prompt: string;
      answer_canonical: string;
      aliases?: string[];
      payload?: Record<string, unknown>;
      asset_ref?: string;
      card_id?: string;
    }
  ) =>
    req<QuizItemRecord>(
      `/api/modules/quiz/decks/${encodeURIComponent(deckId)}/items`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }
    ),
  updateQuizDeckItem: (
    deckId: string,
    itemId: string,
    body: {
      section_title?: string;
      section_order?: number;
      item_order?: number;
      prompt?: string;
      answer_canonical?: string;
      aliases?: string[];
      payload?: Record<string, unknown>;
      asset_ref?: string;
      card_id?: string;
    }
  ) =>
    req<QuizItemRecord>(
      `/api/modules/quiz/decks/${encodeURIComponent(deckId)}/items/${encodeURIComponent(itemId)}`,
      {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }
    ),
  deleteQuizDeckItem: (deckId: string, itemId: string) =>
    req<{ deleted: boolean; item_id?: string; id?: string; undo_token: string }>(
      `/api/modules/quiz/decks/${encodeURIComponent(deckId)}/items/${encodeURIComponent(itemId)}`,
      { method: "DELETE" }
    ),
  restoreQuizDeckItem: (deckId: string, undoToken: string) =>
    req<{ restored: boolean; item_id: string }>(
      `/api/modules/quiz/decks/${encodeURIComponent(deckId)}/items/restore`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ undo_token: undoToken }),
      }
    ),
  matchQuizDeckInput: (
    deckId: string,
    userInput: string,
    answeredItemIds?: string[],
    options?: { dimension_key?: string; exact_only?: boolean }
  ) =>
    req<QuizMatchInputResult>(
      `/api/modules/quiz/decks/${encodeURIComponent(deckId)}/match-input`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          user_input: userInput,
          answered_item_ids: answeredItemIds,
          ...options,
        }),
      }
    ),
  fetchJetPunkUrl: (body: { url: string; title?: string; tags?: string[] }) =>
    req<QuizImporterDraftResult>("/api/modules/quiz/importers/jetpunk/fetch-url", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  importJetPunkLocal: (body: {
    file_path?: string;
    svg_path?: string;
    html_content?: string;
    filename?: string;
    source_url?: string;
    title?: string;
    tags?: string[];
  }) =>
    req<QuizImporterDraftResult>("/api/modules/quiz/importers/jetpunk/import-local", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  importWordbookLocal: (body: {
    file_path: string;
    title?: string | null;
    tags?: string[];
    ocr_profile_id?: string;
    llm_profile_id?: string;
    max_pages?: number | null;
  }) =>
    req<JobRecord>("/api/modules/quiz/importers/wordbook/import-local", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  checkQuizAnswer: (
    deckId: string,
    itemId: string,
    userInput: string,
    dimensionKey?: string
  ) =>
    req<QuizAnswerCheckResult>(
      `/api/modules/quiz/decks/${encodeURIComponent(deckId)}/check-answer`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(
          dimensionKey
            ? { item_id: itemId, user_input: userInput, dimension_key: dimensionKey }
            : { item_id: itemId, user_input: userInput }
        ),
      }
    ),
  createQuizAttempt: (
    deckId: string,
    body: {
      mode?: string;
      score: number;
      total: number;
      duration_sec: number;
      detail?: Record<string, unknown>;
    }
  ) =>
    req<QuizAttemptRecord>(
      `/api/modules/quiz/decks/${encodeURIComponent(deckId)}/attempts`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }
    ),
  listQuizAttempts: (deckId: string, limit = 20) =>
    req<{ attempts: QuizAttemptRecord[] }>(
      `/api/modules/quiz/decks/${encodeURIComponent(deckId)}/attempts?limit=${limit}`
    ),
  getQuizItem: (itemId: string) =>
    req<{ item: QuizItemRecord; deck: QuizDeckSummary; dimensions: QuizDimensionSpec[] }>(
      `/api/modules/quiz/items/${encodeURIComponent(itemId)}`
    ),
  changeQuizReview: (
    action: "add" | "pause" | "resume",
    target: { deck_ids?: string[]; item_ids?: string[] }
  ) =>
    req<{ changed: string[]; added: number; resumed: number; existing: number }>(
      "/api/modules/quiz/review",
      jsonBody("POST", { action, ...target })
    ),
  importLocalQuizZip: (path: string, conflictPolicy: "reject" | "create_new") =>
    req<QuizIngestionResult>(
      "/api/modules/quiz/importers/zip/local",
      jsonBody("POST", { path, conflict_policy: conflictPolicy })
    ),
  uploadQuizZip: (file: File, conflictPolicy: "reject" | "create_new") => {
    const form = new FormData();
    form.append("file", file);
    form.append("conflict_policy", conflictPolicy);
    return req<QuizIngestionResult>("/api/modules/quiz/importers/zip/upload", {
      method: "POST",
      body: form,
    });
  },
  readLocalQuizJson: (path: string) =>
    req<{ path: string; content: string; payload: Record<string, unknown> }>(
      "/api/modules/quiz/importers/json/read-local",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path }),
      }
    ),
  validateQuizImport: (payload: Record<string, unknown>) =>
    req<QuizValidationResult>("/api/modules/quiz/import/validate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ payload }),
    }),
  ingestQuizImport: (body: {
    payload: Record<string, unknown>;
    mode: "draft" | "commit";
    conflict_policy?: "reject" | "create_new" | "new_version";
  }) =>
    req<QuizIngestionResult>("/api/modules/quiz/import/ingest", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  listQuizDrafts: (status?: string) =>
    req<{ drafts: QuizDraftRecord[] }>(
      `/api/modules/quiz/drafts${status ? `?status=${encodeURIComponent(status)}` : ""}`
    ),
  getQuizDraft: (draftId: string) =>
    req<QuizDraftRecord>(`/api/modules/quiz/drafts/${encodeURIComponent(draftId)}`),
  updateQuizDraft: (
    draftId: string,
    body: { title?: string; payload?: Record<string, unknown> }
  ) =>
    req<QuizDraftRecord>(`/api/modules/quiz/drafts/${encodeURIComponent(draftId)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  commitQuizDraft: (
    draftId: string,
    conflictPolicy: "reject" | "create_new" | "new_version" = "reject"
  ) =>
    req<QuizIngestionResult>(
      `/api/modules/quiz/drafts/${encodeURIComponent(draftId)}/commit`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ conflict_policy: conflictPolicy }),
      }
    ),
  discardQuizDraft: (draftId: string) =>
    req<QuizDraftRecord>(`/api/modules/quiz/drafts/${encodeURIComponent(draftId)}`, {
      method: "DELETE",
    }),
  getQuizCard: (cardId: string) =>
    req<QuizPrivateCard>(`/api/modules/quiz/cards/${encodeURIComponent(cardId)}`),
  upsertQuizCard: (body: {
    id?: string;
    card_type?: "word" | "country" | "generic";
    canonical_name: string;
    disambiguation_hint?: string;
    aliases?: string[];
    structured?: Record<string, unknown>;
    body_md?: string;
  }) =>
    req<QuizPrivateCard>("/api/modules/quiz/cards/upsert", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
};
