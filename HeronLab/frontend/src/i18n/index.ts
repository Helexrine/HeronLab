import React, { createContext, useCallback, useContext } from "react";
import type { AppLanguage } from "../settings/appSettings";
import * as common from "./locales/common";
import * as settings from "./locales/settings";
import * as agent from "./locales/agent";
import * as modules from "./locales/modules";
import * as textbook from "./locales/textbook";
import * as syllabus from "./locales/syllabus";
import * as quiz from "./locales/quiz";
import * as review from "./locales/review";
import * as pastPapers from "./locales/pastPapers";
import * as videoNotes from "./locales/videoNotes";
import * as knowledge from "./locales/knowledge";

const zh = {
  ...common.zh,
  ...settings.zh,
  ...agent.zh,
  ...modules.zh,
  ...textbook.zh,
  ...syllabus.zh,
  ...quiz.zh,
  ...review.zh,
  ...pastPapers.zh,
  ...videoNotes.zh,
  ...knowledge.zh,
} as const;

export type TranslationKey = keyof typeof zh;

const en: Record<TranslationKey, string> = {
  ...common.en,
  ...settings.en,
  ...agent.en,
  ...modules.en,
  ...textbook.en,
  ...syllabus.en,
  ...quiz.en,
  ...review.en,
  ...pastPapers.en,
  ...videoNotes.en,
  ...knowledge.en,
};

const DICTS: Record<AppLanguage, Record<TranslationKey, string>> = { zh, en };

export type TranslationParams = Record<string, string | number>;

export type Translate = (key: TranslationKey, params?: TranslationParams) => string;

function fillParams(text: string, params?: TranslationParams): string {
  if (!params) return text;
  return text.replace(/\{(\w+)\}/g, (raw, name: string) =>
    name in params ? String(params[name]) : raw
  );
}

interface I18nContextValue {
  lang: AppLanguage;
  t: Translate;
}

const I18nContext = createContext<I18nContextValue>({
  lang: "zh",
  t: (key, params) => fillParams(zh[key], params),
});

export const I18nProvider: React.FC<{ lang: AppLanguage; children: React.ReactNode }> = ({
  lang,
  children,
}) => {
  const dict = DICTS[lang] || zh;
  const t = useCallback<Translate>(
    (key, params) => fillParams(dict[key], params),
    [dict]
  );
  return React.createElement(I18nContext.Provider, { value: { lang, t } }, children);
};

export function useI18n(): I18nContextValue {
  return useContext(I18nContext);
}
