import React, { useEffect, useState } from "react";
import { api, StorageSettings } from "../api";
import { hostBridge } from "../api/hostBridge";
import { useI18n } from "../i18n";
import {
  AppLanguage,
  AppSettings,
  DEFAULT_FONT_SETTINGS,
  EN_FONT_PRESETS,
  FontRole,
  NavLayout,
  ResolvedTheme,
  ThemePreference,
  ZH_FONT_PRESETS,
} from "../settings/appSettings";
import { ConfirmModal } from "./ConfirmModal";
import { FontPicker } from "./FontPicker";
import { API_ENGINE_ID } from "./framework/EngineOptions";
import { LlmModelsPanel } from "./LlmModelsPanel";
import { OcrProfilesPanel } from "./OcrProfilesPanel";
import { SpeechPanel } from "./SpeechPanel";

type SettingsTab = "general" | "theme" | "models";
export type ModelsSubTab = "llm" | "ocr" | "speech";
type StorageTarget = "data_root" | "obsidian_vault";

interface SettingsModalProps {
  open: boolean;
  /** Opens at this model page instead of the last one shown. */
  modelsPage?: ModelsSubTab | null;
  settings: AppSettings;
  resolvedTheme: ResolvedTheme;
  onUpdateSettings: (patch: Partial<AppSettings>) => void;
  onStorageMigrated?: () => void;
  onClose: () => void;
}

const FONT_ROLES: FontRole[] = ["heading", "ui", "badge", "mono"];

function isDiskRootPath(p: string): boolean {
  const trimmed = p.trim();
  return (
    /^[a-zA-Z]:[\\/]*$/.test(trimmed) ||
    /^\/+$/.test(trimmed) ||
    /^\\\\[^\\]+\\[^\\]+[\\/]*$/.test(trimmed)
  );
}

