import React, { createContext, useCallback, useContext } from "react";
import type { AppLanguage } from "../settings/appSettings";
import * as common from "./locales/common";
import * as settings from "./locales/settings";
import * as agent from "./locales/agent";
import * as modules from "./locales/modules";

const frameworkZh = {
  ...common.zh,
  ...settings.zh,
  ...agent.zh,
  ...modules.zh,
} as const;

/** The texts of every module; each `modules/<id>/locale.ts` adds its own keys. */
export interface ModuleTexts {}

export type TranslationKey = keyof typeof frameworkZh | keyof ModuleTexts;

const frameworkEn: Record<keyof typeof frameworkZh, string> = {
  ...common.en,
  ...settings.en,
  ...agent.en,
  ...modules.en,
};

type Dict = Record<TranslationKey, string>;

// The modules' texts are missing until `registerTexts` has run for each of them.
const DICTS: Record<AppLanguage, Dict> = {
  zh: { ...frameworkZh } as unknown as Dict,
  en: { ...frameworkEn } as unknown as Dict,
};

/** Adds a module's texts; the module registry does this before anything is shown. */
export function registerTexts(texts: Record<AppLanguage, Partial<Dict>>): void {
  Object.assign(DICTS.zh, texts.zh);
  Object.assign(DICTS.en, texts.en);
}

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

/** For what is shown before the application, such as the splash screen. */
export function translate(lang: AppLanguage, key: TranslationKey): string {
  return DICTS[lang][key];
}

const I18nContext = createContext<I18nContextValue>({
  lang: "zh",
  t: (key, params) => fillParams(DICTS.zh[key], params),
});

export const I18nProvider: React.FC<{ lang: AppLanguage; children: React.ReactNode }> = ({
  lang,
  children,
}) => {
  const dict = DICTS[lang] || DICTS.zh;
  const t = useCallback<Translate>(
    (key, params) => fillParams(dict[key], params),
    [dict]
  );
  return React.createElement(I18nContext.Provider, { value: { lang, t } }, children);
};

export function useI18n(): I18nContextValue {
  return useContext(I18nContext);
}
