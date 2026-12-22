import React, { useCallback, useEffect, useState } from "react";
import { api, type SpeechCheck, type SpeechSettings, type SpeechStatus } from "../api";
import { hostBridge } from "../api/hostBridge";
import { useI18n, type Translate, type TranslationKey } from "../i18n";
import { CustomSelect } from "./CustomSelect";

/** For language selects; the empty value lets Whisper detect the language. */
export const speechLanguageOptions = (t: Translate) =>
  ["", "zh", "en", "ja", "ko", "fr", "de", "es", "ru"].map((code) => ({
    value: code,
    label: t(`speech.language.${code || "auto"}` as TranslationKey),
  }));

/** For example "large-v3 · 显卡". */
export const speechSummary = (speech: SpeechStatus, t: Translate) =>
  `${speech.model} · ${t(speech.device === "cpu" ? "speech.cpu" : "speech.gpu")}`;

const FolderField: React.FC<{
  label: string;
  hint: string;
  value: string;
  /** The folder in use when no other one is set. */
  current: string;
  onSave: (folder: string) => void;
}> = ({ label, hint, value, current, onSave }) => {
  const { t } = useI18n();
  const [draft, setDraft] = useState(value);
  useEffect(() => setDraft(value), [value]);
  const commit = (folder: string) => {
    setDraft(folder);
    if (folder.trim() !== value) onSave(folder.trim());
  };
  return (
    <div className="field">
      <span className="field-label">{label}</span>
      <div className="form-row-aligned">
        <input
          type="text"
          aria-label={label}
          value={draft}
          placeholder={current}
          onChange={(e) => setDraft(e.target.value)}
          onBlur={() => commit(draft)}
          onKeyDown={(e) => e.key === "Enter" && commit(draft)}
        />
        <button
          type="button"
          className="form-row-btn"
          onClick={() =>
            void hostBridge.pickFolder(value || current).then((folder) => folder && commit(folder))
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

  const save = (patch: Partial<SpeechSettings>) => {
    setCheck(null);
    void load(api.updateSpeech(patch));
  };
  const runCheck = async () => {
    setCheck("running");
    try {
      setCheck(await api.checkSpeech());
    } catch (e: unknown) {
      setCheck({ ok: false, gpu: "", error: e instanceof Error ? e.message : String(e) });
    }
  };

  const missing: [string, TranslationKey, string][] = [
    ["whisper-python", "speech.missing.python", status.root],
    ["ffmpeg", "speech.missing.ffmpeg", status.root],
    ["whisper-model", "speech.missing.model", status.model_dir],
  ];
  const models = status.models.includes(status.model)
    ? status.models
    : [status.model, ...status.models];

  return (
    <div className="speech-panel">
      {error && <div className="status-inline status-inline--error">{error}</div>}
      {status.ready ? (
        <div className="status-inline status-inline--success">{t("speech.ready")}</div>
      ) : (
        <div className="status-inline status-inline--error">
          {t("speech.notReady")}
          <ul>
            {missing
              .filter(([part]) => !status.parts[part])
              .map(([part, key, folder]) => (
                <li key={part}>{t(key, { folder, model: status.model })}</li>
              ))}
          </ul>
        </div>
      )}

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
        <div className="field">
          <span className="field-label">{t("speech.language")}</span>
          <CustomSelect
            ariaLabel={t("speech.language")}
            value={status.settings.language}
            options={speechLanguageOptions(t)}
            onChange={(language) => save({ language })}
          />
        </div>
      </div>
      <p className="muted">{t("speech.hint")}</p>

      <FolderField
        label={t("speech.modelDir")}
        hint={t("speech.modelDirHint")}
        value={status.settings.model_dir}
        current={status.model_dir}
        onSave={(model_dir) => save({ model_dir })}
      />
      <FolderField
        label={t("speech.root")}
        hint={t("speech.rootHint")}
        value={status.settings.root}
        current={status.root}
        onSave={(root) => save({ root })}
      />

      <div className="speech-panel-check">
        <button
          type="button"
          className="form-row-btn"
          disabled={check === "running" || !status.parts["whisper-python"]}
          onClick={() => void runCheck()}
        >
          {t(check === "running" ? "speech.checking" : "speech.check")}
        </button>
        {check && check !== "running" && (
          <span>
            {!check.ok
              ? t("speech.checkFailed", { error: check.error })
              : check.gpu
                ? t("speech.checkGpu", { gpu: check.gpu })
                : t("speech.checkCpu")}
          </span>
        )}
      </div>
    </div>
  );
};
