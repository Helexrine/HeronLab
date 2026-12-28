export type ThemePreference = "system" | "day" | "night";
export type ResolvedTheme = "day" | "night";
export type AppLanguage = "zh" | "en";
export type WorkspaceSortMode = "default" | "time" | "name";
export type NavLayout = "left" | "top";
export type FontRole = "heading" | "ui" | "badge" | "mono";
export type AgentCommandPolicySetting = "ask" | "auto" | "disabled";

export interface FontRoleConfig {
  en: string;
  zh: string;
}

export interface FontSettings {
  heading: FontRoleConfig;
  ui: FontRoleConfig;
  badge: FontRoleConfig;
  mono: FontRoleConfig;
}

/** Keys used while reviewing: show the answer, then forgot / unsure / remembered. */
export interface ReviewShortcutSettings {
  reveal: string;
  again: string;
  hard: string;
  good: string;
}

export const DEFAULT_REVIEW_SHORTCUTS: ReviewShortcutSettings = {
  reveal: "Space",
  again: "1",
  hard: "2",
  good: "3",
};

export interface QuizShortcutSettings {
  sequentialReveal: string;
  sequentialNext: string;
}

export const DEFAULT_QUIZ_SHORTCUTS: QuizShortcutSettings = {
  sequentialReveal: "Space",
  sequentialNext: "Enter",
};

export interface NotificationSettings {
  inAppToast: boolean;
  desktopSystem: boolean;
}

export const DEFAULT_NOTIFICATION_SETTINGS: NotificationSettings = {
  inAppToast: true,
  desktopSystem: true,
};

export interface AppSettings {
  theme: ThemePreference;
  language: AppLanguage;
  fonts: FontSettings;
  sidebarWidth: number;
  workspaceSortMode: WorkspaceSortMode;
  navLayout: NavLayout;
  leftNavPinned: boolean;
  topBarExpandedAll: boolean;
  directorySidebarCollapsed: boolean;
  directorySidebarHoverExpand: boolean;
  reasoningPanelOpen: boolean;
  reasoningPanelWidth: number;
  agentDockOpen: boolean;
  agentDockWidth: number;
  agentDefaultModelId: string;
  agentDefaultEngineId: string;
  agentCommandPolicy: AgentCommandPolicySetting;
  hiddenModules: string[];
  notifications: NotificationSettings;
  quizShortcuts: QuizShortcutSettings;
  reviewShortcuts: ReviewShortcutSettings;
}

export interface FontPresetOption {
  value: string;
  label: string;
}

export const DEFAULT_FONT_SETTINGS: FontSettings = {
  heading: { en: "Cambria", zh: "Microsoft YaHei" },
  ui: { en: "Segoe UI", zh: "Microsoft YaHei" },
  badge: { en: "Cascadia Mono", zh: "Microsoft YaHei" },
  mono: { en: "Cascadia Mono", zh: "Microsoft YaHei" },
};

export const EN_FONT_PRESETS: Record<FontRole, FontPresetOption[]> = {
  heading: [
    { value: "Cambria", label: "Cambria" },
    { value: "Times New Roman", label: "Times New Roman" },
    { value: "Georgia", label: "Georgia" },
    { value: "Segoe UI", label: "Segoe UI" },
    { value: "Arial", label: "Arial" },
  ],
  ui: [
    { value: "Segoe UI", label: "Segoe UI" },
    { value: "Arial", label: "Arial" },
    { value: "Cambria", label: "Cambria" },
    { value: "Times New Roman", label: "Times New Roman" },
    { value: "Verdana", label: "Verdana" },
  ],
  badge: [
    { value: "Cascadia Mono", label: "Cascadia Mono" },
    { value: "Consolas", label: "Consolas" },
    { value: "Segoe UI", label: "Segoe UI" },
    { value: "Courier New", label: "Courier New" },
  ],
  mono: [
    { value: "Cascadia Mono", label: "Cascadia Mono" },
    { value: "Consolas", label: "Consolas" },
    { value: "Courier New", label: "Courier New" },
  ],
};

export const ZH_FONT_PRESETS: FontPresetOption[] = [
  { value: "Microsoft YaHei", label: "微软雅黑 (Microsoft YaHei)" },
  { value: "SimSun", label: "宋体 (SimSun)" },
  { value: "SimHei", label: "黑体 (SimHei)" },
  { value: "KaiTi", label: "楷体 (KaiTi)" },
  { value: "FangSong", label: "仿宋 (FangSong)" },
  { value: "DengXian", label: "等线 (DengXian)" },
];

