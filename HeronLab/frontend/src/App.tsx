import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { version as appVersion } from "../package.json";
import { api, type AgentActiveRun, LLMProfile, ReasoningTrace } from "./api";
import heronMark from "./assets/brand/heron-mark.svg";
import heronWordmark from "./assets/brand/heron-wordmark.svg";
import { AgentDockPanel } from "./components/framework/AgentDockPanel";
import { DirectorySidebar } from "./components/framework/DirectorySidebar";
import { MessageCenter } from "./components/framework/MessageCenter";
import { UndoToastHost } from "./components/framework/UndoToastHost";
import { LeftModuleRail } from "./components/framework/LeftModuleRail";
import { useModuleAttention } from "./components/framework/ModuleAttention";
import { modulePlace } from "./components/framework/place";
import { TopModuleBar } from "./components/framework/TopModuleBar";
import type {
  ActiveWorkspaceRef,
  DirectorySidebarRegistration,
  StartMapping,
} from "./components/framework/types";
import { SettingsModal, type ModelsSubTab } from "./components/SettingsModal";
import { I18nProvider, useI18n } from "./i18n";
import { getVisibleTabs, HERON_TABS } from "./moduleRegistry";
import {
  applyFontsToRoot,
  applyThemeToRoot,
  AppSettings,
  loadAppSettings,
  ResolvedTheme,
  resolveTheme,
  saveAppSettings,
} from "./settings/appSettings";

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
  const isTabVisible = useCallback(
    (tabId: string) => visibleOrderedTabs.some((tab) => tab.id === tabId),
    [visibleOrderedTabs]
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
  const [modelsPage, setModelsPage] = useState<ModelsSubTab | null>(null);
  const openModelSettings = useCallback((page: ModelsSubTab) => {
    setModelsPage(page);
    setSettingsOpen(true);
  }, []);
  const [reasoningTraces, setReasoningTraces] = useState<ReasoningTrace[]>([]);
  const [llmProfiles, setLlmProfiles] = useState<LLMProfile[]>([]);
  const [directoryReg, setDirectoryReg] = useState<DirectorySidebarRegistration | null>(null);
  const [activeWorkspace, setActiveWorkspace] = useState<ActiveWorkspaceRef | null>(null);
  const [reloadToken, setReloadToken] = useState(0);
  const [pendingMapping, setPendingMapping] = useState<{ tabId: string; start: StartMapping } | null>(null);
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
  const attention = useModuleAttention(reloadToken, settings.hiddenModules);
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
    if (current.navigationMode !== "directory") {
      setDirectoryReg(null);
    }
    if (!current.usesAgentDock) {
      setActiveWorkspace(null);
    }
  }, [current.id, current.navigationMode, current.usesAgentDock]);

  const handleNavigateTab = useCallback((tabId: string, workspaceId?: string) => {
    if (workspaceId) {
      setPendingWorkspaceJump({ tabId, workspaceId });
    }
    setActiveTab(tabId);
  }, []);

  // The module manager restores its place when it opens, so writing it first leads there.
  const handleOpenArchive = useCallback((moduleId: string) => {
    const manager = HERON_TABS.find((tab) => tab.id === "modules")!;
    const place = modulePlace(manager.id, manager.remembers);
    place.write("item", moduleId);
    place.write("tab", "archived");
    setActiveTab(manager.id);
  }, []);

  const handleStartMapping = useCallback((tabId: string, start: StartMapping) => {
    setPendingMapping({ tabId, start });
    setActiveTab(tabId);
  }, []);

  const handleConsumeStartMapping = useCallback(() => {
    setPendingMapping(null);
  }, []);

  const handleConsumeInitialWorkspace = useCallback(() => {
    setPendingWorkspaceJump(null);
  }, []);

  const handleConsumeInitialSession = useCallback(() => {
    setPendingSessionJump(null);
  }, []);

  const handleNavigateToSession = useCallback(
    (moduleType: string, workspaceId: string, sessionId: string) => {
      // The session page shows every chat itself; elsewhere the module's chat dock does.
      const tabId = activeTab === "sessions" ? activeTab : moduleType;
      if (tabId === "sessions") {
        setPendingSessionJump({ tabId, workspaceId, sessionId });
        return;
      }
      setPendingWorkspaceJump({ tabId, workspaceId });
      setPendingSessionJump({ tabId, workspaceId, sessionId });
      setActiveTab(tabId);
      onUpdateSettings({ agentDockOpen: true });
    },
    [activeTab, onUpdateSettings]
  );

  const handleWorkspaceMutated = useCallback((moduleType: string, workspaceId: string) => {
    window.dispatchEvent(
      new CustomEvent("heron:workspace-mutated", { detail: { moduleType, workspaceId } })
    );
  }, []);

  const ActiveComponent = current.component;
  const openArchive = current.hasArchive ? () => handleOpenArchive(current.id) : undefined;
  const isLeftNav = settings.navLayout === "left";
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
              <img className="brand-mark" src={heronMark} alt="" />
              <div className="brand-text">
                <img className="brand-wordmark" src={heronWordmark} alt="HeronLab" />
                <div className="brand-version">v{appVersion}</div>
              </div>
            </div>
          </div>

          <div className="topbar-actions">
            <MessageCenter
              tabs={visibleOrderedTabs}
              attention={attention}
              focusedSessionId={focusedSessionId}
              notifications={settings.notifications}
              onNavigateToSession={handleNavigateToSession}
              onNavigateTab={handleNavigateTab}
              onActiveRunsChange={setActiveRuns}
            />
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
          tabBadges={attention.badges}
          onToggleExpandedAll={() =>
            onUpdateSettings({ topBarExpandedAll: !settings.topBarExpandedAll })
          }
          onSelectTab={setActiveTab}
          onSwitchToLeft={toggleNavLayout}
          onReorderTabs={handleReorderTabs}
        />
      )}

      <div className={`app-body ${isLeftNav ? "app-body--left-nav" : "app-body--top-nav"}`}>
        {isLeftNav && (
          <LeftModuleRail
            tabs={visibleOrderedTabs}
            activeTab={activeTab}
            pinned={settings.leftNavPinned}
            tabBadges={attention.badges}
            onSelectTab={setActiveTab}
            onTogglePin={() =>
              onUpdateSettings({ leftNavPinned: !settings.leftNavPinned })
            }
            onSwitchToTop={toggleNavLayout}
            onReorderTabs={handleReorderTabs}
          />
        )}

        {current.navigationMode === "directory" && (
          <DirectorySidebar
            config={directoryReg}
            collapsed={settings.directorySidebarCollapsed}
            width={settings.sidebarWidth}
            hoverExpand={settings.directorySidebarHoverExpand}
            onToggleCollapsed={() =>
              onUpdateSettings({
                directorySidebarCollapsed: !settings.directorySidebarCollapsed,
              })
            }
            onWidthChange={(w) => onUpdateSettings({ sidebarWidth: w })}
            onOpenArchive={openArchive}
          />
        )}

        <main className={workspaceClasses} ref={workspaceRef}>
          <ActiveComponent
            place={modulePlace(current.id, current.remembers)}
            settings={settings}
            onUpdateSettings={onUpdateSettings}
            onNavigateTab={handleNavigateTab}
            isTabVisible={isTabVisible}
            reviewAvailable={visibleOrderedTabs.some((tab) => tab.hostsReview)}
            onOpenModelSettings={openModelSettings}
            registerDirectory={setDirectoryReg}
            onActiveWorkspaceChange={setActiveWorkspace}
            reloadToken={reloadToken}
            initialWorkspaceId={
              pendingWorkspaceJump && pendingWorkspaceJump.tabId === current.id
                ? pendingWorkspaceJump.workspaceId
                : undefined
            }
            onConsumeInitialWorkspace={handleConsumeInitialWorkspace}
            onStartMapping={handleStartMapping}
            onOpenArchive={openArchive}
            startMapping={pendingMapping?.tabId === current.id ? pendingMapping.start : null}
            onConsumeStartMapping={handleConsumeStartMapping}
            activeRuns={activeRuns}
            initialSessionId={
              pendingSessionJump?.tabId === current.id ? pendingSessionJump.sessionId : undefined
            }
            onConsumeInitialSession={handleConsumeInitialSession}
            onActiveSessionChange={setFocusedSessionId}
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
            defaultEngineId={settings.agentDefaultEngineId}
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
            onChangeDefaultEngine={(id) =>
              onUpdateSettings({ agentDefaultEngineId: id })
            }
            onChangeCommandPolicy={(p) =>
              onUpdateSettings({ agentCommandPolicy: p })
            }
          />
        )}
      </div>

      <UndoToastHost />

      <SettingsModal
        open={settingsOpen}
        modelsPage={modelsPage}
        settings={settings}
        resolvedTheme={resolvedTheme}
        onUpdateSettings={onUpdateSettings}
        onStorageMigrated={() => {
          setReloadToken((n) => n + 1);
          void refreshLlmProfiles();
        }}
        onClose={() => {
          setSettingsOpen(false);
          if (modelsPage) {
            // The module that asked for this page shows the new choices.
            setModelsPage(null);
            setReloadToken((n) => n + 1);
          }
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
