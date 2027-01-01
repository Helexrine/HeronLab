import type { AgentActiveRun } from "./api";
import type React from "react";
import type {
  ActiveWorkspaceRef,
  DirectorySidebarRegistration,
  StartMapping,
} from "./components/framework/types";
import type { ModulePlace } from "./components/framework/place";
import type { ModelsSubTab } from "./components/SettingsModal";
import { registerTexts, type TranslationKey } from "./i18n";
// The order of these lines is the order of the modules' stylesheets.
import moduleManager from "./modules/module_manager/module";
import knowledge from "./modules/knowledge/module";
import pastPapers from "./modules/past_papers/module";
import quiz from "./modules/quiz/module";
import review from "./modules/review/module";
import sessions from "./modules/sessions/module";
import syllabus from "./modules/syllabus/module";
import textbook from "./modules/textbook/module";
import videoNotes from "./modules/video_notes/module";
import type { AppSettings } from "./settings/appSettings";

export type HeronModuleRole = "framework" | "source" | "target" | "tool";

/**
 * How a module lets people pick what they work on:
 * - "directory": the framework's sidebar; the module calls `registerDirectory`.
 * - "grid": the module places the framework's `GridNavigator` on its home page.
 * - "none": the module has no items to pick.
 * Both views take the same `NavigationRegistration`.
 */
export type HeronNavigationMode = "directory" | "grid" | "none";

export interface HeronModuleProps {
  /** Where the user was in this module; holds the fields its registry entry remembers. */
  place: ModulePlace;
  settings: AppSettings;
  onUpdateSettings: (patch: Partial<AppSettings>) => void;
  onNavigateTab?: (tabId: string, workspaceId?: string) => void;
  /** False for a module that is switched off or missing. */
  isTabVisible?: (tabId: string) => boolean;
  /** Opens the global settings at one of the model pages. */
  onOpenModelSettings?: (page: ModelsSubTab) => void;
  registerDirectory?: (reg: DirectorySidebarRegistration | null) => void;
  onActiveWorkspaceChange?: (ref: ActiveWorkspaceRef | null) => void;
  reloadToken?: number;
  initialWorkspaceId?: string;
  onConsumeInitialWorkspace?: () => void;
  /** Goes to a module that maps material and opens its picker at this material. */
  onStartMapping?: (tabId: string, start: StartMapping) => void;
  startMapping?: StartMapping | null;
  onConsumeStartMapping?: () => void;
  /** Running and recently finished chats, for pages that show chats themselves. */
  activeRuns?: AgentActiveRun[];
  initialSessionId?: string;
  onConsumeInitialSession?: () => void;
  /** The chat in view, which needs no notice when it finishes. */
  onActiveSessionChange?: (sessionId: string | null) => void;
  /** Some module that is switched on hosts review, so items can be added to it. */
  reviewAvailable?: boolean;
  /** Goes to this module's archived items; given only to modules with ``hasArchive``. */
  onOpenArchive?: () => void;
}

/** How one of a module's items is shown while reviewing (``frameworks/review.md``). */
export interface ReviewFaceProps {
  itemId: string;
  revealed: boolean;
  onReveal: () => void;
  /** After an answer, the rating to preselect: 1 forgot, 2 unsure, 3 remembered. */
  onSuggest: (rating: 1 | 2 | 3) => void;
  /** ``card``: one item to a screen. ``row``: a compact row of a list.
   *  ``tile``: a cell of an image grid, for items the backend marks as ``tile``. */
  layout: "card" | "row" | "tile";
}

export interface HeronModuleSettingsProps {
  settings: AppSettings;
  onUpdateSettings: (patch: Partial<AppSettings>) => void;
  onOpenModelSettings?: (page: ModelsSubTab) => void;
  reloadToken?: number;
}

export interface HeronTabModule {
  id: string;
  /** The module's own texts (`modules/<id>/locale.ts`), its tab label included. */
  texts?: Parameters<typeof registerTexts>[0];
  labelKey: TranslationKey;
  /** Drawn with ``TabIcon``. */
  icon: React.ReactNode;
  role: HeronModuleRole;
  navigationMode: HeronNavigationMode;
  usesAgentDock: boolean;
  supportedEngines?: readonly string[];
  togglable: boolean;
  /**
   * What the module keeps about where the user was (``frameworks/place.md``): the open item,
   * tab, scroll position. ``"nothing"`` says it has no place to return to.
   */
  remembers: readonly string[] | "nothing";
  /** Prefixes of the job kinds it starts, so a job can lead back to its page. */
  jobKinds?: string[];
  /** Message texts for modules whose backend manifest reports pending work. */
  attention?: {
    /** May contain `{count}`. */
    textKey: TranslationKey;
    actionKey: TranslationKey;
    /** Where the action lands, given to the page as ``initialWorkspaceId``. Without it, where it was. */
    opens?: string;
  };
  workspaceContainerClass?: string;
  component: React.FC<HeronModuleProps>;
  settingsComponent?: React.FC<HeronModuleSettingsProps>;
  /** Its items can be archived; its home page leads to the archived ones. */
  hasArchive?: boolean;
  /** For modules whose items can be reviewed. */
  reviewFace?: React.FC<ReviewFaceProps>;
  /** This module is a place where review happens. */
  hostsReview?: boolean;
}

// A module that is installed on its own is null in this build (``HERON_EXTERNAL_MODULES``).
const IN_THIS_BUILD: (HeronTabModule | null)[] = [
  syllabus,
  textbook,
  videoNotes,
  quiz,
  review,
  pastPapers,
  knowledge,
  sessions,
  moduleManager,
];

/** The order on the rail, however a module got here; others follow, then the framework's pages. */
const ORDER = ["syllabus", "textbook", "video_notes", "quiz", "review", "past_papers", "knowledge"];

const rank = ({ id, role }: HeronTabModule): number => {
  if (role === "framework") return ORDER.length + 1;
  return ORDER.includes(id) ? ORDER.indexOf(id) : ORDER.length;
};

/** Every module with a page. Installed modules are added by ``installedModules.ts`` at the start. */
export const HERON_TABS: HeronTabModule[] = [];

export function addTab(tab: HeronTabModule): void {
  if (tab.texts) registerTexts(tab.texts);
  const next = HERON_TABS.findIndex((other) => rank(other) > rank(tab));
  HERON_TABS.splice(next < 0 ? HERON_TABS.length : next, 0, tab);
}

for (const tab of IN_THIS_BUILD) if (tab) addTab(tab);

export function getVisibleTabs(
  tabs: HeronTabModule[],
  hiddenModules: string[]
): HeronTabModule[] {
  const hidden = new Set(hiddenModules);
  return tabs.filter(
    (tab) => tab.role === "framework" || !tab.togglable || !hidden.has(tab.id)
  );
}

export function getModuleSupportedEngines(moduleType: string): readonly string[] | undefined {
  return HERON_TABS.find((tab) => tab.id === moduleType)?.supportedEngines;
}

export function resolveEffectiveEngineId(moduleType: string, preferredEngineId: string): string {
  const supported = getModuleSupportedEngines(moduleType);
  if (!supported || supported.length === 0) return preferredEngineId;
  return supported.includes(preferredEngineId) ? preferredEngineId : supported[0] || "api";
}
