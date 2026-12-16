import React from "react";
import type { TranslationKey } from "./i18n";
import { TextbookToolPage } from "./modules/textbook/TextbookToolPage";
import type { AppSettings } from "./settings/appSettings";

export interface HeronModuleProps {
  settings: AppSettings;
  onUpdateSettings: (patch: Partial<AppSettings>) => void;
}

export interface HeronTabModule {
  id: string;
  labelKey: TranslationKey;
  component: React.FC<HeronModuleProps>;
}

// Pluggable frontend module registry: future modules register here.
export const HERON_TABS: HeronTabModule[] = [
  {
    id: "textbook",
    labelKey: "tab.textbook",
    component: TextbookToolPage,
  },
];
