import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { api, type AgentActiveRun, LLMProfile, ReasoningTrace } from "./api";
import { AgentDockPanel } from "./components/framework/AgentDockPanel";
import { DirectorySidebar } from "./components/framework/DirectorySidebar";
import { GlobalNoticeBar } from "./components/framework/GlobalNoticeBar";
import { LeftModuleRail } from "./components/framework/LeftModuleRail";
import { TopModuleBar } from "./components/framework/TopModuleBar";
import type {
  ActiveWorkspaceRef,
  DirectorySidebarRegistration,
} from "./components/framework/types";
import { SettingsModal } from "./components/SettingsModal";
import { TopbarTaskPill } from "./components/TaskProgressCenter";
import { I18nProvider, useI18n } from "./i18n";
import { getVisibleTabs, HERON_TABS, HeronTabIcon } from "./moduleRegistry";
import {
  applyFontsToRoot,
  applyThemeToRoot,
  AppSettings,
  loadAppSettings,
  ResolvedTheme,
  resolveTheme,
  saveAppSettings,
} from "./settings/appSettings";

const TabIconSvg: React.FC<{ icon: HeronTabIcon }> = ({ icon }) => {
  if (icon === "syllabus") {
    return (
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="square" strokeLinejoin="miter" aria-hidden="true">
        <path d="M9 5H5v14h14V5h-4" />
        <rect x="9" y="3" width="6" height="4" />
        <path d="M9 12h6M9 16h4" />
      </svg>
    );
  }
  if (icon === "quiz") {
    return (
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="square" strokeLinejoin="miter" aria-hidden="true">
        <rect x="4" y="4" width="16" height="16" />
        <path d="M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.9.4-1.5 1-1.5 2" />
        <circle cx="11.5" cy="17" r="0.8" fill="currentColor" stroke="none" />
      </svg>
    );
  }
  if (icon === "sessions") {
    return (
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="square" strokeLinejoin="miter" aria-hidden="true">
        <path d="M4 4h16v12H8l-4 4V4z" />
        <path d="M8 9h8M8 12h5" />
      </svg>
    );
  }
  if (icon === "modules") {
    return (
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="square" strokeLinejoin="miter" aria-hidden="true">
        <rect x="4" y="4" width="6" height="6" />
        <rect x="14" y="4" width="6" height="6" />
        <rect x="4" y="14" width="6" height="6" />
        <rect x="14" y="14" width="6" height="6" />
      </svg>
    );
  }
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="square" strokeLinejoin="miter" aria-hidden="true">
      <path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v18H6.5A2.5 2.5 0 0 1 4 18.5z" />
      <path d="M4 18.5A2.5 2.5 0 0 1 6.5 16H20" />
      <path d="M9 8h7" />
    </svg>
  );
};

const renderTabIcon = (icon: HeronTabIcon) => <TabIconSvg icon={icon} />;

type WorkspaceSize = "wide" | "narrow" | "compact" | "tiny";

function getWorkspaceSize(width: number): WorkspaceSize {
  if (width <= 360) return "tiny";
  if (width <= 560) return "compact";
  if (width <= 760) return "narrow";
  return "wide";
}

