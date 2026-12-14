import React, { useEffect, useState } from "react";
import { api, ExtractionPreset, JobRecord } from "../../api";
import { TextbookSettingsPanel } from "./TextbookSettingsPanel";

export const TextbookToolPage: React.FC = () => {
  const [showSettings, setShowSettings] = useState(false);
  const [workspaces, setWorkspaces] = useState<any[]>([]);
  const [activeId, setActiveId] = useState<string>("");
  const [detail, setDetail] = useState<any | null>(null);
  const [presets, setPresets] = useState<ExtractionPreset[]>([]);
  const [jobs, setJobs] = useState<JobRecord[]>([]);
  const [msg, setMsg] = useState("");

  // Create workspace form
  const [newTitle, setNewTitle] = useState("");
  const [newSubject, setNewSubject] = useState("AL-Mathematics");

  // Ingestion inputs
  const [sylLocalPath, setSylLocalPath] = useState("");
  const [bookLocalPath, setBookLocalPath] = useState("");
  const [pageOffset, setPageOffset] = useState(0);

  // Editable TOC draft
  const [tocDraft, setTocDraft] = useState<any[]>([]);

  // Chapter Workbench state
  const [selectedChapters, setSelectedChapters] = useState<Record<string, boolean>>({});
  const [selectedPreset, setSelectedPreset] = useState("pure_math_derivation");
  const [customFeedback, setCustomFeedback] = useState("");
  const [previewTitle, setPreviewTitle] = useState("");
  const [previewMd, setPreviewMd] = useState("");
  const [previewObsUri, setPreviewObsUri] = useState("");

  const loadList = async () => {
    const [wsList, prs] = await Promise.all([api.listWorkspaces(), api.listPresets()]);
    setWorkspaces(wsList);
    setPresets(prs);
    if (!activeId && wsList.length > 0) {
      setActiveId(wsList[0].id);
    }
  };

  const loadDetail = async (id: string) => {
    if (!id) return;
    const [d, jb] = await Promise.all([api.getWorkspace(id), api.listJobs(id)]);
    setDetail(d);
    setJobs(jb);
    setTocDraft(d.toc || []);
    setPageOffset(d.state?.page_offset || 0);
  };

  useEffect(() => {
    loadList();
  }, []);

  useEffect(() => {
    if (activeId) loadDetail(activeId);
  }, [activeId]);

  // Poll active jobs while any job is running/queued
  useEffect(() => {
    const hasActive = jobs.some((j) => j.status === "running" || j.status === "queued");
    if (!hasActive || !activeId) return;
    const timer = setInterval(() => {
      loadDetail(activeId);
    }, 2500);
    return () => clearInterval(timer);
  }, [jobs, activeId]);

  const handleCreateWorkspace = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newTitle.trim() || !newSubject.trim()) return;
    try {
      const ws = await api.createWorkspace({ title: newTitle, subject: newSubject });
      setNewTitle("");
      await loadList();
      setActiveId(ws.id);
      setMsg(`Created workspace '${ws.title}'.`);
    } catch (e: any) {
      setMsg(`Error: ${e.message}`);
    }
  };

  const handleUploadSyllabus = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file || !activeId) return;
    try {
      await api.uploadSyllabus(activeId, file);
      setMsg("Syllabus ingestion job started.");
      await loadDetail(activeId);
    } catch (err: any) {
      setMsg(`Error: ${err.message}`);
    }
  };

  const handleImportSyllabus = async () => {
    if (!sylLocalPath.trim() || !activeId) return;
    try {
      await api.importLocalSyllabus(activeId, sylLocalPath);
      setMsg("Local syllabus import job started.");
      await loadDetail(activeId);
    } catch (err: any) {
      setMsg(`Error: ${err.message}`);
    }
  };

  const handleUploadBook = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file || !activeId) return;
    try {
      await api.uploadBook(activeId, file, pageOffset);
      setMsg("Textbook digitization job started.");
      await loadDetail(activeId);
    } catch (err: any) {
      setMsg(`Error: ${err.message}`);
    }
  };

  const handleImportBook = async () => {
    if (!bookLocalPath.trim() || !activeId) return;
    try {
      await api.importLocalBook(activeId, bookLocalPath, pageOffset);
      setMsg("Local textbook import job started.");
      await loadDetail(activeId);
    } catch (err: any) {
      setMsg(`Error: ${err.message}`);
    }
  };

  const handleSliceToc = async () => {
    if (!activeId) return;
    try {
      await api.sliceToc(activeId, tocDraft, true);
      setMsg("Chapters sliced & Stage-1 coarse Syllabus Mapping triggered.");
      await loadDetail(activeId);
    } catch (err: any) {
      setMsg(`Error: ${err.message}`);
    }
  };

  const handleRefineSelected = async () => {
    const chosen = Object.keys(selectedChapters).filter((k) => selectedChapters[k]);
    if (!activeId || chosen.length === 0) {
      setMsg("Select at least one chapter first.");
      return;
    }
    try {
      await api.refineChapters(activeId, {
        chapter_nos: chosen,
        preset_id: selectedPreset,
        custom_feedback: customFeedback,
        auto_update_mapping: true,
      });
      setMsg(`Started sub-agent refinement for chapter(s): ${chosen.join(", ")}.`);
      await loadDetail(activeId);
    } catch (err: any) {
      setMsg(`Error: ${err.message}`);
    }
  };

  const handlePreviewChapter = async (chNo: string) => {
    if (!activeId) return;
    const res = await api.getChapterMarkdown(activeId, chNo);
    setPreviewTitle(`Chapter ${chNo} Refinement (English)`);
    setPreviewMd(res.exists ? res.markdown : "(Not refined yet)");
    setPreviewObsUri(res.obsidian_uri || "");
  };

  const handlePublish = async () => {
    if (!activeId) return;
    const res = await api.publishToObsidian(activeId);
    setMsg(
      res.publish?.published
        ? `Published ${res.publish.synced_count} file(s) to Obsidian Vault.`
        : `Publish skipped: ${res.publish?.reason || "unknown"}`
    );
    await loadDetail(activeId);
  };

  return (
    <div>
      {/* Top Toolbar */}
      <div className="panel">
        <div className="row" style={{ justifyContent: "space-between" }}>
          <div className="row">
            <strong>Book Workspace:</strong>
            <select value={activeId} onChange={(e) => setActiveId(e.target.value)}>
              <option value="">-- Select Workspace --</option>
              {workspaces.map((w) => (
                <option key={w.id} value={w.id}>
                  [{w.subject}] {w.title} ({w.slug})
                </option>
              ))}
            </select>
            <form onSubmit={handleCreateWorkspace} className="row">
              <input
                type="text"
                placeholder="Subject (e.g. AL-Mathematics)"
                value={newSubject}
                onChange={(e) => setNewSubject(e.target.value)}
                style={{ width: 160 }}
              />
              <input
                type="text"
                placeholder="New Book Title (e.g. Pure Math Year 2)"
                value={newTitle}
                onChange={(e) => setNewTitle(e.target.value)}
                style={{ width: 220 }}
              />
              <button type="submit" className="primary">
                + Create
              </button>
            </form>
          </div>
          <button type="button" onClick={() => setShowSettings((s) => !s)}>
            {showSettings ? "Hide Tool Settings" : "Tool Settings (OCR / Models / Presets)"}
          </button>
        </div>
        {msg && <div style={{ marginTop: 8, color: "#0969da" }}>{msg}</div>}
      </div>

      {showSettings && (
        <TextbookSettingsPanel
          onClose={() => setShowSettings(false)}
          onUpdated={() => loadList()}
        />
      )}

      {!detail ? (
        <div className="panel muted">Select or create a Textbook Workspace to begin.</div>
      ) : (
        <>
          {/* Stage 1: Digitization */}
          <div className="grid-2">
            <div className="panel">
              <h3>Step A · Syllabus Digitization</h3>
              <div className="muted" style={{ marginBottom: 8 }}>
                Status: <span className={`badge ${detail.state?.syllabus?.status}`}>{detail.state?.syllabus?.status}</span> ·
                Extracted Points: <strong>{detail.syllabus?.points?.length || 0}</strong>
              </div>
              <label className="field">
                Upload Syllabus PDF or Markdown
                <input type="file" accept=".pdf,.md,.txt,.json" onChange={handleUploadSyllabus} />
              </label>
              <div className="row">
                <input
                  type="text"
                  placeholder="Or paste local path (.pdf / .md / middle_json.json)"
                  value={sylLocalPath}
                  onChange={(e) => setSylLocalPath(e.target.value)}
                  style={{ flex: 1 }}
                />
                <button type="button" onClick={handleImportSyllabus}>
                  Import Local
                </button>
              </div>
              {detail.syllabus?.points?.length > 0 && (
                <div className="mono-box" style={{ marginTop: 8, maxHeight: 160 }}>
                  {detail.syllabus.points
                    .map((p: any) => `[${p.code}] ${p.title}`)
                    .join("\n")}
                </div>
              )}
            </div>

            <div className="panel">
              <h3>Step B · Full Textbook Digitization</h3>
              <div className="muted" style={{ marginBottom: 8 }}>
                Status: <span className={`badge ${detail.state?.book?.status}`}>{detail.state?.book?.status}</span> ·
                Pages: <strong>{detail.state?.book?.page_count || 0}</strong> · Chapters:{" "}
                <strong>{tocDraft.length}</strong>
              </div>
              <div className="row" style={{ marginBottom: 8 }}>
                <label className="field" style={{ width: 150, marginBottom: 0 }}>
                  Page Offset (pdf - printed)
                  <input
                    type="number"
                    value={pageOffset}
                    onChange={(e) => setPageOffset(Number(e.target.value))}
                  />
                </label>
                <label className="field" style={{ flex: 1, marginBottom: 0 }}>
                  Upload Textbook PDF / MD / middle_json
                  <input type="file" accept=".pdf,.md,.json" onChange={handleUploadBook} />
                </label>
              </div>
              <div className="row">
                <input
                  type="text"
                  placeholder="Or import existing path (e.g. D:\StudyLab\...\middle_json.json)"
                  value={bookLocalPath}
                  onChange={(e) => setBookLocalPath(e.target.value)}
                  style={{ flex: 1 }}
                />
                <button type="button" onClick={handleImportBook}>
                  Import Local
                </button>
              </div>
            </div>
          </div>

          {/* TOC Verification & Slicing */}
          <div className="panel">
            <div className="row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
              <h3 style={{ margin: 0 }}>Step B2 · Confirm TOC &amp; Slice Chapters (One-time Setup)</h3>
              <div className="row">
                <button
                  type="button"
                  onClick={() =>
                    setTocDraft([
                      ...tocDraft,
                      {
                        chapter_no: String(tocDraft.length + 1),
                        title: `Chapter ${tocDraft.length + 1}`,
                        start_page: 1,
                        end_page: 20,
                        sections: [],
                      },
                    ])
                  }
                >
                  + Add Chapter Row
                </button>
                <button type="button" className="primary" onClick={handleSliceToc}>
                  Confirm TOC, Slice Chapters &amp; Build Coarse Map
                </button>
              </div>
            </div>
            <table>
              <thead>
                <tr>
                  <th style={{ width: 70 }}>Ch #</th>
                  <th>Chapter Title</th>
                  <th style={{ width: 90 }}>Start Pg</th>
                  <th style={{ width: 90 }}>End Pg</th>
                  <th style={{ width: 80 }}>Action</th>
                </tr>
              </thead>
              <tbody>
                {tocDraft.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="muted">
                      Digitize or import a textbook first, or add chapter rows manually.
                    </td>
                  </tr>
                ) : (
                  tocDraft.map((ch, idx) => (
                    <tr key={idx}>
                      <td>
                        <input
                          type="text"
                          style={{ width: 55 }}
                          value={ch.chapter_no}
                          onChange={(e) => {
                            const copy = [...tocDraft];
                            copy[idx] = { ...ch, chapter_no: e.target.value };
                            setTocDraft(copy);
                          }}
                        />
                      </td>
                      <td>
                        <input
                          type="text"
                          style={{ width: "100%" }}
                          value={ch.title}
                          onChange={(e) => {
                            const copy = [...tocDraft];
                            copy[idx] = { ...ch, title: e.target.value };
                            setTocDraft(copy);
                          }}
                        />
                      </td>
                      <td>
                        <input
                          type="number"
                          style={{ width: 75 }}
                          value={ch.start_page}
                          onChange={(e) => {
                            const copy = [...tocDraft];
                            copy[idx] = { ...ch, start_page: Number(e.target.value) };
                            setTocDraft(copy);
                          }}
                        />
                      </td>
                      <td>
                        <input
                          type="number"
                          style={{ width: 75 }}
                          value={ch.end_page}
                          onChange={(e) => {
                            const copy = [...tocDraft];
                            copy[idx] = { ...ch, end_page: Number(e.target.value) };
                            setTocDraft(copy);
                          }}
                        />
                      </td>
                      <td>
                        <button
                          type="button"
                          className="danger"
                          onClick={() => setTocDraft(tocDraft.filter((_, i) => i !== idx))}
                        >
                          Remove
                        </button>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>

          {/* Stage 2: On-Demand Chapter Workbench */}
          <div className="panel">
            <h3>Step C · On-Demand Chapter Refinement Workbench (English Sub-agent Harness)</h3>
            <p className="muted">
              Process only the chapters you are studying right now. Adjust the preset or add real-time learning
              feedback anytime and re-run a chapter without touching OCR data.
            </p>
            <div className="row" style={{ marginBottom: 10 }}>
              <label className="field" style={{ width: 320, marginBottom: 0 }}>
                Extraction Preset (English)
                <select value={selectedPreset} onChange={(e) => setSelectedPreset(e.target.value)}>
                  {presets.map((pr) => (
                    <option key={pr.id} value={pr.id}>
                      {pr.name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field" style={{ flex: 1, marginBottom: 0 }}>
                Real-time Learning Feedback / Structural Override (optional)
                <input
                  type="text"
                  placeholder="e.g. Expand every integration-by-parts derivation step and include 2 worked examples for each identity"
                  value={customFeedback}
                  onChange={(e) => setCustomFeedback(e.target.value)}
                />
              </label>
              <button
                type="button"
                className="primary"
                style={{ marginTop: 14 }}
                onClick={handleRefineSelected}
              >
                Refine Selected Chapter(s)
              </button>
            </div>

            <table>
              <thead>
                <tr>
                  <th style={{ width: 40 }}>Pick</th>
                  <th style={{ width: 60 }}>Ch</th>
                  <th>Title</th>
                  <th style={{ width: 100 }}>Pages</th>
                  <th style={{ width: 90 }}>Status</th>
                  <th style={{ width: 70 }}>Ver / KPs</th>
                  <th style={{ width: 160 }}>Preset Used</th>
                  <th style={{ width: 110 }}>Preview</th>
                </tr>
              </thead>
              <tbody>
                {(detail.toc || []).map((ch: any) => {
                  const cno = String(ch.chapter_no);
                  const st = detail.state?.chapters?.[cno] || { status: "pending" };
                  return (
                    <tr key={cno}>
                      <td>
                        <input
                          type="checkbox"
                          checked={!!selectedChapters[cno]}
                          onChange={(e) =>
                            setSelectedChapters({ ...selectedChapters, [cno]: e.target.checked })
                          }
                        />
                      </td>
                      <td>{cno}</td>
                      <td>{ch.title}</td>
                      <td>
                        {ch.start_page}–{ch.end_page}
                      </td>
                      <td>
                        <span className={`badge ${st.status}`}>{st.status}</span>
                      </td>
                      <td>
                        v{st.version || 0} / {st.kp_count || 0}
                      </td>
                      <td className="muted">{st.preset_id || "-"}</td>
                      <td>
                        <button type="button" onClick={() => handlePreviewChapter(cno)}>
                          View MD
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>

            {previewMd && (
              <div style={{ marginTop: 12 }}>
                <div className="row" style={{ justifyContent: "space-between", marginBottom: 6 }}>
                  <strong>{previewTitle}</strong>
                  {previewObsUri && (
                    <a href={previewObsUri} target="_blank" rel="noreferrer">
                      Open in Obsidian
                    </a>
                  )}
                </div>
                <div className="mono-box">{previewMd}</div>
              </div>
            )}
          </div>

          {/* Step D: Progressive Syllabus Mapping Outline */}
          <div className="panel">
            <div className="row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
              <h3 style={{ margin: 0 }}>
                Step D · Progressive Syllabus–Textbook Mapping Outline (Obsidian Hub MOC)
              </h3>
              <div className="row">
                <button
                  type="button"
                  onClick={async () => {
                    await api.rebuildMapping(activeId);
                    setMsg("Triggered full mapping outline rebuild.");
                    await loadDetail(activeId);
                  }}
                >
                  Rebuild Mapping
                </button>
                <button type="button" className="primary" onClick={handlePublish}>
                  Sync output/ to Obsidian Vault
                </button>
                {detail.obsidian_map_uri && (
                  <a href={detail.obsidian_map_uri} target="_blank" rel="noreferrer">
                    Open Map in Obsidian
                  </a>
                )}
              </div>
            </div>
            <div className="muted" style={{ marginBottom: 8 }}>
              Covered: <strong>{detail.state?.mapping?.covered_points || 0}</strong> · Not in Textbook:{" "}
              <strong>{detail.state?.mapping?.uncovered_points || 0}</strong> · Beyond Syllabus KPs:{" "}
              <strong>{detail.state?.mapping?.beyond_syllabus_kps || 0}</strong>
            </div>
            <div className="mono-box">
              {detail.outline_md || "(Mapping outline will appear after TOC slicing & syllabus parsing.)"}
            </div>
          </div>

          {/* Background Jobs & Live Logs */}
          <div className="panel">
            <div className="row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
              <h3 style={{ margin: 0 }}>Background Jobs &amp; Logs</h3>
              <button type="button" onClick={() => loadDetail(activeId)}>
                Refresh
              </button>
            </div>
            {jobs.length === 0 ? (
              <div className="muted">No jobs executed for this workspace yet.</div>
            ) : (
              jobs.slice(0, 5).map((j) => (
                <div key={j.id} style={{ marginBottom: 10 }}>
                  <div className="row">
                    <span className={`badge ${j.status}`}>{j.status}</span>
                    <strong>{j.title}</strong>
                    <span className="muted">{j.message}</span>
                  </div>
                  <div className="mono-box" style={{ maxHeight: 120, marginTop: 4 }}>
                    {j.logs.join("\n")}
                  </div>
                </div>
              ))
            )}
          </div>
        </>
      )}
    </div>
  );
};
