import React, { useCallback, useEffect, useMemo, useState } from "react";
import { Switch } from "../../components/Switch";
import { usePlaceState } from "../../components/framework/place";
import {
  api,
  type ArchiveRestoreCheckResult,
  type ArchiveRestoreRequest,
  type InstalledModule,
  type ManagedModuleSummary,
  type ModuleActiveItem,
  type ModuleArchivedItem,
  type ModuleRole,
} from "../../api";
import { ConfirmModal } from "../../components/ConfirmModal";
import { useI18n, type TranslationKey } from "../../i18n";
import { HERON_TABS, type HeronModuleProps } from "../../moduleRegistry";
import { ArchivePurgeModal } from "./ArchivePurgeModal";
import { ImportModuleDialog } from "./ImportModuleDialog";
import { ModulePackage } from "./ModulePackage";
import { ModuleAiToolsTab } from "./ModuleAiToolsTab";
import { RestartModal } from "./RestartModal";
import { RestoreConflictModal } from "./RestoreConflictModal";
import "./moduleManager.css";

type DetailTab = "active" | "archived" | "settings" | "ai_tools";

const ROLE_LABEL_KEYS: Record<ModuleRole, TranslationKey> = {
  framework: "modules.role.framework",
  source: "modules.role.source",
  target: "modules.role.target",
  tool: "modules.role.tool",
};

const FRAMEWORK_LABEL_KEYS: Record<string, TranslationKey> = {
  jobs: "modules.framework.jobs",
  ocr: "modules.framework.ocr",
  publish: "modules.framework.publish",
  directory: "modules.framework.directory",
  map: "modules.framework.map",
  review: "modules.framework.review",
  materials: "modules.framework.materials",
  mapping_review: "modules.framework.mapping_review",
  text_check: "modules.framework.text_check",
  import_sources: "modules.framework.import_sources",
};

function formatDateTime(raw: string): string {
  if (!raw) return "-";
  return raw.replace("T", " ").slice(0, 19);
}

/** A card that opens when it is clicked. */
const opens = (open: () => void) => ({
  role: "button",
  tabIndex: 0,
  onClick: open,
  onKeyDown: (e: React.KeyboardEvent) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      open();
    }
  },
});

