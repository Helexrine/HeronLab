import type { AgentActiveRun } from "./api";
import React from "react";
import type {
  ActiveWorkspaceRef,
  DirectorySidebarRegistration,
  StartMapping,
} from "./components/framework/types";
import type { ModulePlace } from "./components/framework/place";
import type { ModelsSubTab } from "./components/SettingsModal";
import { registerTexts, type TranslationKey } from "./i18n";
import { ModuleManagerPage } from "./modules/module_manager/ModuleManagerPage";
import { KnowledgePage } from "./modules/knowledge/KnowledgePage";
import { KnowledgeSettingsPanel } from "./modules/knowledge/KnowledgeSettingsPanel";
import { PastPapersPage } from "./modules/past_papers/PastPapersPage";
import { PastPapersSettingsPanel } from "./modules/past_papers/PastPapersSettingsPanel";
import { QuizSettingsPanel } from "./modules/quiz/QuizSettingsPanel";
import { QuizReviewFace } from "./modules/quiz/QuizReviewFace";
import { QuizToolPage } from "./modules/quiz/QuizToolPage";
import { KnowledgeReviewFace } from "./modules/knowledge/KnowledgeReviewFace";
import { ReviewPage } from "./modules/review/ReviewPage";
import { ReviewSettingsPanel } from "./modules/review/ReviewSettingsPanel";
import { SessionManagerPage } from "./modules/sessions/SessionManagerPage";
import { SyllabusSettingsPanel } from "./modules/syllabus/SyllabusSettingsPanel";
import { SyllabusToolPage } from "./modules/syllabus/SyllabusToolPage";
import { TextbookSettingsPanel } from "./modules/textbook/TextbookSettingsPanel";
import { TextbookToolPage } from "./modules/textbook/TextbookToolPage";
import { VideoNotesPage } from "./modules/video_notes/VideoNotesPage";
import { VideoNotesSettingsPanel } from "./modules/video_notes/VideoNotesSettings";
import * as knowledgeTexts from "./modules/knowledge/locale";
import * as pastPapersTexts from "./modules/past_papers/locale";
import * as quizTexts from "./modules/quiz/locale";
import * as reviewTexts from "./modules/review/locale";
import * as syllabusTexts from "./modules/syllabus/locale";
import * as textbookTexts from "./modules/textbook/locale";
import * as videoNotesTexts from "./modules/video_notes/locale";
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

export type HeronTabIcon =
  | "syllabus"
  | "textbook"
  | "video"
  | "quiz"
  | "bank"
  | "knowledge"
  | "review"
  | "sessions"
  | "modules";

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
  icon: HeronTabIcon;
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

// Pluggable frontend module registry: future modules register here.
export const HERON_TABS: HeronTabModule[] = [
  {
    id: "syllabus",
    jobKinds: ["syllabus_"],
    texts: syllabusTexts,
    labelKey: "tab.syllabus",
    icon: "syllabus",
    role: "target",
    navigationMode: "directory",
    usesAgentDock: true,
    togglable: true,
    remembers: ["item", "mode", "browseTab", "resultTab", "mapCenter", "scroll"],
    hasArchive: true,
    component: SyllabusToolPage,
    settingsComponent: SyllabusSettingsPanel,
  },
  {
    id: "textbook",
    jobKinds: ["book_ingest", "chapter_refine", "item_extract"],
    texts: textbookTexts,
    labelKey: "tab.textbook",
    icon: "textbook",
    role: "source",
    navigationMode: "directory",
    usesAgentDock: true,
    togglable: true,
    remembers: ["item", "mode", "chapter", "scroll"],
    hasArchive: true,
    component: TextbookToolPage,
    settingsComponent: TextbookSettingsPanel,
  },
  {
    id: "video_notes",
    jobKinds: ["video_notes_"],
    texts: videoNotesTexts,
    labelKey: "tab.video_notes",
    icon: "video",
    role: "source",
    navigationMode: "directory",
    usesAgentDock: true,
    togglable: true,
    remembers: ["item", "tab", "scroll"],
    hasArchive: true,
    component: VideoNotesPage,
    settingsComponent: VideoNotesSettingsPanel,
  },
  {
    id: "quiz",
    jobKinds: ["quiz_"],
    texts: quizTexts,
    labelKey: "tab.quiz",
    icon: "quiz",
    role: "tool",
    navigationMode: "grid",
    usesAgentDock: true,
    togglable: true,
    remembers: ["item", "view", "scroll"],
    hasArchive: true,
    component: QuizToolPage,
    settingsComponent: QuizSettingsPanel,
    reviewFace: QuizReviewFace,
  },
  {
    id: "review",
    texts: reviewTexts,
    labelKey: "tab.review",
    icon: "review",
    role: "tool",
    navigationMode: "none",
    usesAgentDock: false,
    togglable: true,
    attention: {
      textKey: "notice.reviewDue",
      actionKey: "notice.reviewGo",
      opens: "home",
    },
    remembers: ["view", "scroll"],
    component: ReviewPage,
    settingsComponent: ReviewSettingsPanel,
    hostsReview: true,
  },
  {
    id: "past_papers",
    jobKinds: ["past_papers"],
    texts: pastPapersTexts,
    labelKey: "tab.past_papers",
    icon: "bank",
    role: "source",
    navigationMode: "directory",
    usesAgentDock: false,
    togglable: true,
    remembers: ["item", "scroll"],
    component: PastPapersPage,
    settingsComponent: PastPapersSettingsPanel,
  },
  {
    id: "knowledge",
    jobKinds: ["kg_"],
    texts: knowledgeTexts,
    labelKey: "tab.knowledge",
    icon: "knowledge",
    role: "target",
    navigationMode: "none",
    usesAgentDock: true,
    togglable: true,
    hasArchive: true,
    workspaceContainerClass: "container--knowledge",
    remembers: ["item", "view", "run", "step", "card"],
    component: KnowledgePage,
    settingsComponent: KnowledgeSettingsPanel,
    reviewFace: KnowledgeReviewFace,
  },
  {
    id: "sessions",
    labelKey: "tab.sessions",
    icon: "sessions",
    role: "framework",
    navigationMode: "none",
    usesAgentDock: false,
    togglable: false,
    workspaceContainerClass: "container--sessions",
    remembers: ["open", "scope"],
    component: SessionManagerPage,
  },
  {
    id: "modules",
    labelKey: "tab.modules",
    icon: "modules",
    role: "framework",
    navigationMode: "none",
    usesAgentDock: false,
    togglable: false,
    workspaceContainerClass: "container--modules",
    remembers: ["item", "tab"],
    component: ModuleManagerPage,
  },
];

for (const { texts } of HERON_TABS) if (texts) registerTexts(texts);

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
