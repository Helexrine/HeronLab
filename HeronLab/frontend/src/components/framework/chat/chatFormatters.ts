import katex from "katex";
import { marked } from "marked";
import type {
  ApprovalDiff,
  ApprovalOperation,
  ApprovalRiskLevel,
  ChatMessage,
  ChatToolCall,
} from "../../../api";
import { renderChemFenceToHtml } from "../../../utils/chemRenderer";

export interface ApprovalMeta {
  approvalId: string;
  toolName: string;
  title?: string;
  summary?: string;
  details?: Record<string, unknown>;
  riskLevel?: ApprovalRiskLevel;
  warnings?: string[];
  operations?: Array<ApprovalOperation | string>;
  diffs?: ApprovalDiff[];
  command?: string;
  cwd?: string;
}

export interface UsageTotals {
  prompt_tokens: number | null;
  completion_tokens: number | null;
  total_tokens: number | null;
  cache_hit_tokens: number | null;
  cache_miss_tokens: number | null;
}

export const EMPTY_TOKEN_VALUE = "--";
export const SCROLL_STICKY_THRESHOLD = 48;

export function renderMarkdownWithKatex(raw: string): string {
  const placeholders: string[] = [];
  const stash = (html: string) => {
    const idx = placeholders.length;
    placeholders.push(html);
    return `@@HERON_MATH_${idx}@@`;
  };

  const codeStash: string[] = [];
  let text = raw.replace(
    /```([a-zA-Z0-9_-]*)[ \t]*\r?\n([\s\S]*?)```|`[^`\n]+`/g,
    (m, fenceLang?: string, fenceBody?: string) => {
      if (fenceLang && typeof fenceBody === "string") {
        const chemHtml = renderChemFenceToHtml(fenceLang, fenceBody);
        if (chemHtml) {
          return stash(chemHtml);
        }
      }
      const idx = codeStash.length;
      codeStash.push(m);
      return `@@HERON_CODE_${idx}@@`;
    }
  );

  text = text.replace(/\$\$([\s\S]+?)\$\$/g, (_m, expr: string) => {
    try {
      return stash(
        `<div class="md-math-block">${katex.renderToString(expr.trim(), {
          displayMode: true,
          throwOnError: false,
        })}</div>`
      );
    } catch {
      return stash(`<code>${expr}</code>`);
    }
  });

  text = text.replace(/(?<!\\)\$([^\n$]+?)(?<!\\)\$/g, (_m, expr: string) => {
    if (!expr.trim()) return _m;
    try {
      return stash(
        katex.renderToString(expr.trim(), {
          displayMode: false,
          throwOnError: false,
        })
      );
    } catch {
      return stash(`<code>${expr}</code>`);
    }
  });

  text = text.replace(/@@HERON_CODE_(\d+)@@/g, (_m, i) => codeStash[Number(i)] || "");
  let html = marked.parse(text, { gfm: true, breaks: true, async: false }) as string;
  html = html.replace(/@@HERON_MATH_(\d+)@@/g, (_m, i) => placeholders[Number(i)] || "");
  return html
    .replace(/<script[\s\S]*?<\/script>/gi, "")
    .replace(/\son[a-z]+\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+)/gi, "");
}

export function formatToolLabel(tc: ChatToolCall): string {
  const args = tc.arguments || {};
  const candidate =
    args.path ?? args.file ?? args.command ?? args.query ?? args.target ?? args.chapter_no;
  if (typeof candidate === "string" && candidate.trim()) {
    const short =
      candidate.trim().length > 42 ? `${candidate.trim().slice(0, 39)}...` : candidate.trim();
    return `${tc.name} · ${short}`;
  }
  if (tc.summary && tc.summary.trim()) {
    return `${tc.name} · ${tc.summary.trim()}`;
  }
  return tc.name;
}

export function normalizeTokenCount(value: unknown): number | null {
  if (typeof value !== "number" || !Number.isFinite(value) || value < 0) return null;
  return Math.round(value);
}

export function aggregateMessagesUsage(messages: ChatMessage[]): UsageTotals | null {
  const totals: UsageTotals = {
    prompt_tokens: null,
    completion_tokens: null,
    total_tokens: null,
    cache_hit_tokens: null,
    cache_miss_tokens: null,
  };
  let sawUsage = false;

  for (const message of messages) {
    if (message.role !== "assistant" || !message.usage) continue;
    sawUsage = true;

    const prompt = normalizeTokenCount(message.usage.prompt_tokens);
    const completion = normalizeTokenCount(message.usage.completion_tokens);
    const reportedTotal = normalizeTokenCount(message.usage.total_tokens);
    const total =
      reportedTotal !== null
        ? reportedTotal
        : prompt !== null && completion !== null
          ? prompt + completion
          : null;
    const cacheHit = normalizeTokenCount(message.usage.cache_hit_tokens);
    const cacheMiss = normalizeTokenCount(message.usage.cache_miss_tokens);

    if (prompt !== null) totals.prompt_tokens = (totals.prompt_tokens ?? 0) + prompt;
    if (completion !== null) {
      totals.completion_tokens = (totals.completion_tokens ?? 0) + completion;
    }
    if (total !== null) totals.total_tokens = (totals.total_tokens ?? 0) + total;
    if (cacheHit !== null) {
      totals.cache_hit_tokens = (totals.cache_hit_tokens ?? 0) + cacheHit;
    }
    if (cacheMiss !== null) {
      totals.cache_miss_tokens = (totals.cache_miss_tokens ?? 0) + cacheMiss;
    }
  }

  if (!sawUsage) return null;
  if (
    totals.total_tokens === null &&
    totals.prompt_tokens !== null &&
    totals.completion_tokens !== null
  ) {
    totals.total_tokens = totals.prompt_tokens + totals.completion_tokens;
  }
  return Object.values(totals).some((value) => value !== null) ? totals : null;
}

export function buildTurnUsageByMessageId(messages: ChatMessage[]): Map<string, UsageTotals> {
  const map = new Map<string, UsageTotals>();
  let turnAssistants: ChatMessage[] = [];

  const flushTurn = () => {
    if (turnAssistants.length === 0) return;
    const lastAsst = turnAssistants[turnAssistants.length - 1];
    if (lastAsst.status === "streaming") return;
    const totals = aggregateMessagesUsage(turnAssistants);
    if (totals) {
      map.set(lastAsst.id, totals);
    }
  };

  for (const msg of messages) {
    if (msg.role === "user") {
      flushTurn();
      turnAssistants = [];
    } else if (msg.role === "assistant") {
      turnAssistants.push(msg);
    }
  }
  flushTurn();
  return map;
}

export function isStepLimitMessage(content: string | undefined): boolean {
  if (!content) return false;
  return content.includes("已达到单轮最大执行步数上限");
}

export function computeCacheHitRate(totals: UsageTotals | null): number | null {
  if (!totals) return null;
  const hit = totals.cache_hit_tokens;
  if (hit === null) return null;
  const miss = totals.cache_miss_tokens;
  if (miss !== null && hit + miss > 0) return hit / (hit + miss);
  const prompt = totals.prompt_tokens;
  if (prompt !== null && prompt > 0 && hit <= prompt) return hit / prompt;
  return null;
}

export function formatTokenCount(value: number | null): string {
  return value === null ? EMPTY_TOKEN_VALUE : value.toLocaleString("en-US");
}

export function formatCompactTokens(value: number | null): string {
  if (value === null) return EMPTY_TOKEN_VALUE;
  if (value < 1000) return String(value);
  if (value < 999_950) {
    return `${(value / 1000).toFixed(1).replace(/\.0$/, "")}K`;
  }
  return `${(value / 1_000_000).toFixed(2).replace(/\.?0+$/, "")}M`;
}

export function formatCacheHitRate(rate: number | null): string {
  if (rate === null || !Number.isFinite(rate)) return EMPTY_TOKEN_VALUE;
  return `${(rate * 100).toFixed(1)}%`;
}
