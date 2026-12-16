import React, { useCallback, useEffect, useState } from "react";
import { SettingsModal } from "./components/SettingsModal";
import { TopbarTaskPill } from "./components/TaskProgressCenter";
import { I18nProvider, useI18n } from "./i18n";
import { HERON_TABS } from "./moduleRegistry";
import {
  applyFontsToRoot,
  applyThemeToRoot,
  AppSettings,
  loadAppSettings,
  ResolvedTheme,
  resolveTheme,
  saveAppSettings,
} from "./settings/appSettings";

const AppContent: React.FC<{
  settings: AppSettings;
  resolvedTheme: ResolvedTheme;
  onUpdateSettings: (patch: Partial<AppSettings>) => void;
}> = ({ settings, resolvedTheme, onUpdateSettings }) => {
  const { t } = useI18n();
  const [activeTab, setActiveTab] = useState<string>(HERON_TABS[0].id);
  const [settingsOpen, setSettingsOpen] = useState(false);

  const current = HERON_TABS.find((tab) => tab.id === activeTab) || HERON_TABS[0];
  const ActiveComponent = current.component;

  return (
    <div className="app-shell">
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
            <nav className="topbar-nav" aria-label="Primary">
              {HERON_TABS.map((tab) => (
                <button
                  key={tab.id}
                  type="button"
                  className={`tab-btn ${tab.id === activeTab ? "active" : ""}`}
                  onClick={() => setActiveTab(tab.id)}
                >
                  {t(tab.labelKey)}
                </button>
              ))}
            </nav>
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

      <main className="container">
        <ActiveComponent settings={settings} onUpdateSettings={onUpdateSettings} />
      </main>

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
