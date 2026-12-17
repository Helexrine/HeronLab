import React, { useEffect, useState } from "react";
import { api, LLMProfile, StorageSettings } from "../api";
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
import { OcrProfilesPanel } from "./OcrProfilesPanel";

type SettingsTab = "general" | "theme" | "storage" | "llm" | "ocr";

interface SettingsModalProps {
  open: boolean;
  settings: AppSettings;
  resolvedTheme: ResolvedTheme;
  onUpdateSettings: (patch: Partial<AppSettings>) => void;
  onClose: () => void;
}

const FONT_ROLES: FontRole[] = ["heading", "ui", "badge", "mono"];

export const SettingsModal: React.FC<SettingsModalProps> = ({
  open,
  settings,
  resolvedTheme,
  onUpdateSettings,
  onClose,
}) => {
  const { t } = useI18n();
  const [activeTab, setActiveTab] = useState<SettingsTab>("general");

  // Storage & LLM state
  const [storage, setStorage] = useState<StorageSettings>({
    data_root: "",
    obsidian_vault_path: "",
    obsidian_vault_exists: false,
  });
  const [profiles, setProfiles] = useState<LLMProfile[]>([]);
  const [statusMsg, setStatusMsg] = useState("");
  const [testResults, setTestResults] = useState<Record<string, string>>({});

  // New LLM form
  const [name, setName] = useState("");
  const [baseUrl, setBaseUrl] = useState("https://api.deepseek.com/v1");
  const [apiKey, setApiKey] = useState("");
  const [model, setModel] = useState("deepseek-chat");
  const [maxConc, setMaxConc] = useState(4);
  const [supportsVision, setSupportsVision] = useState(false);

  // Confirm dialogs
  const [confirmResetFonts, setConfirmResetFonts] = useState(false);
  const [pendingDeleteProfile, setPendingDeleteProfile] = useState<LLMProfile | null>(null);

  const loadBackendSettings = async () => {
    try {
      const [st, profs] = await Promise.all([api.getStorage(), api.listLLMProfiles()]);
      setStorage(st);
      setProfiles(profs);
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : String(e);
      setStatusMsg(msg);
    }
  };

  useEffect(() => {
    if (open) {
      setStatusMsg("");
      loadBackendSettings();
    }
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !confirmResetFonts && !pendingDeleteProfile) {
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, confirmResetFonts, pendingDeleteProfile, onClose]);

  if (!open) return null;

  const handleSaveStorage = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      const updated = await api.updateStorage({
        data_root: storage.data_root,
        obsidian_vault_path: storage.obsidian_vault_path,
      });
      setStorage(updated);
      setStatusMsg(t("settings.storage.saved"));
    } catch (err: unknown) {
      setStatusMsg(err instanceof Error ? err.message : String(err));
    }
  };

  const handleCreateProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim() || !baseUrl.trim() || !apiKey.trim() || !model.trim()) return;
    try {
      await api.createLLMProfile({
        name,
        base_url: baseUrl,
        api_key: apiKey,
        model,
        max_concurrency: maxConc,
        supports_vision: supportsVision,
      });
      setName("");
      setApiKey("");
      setStatusMsg(t("settings.llm.added"));
      await loadBackendSettings();
    } catch (err: unknown) {
      setStatusMsg(err instanceof Error ? err.message : String(err));
    }
  };

  const handleConfirmDeleteProfile = async () => {
    if (!pendingDeleteProfile) return;
    const id = pendingDeleteProfile.id;
    setPendingDeleteProfile(null);
    await api.deleteLLMProfile(id);
    await loadBackendSettings();
  };

  const handleTestProfile = async (id: string) => {
    setTestResults((prev) => ({ ...prev, [id]: t("common.testing") }));
    const res = await api.testLLMProfile(id);
    setTestResults((prev) => ({
      ...prev,
      [id]: res.ok ? `OK (${res.latency_ms} ms): ${res.reply}` : `FAIL: ${res.error}`,
    }));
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
          {(["general", "theme", "storage", "llm", "ocr"] as SettingsTab[]).map((tabId) => (
            <button
              key={tabId}
              type="button"
              role="tab"
              aria-selected={activeTab === tabId}
              className={`modal-tab-btn ${activeTab === tabId ? "active" : ""}`}
              onClick={() => {
                setActiveTab(tabId);
                setStatusMsg("");
              }}
            >
              {t(`settings.tab.${tabId}`)}
            </button>
          ))}
        </div>

        <div className="modal-body">
          {statusMsg && <div className="status-inline status-inline--success">{statusMsg}</div>}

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

          {activeTab === "storage" && (
            <div>
              <h3 style={{ marginTop: 0 }}>{t("settings.storage.title")}</h3>
              <form onSubmit={handleSaveStorage}>
                <label className="field">
                  {t("settings.storage.dataRoot")}
                  <input
                    type="text"
                    value={storage.data_root}
                    onChange={(e) => setStorage({ ...storage, data_root: e.target.value })}
                  />
                </label>
                <label className="field">
                  {t("settings.storage.vaultPath")}
                  <input
                    type="text"
                    placeholder={t("settings.storage.vaultPlaceholder")}
                    value={storage.obsidian_vault_path}
                    onChange={(e) => setStorage({ ...storage, obsidian_vault_path: e.target.value })}
                  />
                </label>
                <div className="row">
                  <button type="submit" className="primary">
                    {t("settings.storage.saveBtn")}
                  </button>
                  <span className="badge">
                    {storage.obsidian_vault_path
                      ? storage.obsidian_vault_exists
                        ? t("settings.storage.vaultReady")
                        : t("settings.storage.vaultCreate")
                      : t("settings.storage.vaultUnset")}
                  </span>
                </div>
              </form>
            </div>
          )}

          {activeTab === "llm" && (
            <div>
              <h3 style={{ marginTop: 0 }}>{t("settings.llm.title")}</h3>
              <form onSubmit={handleCreateProfile} style={{ marginBottom: 14 }}>
                <div className="grid-2">
                  <label className="field">
                    {t("settings.llm.name")}
                    <input
                      type="text"
                      placeholder={t("settings.llm.namePlaceholder")}
                      value={name}
                      onChange={(e) => setName(e.target.value)}
                      required
                    />
                  </label>
                  <label className="field">
                    {t("settings.llm.model")}
                    <input
                      type="text"
                      placeholder={t("settings.llm.modelPlaceholder")}
                      value={model}
                      onChange={(e) => setModel(e.target.value)}
                      required
                    />
                  </label>
                  <label className="field">
                    {t("settings.llm.baseUrl")}
                    <input
                      type="text"
                      value={baseUrl}
                      onChange={(e) => setBaseUrl(e.target.value)}
                      required
                    />
                  </label>
                  <label className="field">
                    {t("settings.llm.apiKey")}
                    <input
                      type="password"
                      value={apiKey}
                      onChange={(e) => setApiKey(e.target.value)}
                      required
                    />
                  </label>
                </div>
                <div className="row">
                  <label className="field" style={{ width: 130, marginBottom: 0 }}>
                    {t("settings.llm.maxConcurrency")}
                    <input
                      type="number"
                      min={1}
                      max={32}
                      value={maxConc}
                      onChange={(e) => setMaxConc(Number(e.target.value))}
                    />
                  </label>
                  <label style={{ display: "flex", alignItems: "center", gap: 6, marginTop: 14 }}>
                    <input
                      type="checkbox"
                      checked={supportsVision}
                      onChange={(e) => setSupportsVision(e.target.checked)}
                    />
                    {t("settings.llm.supportsVision")}
                  </label>
                  <button type="submit" className="primary" style={{ marginTop: 14 }}>
                    {t("settings.llm.addBtn")}
                  </button>
                </div>
              </form>

              <table>
                <thead>
                  <tr>
                    <th>{t("settings.llm.col.name")}</th>
                    <th>{t("settings.llm.col.model")}</th>
                    <th>{t("settings.llm.col.baseUrl")}</th>
                    <th>{t("settings.llm.col.key")}</th>
                    <th>{t("settings.llm.col.vision")}</th>
                    <th>{t("settings.llm.col.concurrency")}</th>
                    <th>{t("common.actions")}</th>
                  </tr>
                </thead>
                <tbody>
                  {profiles.length === 0 ? (
                    <tr>
                      <td colSpan={7} className="muted">
                        {t("settings.llm.empty")}
                      </td>
                    </tr>
                  ) : (
                    profiles.map((p) => (
                      <tr key={p.id}>
                        <td>
                          <strong>{p.name}</strong>
                          <div className="path-ellipsis">{p.id}</div>
                        </td>
                        <td>{p.model}</td>
                        <td>
                          <div className="path-ellipsis" style={{ maxWidth: 160 }} title={p.base_url}>
                            {p.base_url}
                          </div>
                        </td>
                        <td className="path-ellipsis">{p.api_key_masked}</td>
                        <td>{p.supports_vision ? t("common.yes") : t("common.no")}</td>
                        <td>{p.max_concurrency}</td>
                        <td>
                          <div className="action-bar-nowrap">
                            <button type="button" onClick={() => handleTestProfile(p.id)}>
                              {t("common.test")}
                            </button>
                            <button
                              type="button"
                              className="danger"
                              onClick={() => setPendingDeleteProfile(p)}
                            >
                              {t("common.delete")}
                            </button>
                          </div>
                          {testResults[p.id] && <div className="muted">{testResults[p.id]}</div>}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          )}

          {activeTab === "ocr" && <OcrProfilesPanel onStatus={setStatusMsg} />}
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
        open={pendingDeleteProfile !== null}
        title={t("settings.llm.deleteConfirmTitle")}
        message={t("settings.llm.deleteConfirmMsg")}
        detail={
          pendingDeleteProfile
            ? `${pendingDeleteProfile.name} (${pendingDeleteProfile.model})`
            : undefined
        }
        confirmLabel={t("common.delete")}
        cancelLabel={t("common.cancel")}
        danger
        onConfirm={handleConfirmDeleteProfile}
        onCancel={() => setPendingDeleteProfile(null)}
      />
    </div>
  );
};
