import React, { useCallback, useEffect, useState } from "react";
import { api, ReasoningTrace } from "./api";
import { ReasoningPanel } from "./components/ReasoningPanel";
import { SettingsModal } from "./components/SettingsModal";
import { TopbarTaskPill } from "./components/TaskProgressCenter";
import { I18nProvider, useI18n } from "./i18n";
import { HERON_TABS, HeronTabIcon } from "./moduleRegistry";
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
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="square" strokeLinejoin="miter" aria-hidden="true">
      <path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v18H6.5A2.5 2.5 0 0 1 4 18.5z" />
      <path d="M4 18.5A2.5 2.5 0 0 1 6.5 16H20" />
      <path d="M9 8h7" />
    </svg>
  );
};

const LayoutSwitchIcon: React.FC<{ toTop: boolean }> = ({ toTop }) => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" aria-hidden="true">
    <rect x="3" y="4" width="18" height="16" />
    {toTop ? <line x1="3" y1="9" x2="21" y2="9" /> : <line x1="9" y1="4" x2="9" y2="20" />}
  </svg>
);

const AppContent: React.FC<{
  settings: AppSettings;
  resolvedTheme: ResolvedTheme;
  onUpdateSettings: (patch: Partial<AppSettings>) => void;
}> = ({ settings, resolvedTheme, onUpdateSettings }) => {
  const { t } = useI18n();
  const [activeTab, setActiveTab] = useState<string>("textbook");
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [railHover, setRailHover] = useState(false);
  const [reasoningTraces, setReasoningTraces] = useState<ReasoningTrace[]>([]);

  const hasActiveThinking = reasoningTraces.some(
    (tr) => tr.status === "thinking" || tr.status === "answering"
  );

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
    const intervalMs = settings.reasoningPanelOpen || hasActiveThinking ? 1000 : 3000;
    const timer = window.setInterval(fetchReasoning, intervalMs);
    return () => window.clearInterval(timer);
  }, [fetchReasoning, settings.reasoningPanelOpen, hasActiveThinking]);

  const handleClearReasoning = useCallback(async () => {
    try {
      await api.clearReasoning();
      setReasoningTraces([]);
    } catch {
      // ignore
    }
  }, []);

  const current = HERON_TABS.find((tab) => tab.id === activeTab) || HERON_TABS[0];
  const ActiveComponent = current.component;
  const isLeftNav = settings.navLayout === "left";
  const railExpanded = settings.leftNavPinned || railHover;

  const toggleNavLayout = () =>
    onUpdateSettings({ navLayout: isLeftNav ? "top" : "left" });

  return (
    <div className="app-shell">
      <header className={`topbar ${!isLeftNav ? "topbar--with-tabs" : ""}`}>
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

            {!isLeftNav && (
              <nav className="top-tabs-bar" role="tablist" aria-label="Primary">
                {HERON_TABS.map((tab) => (
                  <button
                    key={tab.id}
                    type="button"
                    role="tab"
                    aria-selected={tab.id === activeTab}
                    className={`top-tab-item ${tab.id === activeTab ? "active" : ""}`}
                    onClick={() => setActiveTab(tab.id)}
                  >
                    <TabIconSvg icon={tab.icon} />
                    <span>{t(tab.labelKey)}</span>
                  </button>
                ))}
                <button
                  type="button"
                  className="nav-layout-toggle-btn"
                  title={t("nav.switchToLeft")}
                  aria-label={t("nav.switchToLeft")}
                  onClick={toggleNavLayout}
                >
                  <LayoutSwitchIcon toTop={false} />
                </button>
              </nav>
            )}
          </div>

          <div className="topbar-actions">
            <TopbarTaskPill />
            <button
              type="button"
              className={`reasoning-toggle-btn ${settings.reasoningPanelOpen ? "is-open" : ""} ${
                hasActiveThinking ? "is-thinking" : ""
              }`}
              onClick={() =>
                onUpdateSettings({ reasoningPanelOpen: !settings.reasoningPanelOpen })
              }
              title={t("reasoning.title")}
            >
              {hasActiveThinking && <span className="reasoning-pulse-dot" aria-hidden="true" />}
              <span>{t("reasoning.toggle")}</span>
            </button>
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

      <div className={`app-body ${isLeftNav ? "app-body--left-nav" : ""}`}>
        {isLeftNav && (
          <aside className={`left-rail-shell ${settings.leftNavPinned ? "is-pinned" : ""}`}>
            <nav
              className={`left-rail ${railExpanded ? "is-expanded" : ""} ${
                settings.leftNavPinned ? "is-pinned" : "is-overlay"
              }`}
              role="tablist"
              aria-orientation="vertical"
              aria-label="Primary"
              onMouseEnter={() => setRailHover(true)}
              onMouseLeave={() => setRailHover(false)}
            >
              <button
                type="button"
                className="left-rail-pin-btn"
                title={settings.leftNavPinned ? t("nav.collapseRail") : t("nav.expandRail")}
                aria-label={settings.leftNavPinned ? t("nav.collapseRail") : t("nav.expandRail")}
                aria-expanded={settings.leftNavPinned}
                onClick={() => onUpdateSettings({ leftNavPinned: !settings.leftNavPinned })}
              >
                <span className="left-rail-triangle" aria-hidden="true">
                  {settings.leftNavPinned ? "\u25C2" : "\u25B8"}
                </span>
                {railExpanded && (
                  <span className="left-rail-label">
                    {settings.leftNavPinned ? t("nav.collapseRail") : t("nav.expandRail")}
                  </span>
                )}
              </button>

              <div className="left-rail-tabs">
                {HERON_TABS.map((tab) => (
                  <button
                    key={tab.id}
                    type="button"
                    role="tab"
                    aria-selected={tab.id === activeTab}
                    title={t(tab.labelKey)}
                    className={`left-rail-tab ${tab.id === activeTab ? "active" : ""}`}
                    onClick={() => setActiveTab(tab.id)}
                  >
                    <span className="left-rail-icon">
                      <TabIconSvg icon={tab.icon} />
                    </span>
                    {railExpanded && <span className="left-rail-label">{t(tab.labelKey)}</span>}
                  </button>
                ))}
              </div>

              <div className="left-rail-footer">
                <button
                  type="button"
                  className="left-rail-tab left-rail-switch"
                  title={t("nav.switchToTop")}
                  aria-label={t("nav.switchToTop")}
                  onClick={toggleNavLayout}
                >
                  <span className="left-rail-icon">
                    <LayoutSwitchIcon toTop />
                  </span>
                  {railExpanded && <span className="left-rail-label">{t("nav.switchToTop")}</span>}
                </button>
              </div>
            </nav>
          </aside>
        )}

        <main className={`container ${isLeftNav ? "container--with-rail" : ""}`}>
          <ActiveComponent
            settings={settings}
            onUpdateSettings={onUpdateSettings}
            onNavigateTab={setActiveTab}
          />
        </main>

        <ReasoningPanel
          open={settings.reasoningPanelOpen}
          width={settings.reasoningPanelWidth}
          traces={reasoningTraces}
          onWidthChange={(w) => onUpdateSettings({ reasoningPanelWidth: w })}
          onClear={handleClearReasoning}
          onClose={() => onUpdateSettings({ reasoningPanelOpen: false })}
        />
      </div>

      <SettingsModal
        open={settingsOpen}
        settings={settings}
        resolvedTheme={resolvedTheme}
        onUpdateSettings={onUpdateSettings}
        onClose={() => setSettingsOpen(false)}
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
