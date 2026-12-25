import React, { useEffect, useState } from "react";
import { api, LLMProfile, OCRProfile, OCRProviderType, OCRServiceStatus } from "../api";
import { useI18n } from "../i18n";
import { ConfirmModal } from "./ConfirmModal";
import { CustomSelect } from "./CustomSelect";

const TYPES: OCRProviderType[] = ["mineru_local", "vlm_api", "custom_http", "local_cli", "paddle_vl"];

const DEFAULT_CONFIG: Record<OCRProviderType, Record<string, any>> = {
  mineru_local: { exe: "", host: "127.0.0.1", port: 8765, tier: "standard", ocr_mode: "auto" },
  vlm_api: { llm_profile_id: "", dpi: 180 },
  custom_http: { endpoint_url: "", api_key: "", model: "", request_format: "multipart_pdf", timeout: 600 },
  local_cli: { command: "", timeout: 3600 },
  paddle_vl: { root: "D:/Tools/paddleocr-vl" },
};

interface Draft {
  id: string | null;
  name: string;
  provider_type: OCRProviderType;
  config: Record<string, any>;
  is_default: boolean;
}

const emptyDraft = (): Draft => ({
  id: null,
  name: "",
  provider_type: "mineru_local",
  config: { ...DEFAULT_CONFIG.mineru_local },
  is_default: false,
});

