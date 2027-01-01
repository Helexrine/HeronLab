import React, { useCallback, useEffect, useRef, useState } from "react";
import { api, type SpeechCheck, type SpeechStatus } from "../api";
import { hostBridge } from "../api/hostBridge";
import { useI18n, type Translate, type TranslationKey } from "../i18n";
import { CustomSelect } from "./CustomSelect";

/** For language selects; the empty value lets Whisper detect the language. */
export const speechLanguageOptions = (t: Translate) =>
  ["", "zh", "en", "ja", "ko", "fr", "de", "es", "ru"].map((code) => ({
    value: code,
    label: t(`speech.language.${code || "auto"}` as TranslationKey),
  }));

const DEVICE_LABELS: Record<string, TranslationKey> = { cuda: "speech.gpu", cpu: "speech.cpu" };

/** For example "large-v3 · 显卡" or "whisper-1 · api.openai.com". */
export const speechSummary = (speech: SpeechStatus, t: Translate) =>
  [speech.model, DEVICE_LABELS[speech.device] ? t(DEVICE_LABELS[speech.device]) : speech.device]
    .filter(Boolean)
    .join(" · ");

/** A text field that saves when it is left or Enter is pressed. */
const SavedInput: React.FC<{
  label: string;
  value: string;
  placeholder: string;
  type?: "text" | "password";
  onSave: (value: string) => void;
}> = ({ label, value, placeholder, type = "text", onSave }) => {
  const [draft, setDraft] = useState(value);
  useEffect(() => setDraft(value), [value]);
  const commit = () => {
    if (draft.trim() === value) return;
    onSave(draft.trim());
    // A saved key is not shown again.
    if (type === "password") setDraft("");
  };
  return (
    <input
      type={type}
      aria-label={label}
      autoComplete="off"
      value={draft}
      placeholder={placeholder}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => e.key === "Enter" && commit()}
    />
  );
};

const FolderField: React.FC<{
  label: string;
  hint: string;
  value: string;
  /** The folder in use when no other one is set. */
  current: string;
  onSave: (folder: string) => void;
}> = ({ label, hint, value, current, onSave }) => {
  const { t } = useI18n();
  return (
    <div className="field">
      <span className="field-label">{label}</span>
      <div className="form-row-aligned">
        <SavedInput label={label} value={value} placeholder={current} onSave={onSave} />
        <button
          type="button"
          className="form-row-btn"
          onClick={() =>
            void hostBridge.pickFolder(value || current).then((folder) => folder && onSave(folder))
          }
        >
          {t("speech.pickFolder")}
        </button>
      </div>
      <span className="muted">{hint}</span>
    </div>
  );
};

