import React from "react";
import type {
  ActiveWorkspaceRef,
  DirectorySidebarRegistration,
} from "./components/framework/types";
import type { TranslationKey } from "./i18n";
import { SessionManagerPage } from "./modules/sessions/SessionManagerPage";
import { SyllabusToolPage } from "./modules/syllabus/SyllabusToolPage";
import { TextbookToolPage } from "./modules/textbook/TextbookToolPage";
import type { AppSettings } from "./settings/appSettings";

export type HeronTabIcon = "syllabus" | "textbook" | "sessions";

export interface HeronModuleProps {
  settings: AppSettings;
  onUpdateSettings: (patch: Partial<AppSettings>) => void;
  onNavigateTab?: (tabId: string) => void;
  registerDirectory?: (reg: DirectorySidebarRegistration | null) => void;
  onActiveWorkspaceChange?: (ref: ActiveWorkspaceRef | null) => void;
  reloadToken?: number;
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
  {
    id: "sessions",
    labelKey: "tab.sessions",
    icon: "sessions",
    component: SessionManagerPage,
  },
];
