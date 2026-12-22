import React, { useEffect, useState } from "react";
import { api, LLMProfile, StorageSettings } from "../api";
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
import { ClaudeCodePanel } from "./ClaudeCodePanel";
import { ConfirmModal } from "./ConfirmModal";
import { CustomSelect } from "./CustomSelect";
import { FontPicker } from "./FontPicker";
import { effortLabel } from "./framework/EffortMenu";
import { API_ENGINE_ID, CLAUDE_CODE_ENGINE_ID } from "./framework/EngineOptions";
import { OcrProfilesPanel } from "./OcrProfilesPanel";
import { SpeechPanel } from "./SpeechPanel";

type SettingsTab = "general" | "theme" | "models";
export type ModelsSubTab = "llm" | "claude_code" | "ocr" | "speech";

interface ProfileDraft {
  max_concurrency: string;
  agent_max_steps: string;
  reasoning_effort: LLMProfile["reasoning_effort"];
}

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

  // Storage & LLM state
  const [storage, setStorage] = useState<StorageSettings>({
    data_root: "",
    obsidian_vault_path: "",
    obsidian_vault_exists: false,
  });
  const [profiles, setProfiles] = useState<LLMProfile[]>([]);
  const [agentMaxSteps, setAgentMaxSteps] = useState<string>("12");
  const [savingAgentSteps, setSavingAgentSteps] = useState(false);
  const [statusMsg, setStatusMsg] = useState("");
  const [errorMsg, setErrorMsg] = useState("");
  const [testResults, setTestResults] = useState<Record<string, string>>({});

  // Storage migration flow state
  const [migrating, setMigrating] = useState(false);
  const [step1Target, setStep1Target] = useState<StorageTarget | null>(null);
  const [step2Target, setStep2Target] = useState<{ target: StorageTarget; path: string } | null>(
    null
  );
  const [diskRootError, setDiskRootError] = useState(false);

  // New LLM form
  const [name, setName] = useState("");
  const [baseUrl, setBaseUrl] = useState("https://api.deepseek.com/v1");
  const [apiKey, setApiKey] = useState("");
  const [model, setModel] = useState("deepseek-flash");
  const [maxConc, setMaxConc] = useState(4);
  const [newAgentMaxSteps, setNewAgentMaxSteps] = useState("");
  const [supportsVision, setSupportsVision] = useState(false);

  // Per-row inline edits for existing LLM profiles
  const [profileDrafts, setProfileDrafts] = useState<
    Record<string, ProfileDraft>
  >({});
  const [savingProfileId, setSavingProfileId] = useState<string | null>(null);

  // Confirm dialogs
  const [confirmResetFonts, setConfirmResetFonts] = useState(false);
  const [pendingDeleteProfile, setPendingDeleteProfile] = useState<LLMProfile | null>(null);

  const loadBackendSettings = async () => {
    try {
      const [st, profs, agentCfg] = await Promise.all([
        api.getStorage(),
        api.listLLMProfiles(),
        api.getAgentSettings().catch(() => ({ agent_max_steps: 12 })),
      ]);
      setStorage(st);
      setProfiles(profs);
      const drafts: Record<string, ProfileDraft> = {};
      for (const p of profs) {
        drafts[p.id] = {
          max_concurrency: String(p.max_concurrency ?? 4),
          agent_max_steps:
            p.agent_max_steps === null || p.agent_max_steps === undefined
              ? ""
              : String(p.agent_max_steps),
          reasoning_effort: p.reasoning_effort,
        };
      }
      setProfileDrafts(drafts);
      setAgentMaxSteps(String(agentCfg.agent_max_steps));
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : String(e);
      setStatusMsg(msg);
    }
  };

  const handleSaveAgentSteps = async () => {
    const parsed = Number.parseInt(agentMaxSteps, 10);
    const value = Number.isFinite(parsed) && parsed >= 0 ? Math.min(1000, parsed) : 12;
    setSavingAgentSteps(true);
    setErrorMsg("");
    try {
      const saved = await api.updateAgentSettings({ agent_max_steps: value });
      setAgentMaxSteps(String(saved.agent_max_steps));
      setStatusMsg(t("settings.agent.saved"));
    } catch (err: unknown) {
      setStatusMsg("");
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setSavingAgentSteps(false);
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
    const anySubModalOpen =
      confirmResetFonts ||
      pendingDeleteProfile !== null ||
      step1Target !== null ||
      step2Target !== null ||
      diskRootError;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !anySubModalOpen) {
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, confirmResetFonts, pendingDeleteProfile, step1Target, step2Target, diskRootError, onClose]);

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

  const handleCreateProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim() || !baseUrl.trim() || !apiKey.trim() || !model.trim()) return;
    let parsedAgentMaxSteps: number | null = null;
    if (newAgentMaxSteps.trim() !== "") {
      const parsed = Number.parseInt(newAgentMaxSteps.trim(), 10);
      if (Number.isFinite(parsed) && parsed >= 0) {
        parsedAgentMaxSteps = Math.min(1000, parsed);
      }
    }
    setErrorMsg("");
    try {
      await api.createLLMProfile({
        name,
        base_url: baseUrl,
        api_key: apiKey,
        model,
        max_concurrency: maxConc,
        agent_max_steps: parsedAgentMaxSteps,
        supports_vision: supportsVision,
      });
      setName("");
      setApiKey("");
      setNewAgentMaxSteps("");
      setStatusMsg(t("settings.llm.added"));
      await loadBackendSettings();
    } catch (err: unknown) {
      setStatusMsg("");
      setErrorMsg(err instanceof Error ? err.message : String(err));
    }
  };

  const isProfileDirty = (p: LLMProfile): boolean => {
    const draft = profileDrafts[p.id];
    if (!draft) return false;
    const origConc = String(p.max_concurrency ?? 4);
    const origSteps =
      p.agent_max_steps === null || p.agent_max_steps === undefined
        ? ""
        : String(p.agent_max_steps);
    return (
      draft.max_concurrency.trim() !== origConc ||
      draft.agent_max_steps.trim() !== origSteps ||
      draft.reasoning_effort !== p.reasoning_effort
    );
  };

  const handleSaveProfileRow = async (p: LLMProfile) => {
    const draft = profileDrafts[p.id];
    if (!draft) return;
    const parsedConcRaw = Number.parseInt(draft.max_concurrency.trim(), 10);
    const parsedConc = Number.isFinite(parsedConcRaw)
      ? Math.max(1, Math.min(32, parsedConcRaw))
      : p.max_concurrency || 4;
    let parsedSteps: number | null = null;
    if (draft.agent_max_steps.trim() !== "") {
      const n = Number.parseInt(draft.agent_max_steps.trim(), 10);
      if (Number.isFinite(n) && n >= 0) {
        parsedSteps = Math.min(1000, n);
      }
    }
    setSavingProfileId(p.id);
    setErrorMsg("");
    try {
      await api.updateLLMProfile(p.id, {
        max_concurrency: parsedConc,
        agent_max_steps: parsedSteps,
        reasoning_effort: draft.reasoning_effort,
      });
      setStatusMsg(t("settings.llm.updated"));
      await loadBackendSettings();
    } catch (err: unknown) {
      setStatusMsg("");
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setSavingProfileId(null);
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
            <div>
              <div className="theme-switcher" role="tablist" style={{ marginBottom: 14 }}>
                {(["llm", "claude_code", "ocr", "speech"] as ModelsSubTab[]).map((sub) => (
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
                <div>
                  <label className="field" style={{ marginBottom: 12 }}>
                    {t("settings.agent.defaultMaxSteps")}
                    <div className="row" style={{ alignItems: "center", gap: 8 }}>
                      <input
                        type="number"
                        min={0}
                        max={1000}
                        step={1}
                        value={agentMaxSteps}
                        style={{ width: 120, height: 36, boxSizing: "border-box", margin: 0 }}
                        onChange={(e) => setAgentMaxSteps(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") {
                            e.preventDefault();
                            void handleSaveAgentSteps();
                          }
                        }}
                      />
                      <button
                        type="button"
                        className="primary"
                        disabled={savingAgentSteps}
                        style={{ height: 36, boxSizing: "border-box", margin: 0 }}
                        onClick={() => void handleSaveAgentSteps()}
                      >
                        {t("common.save")}
                      </button>
                      <span className="muted" style={{ fontSize: 12 }}>
                        {t("settings.agent.defaultMaxStepsHint")}
                      </span>
                    </div>
                  </label>

                  <hr className="panel-divider" />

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
                <div className="row" style={{ alignItems: "flex-end", flexWrap: "wrap", gap: 10 }}>
                  <label className="field" style={{ width: 120, marginBottom: 0 }}>
                    {t("settings.llm.maxConcurrency")}
                    <input
                      type="number"
                      min={1}
                      max={32}
                      value={maxConc}
                      style={{ height: 36, boxSizing: "border-box", margin: 0 }}
                      onChange={(e) => setMaxConc(Number(e.target.value))}
                    />
                  </label>
                  <label className="field" style={{ width: 140, marginBottom: 0 }}>
                    {t("settings.llm.agentMaxSteps")}
                    <input
                      type="number"
                      min={0}
                      max={1000}
                      step={1}
                      placeholder={t("settings.llm.agentMaxStepsPlaceholder")}
                      value={newAgentMaxSteps}
                      style={{ height: 36, boxSizing: "border-box", margin: 0 }}
                      onChange={(e) => setNewAgentMaxSteps(e.target.value)}
                    />
                  </label>
                  <label style={{ display: "flex", alignItems: "center", gap: 6, height: 36 }}>
                    <input
                      type="checkbox"
                      checked={supportsVision}
                      onChange={(e) => setSupportsVision(e.target.checked)}
                    />
                    {t("settings.llm.supportsVision")}
                  </label>
                  <button
                    type="submit"
                    className="primary"
                    style={{ height: 36, boxSizing: "border-box", margin: 0 }}
                  >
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
                    <th>{t("settings.llm.col.maxSteps")}</th>
                    <th>{t("effort.title")}</th>
                    <th>{t("common.actions")}</th>
                  </tr>
                </thead>
                <tbody>
                  {profiles.length === 0 ? (
                    <tr>
                      <td colSpan={9} className="muted">
                        {t("settings.llm.empty")}
                      </td>
                    </tr>
                  ) : (
                    profiles.map((p) => {
                      const draft = profileDrafts[p.id] ?? {
                        max_concurrency: String(p.max_concurrency ?? 4),
                        agent_max_steps:
                          p.agent_max_steps === null || p.agent_max_steps === undefined
                            ? ""
                            : String(p.agent_max_steps),
                        reasoning_effort: p.reasoning_effort,
                      };
                      const dirty = isProfileDirty(p);
                      return (
                        <tr key={p.id}>
                          <td>
                            <strong>{p.name}</strong>
                            <div className="path-ellipsis">{p.id}</div>
                          </td>
                          <td>{p.model}</td>
                          <td>
                            <div className="path-ellipsis" style={{ maxWidth: 140 }} title={p.base_url}>
                              {p.base_url}
                            </div>
                          </td>
                          <td className="path-ellipsis">{p.api_key_masked}</td>
                          <td>{p.supports_vision ? t("common.yes") : t("common.no")}</td>
                          <td>
                            <input
                              type="number"
                              min={1}
                              max={32}
                              step={1}
                              aria-label={`${p.name} ${t("settings.llm.col.concurrency")}`}
                              value={draft.max_concurrency}
                              style={{ width: 64, height: 30, padding: "2px 6px", boxSizing: "border-box", margin: 0 }}
                              onChange={(e) =>
                                setProfileDrafts((prev) => ({
                                  ...prev,
                                  [p.id]: { ...draft, max_concurrency: e.target.value },
                                }))
                              }
                              onKeyDown={(e) => {
                                if (e.key === "Enter" && dirty) {
                                  e.preventDefault();
                                  void handleSaveProfileRow(p);
                                }
                              }}
                            />
                          </td>
                          <td>
                            <input
                              type="number"
                              min={0}
                              max={1000}
                              step={1}
                              placeholder={t("settings.llm.agentMaxStepsPlaceholder")}
                              aria-label={`${p.name} ${t("settings.llm.col.maxSteps")}`}
                              value={draft.agent_max_steps}
                              style={{ width: 82, height: 30, padding: "2px 6px", boxSizing: "border-box", margin: 0 }}
                              onChange={(e) =>
                                setProfileDrafts((prev) => ({
                                  ...prev,
                                  [p.id]: { ...draft, agent_max_steps: e.target.value },
                                }))
                              }
                              onKeyDown={(e) => {
                                if (e.key === "Enter" && dirty) {
                                  e.preventDefault();
                                  void handleSaveProfileRow(p);
                                }
                              }}
                            />
                          </td>
                          <td>
                            {p.efforts.length > 0 ? (
                              <CustomSelect
                                compact
                                value={draft.reasoning_effort}
                                ariaLabel={`${p.name} ${t("effort.title")}`}
                                options={[
                                  { value: "", label: t("effort.modelDefault") },
                                  ...p.efforts.map((effort) => ({
                                    value: effort,
                                    label: t(effortLabel(effort)),
                                  })),
                                ]}
                                onChange={(value) =>
                                  setProfileDrafts((prev) => ({
                                    ...prev,
                                    [p.id]: {
                                      ...draft,
                                      reasoning_effort: value as ProfileDraft["reasoning_effort"],
                                    },
                                  }))
                                }
                              />
                            ) : (
                              <span className="muted">--</span>
                            )}
                          </td>
                          <td>
                            <div className="action-bar-nowrap">
                              {dirty && (
                                <button
                                  type="button"
                                  className="primary"
                                  disabled={savingProfileId === p.id}
                                  style={{ boxShadow: "none", transform: "none" }}
                                  onClick={() => void handleSaveProfileRow(p)}
                                >
                                  {t("common.save")}
                                </button>
                              )}
                              <button
                                type="button"
                                style={{ boxShadow: "none", transform: "none" }}
                                onClick={() => handleTestProfile(p.id)}
                              >
                                {t("common.test")}
                              </button>
                              <button
                                type="button"
                                className="danger"
                                style={{ boxShadow: "none", transform: "none" }}
                                onClick={() => setPendingDeleteProfile(p)}
                              >
                                {t("common.delete")}
                              </button>
                            </div>
                            {testResults[p.id] && <div className="muted">{testResults[p.id]}</div>}
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
              <p className="muted">{t("settings.llm.effortHint")}</p>
                </div>
              )}

              {modelsSubTab === "claude_code" && (
                <ClaudeCodePanel
                  onDisabled={() => {
                    if (settings.agentDefaultEngineId === CLAUDE_CODE_ENGINE_ID) {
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