/** Settings → Models → Speech recognition. */
export const SpeechPanel: React.FC = () => {
  const { t } = useI18n();
  const [status, setStatus] = useState<SpeechStatus | null>(null);
  const [check, setCheck] = useState<SpeechCheck | "running" | null>(null);
  const [error, setError] = useState("");
  /** Saves run one after another, so an older answer never replaces a newer one. */
  const saving = useRef<Promise<void>>(Promise.resolve());

  const load = useCallback(async (request: Promise<SpeechStatus>) => {
    setError("");
    try {
      setStatus(await request);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);
  useEffect(() => void load(api.getSpeech()), [load]);

  if (!status) return <div className="muted">{error || t("common.loading")}</div>;

  const save = (patch: Parameters<typeof api.updateSpeech>[0]) => {
    setCheck(null);
    saving.current = saving.current.then(() => load(api.updateSpeech(patch)));
  };
  const runCheck = async () => {
    setCheck("running");
    await saving.current;
    try {
      setCheck(await api.checkSpeech());
    } catch (e: unknown) {
      setCheck({ ok: false, gpu: "", error: e instanceof Error ? e.message : String(e) });
    }
  };

  const { settings } = status;
  const usesApi = settings.engine === "api";
  const missing: [string, TranslationKey, string][] = [
    ["speech-api", "speech.missing.api", ""],
    ["whisper-python", "speech.missing.python", status.root],
    ["whisper-model", "speech.missing.model", status.model_dir],
    ["ffmpeg", "speech.missing.ffmpeg", status.root],
  ];
  const models = status.models.includes(status.model)
    ? status.models
    : [status.model, ...status.models];

  const languageField = (
    <div className="field">
      <span className="field-label">{t("speech.language")}</span>
      <CustomSelect
        ariaLabel={t("speech.language")}
        value={settings.language}
        options={speechLanguageOptions(t)}
        onChange={(language) => save({ language })}
      />
    </div>
  );

  return (
    <div className="speech-panel">
      {error && <div className="status-inline status-inline--error">{error}</div>}

      <div className="field">
        <span className="field-label">{t("speech.engine")}</span>
        <CustomSelect
          ariaLabel={t("speech.engine")}
          value={settings.engine}
          options={[
            { value: "whisper", label: t("speech.engine.whisper") },
            { value: "api", label: t("speech.engine.api") },
          ]}
          onChange={(engine) => save({ engine: engine as SpeechStatus["settings"]["engine"] })}
        />
        <span className="muted">
          {t(usesApi ? "speech.engine.apiHint" : "speech.engine.whisperHint")}
        </span>
      </div>

      {!status.ready && (
        <div className="status-inline status-inline--error">
          {t("speech.notReady")}
          <ul>
            {missing
              .filter(([part]) => status.parts[part] === false)
              .map(([part, key, folder]) => (
                <li key={part}>{t(key, { folder, model: status.model })}</li>
              ))}
          </ul>
        </div>
      )}
      {status.upload_host && (
        <div className="status-inline">{t("speech.uploads", { host: status.upload_host })}</div>
      )}

      {usesApi ? (
        <>
          <div className="field">
            <span className="field-label">{t("speech.apiUrl")}</span>
            <SavedInput
              label={t("speech.apiUrl")}
              value={settings.api_base_url}
              placeholder="https://api.openai.com/v1"
              onSave={(api_base_url) => save({ api_base_url })}
            />
          </div>
          <div className="speech-panel-choices">
            <div className="field">
              <span className="field-label">{t("speech.apiModel")}</span>
              <SavedInput
                label={t("speech.apiModel")}
                value={settings.api_model}
                placeholder="whisper-1"
                onSave={(api_model) => save({ api_model })}
              />
            </div>
            <div className="field">
              <span className="field-label">{t("speech.apiKey")}</span>
              <SavedInput
                label={t("speech.apiKey")}
                type="password"
                value=""
                placeholder={t(status.has_api_key ? "speech.apiKeySaved" : "speech.apiKeyEmpty")}
                onSave={(api_key) => save({ api_key })}
              />
            </div>
            {languageField}
          </div>
          <p className="muted">{t("speech.apiTimes")}</p>
        </>
      ) : (
        <>
          <div className="speech-panel-choices">
            <div className="field">
              <span className="field-label">{t("speech.model")}</span>
              <CustomSelect
                ariaLabel={t("speech.model")}
                value={status.model}
                options={models.map((name) => ({
                  value: name,
                  label: status.models.includes(name) ? name : t("speech.modelMissing", { name }),
                }))}
                onChange={(model) => save({ model })}
              />
            </div>
            <div className="field">
              <span className="field-label">{t("speech.device")}</span>
              <CustomSelect
                ariaLabel={t("speech.device")}
                value={status.device}
                options={[
                  { value: "cuda", label: t("speech.gpu") },
                  { value: "cpu", label: t("speech.cpu") },
                ]}
                onChange={(device) => save({ device })}
              />
            </div>
            {languageField}
          </div>
          <p className="muted">{t("speech.hint")}</p>
          <FolderField
            label={t("speech.modelDir")}
            hint={t("speech.modelDirHint")}
            value={settings.model_dir}
            current={status.model_dir}
            onSave={(model_dir) => save({ model_dir })}
          />
        </>
      )}
      <FolderField
        label={t("speech.root")}
        hint={t(usesApi ? "speech.rootHintApi" : "speech.rootHint")}
        value={settings.root}
        current={status.root}
        onSave={(root) => save({ root })}
      />

      <div className="speech-panel-check">
        <button
          type="button"
          className="form-row-btn"
          disabled={check === "running" || !status.parts[usesApi ? "speech-api" : "whisper-python"]}
          onClick={() => void runCheck()}
        >
          {t(check === "running" ? "speech.checking" : "speech.check")}
        </button>
        {check && check !== "running" && (
          <span>
            {!check.ok
              ? t("speech.checkFailed", { error: check.error })
              : usesApi
                ? t("speech.checkApi")
                : status.device === "cpu"
                  ? t("speech.checkCpu")
                  : check.gpu
                    ? t("speech.checkGpu", { gpu: check.gpu })
                    : t("speech.checkNoGpu")}
          </span>
        )}
      </div>
    </div>
  );
};
