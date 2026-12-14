import React, { useEffect, useState } from "react";
import { api, LLMProfile, StorageSettings } from "../api";

export const GlobalSettingsPage: React.FC = () => {
  const [storage, setStorage] = useState<StorageSettings>({
    data_root: "",
    obsidian_vault_path: "",
    obsidian_vault_exists: false,
  });
  const [profiles, setProfiles] = useState<LLMProfile[]>([]);
  const [statusMsg, setStatusMsg] = useState("");
  const [testResults, setTestResults] = useState<Record<string, string>>({});

  // New LLM profile form
  const [name, setName] = useState("");
  const [baseUrl, setBaseUrl] = useState("https://api.deepseek.com/v1");
  const [apiKey, setApiKey] = useState("");
  const [model, setModel] = useState("deepseek-chat");
  const [maxConc, setMaxConc] = useState(4);
  const [supportsVision, setSupportsVision] = useState(false);

  const loadAll = async () => {
    try {
      const [st, profs] = await Promise.all([api.getStorage(), api.listLLMProfiles()]);
      setStorage(st);
      setProfiles(profs);
    } catch (e: any) {
      setStatusMsg(`Load error: ${e.message}`);
    }
  };

  useEffect(() => {
    loadAll();
  }, []);

  const handleSaveStorage = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      const updated = await api.updateStorage({
        data_root: storage.data_root,
        obsidian_vault_path: storage.obsidian_vault_path,
      });
      setStorage(updated);
      setStatusMsg("Global storage & Obsidian Vault settings saved.");
    } catch (e: any) {
      setStatusMsg(`Save failed: ${e.message}`);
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
      setStatusMsg("Added LLM API profile.");
      await loadAll();
    } catch (e: any) {
      setStatusMsg(`Add failed: ${e.message}`);
    }
  };

  const handleDeleteProfile = async (id: string) => {
    await api.deleteLLMProfile(id);
    await loadAll();
  };

  const handleTestProfile = async (id: string) => {
    setTestResults((prev) => ({ ...prev, [id]: "Testing..." }));
    const res = await api.testLLMProfile(id);
    setTestResults((prev) => ({
      ...prev,
      [id]: res.ok ? `OK (${res.latency_ms} ms): ${res.reply}` : `FAIL: ${res.error}`,
    }));
  };

  return (
    <div>
      {statusMsg && (
        <div className="panel">
          <strong>Status:</strong> {statusMsg}
        </div>
      )}

      <div className="panel">
        <h2>1. Mother Data Workspace & Obsidian Vault</h2>
        <p className="muted">
          Heron isolates each module&apos;s raw/intermediate files under the mother data root, and publishes
          only clean <code>output/</code> Markdown artifacts into your single Obsidian Vault.
        </p>
        <form onSubmit={handleSaveStorage}>
          <label className="field">
            Heron Mother Data Directory (workspaces/ &amp; heron.db)
            <input
              type="text"
              value={storage.data_root}
              onChange={(e) => setStorage({ ...storage, data_root: e.target.value })}
            />
          </label>
          <label className="field">
            Obsidian Vault Root Path (leave empty to keep outputs local only)
            <input
              type="text"
              placeholder="e.g. D:\Obsidian\StudyVault"
              value={storage.obsidian_vault_path}
              onChange={(e) => setStorage({ ...storage, obsidian_vault_path: e.target.value })}
            />
          </label>
          <div className="row">
            <button type="submit" className="primary">
              Save &amp; Initialize Directories
            </button>
            <span className="muted">
              Vault status: {storage.obsidian_vault_path ? (storage.obsidian_vault_exists ? "Ready" : "Will be created on save") : "Not configured"}
            </span>
          </div>
        </form>
      </div>

      <div className="panel">
        <h2>2. Global LLM API Profile Pool (OpenAI-Compatible)</h2>
        <p className="muted">
          Register your LLM endpoints once here. Individual tools (Textbook Deconstruction, future Video Notes /
          Past Papers) bind specific roles to profiles from this shared pool.
        </p>

        <form onSubmit={handleCreateProfile} style={{ marginBottom: 14 }}>
          <div className="grid-2">
            <label className="field">
              Profile Name
              <input
                type="text"
                placeholder="e.g. DeepSeek-V3 / Gemini-2.5-Pro"
                value={name}
                onChange={(e) => setName(e.target.value)}
                required
              />
            </label>
            <label className="field">
              Model ID
              <input
                type="text"
                placeholder="e.g. deepseek-chat / gemini-2.5-pro"
                value={model}
                onChange={(e) => setModel(e.target.value)}
                required
              />
            </label>
            <label className="field">
              Base URL
              <input
                type="text"
                value={baseUrl}
                onChange={(e) => setBaseUrl(e.target.value)}
                required
              />
            </label>
            <label className="field">
              API Key
              <input
                type="password"
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
                required
              />
            </label>
          </div>
          <div className="row">
            <label className="field" style={{ width: 140 }}>
              Max Concurrency
              <input
                type="number"
                min={1}
                max={32}
                value={maxConc}
                onChange={(e) => setMaxConc(Number(e.target.value))}
              />
            </label>
            <label style={{ display: "flex", alignItems: "center", gap: 6, marginTop: 10 }}>
              <input
                type="checkbox"
                checked={supportsVision}
                onChange={(e) => setSupportsVision(e.target.checked)}
              />
              Supports Vision (usable for VLM OCR)
            </label>
            <button type="submit" className="primary" style={{ marginTop: 10 }}>
              Add LLM Profile
            </button>
          </div>
        </form>

        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Model</th>
              <th>Base URL</th>
              <th>Key</th>
              <th>Vision</th>
              <th>Concurrency</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            {profiles.length === 0 ? (
              <tr>
                <td colSpan={7} className="muted">
                  No LLM profiles configured yet.
                </td>
              </tr>
            ) : (
              profiles.map((p) => (
                <tr key={p.id}>
                  <td>
                    <strong>{p.name}</strong>
                    <div className="muted">{p.id}</div>
                  </td>
                  <td>{p.model}</td>
                  <td>{p.base_url}</td>
                  <td>{p.api_key_masked}</td>
                  <td>{p.supports_vision ? "Yes" : "No"}</td>
                  <td>{p.max_concurrency}</td>
                  <td>
                    <div className="row">
                      <button type="button" onClick={() => handleTestProfile(p.id)}>
                        Test
                      </button>
                      <button
                        type="button"
                        className="danger"
                        onClick={() => handleDeleteProfile(p.id)}
                      >
                        Delete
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
    </div>
  );
};