export const OcrProfilesPanel: React.FC<{ onStatus: (msg: string) => void }> = ({ onStatus }) => {
  const { t } = useI18n();
  const [profiles, setProfiles] = useState<OCRProfile[]>([]);
  const [llmProfiles, setLlmProfiles] = useState<LLMProfile[]>([]);
  const [draft, setDraft] = useState<Draft>(emptyDraft());
  const [services, setServices] = useState<Record<string, OCRServiceStatus | undefined>>({});
  const [busy, setBusy] = useState<Record<string, string>>({});
  const [testResults, setTestResults] = useState<Record<string, string>>({});
  const [pendingDelete, setPendingDelete] = useState<OCRProfile | null>(null);

  const load = async () => {
    const [ocr, llm] = await Promise.all([api.listOCRProfiles(), api.listLLMProfiles()]);
    setProfiles(ocr);
    setLlmProfiles(llm);
    for (const p of ocr.filter((x) => x.provider_type === "mineru_local")) {
      api
        .ocrServiceStatus(p.id)
        .then((s) => setServices((prev) => ({ ...prev, [p.id]: s })))
        .catch(() => undefined);
    }
  };

  useEffect(() => {
    load().catch((e) => onStatus(e instanceof Error ? e.message : String(e)));
  }, []);

  const setCfg = (key: string, value: unknown) =>
    setDraft((d) => ({ ...d, config: { ...d.config, [key]: value } }));

  const changeType = (type: OCRProviderType) =>
    setDraft((d) => ({ ...d, provider_type: type, config: { ...DEFAULT_CONFIG[type] } }));

  const startEdit = (p: OCRProfile) =>
    setDraft({
      id: p.id,
      name: p.name,
      provider_type: p.provider_type,
      config: { ...DEFAULT_CONFIG[p.provider_type], ...p.config },
      is_default: p.is_default,
    });

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!draft.name.trim()) return;
    try {
      const body = {
        name: draft.name,
        provider_type: draft.provider_type,
        config: draft.config,
        is_default: draft.is_default,
      };
      if (draft.id) await api.updateOCRProfile(draft.id, body);
      else await api.createOCRProfile(body);
      setDraft(emptyDraft());
      onStatus(t("settings.ocr.saved"));
      await load();
    } catch (err) {
      onStatus(err instanceof Error ? err.message : String(err));
    }
  };

  const runBusy = async (id: string, label: string, fn: () => Promise<void>) => {
    setBusy((b) => ({ ...b, [id]: label }));
    try {
      await fn();
    } catch (err) {
      onStatus(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy((b) => {
        const { [id]: _drop, ...rest } = b;
        return rest;
      });
    }
  };

  const handleTest = (p: OCRProfile) =>
    runBusy(p.id, "test", async () => {
      const res = await api.testOCRProfile(p.id);
      setTestResults((prev) => ({ ...prev, [p.id]: `${res.ok ? "OK" : "FAIL"}: ${res.detail || ""}` }));
    });

  const handleService = (p: OCRProfile, action: "start" | "stop") =>
    runBusy(p.id, action, async () => {
      const s = action === "start" ? await api.ocrServiceStart(p.id) : await api.ocrServiceStop(p.id);
      setServices((prev) => ({ ...prev, [p.id]: s }));
    });

  const handleSetDefault = async (p: OCRProfile) => {
    await api.updateOCRProfile(p.id, { is_default: true });
    await load();
  };

  const handleConfirmDelete = async () => {
    if (!pendingDelete) return;
    const id = pendingDelete.id;
    setPendingDelete(null);
    await api.deleteOCRProfile(id);
    if (draft.id === id) setDraft(emptyDraft());
    await load();
  };

  const cfg = draft.config;
  const editing = draft.id !== null;

  return (
    <div>
      <h3 style={{ marginTop: 0 }}>{t("settings.ocr.title")}</h3>
      <form onSubmit={handleSave} style={{ marginBottom: 14 }}>
        <div className="grid-2">
          <label className="field">
            {t("settings.ocr.name")}
            <input type="text" value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} required />
          </label>
          <label className="field">
            {t("settings.ocr.type")}
            <CustomSelect
              value={draft.provider_type}
              disabled={editing}
              options={TYPES.map((ty) => ({
                value: ty,
                label: t(`settings.ocr.type.${ty}`),
              }))}
              onChange={(val) => changeType(val as OCRProviderType)}
            />
          </label>
        </div>

        {draft.provider_type === "mineru_local" && (
          <>
            <label className="field">
              {t("settings.ocr.exe")}
              <input type="text" value={cfg.exe ?? ""} onChange={(e) => setCfg("exe", e.target.value)} />
            </label>
            <div className="row">
              <label className="field" style={{ flex: 1 }}>
                {t("settings.ocr.host")}
                <input type="text" value={cfg.host ?? ""} onChange={(e) => setCfg("host", e.target.value)} />
              </label>
              <label className="field" style={{ width: 95 }}>
                {t("settings.ocr.port")}
                <input type="number" value={cfg.port ?? 8765} onChange={(e) => setCfg("port", Number(e.target.value))} />
              </label>
              <label className="field" style={{ width: 120 }}>
                {t("settings.ocr.tier")}
                <CustomSelect
                  value={cfg.tier ?? "standard"}
                  options={["flash", "basic", "standard", "advanced"].map((x) => ({
                    value: x,
                    label: x,
                  }))}
                  onChange={(val) => setCfg("tier", val)}
                />
              </label>
              <label className="field" style={{ width: 110 }}>
                {t("settings.ocr.ocrMode")}
                <CustomSelect
                  value={cfg.ocr_mode ?? "auto"}
                  options={["auto", "ocr", "txt"].map((x) => ({
                    value: x,
                    label: x,
                  }))}
                  onChange={(val) => setCfg("ocr_mode", val)}
                />
              </label>
            </div>
          </>
        )}

        {draft.provider_type === "vlm_api" && (
          <div className="row">
            <label className="field" style={{ flex: 1 }}>
              {t("settings.ocr.llmProfile")}
              <CustomSelect
                value={cfg.llm_profile_id ?? ""}
                placeholder={t("settings.ocr.selectLlm")}
                options={[
                  { value: "", label: t("settings.ocr.selectLlm") },
                  ...llmProfiles.map((p) => ({
                    value: p.id,
                    label: `${p.name} (${p.model}) ${p.supports_vision ? "[Vision]" : ""}`.trim(),
                  })),
                ]}
                onChange={(val) => setCfg("llm_profile_id", val)}
              />
            </label>
            <label className="field" style={{ width: 110 }}>
              {t("settings.ocr.dpi")}
              <input type="number" min={100} max={300} value={cfg.dpi ?? 180} onChange={(e) => setCfg("dpi", Number(e.target.value))} />
            </label>
          </div>
        )}

        {draft.provider_type === "custom_http" && (
          <>
            <label className="field">
              {t("settings.ocr.endpoint")}
              <input type="text" value={cfg.endpoint_url ?? ""} onChange={(e) => setCfg("endpoint_url", e.target.value)} />
            </label>
            <div className="grid-2">
              <label className="field">
                {t("settings.llm.apiKey")}
                <input
                  type="password"
                  placeholder={editing ? t("settings.ocr.keyKeep") : ""}
                  value={cfg.api_key ?? ""}
                  onChange={(e) => setCfg("api_key", e.target.value)}
                />
              </label>
              <label className="field">
                {t("settings.llm.model")}
                <input type="text" value={cfg.model ?? ""} onChange={(e) => setCfg("model", e.target.value)} />
              </label>
            </div>
            <div className="row">
              <label className="field" style={{ flex: 1 }}>
                {t("settings.ocr.requestFormat")}
                <CustomSelect
                  value={cfg.request_format ?? "multipart_pdf"}
                  options={[
                    { value: "multipart_pdf", label: "multipart_pdf" },
                    { value: "json_base64", label: "json_base64" },
                    { value: "openai_ocr", label: "openai_ocr" },
                  ]}
                  onChange={(val) => setCfg("request_format", val)}
                />
              </label>
              <label className="field" style={{ width: 130 }}>
                {t("settings.ocr.timeout")}
                <input type="number" min={10} value={cfg.timeout ?? 600} onChange={(e) => setCfg("timeout", Number(e.target.value))} />
              </label>
            </div>
          </>
        )}

        {draft.provider_type === "paddle_vl" && (
          <label className="field">
            {t("settings.ocr.paddleRoot")}
            <input type="text" value={cfg.root ?? ""} onChange={(e) => setCfg("root", e.target.value)} />
          </label>
        )}

        {draft.provider_type === "local_cli" && (
          <div className="row">
            <label className="field" style={{ flex: 1 }}>
              {t("settings.ocr.command")}
              <input
                type="text"
                placeholder={t("settings.ocr.commandPlaceholder")}
                value={cfg.command ?? ""}
                onChange={(e) => setCfg("command", e.target.value)}
              />
            </label>
            <label className="field" style={{ width: 130 }}>
              {t("settings.ocr.timeout")}
              <input type="number" min={10} value={cfg.timeout ?? 3600} onChange={(e) => setCfg("timeout", Number(e.target.value))} />
            </label>
          </div>
        )}

        <div className="row">
          <label style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
            <input type="checkbox" data-tick="single" checked={draft.is_default} onChange={(e) => setDraft({ ...draft, is_default: e.target.checked })} />
            {t("settings.ocr.makeDefault")}
          </label>
          <button type="submit" className="primary">
            {editing ? t("settings.ocr.saveBtn") : t("settings.ocr.addBtn")}
          </button>
          {editing && (
            <button type="button" onClick={() => setDraft(emptyDraft())}>
              {t("common.cancel")}
            </button>
          )}
        </div>
      </form>

      <table>
        <thead>
          <tr>
            <th>{t("settings.ocr.col.name")}</th>
            <th>{t("settings.ocr.col.type")}</th>
            <th>{t("settings.ocr.col.service")}</th>
            <th>{t("common.actions")}</th>
          </tr>
        </thead>
        <tbody>
          {profiles.length === 0 ? (
            <tr>
              <td colSpan={4} className="muted">
                {t("settings.ocr.empty")}
              </td>
            </tr>
          ) : (
            profiles.map((p) => {
              const svc = services[p.id];
              return (
                <tr key={p.id}>
                  <td>
                    <strong>{p.name}</strong> {p.is_default && <span className="badge done">{t("common.default")}</span>}
                    <div className="path-ellipsis">{p.id}</div>
                  </td>
                  <td>{t(`settings.ocr.type.${p.provider_type}`)}</td>
                  <td>
                    {p.provider_type === "mineru_local" ? (
                      <span className={`badge ${svc?.online ? "done" : ""}`}>
                        {svc?.online ? t("common.online") : t("common.offline")}
                      </span>
                    ) : (
                      <span className="muted">-</span>
                    )}
                  </td>
                  <td>
                    <div className="action-bar-nowrap" style={{ flexWrap: "wrap" }}>
                      <button type="button" onClick={() => startEdit(p)}>
                        {t("common.edit")}
                      </button>
                      <button type="button" disabled={!!busy[p.id]} onClick={() => handleTest(p)}>
                        {busy[p.id] === "test" ? t("common.testing") : t("common.test")}
                      </button>
                      {p.provider_type === "mineru_local" && (
                        <button
                          type="button"
                          disabled={!!busy[p.id]}
                          onClick={() => handleService(p, svc?.managed ? "stop" : "start")}
                        >
                          {svc?.managed ? t("common.stop") : t("common.start")}
                        </button>
                      )}
                      {!p.is_default && (
                        <button type="button" onClick={() => handleSetDefault(p)}>
                          {t("common.default")}
                        </button>
                      )}
                      <button type="button" className="danger" onClick={() => setPendingDelete(p)}>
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

      <ConfirmModal
        open={pendingDelete !== null}
        title={t("settings.ocr.deleteConfirmTitle")}
        message={t("settings.ocr.deleteConfirmMsg")}
        detail={pendingDelete ? pendingDelete.name : undefined}
        confirmLabel={t("common.delete")}
        cancelLabel={t("common.cancel")}
        danger
        onConfirm={handleConfirmDelete}
        onCancel={() => setPendingDelete(null)}
      />
    </div>
  );
};