export const DEFAULT_APP_SETTINGS: AppSettings = {
  theme: "system",
  language: "zh",
  fonts: {
    heading: { ...DEFAULT_FONT_SETTINGS.heading },
    ui: { ...DEFAULT_FONT_SETTINGS.ui },
    badge: { ...DEFAULT_FONT_SETTINGS.badge },
    mono: { ...DEFAULT_FONT_SETTINGS.mono },
  },
  sidebarWidth: 300,
  workspaceSortMode: "default",
  navLayout: "left",
  leftNavPinned: false,
  topBarExpandedAll: false,
  directorySidebarCollapsed: false,
  directorySidebarHoverExpand: true,
  reasoningPanelOpen: false,
  reasoningPanelWidth: 340,
  agentDockOpen: false,
  agentDockWidth: 420,
  agentDefaultModelId: "",
  agentDefaultEngineId: "api",
  agentCommandPolicy: "ask",
  hiddenModules: [],
  notifications: { ...DEFAULT_NOTIFICATION_SETTINGS },
  quizShortcuts: { ...DEFAULT_QUIZ_SHORTCUTS },
  reviewShortcuts: { ...DEFAULT_REVIEW_SHORTCUTS },
};

const SETTINGS_STORAGE_KEY = "heron.appSettings.v1";
const LEGACY_THEME_KEY = "heron.theme";

export function clampSidebarWidth(value: number): number {
  if (!Number.isFinite(value)) return DEFAULT_APP_SETTINGS.sidebarWidth;
  return Math.max(240, Math.min(460, Math.round(value)));
}

export function clampReasoningPanelWidth(value: number): number {
  if (!Number.isFinite(value)) return DEFAULT_APP_SETTINGS.reasoningPanelWidth;
  return Math.max(260, Math.min(560, Math.round(value)));
}

export function clampAgentDockWidth(value: number): number {
  if (!Number.isFinite(value)) return DEFAULT_APP_SETTINGS.agentDockWidth;
  return Math.max(260, Math.min(680, Math.round(value)));
}

function normalizeFontRole(raw: unknown, fallback: FontRoleConfig): FontRoleConfig {
  if (!raw || typeof raw !== "object") return { ...fallback };
  const obj = raw as Partial<FontRoleConfig>;
  return {
    en: typeof obj.en === "string" && obj.en.trim() ? obj.en.trim() : fallback.en,
    zh: typeof obj.zh === "string" && obj.zh.trim() ? obj.zh.trim() : fallback.zh,
  };
}

function normalizeShortcutValue(raw: unknown, fallback: string): string {
  if (typeof raw !== "string") return fallback;
  const trimmed = raw.trim();
  return trimmed || fallback;
}

export function normalizeQuizShortcuts(raw: unknown): QuizShortcutSettings {
  const obj = raw && typeof raw === "object" ? (raw as Partial<QuizShortcutSettings>) : {};
  return {
    sequentialReveal: normalizeShortcutValue(obj.sequentialReveal, DEFAULT_QUIZ_SHORTCUTS.sequentialReveal),
    sequentialNext: normalizeShortcutValue(obj.sequentialNext, DEFAULT_QUIZ_SHORTCUTS.sequentialNext),
  };
}

/** ``saved`` is the whole stored settings object, so that keys bound before the move survive. */
function normalizeReviewShortcuts(saved: Record<string, unknown>): ReviewShortcutSettings {
  const own = saved.reviewShortcuts as Partial<ReviewShortcutSettings> | undefined;
  const old = saved.quizShortcuts as Record<string, unknown> | undefined;
  const pick = (key: keyof ReviewShortcutSettings, oldKey: string) =>
    normalizeShortcutValue(own?.[key] ?? old?.[oldKey], DEFAULT_REVIEW_SHORTCUTS[key]);
  return {
    reveal: pick("reveal", "ankiReveal"),
    again: pick("again", "ankiRateAgain"),
    hard: pick("hard", "ankiRateHard"),
    good: pick("good", "ankiRateGood"),
  };
}

export function matchesShortcut(e: KeyboardEvent, binding: string): boolean {
  const target = (binding || "").trim();
  if (!target) return false;
  if (target === "Space") {
    return e.code === "Space" || e.key === " ";
  }
  if (target === "Enter") {
    return e.key === "Enter" || e.code === "Enter" || e.code === "NumpadEnter";
  }
  if (target === "Tab") {
    return e.key === "Tab" || e.code === "Tab";
  }
  if (target === "Escape") {
    return e.key === "Escape" || e.code === "Escape";
  }
  if (target.length === 1) {
    return e.key.toLowerCase() === target.toLowerCase();
  }
  return e.code === target || e.key.toLowerCase() === target.toLowerCase();
}

export function captureShortcutFromEvent(e: KeyboardEvent): string | null {
  if (e.key === "Shift" || e.key === "Control" || e.key === "Alt" || e.key === "Meta") {
    return null;
  }
  if (e.code === "Space" || e.key === " ") return "Space";
  if (e.key === "Enter" || e.code === "NumpadEnter") return "Enter";
  if (e.key === "Tab") return "Tab";
  if (e.key === "Escape") return "Escape";
  if (e.key.length === 1) return e.key.toUpperCase();
  return e.code || e.key;
}