export const ModuleManagerPage: React.FC<HeronModuleProps> = ({
  place,
  settings,
  onUpdateSettings,
  onNavigateTab,
  onOpenModelSettings,
  reloadToken,
}) => {
  const { t, lang } = useI18n();
  const [modules, setModules] = useState<ManagedModuleSummary[]>([]);
  const [installed, setInstalled] = useState<InstalledModule[]>([]);
  const [importing, setImporting] = useState(false);
  const [askRestart, setAskRestart] = useState(false);
  const [loadingModules, setLoadingModules] = useState(false);
  const [pageMsg, setPageMsg] = useState("");
  const [pageErr, setPageErr] = useState("");

  const [selectedModuleId, setSelectedModuleId] = useState<string | null>(
    () => place.read("item", "") || null
  );
  const [detailTab, setDetailTab] = usePlaceState<DetailTab>(place, "tab", "active");

  const [activeItems, setActiveItems] = useState<ModuleActiveItem[]>([]);
  const [archivedItems, setArchivedItems] = useState<ModuleArchivedItem[]>([]);
  const [loadingItems, setLoadingItems] = useState(false);

  // Archive active item confirm
  const [archiveTarget, setArchiveTarget] = useState<ModuleActiveItem | null>(null);

  // Restore conflict state
  const [restoreCheckingName, setRestoreCheckingName] = useState<string | null>(null);
  const [conflictTarget, setConflictTarget] = useState<ModuleArchivedItem | null>(null);
  const [conflictCheck, setConflictCheck] = useState<ArchiveRestoreCheckResult | null>(null);
  const [restoreSubmitting, setRestoreSubmitting] = useState(false);
  const [restoreError, setRestoreError] = useState("");

  // Purge archived item state
  const [purgeTarget, setPurgeTarget] = useState<ModuleArchivedItem | null>(null);

  const registryById = useMemo(
    () => new Map(HERON_TABS.map((tab) => [tab.id, tab])),
    []
  );

  const hiddenSet = useMemo(
    () => new Set(settings.hiddenModules),
    [settings.hiddenModules]
  );

  const loadModules = useCallback(async () => {
    setLoadingModules(true);
    setPageErr("");
    try {
      const [list, packages] = await Promise.all([
        api.listManagedModules(),
        api.listInstalledModules(),
      ]);
      setModules(list);
      setInstalled(packages);
    } catch (err: unknown) {
      setPageErr(err instanceof Error ? err.message : String(err));
    } finally {
      setLoadingModules(false);
    }
  }, []);

  const loadModuleItems = useCallback(async (moduleId: string) => {
    setLoadingItems(true);
    setPageErr("");
    try {
      const data = await api.listModuleItems(moduleId);
      setActiveItems(data.active || []);
      setArchivedItems(data.archived || []);
    } catch (err: unknown) {
      setActiveItems([]);
      setArchivedItems([]);
      setPageErr(err instanceof Error ? err.message : String(err));
    } finally {
      setLoadingItems(false);
    }
  }, []);

  useEffect(() => {
    void loadModules();
  }, [loadModules, reloadToken]);

  const selectedModule = useMemo(
    () => modules.find((m) => m.id === selectedModuleId) || null,
    [modules, selectedModuleId]
  );

  const selectedRegistry = selectedModule
    ? registryById.get(selectedModule.id)
    : undefined;
  const SelectedSettingsComponent = selectedRegistry?.settingsComponent;

  useEffect(() => {
    if (!selectedModule) return;
    if (selectedModule.supports_workspaces) {
      void loadModuleItems(selectedModule.id);
    } else {
      setActiveItems([]);
      setArchivedItems([]);
    }
  }, [selectedModule, loadModuleItems, reloadToken]);

  const getModuleTitle = useCallback(
    (mod: ManagedModuleSummary) => {
      const reg = registryById.get(mod.id);
      if (reg) return t(reg.labelKey);
      return mod.name || mod.id;
    },
    [registryById, t]
  );

  const isModuleTogglable = (mod: ManagedModuleSummary) =>
    mod.role !== "framework" && mod.togglable;

  const handleToggleVisibility = (mod: ManagedModuleSummary) => {
    if (!isModuleTogglable(mod)) return;
    const next = new Set(settings.hiddenModules);
    if (next.has(mod.id)) {
      next.delete(mod.id);
    } else {
      next.add(mod.id);
    }
    onUpdateSettings({ hiddenModules: Array.from(next) });
  };

  const openItem = (id: string) => {
    setPageMsg("");
    setPageErr("");
    setSelectedModuleId(id);
    place.write("item", id);
  };

  const handleOpenDetail = (mod: ManagedModuleSummary) => {
    openItem(mod.id);
    const hasSettings = Boolean(registryById.get(mod.id)?.settingsComponent);
    if (mod.supports_workspaces) {
      setDetailTab("active");
    } else if (hasSettings) {
      setDetailTab("settings");
    } else if (mod.has_ai_tools) {
      setDetailTab("ai_tools");
    } else {
      setDetailTab("active");
    }
  };

  const handleRefresh = () => {
    setPageMsg("");
    void loadModules();
    if (selectedModule && selectedModule.supports_workspaces) {
      void loadModuleItems(selectedModule.id);
    }
  };

  const handleQuickJumpOpen = (item: ModuleActiveItem) => {
    if (!selectedModule) return;
    if (isModuleTogglable(selectedModule) && hiddenSet.has(selectedModule.id)) {
      onUpdateSettings({
        hiddenModules: settings.hiddenModules.filter((id) => id !== selectedModule.id),
      });
    }
    onNavigateTab?.(selectedModule.id, item.id);
  };

  const handleConfirmArchive = async () => {
    if (!selectedModule || !archiveTarget) return;
    const target = archiveTarget;
    setArchiveTarget(null);
    setPageMsg("");
    setPageErr("");
    try {
      await api.archiveModuleItem(selectedModule.id, target.id);
      setPageMsg(`${t("modules.active.archivedSuccess")} ${target.title}`);
      await Promise.all([loadModuleItems(selectedModule.id), loadModules()]);
    } catch (err: unknown) {
      setPageErr(err instanceof Error ? err.message : String(err));
    }
  };

  const handleRestoreClick = async (item: ModuleArchivedItem) => {
    if (!selectedModule) return;
    setRestoreCheckingName(item.archive_name);
    setRestoreError("");
    setPageMsg("");
    setPageErr("");
    try {
      const check = await api.checkArchiveRestore(
        selectedModule.id,
        item.archive_name
      );
      if (check.has_conflict || !check.can_restore_directly) {
        setConflictTarget(item);
        setConflictCheck(check);
      } else {
        const res = await api.restoreArchive(
          selectedModule.id,
          item.archive_name,
          { strategy: "direct" }
        );
        const parts = [`${t("modules.archived.restoredSuccess")} ${res.restored_item.title}`];
        if (res.preserved_original_id) {
          parts.push(t("modules.archived.restoredPreservedId"));
        }
        setPageMsg(parts.join(" "));
        await Promise.all([loadModuleItems(selectedModule.id), loadModules()]);
      }
    } catch (err: unknown) {
      setPageErr(err instanceof Error ? err.message : String(err));
    } finally {
      setRestoreCheckingName(null);
    }
  };

  const handleResolveConflict = async (request: ArchiveRestoreRequest) => {
    if (!selectedModule || !conflictTarget) return;
    setRestoreSubmitting(true);
    setRestoreError("");
    try {
      const res = await api.restoreArchive(
        selectedModule.id,
        conflictTarget.archive_name,
        request
      );
      const parts = [`${t("modules.archived.restoredSuccess")} ${res.restored_item.title}`];
      if (res.preserved_original_id) {
        parts.push(t("modules.archived.restoredPreservedId"));
      }
      if (res.displaced_archive_name) {
        parts.push(`${t("modules.archived.restoredDisplaced")} ${res.displaced_archive_name}`);
      }
      setConflictTarget(null);
      setConflictCheck(null);
      setPageMsg(parts.join(" "));
      await Promise.all([loadModuleItems(selectedModule.id), loadModules()]);
    } catch (err: unknown) {
      setRestoreError(err instanceof Error ? err.message : String(err));
    } finally {
      setRestoreSubmitting(false);
    }
  };

  const handlePurged = async (archiveName: string, deletedSessionsCount: number) => {
    setPurgeTarget(null);
    const parts = [`${t("modules.archived.purgedSuccess")} ${archiveName}`];
    if (deletedSessionsCount > 0) {
      parts.push(`${t("modules.archived.purgedSessions")} ${deletedSessionsCount}`);
    }
    setPageMsg(parts.join(" · "));
    if (selectedModule) {
      await Promise.all([loadModuleItems(selectedModule.id), loadModules()]);
    }
  };

  const businessModules = useMemo(
    () => modules.filter((m) => m.role !== "framework"),
    [modules]
  );
  const frameworkModules = useMemo(
    () => modules.filter((m) => m.role === "framework"),
    [modules]
  );

  const absentModules = installed.filter(({ id }) => !modules.some((mod) => mod.id === id));

  const renderVisibilityControl = (mod: ManagedModuleSummary) => {
    const togglable = isModuleTogglable(mod);
    const isHidden = hiddenSet.has(mod.id);
    const isVisible = !togglable || !isHidden;

    return (
      <Switch
        checked={isVisible}
        label={getModuleTitle(mod)}
        disabled={!togglable}
        text={t(
          !togglable ? "modules.navLocked" : isVisible ? "modules.navVisible" : "modules.navHidden"
        )}
        onChange={() => handleToggleVisibility(mod)}
      />
    );
  };

  const handlePackageChanged = (waits: boolean) => {
    void loadModules();
    setAskRestart(waits);
  };

  const renderPackage = (module: InstalledModule, manage = false) => (
    <ModulePackage module={module} manage={manage} onChanged={handlePackageChanged} onError={setPageErr} />
  );

  const restartModal = (
    <RestartModal open={askRestart} onClose={() => setAskRestart(false)} onError={setPageErr} />
  );

  const backButton = (
    <button
      type="button"
      className="mm-back-btn"
      onClick={() => {
        setSelectedModuleId(null);
        place.write("item", "");
        setPageMsg("");
        setPageErr("");
      }}
    >
      {t("modules.backOverview")}
    </button>
  );

  /** One that could not be loaded, or is there from the next start. */
  const renderAbsentCard = (module: InstalledModule) => (
    <div key={module.id} className="mm-module-card" {...opens(() => openItem(module.id))}>
      <h4 className="mm-module-name">{module.name[lang]}</h4>
      {renderPackage(module)}
      <div className="mm-module-card-bottom">
        <span />
        <span className="mm-open-link">{t("modules.openDetail")} →</span>
      </div>
    </div>
  );

  const renderModuleCard = (mod: ManagedModuleSummary) => {
    const ownPackage = installed.find((module) => module.id === mod.id);
    const hasSettings = Boolean(registryById.get(mod.id)?.settingsComponent);
    const caps: string[] = [];
    if (mod.supports_workspaces) caps.push(t("modules.cap.workspaces"));
    if (mod.supports_directory_sidebar) caps.push(t("modules.cap.directory"));
    if (mod.supports_agent_dock) caps.push(t("modules.cap.agentDock"));
    if (hasSettings || mod.has_module_settings) caps.push(t("modules.cap.settings"));

    return (
      <div
        key={mod.id}
        className="mm-module-card"
        {...opens(() => handleOpenDetail(mod))}
      >
        <div className="mm-module-card-top">
          <div className="mm-module-title-group">
            <h4 className="mm-module-name">{getModuleTitle(mod)}</h4>
            <span className={`badge mm-role-badge mm-role--${mod.role}`}>
              {t(ROLE_LABEL_KEYS[mod.role] || "modules.role.tool")}
            </span>
          </div>
          {renderVisibilityControl(mod)}
        </div>

        <div className="mm-module-meta">
          <span className="mm-mono-inline">{mod.api_prefix || mod.id}</span>
          {mod.description && <span className="muted mm-ellipsis">{mod.description}</span>}
        </div>

        {ownPackage && renderPackage(ownPackage)}

        <div className="mm-module-card-bottom">
          <div className="mm-module-stats">
            {mod.supports_workspaces ? (
              <>
                <span className="mm-stat">
                  <span className="muted">{t("modules.metric.active")}</span>
                  <strong>{mod.active_count}</strong>
                </span>
                <span className="mm-stat">
                  <span className="muted">{t("modules.metric.archived")}</span>
                  <strong>{mod.archived_count}</strong>
                </span>
              </>
            ) : (
              <span className="muted mm-cap-inline">{caps.join(" · ")}</span>
            )}
          </div>
          <span className="mm-open-link">{t("modules.openDetail")} →</span>
        </div>
      </div>
    );
  };

  const selectedPackage = installed.find((module) => module.id === selectedModuleId);

  if (!selectedModule && selectedPackage) {
    return (
      <div className="mm-page">
        <div className="mm-header">
          <div className="mm-header-left">
            {backButton}
            <h2 className="mm-title">{selectedPackage.name[lang]}</h2>
          </div>
        </div>
        <div className="mm-scroll-body">
          {pageErr && <div className="status-inline status-inline--error">{pageErr}</div>}
          {renderPackage(selectedPackage, true)}
        </div>
        {restartModal}
      </div>
    );
  }

  if (!selectedModule) {
    return (
      <div className="mm-page">
        <div className="mm-header">
          <div className="mm-header-left">
            <h2 className="mm-title">{t("modules.title")}</h2>
            <span className="badge">
              {modules.length} {t("modules.summaryCount")}
            </span>
          </div>
          <div className="mm-header-actions">
            <button type="button" onClick={() => setImporting(true)}>
              {t("modules.install.import")}
            </button>
            <button type="button" disabled={loadingModules} onClick={handleRefresh}>
              {t("common.refresh")}
            </button>
          </div>
        </div>
        {importing && (
          <ImportModuleDialog
            onClose={() => setImporting(false)}
            onImported={() => {
              setImporting(false);
              handlePackageChanged(true);
            }}
          />
        )}
        {restartModal}

        <div className="mm-scroll-body">
          {pageErr && <div className="status-inline status-inline--error">{pageErr}</div>}
          {pageMsg && <div className="status-inline status-inline--success">{pageMsg}</div>}

          {loadingModules && modules.length === 0 ? (
            <div className="muted mm-empty-box">{t("common.loading")}</div>
          ) : modules.length === 0 ? (
            <div className="muted mm-empty-box">{t("modules.empty")}</div>
          ) : (
            <>
              <section className="mm-section">
                <h3 className="mm-section-title">{t("modules.section.business")}</h3>
                <div className="mm-card-grid">
                  {businessModules.map(renderModuleCard)}
                  {absentModules.map(renderAbsentCard)}
                </div>
              </section>

              <section className="mm-section">
                <h3 className="mm-section-title">{t("modules.section.framework")}</h3>
                <div className="mm-card-grid">
                  {frameworkModules.map(renderModuleCard)}
                </div>
              </section>
            </>
          )}
        </div>
      </div>
    );
  }

  const showWorkspaceTabs = selectedModule.supports_workspaces;
  const showSettingsTab = Boolean(SelectedSettingsComponent);
  const showAiToolsTab = Boolean(selectedModule.has_ai_tools);
  const effectiveTab: DetailTab =
    detailTab === "ai_tools" && showAiToolsTab
      ? "ai_tools"
      : detailTab === "settings" && showSettingsTab
        ? "settings"
        : detailTab === "archived" && showWorkspaceTabs
          ? "archived"
          : showWorkspaceTabs
            ? "active"
            : showSettingsTab
              ? "settings"
              : showAiToolsTab
                ? "ai_tools"
                : "active";

  const caps: string[] = [];
  if (selectedModule.supports_workspaces) caps.push(t("modules.cap.workspaces"));
  if (selectedModule.supports_directory_sidebar) caps.push(t("modules.cap.directory"));
  if (selectedModule.supports_agent_dock) caps.push(t("modules.cap.agentDock"));
  if (selectedModule.has_mcp) caps.push(t("modules.cap.mcp"));
  if (showSettingsTab || selectedModule.has_module_settings) {
    caps.push(t("modules.cap.settings"));
  }

  return (
    <div className="mm-page">
      <div className="mm-header">
        <div className="mm-header-left">
          {backButton}
          <h2 className="mm-title">{getModuleTitle(selectedModule)}</h2>
          <span className={`badge mm-role-badge mm-role--${selectedModule.role}`}>
            {t(ROLE_LABEL_KEYS[selectedModule.role] || "modules.role.tool")}
          </span>
        </div>
        <div className="mm-header-actions">
          {renderVisibilityControl(selectedModule)}
          <button type="button" onClick={handleRefresh}>
            {t("common.refresh")}
          </button>
        </div>
      </div>

      {selectedPackage && (
        <div className="mm-package-bar">{renderPackage(selectedPackage, true)}</div>
      )}
      {restartModal}

      {selectedModule.uses.length > 0 && (
        <div className="mm-uses muted">
          {t("modules.uses")}:{" "}
          {selectedModule.uses
            .map((name) => (FRAMEWORK_LABEL_KEYS[name] ? t(FRAMEWORK_LABEL_KEYS[name]) : name))
            .join(" · ")}
        </div>
      )}

      {(showWorkspaceTabs || showSettingsTab || showAiToolsTab) && (
        <div className="mm-subtabs" role="tablist">
          {showWorkspaceTabs && (
            <>
              <button
                type="button"
                role="tab"
                aria-selected={effectiveTab === "active"}
                className={`mm-subtab-btn${effectiveTab === "active" ? " active" : ""}`}
                onClick={() => setDetailTab("active")}
              >
                {t("modules.tab.active")} ({activeItems.length})
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={effectiveTab === "archived"}
                className={`mm-subtab-btn${effectiveTab === "archived" ? " active" : ""}`}
                onClick={() => setDetailTab("archived")}
              >
                {t("modules.tab.archived")} ({archivedItems.length})
              </button>
            </>
          )}
          {showSettingsTab && (
            <button
              type="button"
              role="tab"
              aria-selected={effectiveTab === "settings"}
              className={`mm-subtab-btn${effectiveTab === "settings" ? " active" : ""}`}
              onClick={() => setDetailTab("settings")}
            >
              {t("modules.tab.settings")}
            </button>
          )}
          {showAiToolsTab && (
            <button
              type="button"
              role="tab"
              aria-selected={effectiveTab === "ai_tools"}
              className={`mm-subtab-btn${effectiveTab === "ai_tools" ? " active" : ""}`}
              onClick={() => setDetailTab("ai_tools")}
            >
              {t("modules.tab.aiTools")}
            </button>
          )}
        </div>
      )}

      {(pageErr || pageMsg) && (
        <div className="mm-notice-bar">
          {pageErr && <div className="status-inline status-inline--error">{pageErr}</div>}
          {pageMsg && <div className="status-inline status-inline--success">{pageMsg}</div>}
        </div>
      )}

      <div className="mm-detail-body">
        {!showWorkspaceTabs && !showSettingsTab && !showAiToolsTab ? (
          <div className="mm-detail-scroll">
            <div className="mm-meta-panel">
              {selectedModule.description && (
                <p className="muted" style={{ margin: 0 }}>
                  {selectedModule.description}
                </p>
              )}
              <div className="mm-kv-grid">
                <div className="mm-kv-item">
                  <span className="mm-kv-label">{t("modules.meta.id")}</span>
                  <span className="mm-kv-value mm-mono-inline">{selectedModule.id}</span>
                </div>
                <div className="mm-kv-item">
                  <span className="mm-kv-label">{t("modules.meta.apiPrefix")}</span>
                  <span className="mm-kv-value mm-mono-inline">
                    {selectedModule.api_prefix || "-"}
                  </span>
                </div>
                <div className="mm-kv-item">
                  <span className="mm-kv-label">{t("modules.meta.role")}</span>
                  <span className="mm-kv-value">
                    {t(ROLE_LABEL_KEYS[selectedModule.role] || "modules.role.tool")}
                  </span>
                </div>
                <div className="mm-kv-item">
                  <span className="mm-kv-label">{t("modules.meta.capabilities")}</span>
                  <span className="mm-kv-value">{caps.join(" · ") || "-"}</span>
                </div>
              </div>
              <div className="muted">{t("modules.meta.noWorkspaces")}</div>
            </div>
          </div>
        ) : effectiveTab === "ai_tools" && showAiToolsTab ? (
          <div className="mm-detail-scroll">
            <ModuleAiToolsTab
              moduleId={selectedModule.id}
              commandPolicy={settings.agentCommandPolicy}
              reloadToken={reloadToken}
            />
          </div>
        ) : effectiveTab === "settings" && SelectedSettingsComponent ? (
          <div className="mm-detail-scroll">
            <SelectedSettingsComponent
              settings={settings}
              onUpdateSettings={onUpdateSettings}
              onOpenModelSettings={onOpenModelSettings}
              reloadToken={reloadToken}
            />
          </div>
        ) : effectiveTab === "active" ? (
          <div className="mm-detail-scroll">
            {loadingItems ? (
              <div className="muted mm-empty-box">{t("common.loading")}</div>
            ) : activeItems.length === 0 ? (
              <div className="muted mm-empty-box">{t("modules.active.empty")}</div>
            ) : (
              <table className="mm-table">
                <thead>
                  <tr>
                    <th>{t("modules.col.title")}</th>
                    <th style={{ width: 140 }}>{t("modules.col.subject")}</th>
                    <th style={{ width: 100 }}>{t("modules.col.status")}</th>
                    <th style={{ width: 72 }}>{t("modules.col.sessions")}</th>
                    <th style={{ width: 160 }}>{t("modules.col.updatedAt")}</th>
                    <th style={{ width: 160 }}>{t("modules.col.actions")}</th>
                  </tr>
                </thead>
                <tbody>
                  {activeItems.map((item) => (
                    <tr key={item.id}>
                      <td>
                        <div className="mm-item-title-cell">
                          <strong>{item.title || item.id}</strong>
                          {item.slug && (
                            <span className="mm-kv-sub mm-mono-inline">{item.slug}</span>
                          )}
                        </div>
                      </td>
                      <td>{item.subject || "-"}</td>
                      <td>
                        <span className={`badge ${item.status}`}>
                          {item.status || "-"}
                        </span>
                      </td>
                      <td>{item.session_count}</td>
                      <td className="mm-mono-cell">
                        {formatDateTime(item.updated_at)}
                      </td>
                      <td>
                        <div className="mm-row-actions">
                          <button
                            type="button"
                            className="primary"
                            onClick={() => handleQuickJumpOpen(item)}
                          >
                            {t("modules.active.open")}
                          </button>
                          <button
                            type="button"
                            onClick={() => setArchiveTarget(item)}
                          >
                            {t("modules.active.archive")}
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        ) : (
          <div className="mm-detail-scroll">
            {loadingItems ? (
              <div className="muted mm-empty-box">{t("common.loading")}</div>
            ) : archivedItems.length === 0 ? (
              <div className="muted mm-empty-box">{t("modules.archived.empty")}</div>
            ) : (
              <table className="mm-table">
                <thead>
                  <tr>
                    <th>{t("modules.col.title")}</th>
                    <th style={{ width: 140 }}>{t("modules.col.subject")}</th>
                    <th style={{ width: 72 }}>{t("modules.col.sessions")}</th>
                    <th style={{ width: 160 }}>{t("modules.col.archivedAt")}</th>
                    <th style={{ width: 196 }}>{t("modules.col.actions")}</th>
                  </tr>
                </thead>
                <tbody>
                  {archivedItems.map((item) => (
                    <tr key={item.archive_name}>
                      <td>
                        <div className="mm-item-title-cell">
                          <div className="mm-item-title-line">
                            <strong>{item.title || item.archive_name}</strong>
                            {!item.has_meta_file && (
                              <span className="badge">
                                {t("modules.archived.legacyBadge")}
                              </span>
                            )}
                          </div>
                          <span
                            className="mm-kv-sub path-ellipsis mm-mono-inline"
                            title={item.archive_name}
                          >
                            {item.archive_name}
                          </span>
                        </div>
                      </td>
                      <td>{item.subject || "-"}</td>
                      <td>{item.session_count}</td>
                      <td className="mm-mono-cell">
                        {formatDateTime(item.archived_at)}
                      </td>
                      <td>
                        <div className="mm-row-actions">
                          <button
                            type="button"
                            className="primary"
                            disabled={restoreCheckingName === item.archive_name}
                            onClick={() => void handleRestoreClick(item)}
                          >
                            {restoreCheckingName === item.archive_name
                              ? t("common.loading")
                              : t("modules.archived.restore")}
                          </button>
                          <button
                            type="button"
                            className="danger"
                            onClick={() => setPurgeTarget(item)}
                          >
                            {t("modules.archived.purge")}
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        )}
      </div>

      <ConfirmModal
        open={archiveTarget !== null}
        title={t("modules.active.archiveConfirmTitle")}
        message={t("modules.active.archiveConfirmMsg")}
        detail={archiveTarget?.title || archiveTarget?.id}
        confirmLabel={t("modules.active.archive")}
        cancelLabel={t("common.cancel")}
        danger={false}
        onConfirm={() => void handleConfirmArchive()}
        onCancel={() => setArchiveTarget(null)}
      />

      <RestoreConflictModal
        open={conflictTarget !== null && conflictCheck !== null}
        moduleId={selectedModule.id}
        item={conflictTarget}
        check={conflictCheck}
        submitting={restoreSubmitting}
        errorMsg={restoreError}
        onResolve={(req) => void handleResolveConflict(req)}
        onCancel={() => {
          setConflictTarget(null);
          setConflictCheck(null);
          setRestoreError("");
        }}
      />

      <ArchivePurgeModal
        open={purgeTarget !== null}
        moduleId={selectedModule.id}
        item={purgeTarget}
        onPurged={(name, count) => void handlePurged(name, count)}
        onClose={() => setPurgeTarget(null)}
      />
    </div>
  );
};
