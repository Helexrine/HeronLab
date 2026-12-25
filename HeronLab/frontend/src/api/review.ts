import { req, jsonBody } from "./client";

export interface ReviewState {
  status: "active" | "paused";
  reps: number;
  due_at: string;
}

export interface ReviewSettings {
  new_per_day: number;
  review_per_day: number;
  day_start_hour: number;
  retention_percent: number;
  maximum_interval: number;
  reminder_enabled: boolean;
  mix: boolean;
  show_suggested_scoring: boolean;
  suggest_on_correct: "good" | "hard";
  suggest_on_wrong: "again" | "hard";
  disabled_sources: string[];
}

export type ReviewMode = "recall" | "answer";

export interface ReviewOverview {
  total: number;
  groups: Array<{
    module_id: string;
    group_id: string;
    title: string;
    mode: ReviewMode;
    titles: string[];
    details: string[];
    due: number;
    new: number;
  }>;
  old: { done: number; total: number };
  new: { done: number; total: number; limit: number };
  forecast: Array<{ date: string; count: number }>;
  sources: Array<{
    module_id: string;
    mode: ReviewMode;
    items: number;
    groups: number;
    enabled: boolean;
  }>;
}

export interface ReviewQueueItem {
  module_id: string;
  item_id: string;
  mode: ReviewMode;
  title: string;
  group_id: string;
  group_title: string;
  detail: string;
  /** The module's review face can show this item as a row of a list. */
  listable: boolean;
  /** A list shows it in the image grid of its group. */
  tile: boolean;
  reps: number;
  /** Seconds until the item would come back, by rating "1" | "2" | "3". */
  intervals: Record<string, number>;
}

export interface ReviewItemRow {
  module_id: string;
  item_id: string;
  title: string;
  group_id: string;
  group_title: string;
  status: "active" | "paused";
  due_at: string | null;
  /** Review days from today, below zero when overdue; null for a new item. */
  due_in: number | null;
  reps: number;
  lapses: number;
}

export type ReviewBatchAction = "pause" | "resume" | "remove" | "due_today";

export interface ReviewQueue {
  items: ReviewQueueItem[];
  done: number;
}

const reviewQuery = (modules: string[]) =>
  modules.map((id) => `modules=${encodeURIComponent(id)}`).join("&");

export const reviewApi = {
  getReviewSettings: () => req<ReviewSettings>("/api/modules/review/settings"),
  saveReviewSettings: (settings: ReviewSettings) =>
    req<ReviewSettings>("/api/modules/review/settings", jsonBody("PUT", settings)),
  getReviewOverview: (modules: string[]) =>
    req<ReviewOverview>(`/api/modules/review/overview?${reviewQuery(modules)}`),
  getReviewItems: (modules: string[]) =>
    req<{ items: ReviewItemRow[] }>(`/api/modules/review/items?${reviewQuery(modules)}`),
  batchReview: (action: ReviewBatchAction, items: { module_id: string; item_id: string }[]) =>
    req<{ changed: number; undo: unknown }>(
      "/api/modules/review/batch",
      jsonBody("POST", { action, items })
    ),
  undoReviewBatch: (undo: unknown) =>
    req<{ undone: boolean }>("/api/modules/review/batch/undo", jsonBody("POST", undo)),
  getReviewQueue: (modules: string[], only?: { module: string; group: string }) =>
    req<ReviewQueue>(
      `/api/modules/review/queue?${reviewQuery(modules)}` +
        (only
          ? `&module=${encodeURIComponent(only.module)}&group=${encodeURIComponent(only.group)}`
          : "")
    ),
  rateReview: (body: { module_id: string; item_id: string; rating: 1 | 2 | 3; reps: number; batch?: string }) =>
    req<{ rated: boolean }>("/api/modules/review/rate", jsonBody("POST", body)),
  undoReview: (modules: string[], only?: { module: string; group: string }) =>
    req<{ items: { module_id: string; item_id: string }[]; title: string }>(
      "/api/modules/review/undo",
      jsonBody("POST", { modules, ...only })
    ),
  pauseReview: (body: { module_id: string; item_id: string }) =>
    req<{ changed: boolean }>("/api/modules/review/pause", jsonBody("POST", body)),
  resumeReview: (body: { module_id: string; item_id: string }) =>
    req<{ changed: boolean }>("/api/modules/review/resume", jsonBody("POST", body)),
};
