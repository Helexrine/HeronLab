import React from "react";
import type { TranslationKey } from "./i18n";
import { SyllabusToolPage } from "./modules/syllabus/SyllabusToolPage";
import { TextbookToolPage } from "./modules/textbook/TextbookToolPage";
import type { AppSettings } from "./settings/appSettings";

export type HeronTabIcon = "syllabus" | "textbook";

export interface HeronModuleProps {
  settings: AppSettings;
  onUpdateSettings: (patch: Partial<AppSettings>) => void;
  onNavigateTab?: (tabId: string) => void;
}

export interface HeronTabModule {
  id: string;
  labelKey: TranslationKey;
  icon: HeronTabIcon;
  component: React.FC<HeronModuleProps>;
}

// Pluggable frontend module registry: future modules register here.
export const HERON_TABS: HeronTabModule[] = [
  {
    id: "syllabus",
    labelKey: "tab.syllabus",
    icon: "syllabus",
    component: SyllabusToolPage,
  },
  {
    id: "textbook",
    labelKey: "tab.textbook",
    icon: "textbook",
    component: TextbookToolPage,
  },
];
