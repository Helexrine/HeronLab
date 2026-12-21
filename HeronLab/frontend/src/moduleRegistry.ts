import React from "react";
import type {
  ActiveWorkspaceRef,
  DirectorySidebarRegistration,
} from "./components/framework/types";
import type { TranslationKey } from "./i18n";
import { ModuleManagerPage } from "./modules/module_manager/ModuleManagerPage";
import { QuizSettingsPanel } from "./modules/quiz/QuizSettingsPanel";
import { QuizToolPage } from "./modules/quiz/QuizToolPage";
import { SessionManagerPage } from "./modules/sessions/SessionManagerPage";
import { SyllabusSettingsPanel } from "./modules/syllabus/SyllabusSettingsPanel";
import { SyllabusToolPage } from "./modules/syllabus/SyllabusToolPage";
import { TextbookSettingsPanel } from "./modules/textbook/TextbookSettingsPanel";
import { TextbookToolPage } from "./modules/textbook/TextbookToolPage";
import type { AppSettings } from "./settings/appSettings";

export type HeronModuleRole = "framework" | "source" | "target" | "tool";

export type HeronTabIcon = "syllabus" | "textbook" | "quiz" | "sessions" | "modules";

export interface HeronModuleProps {
  settings: AppSettings;
  onUpdateSettings: (patch: Partial<AppSettings>) => void;
  onNavigateTab?: (tabId: string, workspaceId?: string) => void;
  registerDirectory?: (reg: DirectorySidebarRegistration | null) => void;
  onActiveWorkspaceChange?: (ref: ActiveWorkspaceRef | null) => void;
  reloadToken?: number;
  initialWorkspaceId?: string;
  onConsumeInitialWorkspace?: () => void;
}

export interface HeronModuleSettingsProps {
  settings: AppSettings;
  onUpdateSettings: (patch: Partial<AppSettings>) => void;
}

export interface HeronTabModule {
  id: string;
  labelKey: TranslationKey;
  icon: HeronTabIcon;
  role: HeronModuleRole;
  usesDirectorySidebar: boolean;
  usesAgentDock: boolean;
  togglable: boolean;
  workspaceContainerClass?: string;
  component: React.FC<HeronModuleProps>;
  settingsComponent?: React.FC<HeronModuleSettingsProps>;
}

// Pluggable frontend module registry: future modules register here.
export const HERON_TABS: HeronTabModule[] = [
  {
    id: "syllabus",
    labelKey: "tab.syllabus",
    icon: "syllabus",
    role: "target",
    usesDirectorySidebar: true,
    usesAgentDock: true,
    togglable: true,
    component: SyllabusToolPage,
    settingsComponent: SyllabusSettingsPanel,
  },
  {
    id: "textbook",
    labelKey: "tab.textbook",
    icon: "textbook",
    role: "source",
    usesDirectorySidebar: true,
    usesAgentDock: true,
    togglable: true,
    component: TextbookToolPage,
    settingsComponent: TextbookSettingsPanel,
  },
  {
    id: "quiz",
    labelKey: "tab.quiz",
    icon: "quiz",
    role: "tool",
    usesDirectorySidebar: false,
    usesAgentDock: true,
    togglable: true,
    component: QuizToolPage,
    settingsComponent: QuizSettingsPanel,
  },
  {
    id: "sessions",
    labelKey: "tab.sessions",
    icon: "sessions",
    role: "framework",
    usesDirectorySidebar: false,
    usesAgentDock: false,
    togglable: false,
    workspaceContainerClass: "container--sessions",
    component: SessionManagerPage,
  },
  {
    id: "modules",
    labelKey: "tab.modules",
    icon: "modules",
    role: "framework",
    usesDirectorySidebar: false,
    usesAgentDock: false,
    togglable: false,
    workspaceContainerClass: "container--modules",
    component: ModuleManagerPage,
  },
];

export function getVisibleTabs(
  tabs: HeronTabModule[],
  hiddenModules: string[]
): HeronTabModule[] {
  const hidden = new Set(hiddenModules);
  return tabs.filter(
    (tab) => tab.role === "framework" || !tab.togglable || !hidden.has(tab.id)
  );
}
