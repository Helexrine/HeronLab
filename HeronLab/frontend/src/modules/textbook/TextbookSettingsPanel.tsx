import React, { useEffect, useState } from "react";
import { api, ExtractionPreset, LLMProfile, TextbookToolSettings } from "../../api";

interface Props {
  onClose?: () => void;
  onUpdated?: () => void;
}

export const TextbookSettingsPanel: React.FC<Props> = ({ onClose, onUpdated }) => {
  const [settings, setSettings] = useState<TextbookToolSettings | null>(null);
  const [profiles, setProfiles] = useState<LLMProfile[]>([]);
  const [presets, setPresets] = useState<ExtractionPreset[]>([]);
  const [editingPreset, setEditingPreset] = useState<ExtractionPreset | null>(null);
  const [mineruStatus, setMineruStatus] = useState<string>("");
  const [msg, setMsg] = useState("");

  const load = async () => {
    const [cfg, profs, prs] = await Promise.all([
      api.getTextbookSettings(),
      api.listLLMProfiles(),
      api.listPresets(),
    ]);
    setSettings(cfg);
    setProfiles(profs);
    setPresets(prs);
    if (!editingPreset && prs.length > 0) {
      setEditingPreset(prs[0]);
    }
  };

  useEffect(() => {
    load();
  }, []);

  const handleSaveSettings = async () => {
    if (!settings) return;
    await api.updateTextbookSettings(settings);
    setMsg("Textbook tool settings saved.");
    onUpdated?.();
  };

  const handleCheckMineru = async () => {
    setMineruStatus("Checking...");
    const res = await api.checkMineruHealth();
    setMineruStatus(
      res.online ? `Online at ${res.base_url}` : `Offline (${res.base_url}): ${res.error}`
    );
  };

  const handleSavePreset = async () => {
    if (!editingPreset) return;
    await api.savePreset(editingPreset);
    setMsg(`Preset '${editingPreset.id}' saved.`);
    await load();
    onUpdated?.();
  };

  if (!settings) return <div className="panel">Loading tool settings...</div>;

  return (
    <div className="panel" style={{ borderColor: "#0969da" }}>
      <div className="row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
        <h2 style={{ margin: 0 }}>Textbook Tool Settings (OCR · Role Models · English Presets)</h2>
        {onClose && <button onClick={onClose}>Close Settings</button>}
      </div>
      {msg && <div style={{ marginBottom: 8, color: "#116329" }}>{msg}</div>}

      <div className="grid-2">
        <div>
          <h3>1. OCR Engine Configuration</h3>
          <label className="field">
            Active OCR Provider
            <select
              value={settings.ocr_provider}
              onChange={(e) =>
                setSettings({
                  ...settings,
                  ocr_provider: e.target.value as TextbookToolSettings["ocr_provider"],
                })
              }
            >
              <option value="mineru_local">Local MinerU Service (recommended for local GPU)</option>
              <option value="vlm_api">Vision LLM API OCR (renders PDF pages to PNG)</option>
              <option value="manual_import">Manual Import Only (existing .md / middle_json.json)</option>
            </select>
          </label>

          {settings.ocr_provider === "mineru_local" && (
            <>
              <label className="field">
                MinerU Executable Path
                <input
                  type="text"
                  value={settings.mineru_exe}
                  onChange={(e) => setSettings({ ...settings, mineru_exe: e.target.value })}
                />
              </label>
              <div className="row">
                <label className="field" style={{ flex: 1 }}>
                  Host
                  <input
                    type="text"
                    value={settings.mineru_host}
                    onChange={(e) => setSettings({ ...settings, mineru_host: e.target.value })}
                  />
                </label>
                <label className="field" style={{ width: 100 }}>
                  Port
                  <input
                    type="number"
                    value={settings.mineru_port}
                    onChange={(e) => setSettings({ ...settings, mineru_port: Number(e.target.value) })}
                  />
                </label>
                <label className="field" style={{ width: 120 }}>
                  Tier
                  <select
                    value={settings.mineru_tier}
                    onChange={(e) => setSettings({ ...settings, mineru_tier: e.target.value })}
                  >
                    <option value="flash">flash</option>
                    <option value="basic">basic</option>
                    <option value="standard">standard</option>
                    <option value="advanced">advanced</option>
                  </select>
                </label>
              </div>
              <div className="row" style={{ marginBottom: 8 }}>
                <button type="button" onClick={handleCheckMineru}>
                  Check MinerU Health
                </button>
                <span className="muted">{mineruStatus}</span>
              </div>
            </>
          )}

          {settings.ocr_provider === "vlm_api" && (
            <div className="row">
              <label className="field" style={{ flex: 1 }}>
                Vision LLM Profile
                <select
                  value={settings.vlm_profile_id}
                  onChange={(e) => setSettings({ ...settings, vlm_profile_id: e.target.value })}
                >
                  <option value="">-- Select Vision Profile --</option>
                  {profiles.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name} ({p.model}) {p.supports_vision ? "[Vision]" : ""}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field" style={{ width: 100 }}>
                Render DPI
                <input
                  type="number"
                  min={100}
                  max={300}
                  value={settings.vlm_dpi}
                  onChange={(e) => setSettings({ ...settings, vlm_dpi: Number(e.target.value) })}
                />
              </label>
            </div>
          )}
        </div>

        <div>
          <h3>2. LLM Role Routing (from Global API Pool)</h3>
          <label className="field">
            Syllabus &amp; TOC Extraction Model
            <select
              value={settings.toc_profile_id}
              onChange={(e) => setSettings({ ...settings, toc_profile_id: e.target.value })}
            >
              <option value="">-- Select Profile --</option>
              {profiles.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name} ({p.model})
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            Chapter Sub-agent Refinement Model
            <select
              value={settings.chapter_profile_id}
              onChange={(e) => setSettings({ ...settings, chapter_profile_id: e.target.value })}
            >
              <option value="">-- Select Profile --</option>
              {profiles.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name} ({p.model})
                </option>
              ))}
            </select>
          </label>
          <div className="row">
            <label className="field" style={{ flex: 1 }}>
              Syllabus Mapping Model
              <select
                value={settings.mapping_profile_id}
                onChange={(e) => setSettings({ ...settings, mapping_profile_id: e.target.value })}
              >
                <option value="">-- Select Profile --</option>
                {profiles.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name} ({p.model})
                  </option>
                ))}
              </select>
            </label>
            <label className="field" style={{ width: 140 }}>
              Chapter Concurrency
              <input
                type="number"
                min={1}
                max={12}
                value={settings.chapter_concurrency}
                onChange={(e) =>
                  setSettings({ ...settings, chapter_concurrency: Number(e.target.value) })
                }
              />
            </label>
          </div>
        </div>
      </div>

      <button type="button" className="primary" onClick={handleSaveSettings}>
        Save OCR &amp; Model Routing Settings
      </button>

      <hr style={{ margin: "16px 0", border: "none", borderTop: "1px solid #d0d7de" }} />

      <h3>3. Editable English Extraction Presets (Prompt Profiles)</h3>
      <div className="row" style={{ marginBottom: 8 }}>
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
          + New Preset
        </button>
      </div>

      {editingPreset && (
        <div>
          <div className="grid-2">
            <label className="field">
              Preset ID
              <input
                type="text"
                value={editingPreset.id}
                onChange={(e) => setEditingPreset({ ...editingPreset, id: e.target.value })}
              />
            </label>
            <label className="field">
              Display Name
              <input
                type="text"
                value={editingPreset.name}
                onChange={(e) => setEditingPreset({ ...editingPreset, name: e.target.value })}
              />
            </label>
          </div>
          <div className="row" style={{ marginBottom: 8 }}>
            <label>
              <input
                type="checkbox"
                checked={editingPreset.require_glossary}
                onChange={(e) =>
                  setEditingPreset({ ...editingPreset, require_glossary: e.target.checked })
                }
              />{" "}
              Require Centralized Glossary
            </label>
            <label>
              <input
                type="checkbox"
                checked={editingPreset.require_derivation}
                onChange={(e) =>
                  setEditingPreset({ ...editingPreset, require_derivation: e.target.checked })
                }
              />{" "}
              Require Derivations / Proofs
            </label>
            <label>
              <input
                type="checkbox"
                checked={editingPreset.require_formula_examples}
                onChange={(e) =>
                  setEditingPreset({ ...editingPreset, require_formula_examples: e.target.checked })
                }
              />{" "}
              Require Worked Example per Formula
            </label>
          </div>
          <label className="field">
            System Prompt (English)
            <textarea
              rows={4}
              value={editingPreset.system_prompt}
              onChange={(e) => setEditingPreset({ ...editingPreset, system_prompt: e.target.value })}
            />
          </label>
          <label className="field">
            Extra Instructions
            <textarea
              rows={3}
              value={editingPreset.extra_instructions}
              onChange={(e) =>
                setEditingPreset({ ...editingPreset, extra_instructions: e.target.value })
              }
            />
          </label>
          <button type="button" className="primary" onClick={handleSavePreset}>
            Save Preset
          </button>
        </div>
      )}
    </div>
  );
};