export const SettingsModal: React.FC<SettingsModalProps> = ({
  open,
  modelsPage,
  settings,
  resolvedTheme,
  onUpdateSettings,
  onStorageMigrated,
  onClose,
}) => {
  const { t } = useI18n();
  const [activeTab, setActiveTab] = useState<SettingsTab>("general");
  const [modelsSubTab, setModelsSubTab] = useState<ModelsSubTab>("llm");

  useEffect(() => {
    if (!open || !modelsPage) return;
    setActiveTab("models");
    setModelsSubTab(modelsPage);
  }, [open, modelsPage]);

  // Storage state
  const [storage, setStorage] = useState<StorageSettings>({
    data_root: "",
    obsidian_vault_path: "",
    obsidian_vault_exists: false,
  });
  const [statusMsg, setStatusMsg] = useState("");
  const [errorMsg, setErrorMsg] = useState("");

  // Storage migration flow state
  const [migrating, setMigrating] = useState(false);
  const [step1Target, setStep1Target] = useState<StorageTarget | null>(null);
  const [step2Target, setStep2Target] = useState<{ target: StorageTarget; path: string } | null>(
    null
  );
  const [diskRootError, setDiskRootError] = useState(false);

  // Confirm dialogs
  const [confirmResetFonts, setConfirmResetFonts] = useState(false);

  const loadBackendSettings = async () => {
    try {
      setStorage(await api.getStorage());
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : String(e);
      setStatusMsg(msg);
    }
  };

  useEffect(() => {
    if (open) {
      setStatusMsg("");
      setErrorMsg("");
      loadBackendSettings();
    }
  }, [open]);

  useEffect(() => {
    if (!open) return;
    // Runs before the dialogs' own handlers, so one Escape closes only the topmost of them.
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && document.querySelectorAll(".modal-backdrop").length === 1) {
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown, true);
    return () => window.removeEventListener("keydown", onKeyDown, true);
  }, [open, onClose]);

  if (!open) return null;

  const handleConfirmStep1 = async () => {
    const target = step1Target;
    setStep1Target(null);
    if (!target) return;
    const currentPath =
      target === "data_root" ? storage.data_root : storage.obsidian_vault_path;
    try {
      const picked = await hostBridge.pickFolder(currentPath || undefined);
      if (!picked || !picked.trim()) return;
      const normalized = picked.trim();
      if (isDiskRootPath(normalized)) {
        setDiskRootError(true);
        return;
      }
      setStep2Target({ target, path: normalized });
    } catch (err: unknown) {
      setStatusMsg("");
      setErrorMsg(err instanceof Error ? err.message : String(err));
    }
  };

  const handleConfirmStep2 = async () => {
    if (!step2Target) return;
    const { target, path } = step2Target;
    setStep2Target(null);
    setErrorMsg("");
    setStatusMsg(t("settings.storage.migrating"));
    setMigrating(true);
    try {
      const res =
        target === "data_root"
          ? await api.migrateDataRoot(path)
          : await api.migrateObsidianVault(path);
      setStorage(res.storage);
      setStatusMsg(
        res.warnings && res.warnings.length > 0
          ? `${t("settings.storage.migrated")} (${res.warnings.join("; ")})`
          : t("settings.storage.migrated")
      );
      onStorageMigrated?.();
    } catch (err: unknown) {
      setStatusMsg("");
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setMigrating(false);
    }
  };

  const updateFontRole = (role: FontRole, channel: "en" | "zh", value: string) => {
    onUpdateSettings({
      fonts: {
        ...settings.fonts,
        [role]: {
          ...settings.fonts[role],
          [channel]: value,
        },
      },
    });
  };

  const roleLabelKey = (role: FontRole) => {
    switch (role) {
      case "heading":
        return "settings.fonts.role.heading" as const;
      case "ui":
        return "settings.fonts.role.ui" as const;
      case "badge":
        return "settings.fonts.role.badge" as const;
      case "mono":
        return "settings.fonts.role.mono" as const;
    }
  };

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={t("settings.title")}
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="modal-dialog">
        <div className="modal-header">
          <span className="modal-title-badge">{t("settings.title")}</span>
          <button
            type="button"
            className="modal-close-btn"
            aria-label={t("common.close")}
            onClick={onClose}
          >
            ×
          </button>
        </div>

        <div className="modal-tabs" role="tablist">
          {(["general", "theme", "models"] as SettingsTab[]).map((tabId) => (
            <button
              key={tabId}
              type="button"
              role="tab"
              aria-selected={activeTab === tabId}
              className={`modal-tab-btn ${activeTab === tabId ? "active" : ""}`}
              onClick={() => {
                setActiveTab(tabId);
                setStatusMsg("");
                setErrorMsg("");
              }}
            >
              {t(`settings.tab.${tabId}`)}
            </button>
          ))}
        </div>

        <div className="modal-body">
          {statusMsg && <div className="status-inline status-inline--success">{statusMsg}</div>}
          {errorMsg && (
            <div
              className="status-inline"
              style={{
                background: "var(--color-danger-bg)",
                color: "var(--color-danger-text)",
                borderColor: "var(--color-danger-text)",
              }}
            >
              {errorMsg}
            </div>
          )}

          {activeTab === "general" && (
            <div>
              <h3 style={{ marginTop: 0 }}>{t("settings.language.title")}</h3>
              <div className="theme-switcher">
                {(["zh", "en"] as AppLanguage[]).map((langCode) => (
                  <button
                    key={langCode}
                    type="button"
                    className={`theme-option ${settings.language === langCode ? "active" : ""}`}
                    onClick={() => onUpdateSettings({ language: langCode })}
                  >
                    {t(`settings.language.${langCode}`)}
                  </button>
                ))}
              </div>

              <hr className="panel-divider" />

              <h3 style={{ marginTop: 0 }}>{t("settings.nav.title")}</h3>
              <div className="theme-switcher">
                {(["left", "top"] as NavLayout[]).map((layout) => (
                  <button
                    key={layout}
                    type="button"
                    className={`theme-option ${settings.navLayout === layout ? "active" : ""}`}
                    onClick={() => onUpdateSettings({ navLayout: layout })}
                  >
                    {t(`settings.nav.${layout}`)}
                  </button>
                ))}
              </div>
              <label style={{ display: "flex", alignItems: "flex-start", gap: 8, marginTop: 10, cursor: "pointer" }}>
                <input
                  type="checkbox"
                  data-tick="single"
                  checked={settings.directorySidebarHoverExpand}
                  onChange={(e) =>
                    onUpdateSettings({ directorySidebarHoverExpand: e.target.checked })
                  }
                />
                <span>{t("settings.nav.directoryHoverExpand")}</span>
              </label>

              <hr className="panel-divider" />

              <div className="row" style={{ justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
                <h3 style={{ margin: 0 }}>{t("settings.notifications.title")}</h3>
                <button
                  type="button"
                  onClick={async () => {
                    const sent = await hostBridge.sendNotification({
                      title: t("settings.notifications.testTitle"),
                      body: t("settings.notifications.testBody"),
                      requestPermission: true,
                    });
                    if (sent) {
                      setErrorMsg("");
                      setStatusMsg(t("settings.notifications.testSent"));
                    } else {
                      setStatusMsg("");
                      setErrorMsg(t("settings.notifications.testUnavailable"));
                    }
                  }}
                >
                  {t("settings.notifications.testBtn")}
                </button>
              </div>
              <label style={{ display: "flex", alignItems: "flex-start", gap: 8, marginBottom: 8, cursor: "pointer" }}>
                <input
                  type="checkbox"
                  data-tick="single"
                  checked={settings.notifications.inAppToast}
                  onChange={(e) =>
                    onUpdateSettings({
                      notifications: {
                        ...settings.notifications,
                        inAppToast: e.target.checked,
                      },
                    })
                  }
                />
                <span>{t("settings.notifications.inAppToast")}</span>
              </label>
              <label style={{ display: "flex", alignItems: "flex-start", gap: 8, cursor: "pointer" }}>
                <input
                  type="checkbox"
                  data-tick="single"
                  checked={settings.notifications.desktopSystem}
                  onChange={(e) =>
                    onUpdateSettings({
                      notifications: {
                        ...settings.notifications,
                        desktopSystem: e.target.checked,
                      },
                    })
                  }
                />
                <span>{t("settings.notifications.desktopSystem")}</span>
              </label>

              <hr className="panel-divider" />

              <h3 style={{ marginTop: 0 }}>{t("settings.storage.title")}</h3>
              <label className="field">
                {t("settings.storage.dataRoot")}
                <div className="row" style={{ alignItems: "center" }}>
                  <input
                    type="text"
                    readOnly
                    value={storage.data_root}
                    style={{ flex: 1 }}
                  />
                  <button
                    type="button"
                    className="danger-solid"
                    disabled={migrating}
                    onClick={() => setStep1Target("data_root")}
                  >
                    {t("settings.storage.changePathBtn")}
                  </button>
                </div>
              </label>

              <label className="field" style={{ marginBottom: 0 }}>
                {t("settings.storage.vaultPath")}
                <div className="row" style={{ alignItems: "center" }}>
                  <input
                    type="text"
                    readOnly
                    placeholder={t("settings.storage.vaultPlaceholder")}
                    value={storage.obsidian_vault_path}
                    style={{ flex: 1 }}
                  />
                  <span className="badge">
                    {storage.obsidian_vault_path
                      ? storage.obsidian_vault_exists
                        ? t("settings.storage.vaultReady")
                        : t("settings.storage.vaultCreate")
                      : t("settings.storage.vaultUnset")}
                  </span>
                  <button
                    type="button"
                    className="danger-solid"
                    disabled={migrating}
                    onClick={() => setStep1Target("obsidian_vault")}
                  >
                    {t("settings.storage.changePathBtn")}
                  </button>
                </div>
              </label>
            </div>
          )}

          {activeTab === "theme" && (
            <div>
              <h3 style={{ marginTop: 0 }}>{t("settings.theme.modeTitle")}</h3>
              <div className="theme-switcher" role="radiogroup" aria-label={t("settings.theme.modeTitle")}>
                {(["system", "day", "night"] as ThemePreference[]).map((mode) => (
                  <button
                    key={mode}
                    type="button"
                    className={`theme-option ${settings.theme === mode ? "active" : ""}`}
                    onClick={() => onUpdateSettings({ theme: mode })}
                  >
                    <span className="theme-swatch" aria-hidden="true">
                      {mode === "system" && (
                        <>
                          <span style={{ background: "#1446A0" }} />
                          <span style={{ background: "#0A1D47" }} />
                        </>
                      )}
                      {mode === "day" && (
                        <>
                          <span style={{ background: "#1446A0" }} />
                          <span style={{ background: "#FFB703" }} />
                          <span style={{ background: "#FFFDF7" }} />
                        </>
                      )}
                      {mode === "night" && (
                        <>
                          <span style={{ background: "#0A1D47" }} />
                          <span style={{ background: "#FFC300" }} />
                          <span style={{ background: "#132B63" }} />
                        </>
                      )}
                    </span>
                    {mode === "system"
                      ? `${t("settings.theme.system")} (${
                          resolvedTheme === "day"
                            ? t("settings.theme.dayShort")
                            : t("settings.theme.nightShort")
                        })`
                      : mode === "day"
                        ? t("settings.theme.day")
                        : t("settings.theme.night")}
                  </button>
                ))}
              </div>

              <hr className="panel-divider" />

              <div className="row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
                <h3 style={{ margin: 0 }}>{t("settings.fonts.title")}</h3>
                <button
                  type="button"
                  className="danger"
                  onClick={() => setConfirmResetFonts(true)}
                >
                  {t("settings.fonts.reset")}
                </button>
              </div>

              <div className="font-roles-grid">
                {FONT_ROLES.map((role) => (
                  <div key={role} className="font-role-card">
                    <div className="font-role-title">{t(roleLabelKey(role))}</div>
                    <label className="field" style={{ marginBottom: 4 }}>
                      {t("settings.fonts.enLabel")}
                      <FontPicker
                        value={settings.fonts[role].en}
                        presets={EN_FONT_PRESETS[role]}
                        onChange={(v) => updateFontRole(role, "en", v)}
                      />
                    </label>
                    {settings.language === "zh" && (
                      <label className="field" style={{ marginBottom: 0 }}>
                        {t("settings.fonts.zhLabel")}
                        <FontPicker
                          value={settings.fonts[role].zh}
                          presets={ZH_FONT_PRESETS}
                          onChange={(v) => updateFontRole(role, "zh", v)}
                        />
                      </label>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}

          {activeTab === "models" && (
            <div className="models-page">
              <div className="theme-switcher" role="tablist" style={{ marginBottom: 14 }}>
                {(["llm", "ocr", "speech"] as ModelsSubTab[]).map((sub) => (
                  <button
                    key={sub}
                    type="button"
                    role="tab"
                    aria-selected={modelsSubTab === sub}
                    className={`theme-option ${modelsSubTab === sub ? "active" : ""}`}
                    onClick={() => {
                      setModelsSubTab(sub);
                      setStatusMsg("");
                      setErrorMsg("");
                    }}
                  >
                    {t(`settings.tab.${sub}`)}
                  </button>
                ))}
              </div>

              {modelsSubTab === "llm" && (
                <LlmModelsPanel
                  onStatus={setStatusMsg}
                  onError={setErrorMsg}
                  onEngineDisabled={(engineId) => {
                    if (settings.agentDefaultEngineId === engineId) {
                      onUpdateSettings({ agentDefaultEngineId: API_ENGINE_ID });
                    }
                  }}
                />
              )}
              {modelsSubTab === "ocr" && <OcrProfilesPanel onStatus={setStatusMsg} />}
              {modelsSubTab === "speech" && <SpeechPanel />}
            </div>
          )}
        </div>
      </div>

      <ConfirmModal
        open={confirmResetFonts}
        title={t("settings.fonts.resetConfirmTitle")}
        message={t("settings.fonts.resetConfirmMsg")}
        confirmLabel={t("common.yes")}
        cancelLabel={t("common.no")}
        danger
        onConfirm={() => {
          onUpdateSettings({ fonts: DEFAULT_FONT_SETTINGS });
          setConfirmResetFonts(false);
        }}
        onCancel={() => setConfirmResetFonts(false)}
      />

      <ConfirmModal
        open={step1Target !== null}
        title={t("settings.storage.step1Title")}
        message={t("settings.storage.step1Msg")}
        confirmLabel={t("settings.storage.step1Confirm")}
        cancelLabel={t("common.cancel")}
        danger
        onConfirm={handleConfirmStep1}
        onCancel={() => setStep1Target(null)}
      />

      <ConfirmModal
        open={step2Target !== null}
        title={t("settings.storage.step2Title")}
        message={t("settings.storage.step2Msg")}
        detail={step2Target?.path}
        confirmLabel={t("common.yes")}
        cancelLabel={t("common.no")}
        danger
        onConfirm={handleConfirmStep2}
        onCancel={() => setStep2Target(null)}
      />

      <ConfirmModal
        open={diskRootError}
        title={t("settings.storage.diskRootErrTitle")}
        message={t("settings.storage.diskRootErrMsg")}
        confirmLabel={t("common.confirm")}
        cancelLabel={t("common.close")}
        danger
        onConfirm={() => setDiskRootError(false)}
        onCancel={() => setDiskRootError(false)}
      />
    </div>
  );
};
