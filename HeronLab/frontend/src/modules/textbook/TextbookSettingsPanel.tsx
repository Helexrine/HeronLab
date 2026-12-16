import React, { useEffect, useState } from "react";
import { api, ExtractionPreset, LLMProfile, OCRProfile, TextbookToolSettings } from "../../api";
import { useI18n } from "../../i18n";

interface Props {
  open: boolean;
  onClose: () => void;
  onUpdated?: () => void;
}

export const TextbookSettingsPanel: React.FC<Props> = ({ open, onClose, onUpdated }) => {
  const { t } = useI18n();
  const [settings, setSettings] = useState<TextbookToolSettings | null>(null);
  const [profiles, setProfiles] = useState<LLMProfile[]>([]);
  const [presets, setPresets] = useState<ExtractionPreset[]>([]);
  const [ocrProfiles, setOcrProfiles] = useState<OCRProfile[]>([]);
  const [editingPreset, setEditingPreset] = useState<ExtractionPreset | null>(null);
  const [msg, setMsg] = useState("");

  const load = async () => {
    const [cfg, profs, prs, ocrs] = await Promise.all([
      api.getTextbookSettings(),
      api.listLLMProfiles(),
      api.listPresets(),
      api.listOCRProfiles(),
    ]);
    setSettings(cfg);
    setProfiles(profs);
    setPresets(prs);
    setOcrProfiles(ocrs);
    if (!editingPreset && prs.length > 0) {
      setEditingPreset(prs[0]);
    }
  };

  useEffect(() => {
    if (open) {
      setMsg("");
      load();
    }
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  const handleSaveSettings = async () => {
    if (!settings) return;
    await api.updateTextbookSettings(settings);
    setMsg(t("textbook.settings.saved"));
    onUpdated?.();
  };

  const handleSavePreset = async () => {
    if (!editingPreset) return;
    await api.savePreset(editingPreset);
    setMsg(`Preset '${editingPreset.id}' saved.`);
    await load();
    onUpdated?.();
  };

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={t("textbook.settings.title")}
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="modal-dialog">
        <div className="modal-header">
          <span className="modal-title-badge">{t("textbook.settings.title")}</span>
          <button
            type="button"
            className="modal-close-btn"
            aria-label={t("common.close")}
            onClick={onClose}
          >
            ×
          </button>
        </div>

        <div className="modal-body">
          {!settings ? (
            <div className="muted">{t("common.loading")}</div>
          ) : (
            <>
              {msg && <div className="status-inline status-inline--success">{msg}</div>}

              <div className="grid-2">
                <div>
                  <h3>{t("textbook.settings.ocrTitle")}</h3>
                  <label className="field">
                    {t("textbook.settings.defaultOcr")}
                    <select
                      value={settings.default_ocr_profile_id}
                      onChange={(e) =>
                        setSettings({ ...settings, default_ocr_profile_id: e.target.value })
                      }
                    >
                      <option value="">{t("textbook.settings.selectProfile")}</option>
                      {ocrProfiles.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name} · {t(`settings.ocr.type.${p.provider_type}`)}
                        </option>
                      ))}
                    </select>
                  </label>
                  <div className="muted">{t("textbook.settings.ocrHint")}</div>
                </div>

                <div>
                  <h3>{t("textbook.settings.routingTitle")}</h3>
                  <label className="field">
                    {t("textbook.settings.tocModel")}
                    <select
                      value={settings.toc_profile_id}
                      onChange={(e) =>
                        setSettings({ ...settings, toc_profile_id: e.target.value })
                      }
                    >
                      <option value="">{t("textbook.settings.selectProfile")}</option>
                      {profiles.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name} ({p.model})
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="field">
                    {t("textbook.settings.chapterModel")}
                    <select
                      value={settings.chapter_profile_id}
                      onChange={(e) =>
                        setSettings({ ...settings, chapter_profile_id: e.target.value })
                      }
                    >
                      <option value="">{t("textbook.settings.selectProfile")}</option>
                      {profiles.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name} ({p.model})
                        </option>
                      ))}
                    </select>
                  </label>
                  <div className="row">
                    <label className="field" style={{ flex: 1 }}>
                      {t("textbook.settings.mappingModel")}
                      <select
                        value={settings.mapping_profile_id}
                        onChange={(e) =>
                          setSettings({ ...settings, mapping_profile_id: e.target.value })
                        }
                      >
                        <option value="">{t("textbook.settings.selectProfile")}</option>
                        {profiles.map((p) => (
                          <option key={p.id} value={p.id}>
                            {p.name} ({p.model})
                          </option>
                        ))}
                      </select>
                    </label>
                    <label className="field" style={{ width: 120 }}>
                      {t("textbook.settings.concurrency")}
                      <input
                        type="number"
                        min={1}
                        max={12}
                        value={settings.chapter_concurrency}
                        onChange={(e) =>
                          setSettings({
                            ...settings,
                            chapter_concurrency: Number(e.target.value),
                          })
                        }
                      />
                    </label>
                  </div>
                </div>
              </div>

              <button type="button" className="primary" onClick={handleSaveSettings}>
                {t("textbook.settings.saveRouting")}
              </button>

              <hr className="panel-divider" />

              <h3>{t("textbook.settings.presetsTitle")}</h3>
              <div className="row" style={{ marginBottom: 10 }}>
                {presets.map((pr) => (
                  <button
                    key={pr.id}
                    type="button"
                    className={editingPreset?.id === pr.id ? "primary" : ""}
                    onClick={() => setEditingPreset(pr)}
                  >
                    {pr.name}
                  </button>
                ))}
                <button
                  type="button"
                  onClick={() =>
                    setEditingPreset({
                      id: `custom_${Date.now().toString().slice(-4)}`,
                      name: "Custom Preset (English)",
                      description: "",
                      require_glossary: false,
                      require_derivation: true,
                      require_formula_examples: true,
                      system_prompt: "",
                      extra_instructions: "",
                    })
                  }
                >
                  {t("textbook.settings.newPreset")}
                </button>
              </div>

              {editingPreset && (
                <div>
                  <div className="grid-2">
                    <label className="field">
                      {t("textbook.settings.presetId")}
                      <input
                        type="text"
                        value={editingPreset.id}
                        onChange={(e) =>
                          setEditingPreset({ ...editingPreset, id: e.target.value })
                        }
                      />
                    </label>
                    <label className="field">
                      {t("textbook.settings.presetName")}
                      <input
                        type="text"
                        value={editingPreset.name}
                        onChange={(e) =>
                          setEditingPreset({ ...editingPreset, name: e.target.value })
                        }
                      />
                    </label>
                  </div>
                  <div className="row" style={{ marginBottom: 10 }}>
                    <label style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                      <input
                        type="checkbox"
                        checked={editingPreset.require_glossary}
                        onChange={(e) =>
                          setEditingPreset({
                            ...editingPreset,
                            require_glossary: e.target.checked,
                          })
                        }
                      />
                      {t("textbook.settings.reqGlossary")}
                    </label>
                    <label style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                      <input
                        type="checkbox"
                        checked={editingPreset.require_derivation}
                        onChange={(e) =>
                          setEditingPreset({
                            ...editingPreset,
                            require_derivation: e.target.checked,
                          })
                        }
                      />
                      {t("textbook.settings.reqDerivation")}
                    </label>
                    <label style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                      <input
                        type="checkbox"
                        checked={editingPreset.require_formula_examples}
                        onChange={(e) =>
                          setEditingPreset({
                            ...editingPreset,
                            require_formula_examples: e.target.checked,
                          })
                        }
                      />
                      {t("textbook.settings.reqExamples")}
                    </label>
                  </div>
                  <label className="field">
                    {t("textbook.settings.systemPrompt")}
                    <textarea
                      rows={4}
                      value={editingPreset.system_prompt}
                      onChange={(e) =>
                        setEditingPreset({ ...editingPreset, system_prompt: e.target.value })
                      }
                    />
                  </label>
                  <label className="field">
                    {t("textbook.settings.extraInstructions")}
                    <textarea
                      rows={3}
                      value={editingPreset.extra_instructions}
                      onChange={(e) =>
                        setEditingPreset({ ...editingPreset, extra_instructions: e.target.value })
                      }
                    />
                  </label>
                  <button type="button" className="primary" onClick={handleSavePreset}>
                    {t("textbook.settings.savePreset")}
                  </button>
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
};
