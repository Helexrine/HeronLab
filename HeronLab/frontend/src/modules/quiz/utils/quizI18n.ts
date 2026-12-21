import type { QuizDeckSummary, QuizDimensionSpec, QuizItemRecord } from "../../../api";
import type { AppLanguage } from "../../../settings/appSettings";

export interface DeckI18nEntry {
  title?: string;
  description?: string;
  dimensions?: Record<string, string>;
}

export interface ItemI18nEntry {
  prompt?: string;
  prompt_sub?: string;
  section_title?: string;
  explanation?: string;
}

function asRecord(val: unknown): Record<string, unknown> | null {
  return val && typeof val === "object" && !Array.isArray(val)
    ? (val as Record<string, unknown>)
    : null;
}

function pickLocalizedString(
  i18nRoot: unknown,
  lang: AppLanguage,
  field: string
): string {
  const root = asRecord(i18nRoot);
  if (!root) return "";
  const langObj = asRecord(root[lang]);
  if (!langObj) return "";
  const val = langObj[field];
  return typeof val === "string" ? val.trim() : "";
}

export function getDeckI18nMap(
  meta: Record<string, unknown> | undefined
): Partial<Record<AppLanguage, DeckI18nEntry>> {
  const root = asRecord(meta?.i18n);
  if (!root) return {};
  const result: Partial<Record<AppLanguage, DeckI18nEntry>> = {};
  for (const lang of ["zh", "en"] as const) {
    const entry = asRecord(root[lang]);
    if (!entry) continue;
    const dimsRaw = asRecord(entry.dimensions);
    const dimensions: Record<string, string> = {};
    if (dimsRaw) {
      for (const [k, v] of Object.entries(dimsRaw)) {
        if (typeof v === "string" && v.trim()) {
          dimensions[k] = v.trim();
        }
      }
    }
    result[lang] = {
      title: typeof entry.title === "string" ? entry.title : undefined,
      description:
        typeof entry.description === "string" ? entry.description : undefined,
      dimensions: Object.keys(dimensions).length > 0 ? dimensions : undefined,
    };
  }
  return result;
}

export function getItemI18nMap(
  payload: Record<string, unknown> | undefined
): Partial<Record<AppLanguage, ItemI18nEntry>> {
  const root = asRecord(payload?.i18n);
  if (!root) return {};
  const result: Partial<Record<AppLanguage, ItemI18nEntry>> = {};
  for (const lang of ["zh", "en"] as const) {
    const entry = asRecord(root[lang]);
    if (!entry) continue;
    result[lang] = {
      prompt: typeof entry.prompt === "string" ? entry.prompt : undefined,
      prompt_sub:
        typeof entry.prompt_sub === "string" ? entry.prompt_sub : undefined,
      section_title:
        typeof entry.section_title === "string" ? entry.section_title : undefined,
      explanation:
        typeof entry.explanation === "string" ? entry.explanation : undefined,
    };
  }
  return result;
}

export function resolveDeckTitle(
  deck: Pick<QuizDeckSummary, "title" | "meta">,
  lang: AppLanguage
): string {
  const localized = pickLocalizedString(deck.meta?.i18n, lang, "title");
  return localized || deck.title;
}

export function resolveDeckDescription(
  deck: Pick<QuizDeckSummary, "description" | "meta">,
  lang: AppLanguage
): string {
  const localized = pickLocalizedString(deck.meta?.i18n, lang, "description");
  return localized || deck.description || "";
}

export function resolveDimensionLabel(
  dim: QuizDimensionSpec,
  deckMeta: Record<string, unknown> | undefined,
  lang: AppLanguage
): string {
  const root = asRecord(deckMeta?.i18n);
  const langObj = root ? asRecord(root[lang]) : null;
  const dimsObj = langObj ? asRecord(langObj.dimensions) : null;
  const localized = dimsObj && typeof dimsObj[dim.key] === "string"
    ? String(dimsObj[dim.key]).trim()
    : "";
  return localized || dim.label || dim.key;
}

export function resolveItemPrompt(
  item: Pick<QuizItemRecord, "prompt" | "payload">,
  lang: AppLanguage
): string {
  const localized = pickLocalizedString(item.payload?.i18n, lang, "prompt");
  return localized || item.prompt;
}

export function resolveItemPromptSub(
  item: Pick<QuizItemRecord, "payload">,
  lang: AppLanguage
): string {
  const localized = pickLocalizedString(item.payload?.i18n, lang, "prompt_sub");
  if (localized) return localized;
  return typeof item.payload?.prompt_sub === "string"
    ? item.payload.prompt_sub
    : "";
}

export function resolveItemSectionTitle(
  item: Pick<QuizItemRecord, "section_title" | "payload">,
  lang: AppLanguage
): string {
  const localized = pickLocalizedString(item.payload?.i18n, lang, "section_title");
  return localized || item.section_title || "";
}

export function resolveItemExplanation(
  item: Pick<QuizItemRecord, "payload">,
  lang: AppLanguage
): string {
  const localized = pickLocalizedString(item.payload?.i18n, lang, "explanation");
  if (localized) return localized;
  return typeof item.payload?.explanation === "string"
    ? item.payload.explanation
    : "";
}