const AppContent: React.FC<{
  settings: AppSettings;
  resolvedTheme: ResolvedTheme;
  onUpdateSettings: (patch: Partial<AppSettings>) => void;
}> = ({ settings, resolvedTheme, onUpdateSettings }) => {
  const { t } = useI18n();
  const [activeTab, setActiveTab] = useState<string>("textbook");
  const [tabOrder, setTabOrder] = useState<string[]>(() => {
    try {
      const raw = window.localStorage.getItem("heron.moduleTabOrder");
      if (raw) {
        const parsed = JSON.parse(raw);
        if (Array.isArray(parsed)) return parsed.filter((x) => typeof x === "string");
      }
    } catch {
      // ignore storage errors
    }
    return HERON_TABS.map((t) => t.id);
  });
  const orderedTabs = React.useMemo(() => {
    const byId = new Map(HERON_TABS.map((tab) => [tab.id, tab]));
    const list: typeof HERON_TABS = [];
    for (const id of tabOrder) {
      const item = byId.get(id);
      if (item) {
        list.push(item);
        byId.delete(id);
      }
    }
    for (const rest of byId.values()) list.push(rest);
    return list;
  }, [tabOrder]);
  const visibleOrderedTabs = React.useMemo(
    () => getVisibleTabs(orderedTabs, settings.hiddenModules),
    [orderedTabs, settings.hiddenModules]
  );
  const current =
    visibleOrderedTabs.find((tab) => tab.id === activeTab) ||
    visibleOrderedTabs[0] ||
    orderedTabs[0];
  useEffect(() => {
    if (
      visibleOrderedTabs.length > 0 &&
      !visibleOrderedTabs.some((t) => t.id === activeTab)
    ) {
      setActiveTab(visibleOrderedTabs[0].id);
    }
  }, [visibleOrderedTabs, activeTab]);
  const handleReorderTabs = useCallback((nextIds: string[]) => {
    setTabOrder((prev) => {
      const nextSet = new Set(nextIds);
      const seenPrev = new Set<string>();
      const used = new Set<string>();
      const queue = [...nextIds];
      const merged: string[] = [];
      for (const id of prev) {
        if (seenPrev.has(id)) continue;
        seenPrev.add(id);
        if (nextSet.has(id)) {
          while (queue.length > 0) {
            const replacement = queue.shift()!;
            if (!used.has(replacement)) {
              merged.push(replacement);
              used.add(replacement);
              break;
            }
          }
        } else if (!used.has(id)) {
          merged.push(id);
          used.add(id);
        }
      }
      for (const id of queue) {
        if (!used.has(id)) {
          merged.push(id);
          used.add(id);
        }
      }
      try {
        window.localStorage.setItem("heron.moduleTabOrder", JSON.stringify(merged));
      } catch {
        // ignore storage errors
      }
      return merged;
    });
  }, []);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [reasoningTraces, setReasoningTraces] = useState<ReasoningTrace[]>([]);
  const [llmProfiles, setLlmProfiles] = useState<LLMProfile[]>([]);
  const [directoryReg, setDirectoryReg] = useState<DirectorySidebarRegistration | null>(null);
  const [activeWorkspace, setActiveWorkspace] = useState<ActiveWorkspaceRef | null>(null);
  const [reloadToken, setReloadToken] = useState(0);
  const [pendingWorkspaceJump, setPendingWorkspaceJump] = useState<{
    tabId: string;
    workspaceId: string;
  } | null>(null);
  const [pendingSessionJump, setPendingSessionJump] = useState<{
    tabId: string;
    workspaceId: string;
    sessionId: string;
  } | null>(null);
  const [activeRuns, setActiveRuns] = useState<AgentActiveRun[]>([]);
  const [focusedSessionId, setFocusedSessionId] = useState<string | null>(null);
  const [quizTotalDue, setQuizTotalDue] = useState(0);
  const [ankiReminderEnabled, setAnkiReminderEnabled] = useState(true);
  const [ankiReminderDismissed, setAnkiReminderDismissed] = useState(false);
  const [workspaceSize, setWorkspaceSize] = useState<WorkspaceSize>("wide");
  const workspaceRef = useRef<HTMLElement | null>(null);

  useLayoutEffect(() => {
    const el = workspaceRef.current;
    if (!el) return;

    const measureWidth = (width: number) => {
      const next = getWorkspaceSize(width);
      setWorkspaceSize((prev) => (prev === next ? prev : next));
    };

    const styles = window.getComputedStyle(el);
    measureWidth(
      el.clientWidth -
        parseFloat(styles.paddingLeft || "0") -
        parseFloat(styles.paddingRight || "0")
    );

    const observer = new ResizeObserver((entries) => {
      const entry = entries[0];
      if (entry) measureWidth(entry.contentRect.width);
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  const workspaceClasses = [
    "container",
    "container--workspace",
    current.workspaceContainerClass || "",
    workspaceSize !== "wide" ? "workspace--narrow" : "",
    workspaceSize === "compact" || workspaceSize === "tiny" ? "workspace--compact" : "",
    workspaceSize === "tiny" ? "workspace--tiny" : "",
  ]
    .filter(Boolean)
    .join(" ");

  const hasActiveThinking = reasoningTraces.some(
    (tr) => tr.status === "thinking" || tr.status === "answering"
  );

  const refreshLlmProfiles = useCallback(async () => {
    try {
      const list = await api.listLLMProfiles();
      setLlmProfiles(list);
    } catch {
      // ignore transient errors
    }
  }, []);

  useEffect(() => {
    void refreshLlmProfiles();
  }, [refreshLlmProfiles]);

  const refreshQuizDueStatus = useCallback(async () => {
    try {
      const [decks, quizSettings] = await Promise.all([
        api.listQuizDecks(),
        api.getQuizSettings().catch(() => null),
      ]);
      const totalDue = decks.reduce((sum, d) => sum + (d.due_count ?? 0), 0);
      setQuizTotalDue(totalDue);
      if (quizSettings && typeof quizSettings.anki_reminder_enabled === "boolean") {
        setAnkiReminderEnabled(quizSettings.anki_reminder_enabled);
      }
    } catch {
      // ignore transient errors
    }
  }, []);

  useEffect(() => {
    void refreshQuizDueStatus();

    const onWorkspaceMutated = (e: Event) => {
      const detail = (e as CustomEvent<{ moduleType?: string }>).detail;
      if (!detail?.moduleType || detail.moduleType === "quiz") {
        void refreshQuizDueStatus();
      }
    };
    const onSettingsUpdated = () => {
      void refreshQuizDueStatus();
    };
    const onWindowFocus = () => {
      void refreshQuizDueStatus();
    };

    window.addEventListener("heron:workspace-mutated", onWorkspaceMutated);
    window.addEventListener("heron:settings-updated", onSettingsUpdated);
    window.addEventListener("focus", onWindowFocus);
    const timer = window.setInterval(() => void refreshQuizDueStatus(), 10 * 60 * 1000);

    return () => {
      window.removeEventListener("heron:workspace-mutated", onWorkspaceMutated);
      window.removeEventListener("heron:settings-updated", onSettingsUpdated);
      window.removeEventListener("focus", onWindowFocus);
      window.clearInterval(timer);
    };
  }, [refreshQuizDueStatus, reloadToken]);

  const fetchReasoning = useCallback(async () => {
    try {
      const data = await api.listReasoning(30);
      setReasoningTraces(data);
    } catch {
      // ignore transient polling errors
    }
  }, []);

  useEffect(() => {
    fetchReasoning();
    const intervalMs = settings.agentDockOpen || hasActiveThinking ? 1000 : 3000;
    const timer = window.setInterval(fetchReasoning, intervalMs);
    return () => window.clearInterval(timer);
  }, [fetchReasoning, settings.agentDockOpen, hasActiveThinking]);

  useEffect(() => {
    if (!current.usesDirectorySidebar) {
      setDirectoryReg(null);
    }
    if (!current.usesAgentDock) {
      setActiveWorkspace(null);
    }
  }, [current.id, current.usesDirectorySidebar, current.usesAgentDock]);

  const handleNavigateTab = useCallback((tabId: string, workspaceId?: string) => {
    if (workspaceId) {
      setPendingWorkspaceJump({ tabId, workspaceId });
    }
    setActiveTab(tabId);
  }, []);

  const handleConsumeInitialWorkspace = useCallback(() => {
    setPendingWorkspaceJump(null);
  }, []);

  const handleConsumeInitialSession = useCallback(() => {
    setPendingSessionJump(null);
  }, []);

  const handleNavigateToSession = useCallback(
    (moduleType: string, workspaceId: string, sessionId: string) => {
      const tabId = moduleType;
      setPendingWorkspaceJump({ tabId, workspaceId });
      setPendingSessionJump({ tabId, workspaceId, sessionId });
      setActiveTab(tabId);
      onUpdateSettings({ agentDockOpen: true });
    },
    [onUpdateSettings]
  );

  const handleWorkspaceMutated = useCallback((moduleType: string, workspaceId: string) => {
    window.dispatchEvent(
      new CustomEvent("heron:workspace-mutated", { detail: { moduleType, workspaceId } })
    );
  }, []);

  const ActiveComponent = current.component;
  const isLeftNav = settings.navLayout === "left";
  const tabBadges = React.useMemo<Record<string, number> | undefined>(
    () => (quizTotalDue > 0 ? { quiz: quizTotalDue } : undefined),
    [quizTotalDue]
  );

  const toggleNavLayout = () =>
    onUpdateSettings({ navLayout: isLeftNav ? "top" : "left" });

  return (
    <div
      className={`app-shell ${isLeftNav ? "app-shell--left-nav" : "app-shell--top-nav"}`}
      style={{ "--chrome-top": isLeftNav ? "62px" : "106px" } as React.CSSProperties}
    >
      <header className="topbar">
        <div className="topbar-inner">
          <div className="topbar-left">
            <div className="brand">
              <span className="brand-mark" aria-hidden="true">
                <span className="brand-mark-inner" />
              </span>
              <div>
                <div className="brand-title">HeronLab</div>
                <div className="brand-sub">{t("brand.subtitle")}</div>
              </div>
            </div>
          </div>

          <div className="topbar-actions">
            <TopbarTaskPill />
            <button
              type="button"
              className="settings-trigger-btn"
              onClick={() => setSettingsOpen(true)}
            >
              <span aria-hidden="true">⚙</span>
              <span>{t("nav.settings")}</span>
            </button>
          </div>
        </div>
      </header>

      {!isLeftNav && (
        <TopModuleBar
          tabs={visibleOrderedTabs}
          activeTab={activeTab}
          expandedAll={settings.topBarExpandedAll}
          tabBadges={tabBadges}
          onToggleExpandedAll={() =>
            onUpdateSettings({ topBarExpandedAll: !settings.topBarExpandedAll })
          }
          onSelectTab={setActiveTab}
          onSwitchToLeft={toggleNavLayout}
          onReorderTabs={handleReorderTabs}
          renderIcon={renderTabIcon}
        />
      )}

      <GlobalNoticeBar
        activeSessionId={focusedSessionId}
        onNavigateToSession={handleNavigateToSession}
        onActiveRunsChange={setActiveRuns}
      />

      {ankiReminderEnabled &&
        quizTotalDue > 0 &&
        activeTab !== "quiz" &&
        !ankiReminderDismissed && (
          <div className="global-notice-bar" role="status" aria-live="polite">
            <div className="global-notice-item status-waiting_approval">
              <span className="session-run-dot status-waiting_approval" aria-hidden="true" />
              <span className="global-notice-text">
                {t("notice.ankiDueReminder").replace("{count}", String(quizTotalDue))}
              </span>
              <div className="global-notice-actions">
                <button
                  type="button"
                  className="global-notice-view-btn"
                  onClick={() => setActiveTab("quiz")}
                >
                  {t("notice.ankiGoReview")}
                </button>
                <button
                  type="button"
                  className="global-notice-close-btn"
                  aria-label={t("common.close")}
                  title={t("common.close")}
                  onClick={() => setAnkiReminderDismissed(true)}
                >
                  ×
                </button>
              </div>
            </div>
          </div>
        )}

      <div className={`app-body ${isLeftNav ? "app-body--left-nav" : "app-body--top-nav"}`}>
        {isLeftNav && (
          <LeftModuleRail
            tabs={visibleOrderedTabs}
            activeTab={activeTab}
            pinned={settings.leftNavPinned}
            tabBadges={tabBadges}
            onSelectTab={setActiveTab}
            onTogglePin={() =>
              onUpdateSettings({ leftNavPinned: !settings.leftNavPinned })
            }
            onSwitchToTop={toggleNavLayout}
            onReorderTabs={handleReorderTabs}
            renderIcon={renderTabIcon}
          />
        )}

        {current.usesDirectorySidebar && (
          <DirectorySidebar
            config={directoryReg}
            collapsed={settings.directorySidebarCollapsed}
            width={settings.sidebarWidth}
            onToggleCollapsed={() =>
              onUpdateSettings({
                directorySidebarCollapsed: !settings.directorySidebarCollapsed,
              })
            }
            onWidthChange={(w) => onUpdateSettings({ sidebarWidth: w })}
          />
        )}

        <main className={workspaceClasses} ref={workspaceRef}>
          <ActiveComponent
            settings={settings}
            onUpdateSettings={onUpdateSettings}
            onNavigateTab={handleNavigateTab}
            registerDirectory={setDirectoryReg}
            onActiveWorkspaceChange={setActiveWorkspace}
            reloadToken={reloadToken}
            initialWorkspaceId={
              pendingWorkspaceJump && pendingWorkspaceJump.tabId === current.id
                ? pendingWorkspaceJump.workspaceId
                : undefined
            }
            onConsumeInitialWorkspace={handleConsumeInitialWorkspace}
          />
        </main>

        {current.usesAgentDock && (
          <AgentDockPanel
            open={settings.agentDockOpen}
            width={settings.agentDockWidth}
            activeWorkspace={activeWorkspace}
            liveTraces={reasoningTraces}
            activeRuns={activeRuns}
            llmProfiles={llmProfiles}
            defaultModelId={settings.agentDefaultModelId}
            commandPolicy={settings.agentCommandPolicy}
            initialSessionId={
              pendingSessionJump &&
              pendingSessionJump.tabId === current.id &&
              activeWorkspace?.workspaceId === pendingSessionJump.workspaceId
                ? pendingSessionJump.sessionId
                : undefined
            }
            onConsumeInitialSession={handleConsumeInitialSession}
            onActiveSessionChange={setFocusedSessionId}
            onWorkspaceMutated={handleWorkspaceMutated}
            onToggleOpen={() =>
              onUpdateSettings({ agentDockOpen: !settings.agentDockOpen })
            }
            onWidthChange={(w) => onUpdateSettings({ agentDockWidth: w })}
            onChangeDefaultModel={(id) =>
              onUpdateSettings({ agentDefaultModelId: id })
            }
            onChangeCommandPolicy={(p) =>
              onUpdateSettings({ agentCommandPolicy: p })
            }
          />
        )}
      </div>

      <SettingsModal
        open={settingsOpen}
        settings={settings}
        resolvedTheme={resolvedTheme}
        onUpdateSettings={onUpdateSettings}
        onStorageMigrated={() => {
          setReloadToken((n) => n + 1);
          void refreshLlmProfiles();
        }}
        onClose={() => {
          setSettingsOpen(false);
          void refreshLlmProfiles();
        }}
      />
    </div>
  );
};

export const App: React.FC = () => {
  const [settings, setSettings] = useState<AppSettings>(() => loadAppSettings());
  const [resolvedTheme, setResolvedTheme] = useState<ResolvedTheme>(() =>
    resolveTheme(loadAppSettings().theme)
  );

  const handleUpdateSettings = useCallback((patch: Partial<AppSettings>) => {
    const next = saveAppSettings(patch);
    setSettings(next);
  }, []);

  useEffect(() => {
    setResolvedTheme(applyThemeToRoot(settings.theme));
  }, [settings.theme]);

  useEffect(() => {
    applyFontsToRoot(settings.fonts, settings.language);
  }, [settings.fonts, settings.language]);

  useEffect(() => {
    if (settings.theme !== "system" || !window.matchMedia) return;
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const onChange = () => setResolvedTheme(applyThemeToRoot("system"));
    if (typeof mq.addEventListener === "function") {
      mq.addEventListener("change", onChange);
      return () => mq.removeEventListener("change", onChange);
    }
    return undefined;
  }, [settings.theme]);

  return (
    <I18nProvider lang={settings.language}>
      <AppContent
        settings={settings}
        resolvedTheme={resolvedTheme}
        onUpdateSettings={handleUpdateSettings}
      />
    </I18nProvider>
  );
};