export function normalizeAppSettings(raw: unknown): AppSettings {
  const obj = raw && typeof raw === "object" ? (raw as Partial<AppSettings>) : {};
  const theme: ThemePreference =
    obj.theme === "day" || obj.theme === "night" || obj.theme === "system"
      ? obj.theme
      : DEFAULT_APP_SETTINGS.theme;
  const language: AppLanguage =
    obj.language === "zh" || obj.language === "en" ? obj.language : DEFAULT_APP_SETTINGS.language;
  const workspaceSortMode: WorkspaceSortMode =
    obj.workspaceSortMode === "default" ||
    obj.workspaceSortMode === "time" ||
    obj.workspaceSortMode === "name"
      ? obj.workspaceSortMode
      : DEFAULT_APP_SETTINGS.workspaceSortMode;

  const rawFonts = obj.fonts && typeof obj.fonts === "object" ? obj.fonts : {};
  const fonts: FontSettings = {
    heading: normalizeFontRole((rawFonts as Partial<FontSettings>).heading, DEFAULT_FONT_SETTINGS.heading),
    ui: normalizeFontRole((rawFonts as Partial<FontSettings>).ui, DEFAULT_FONT_SETTINGS.ui),
    badge: normalizeFontRole((rawFonts as Partial<FontSettings>).badge, DEFAULT_FONT_SETTINGS.badge),
    mono: normalizeFontRole((rawFonts as Partial<FontSettings>).mono, DEFAULT_FONT_SETTINGS.mono),
  };

  const navLayout: NavLayout =
    obj.navLayout === "top" || obj.navLayout === "left"
      ? obj.navLayout
      : DEFAULT_APP_SETTINGS.navLayout;
  const leftNavPinned = typeof obj.leftNavPinned === "boolean" ? obj.leftNavPinned : DEFAULT_APP_SETTINGS.leftNavPinned;
  const topBarExpandedAll =
    typeof obj.topBarExpandedAll === "boolean" ? obj.topBarExpandedAll : DEFAULT_APP_SETTINGS.topBarExpandedAll;
  const directorySidebarCollapsed =
    typeof obj.directorySidebarCollapsed === "boolean"
      ? obj.directorySidebarCollapsed
      : DEFAULT_APP_SETTINGS.directorySidebarCollapsed;
  const directorySidebarHoverExpand =
    typeof obj.directorySidebarHoverExpand === "boolean"
      ? obj.directorySidebarHoverExpand
      : DEFAULT_APP_SETTINGS.directorySidebarHoverExpand;
  const reasoningPanelOpen =
    typeof obj.reasoningPanelOpen === "boolean" ? obj.reasoningPanelOpen : DEFAULT_APP_SETTINGS.reasoningPanelOpen;
  const agentDockOpen =
    typeof obj.agentDockOpen === "boolean" ? obj.agentDockOpen : DEFAULT_APP_SETTINGS.agentDockOpen;
  const agentDefaultModelId =
    typeof obj.agentDefaultModelId === "string" ? obj.agentDefaultModelId : DEFAULT_APP_SETTINGS.agentDefaultModelId;
  const agentDefaultEngineId =
    typeof obj.agentDefaultEngineId === "string" && obj.agentDefaultEngineId
      ? obj.agentDefaultEngineId
      : DEFAULT_APP_SETTINGS.agentDefaultEngineId;
  const agentCommandPolicy: AgentCommandPolicySetting =
    obj.agentCommandPolicy === "ask" ||
    obj.agentCommandPolicy === "auto" ||
    obj.agentCommandPolicy === "disabled"
      ? obj.agentCommandPolicy
      : DEFAULT_APP_SETTINGS.agentCommandPolicy;
  const hiddenModules = Array.isArray(obj.hiddenModules)
    ? Array.from(
        new Set(
          obj.hiddenModules
            .filter((item): item is string => typeof item === "string")
            .map((item) => item.trim())
            .filter(Boolean)
        )
      )
    : [];

  const rawNotif =
    obj.notifications && typeof obj.notifications === "object"
      ? (obj.notifications as Partial<NotificationSettings>)
      : {};
  const notifications: NotificationSettings = {
    inAppToast:
      typeof rawNotif.inAppToast === "boolean"
        ? rawNotif.inAppToast
        : DEFAULT_NOTIFICATION_SETTINGS.inAppToast,
    desktopSystem:
      typeof rawNotif.desktopSystem === "boolean"
        ? rawNotif.desktopSystem
        : DEFAULT_NOTIFICATION_SETTINGS.desktopSystem,
  };

  return {
    theme,
    language,
    fonts,
    sidebarWidth: clampSidebarWidth(Number(obj.sidebarWidth)),
    workspaceSortMode,
    navLayout,
    leftNavPinned,
    topBarExpandedAll,
    directorySidebarCollapsed,
    directorySidebarHoverExpand,
    reasoningPanelOpen,
    reasoningPanelWidth: clampReasoningPanelWidth(Number(obj.reasoningPanelWidth)),
    agentDockOpen,
    agentDockWidth: clampAgentDockWidth(Number(obj.agentDockWidth)),
    agentDefaultModelId,
    agentDefaultEngineId,
    agentCommandPolicy,
    hiddenModules,
    notifications,
    quizShortcuts: normalizeQuizShortcuts(obj.quizShortcuts),
    reviewShortcuts: normalizeReviewShortcuts(obj as Record<string, unknown>),
  };
}

export function loadAppSettings(): AppSettings {
  try {
    const rawStr = window.localStorage.getItem(SETTINGS_STORAGE_KEY);
    if (rawStr) {
      return normalizeAppSettings(JSON.parse(rawStr));
    }
    // Migrate legacy theme preference if present
    const legacyTheme = window.localStorage.getItem(LEGACY_THEME_KEY);
    if (legacyTheme === "day" || legacyTheme === "night" || legacyTheme === "system") {
      return normalizeAppSettings({ theme: legacyTheme });
    }
  } catch {
    // ignore storage errors
  }
  return normalizeAppSettings(null);
}

export function saveAppSettings(patch: Partial<AppSettings>): AppSettings {
  const current = loadAppSettings();
  const mergedFonts: FontSettings = {
    heading: { ...current.fonts.heading, ...(patch.fonts?.heading || {}) },
    ui: { ...current.fonts.ui, ...(patch.fonts?.ui || {}) },
    badge: { ...current.fonts.badge, ...(patch.fonts?.badge || {}) },
    mono: { ...current.fonts.mono, ...(patch.fonts?.mono || {}) },
  };
  const next = normalizeAppSettings({
    ...current,
    ...patch,
    fonts: mergedFonts,
    notifications: patch.notifications
      ? { ...current.notifications, ...patch.notifications }
      : current.notifications,
    quizShortcuts: patch.quizShortcuts
      ? { ...current.quizShortcuts, ...patch.quizShortcuts }
      : current.quizShortcuts,
    reviewShortcuts: patch.reviewShortcuts ?? current.reviewShortcuts,
  });

  try {
    window.localStorage.setItem(SETTINGS_STORAGE_KEY, JSON.stringify(next));
    window.localStorage.setItem(LEGACY_THEME_KEY, next.theme);
  } catch {
    // ignore storage errors
  }
  return next;
}

export function formatFontFamily(name: string): string {
  const trimmed = name.trim();
  if (!trimmed) return "sans-serif";
  if (/^[a-zA-Z0-9-]+$/.test(trimmed)) return trimmed;
  return `"${trimmed.replace(/"/g, '\\"')}"`;
}

function buildFontStack(role: FontRole, cfg: FontRoleConfig, lang: AppLanguage): string {
  const fallback =
    role === "heading"
      ? "Georgia, serif"
      : role === "mono" || role === "badge"
        ? "Consolas, monospace"
        : "sans-serif";
  if (lang === "zh") {
    return `${formatFontFamily(cfg.en)}, ${formatFontFamily(cfg.zh)}, ${fallback}`;
  }
  return `${formatFontFamily(cfg.en)}, ${fallback}`;
}

export function applyFontsToRoot(fonts: FontSettings, lang: AppLanguage): void {
  const root = document.documentElement;
  root.style.setProperty("--font-heading", buildFontStack("heading", fonts.heading, lang));
  const uiStack = buildFontStack("ui", fonts.ui, lang);
  root.style.setProperty("--font-ui", uiStack);
  root.style.setProperty("--font-main", uiStack);
  root.style.setProperty("--font-badge", buildFontStack("badge", fonts.badge, lang));
  root.style.setProperty("--font-mono", buildFontStack("mono", fonts.mono, lang));
  root.lang = lang === "zh" ? "zh-CN" : "en";
}

export function resolveTheme(pref: ThemePreference): ResolvedTheme {
  if (pref === "day" || pref === "night") return pref;
  if (typeof window !== "undefined" && window.matchMedia) {
    return window.matchMedia("(prefers-color-scheme: dark)").matches ? "night" : "day";
  }
  return "day";
}

export function applyThemeToRoot(pref: ThemePreference): ResolvedTheme {
  const resolved = resolveTheme(pref);
  document.documentElement.dataset.theme = resolved;
  document.documentElement.style.colorScheme = resolved === "night" ? "dark" : "light";
  return resolved;
}
