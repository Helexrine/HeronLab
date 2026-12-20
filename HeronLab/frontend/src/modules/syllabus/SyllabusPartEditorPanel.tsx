import React, { useState } from "react";
import type {
  SyllabusPageRange,
  SyllabusPart,
  SyllabusRouteRules,
  SyllabusSection,
} from "../../api";
import { CustomSelect } from "../../components/CustomSelect";
import { useI18n } from "../../i18n";
import { CollapseHeading, roleLabelKey } from "./SyllabusShared";

export interface SyllabusMetaDraft {
  exam_board: string;
  spec_code: string;
  spec_version: string;
  route_rules: SyllabusRouteRules;
}

export interface SyllabusPartEditorPanelProps {
  hasRawMd: boolean;
  metaDraft: SyllabusMetaDraft;
  partsDraft: SyllabusPart[];
  partsDirty: boolean;
  analyzing: boolean;
  saving: boolean;
  analysisWarnings: string[];
  excludedSections: Array<Record<string, unknown> | string>;
  tocDraft: SyllabusSection[];
  useLlmAnalyze: boolean;
  llmProfileId: string;
  onChangeUseLlm: (use: boolean) => void;
  onChangeMeta: (meta: SyllabusMetaDraft) => void;
  onChangeParts: (parts: SyllabusPart[]) => void;
  onAnalyzeParts: () => void;
  onSaveParts: () => void;
  onPreviewPage: (pdfPage: number) => void;
  onChangeToc: (toc: SyllabusSection[]) => void;
  onSliceLegacy: () => void;
}

export const SyllabusPartEditorPanel: React.FC<SyllabusPartEditorPanelProps> = ({
  hasRawMd,
  metaDraft,
  partsDraft,
  partsDirty,
  analyzing,
  saving,
  analysisWarnings,
  excludedSections,
  tocDraft,
  useLlmAnalyze,
  llmProfileId,
  onChangeUseLlm,
  onChangeMeta,
  onChangeParts,
  onAnalyzeParts,
  onSaveParts,
  onPreviewPage,
  onChangeToc,
  onSliceLegacy,
}) => {
  const { t } = useI18n();
  const [collapsed, setCollapsed] = useState(false);
  const [showLegacyToc, setShowLegacyToc] = useState(false);
  const [prereqPickerId, setPrereqPickerId] = useState<string>("");

  const isLegacyView = showLegacyToc || (partsDraft.length === 0 && tocDraft.length > 0 && showLegacyToc);

  const updatePart = (idx: number, patch: Partial<SyllabusPart>) => {
    onChangeParts(partsDraft.map((p, i) => (i === idx ? { ...p, ...patch } : p)));
  };

  const updateRange = (partIdx: number, rangeIdx: number, patch: Partial<SyllabusPageRange>) => {
    const part = partsDraft[partIdx];
    const nextRanges = (part.page_ranges || []).map((r, ri) =>
      ri === rangeIdx ? { ...r, ...patch } : r
    );
    updatePart(partIdx, { page_ranges: nextRanges });
  };

  const addRange = (partIdx: number) => {
    const part = partsDraft[partIdx];
    const existing = part.page_ranges || [];
    const lastEnd = existing.length > 0 ? existing[existing.length - 1].end_pdf_page : 0;
    updatePart(partIdx, {
      page_ranges: [
        ...existing,
        { start_pdf_page: lastEnd + 1, end_pdf_page: lastEnd + 10, role: "content" },
      ],
    });
  };

  const removeRange = (partIdx: number, rangeIdx: number) => {
    const part = partsDraft[partIdx];
    updatePart(partIdx, {
      page_ranges: (part.page_ranges || []).filter((_, ri) => ri !== rangeIdx),
    });
  };

  const addPart = () => {
    const n = partsDraft.length + 1;
    const tempId = `tmp-${Date.now()}-${n}`;
    onChangeParts([
      ...partsDraft,
      {
        id: tempId,
        part_code: `P${n}`,
        title: `Part ${n}`,
        paper_codes: [],
        requirement: "compulsory",
        option_group: "",
        requires_part_ids: [],
        page_ranges: [{ start_pdf_page: 1, end_pdf_page: 10, role: "content" }],
        sort_order: partsDraft.length,
      },
    ]);
  };

  const togglePrereq = (partIdx: number, reqId: string) => {
    const part = partsDraft[partIdx];
    const cur = part.requires_part_ids || [];
    const next = cur.includes(reqId) ? cur.filter((x) => x !== reqId) : [...cur, reqId];
    updatePart(partIdx, { requires_part_ids: next });
  };

  const updateToc = (idx: number, patch: Partial<SyllabusSection>) => {
    onChangeToc(tocDraft.map((row, i) => (i === idx ? { ...row, ...patch } : row)));
  };

  const partCodeById = new Map(partsDraft.map((p) => [p.id, p.part_code || p.id]));
  const rules = metaDraft.route_rules || {};

  const maxOptVal =
    rules.max_recommended_optional ?? rules.recommended_optional ?? rules.max_optional ?? "";

  return (
    <div className="panel">
      <div className="panel-header-bar" style={{ marginBottom: collapsed ? 0 : 12 }}>
        <CollapseHeading
          collapsed={collapsed}
          title={isLegacyView ? t("syllabus.step2.title") : t("syllabus.part.stage1Title")}
          onToggle={() => setCollapsed((v) => !v)}
          suffix={
            partsDirty && !isLegacyView ? (
              <span className="badge running">{t("syllabus.part.dirtyHint")}</span>
            ) : undefined
          }
        />

        <div className="action-bar-nowrap">
          {!isLegacyView ? (
            <>
              <label className="syl-inline-check" title={t("syllabus.part.useLlm")}>
                <input
                  type="checkbox"
                  checked={useLlmAnalyze}
                  onChange={(e) => onChangeUseLlm(e.target.checked)}
                />
                <span>{t("syllabus.part.useLlm")}</span>
              </label>
              <button
                type="button"
                disabled={!hasRawMd || analyzing || (useLlmAnalyze && !llmProfileId)}
                onClick={onAnalyzeParts}
              >
                {analyzing ? t("syllabus.part.analyzing") : t("syllabus.part.analyzeBtn")}
              </button>
              <button type="button" onClick={addPart}>
                {t("syllabus.part.addPart")}
              </button>
              <button
                type="button"
                className="primary"
                disabled={saving || partsDraft.length === 0}
                onClick={onSaveParts}
              >
                {t("syllabus.part.saveBtn")}
              </button>
              {partsDraft.length === 0 && (
                <button type="button" onClick={() => setShowLegacyToc(true)}>
                  {t("syllabus.part.legacyToggle")}
                </button>
              )}
            </>
          ) : (
            <>
              <button type="button" onClick={() => setShowLegacyToc(false)}>
                {t("syllabus.part.backToParts")}
              </button>
              <button
                type="button"
                onClick={() =>
                  onChangeToc([
                    ...tocDraft,
                    {
                      section_no: String(tocDraft.length + 1),
                      title: `Section ${tocDraft.length + 1}`,
                      start_page: 1,
                      end_page: 20,
                      is_exam_content: true,
                      reason: "",
                    },
                  ])
                }
              >
                {t("syllabus.step2.addRow")}
              </button>
              <button
                type="button"
                className="primary"
                disabled={!hasRawMd || tocDraft.length === 0}
                onClick={onSliceLegacy}
              >
                {t("syllabus.step2.sliceBtn")}
              </button>
            </>
          )}
        </div>
      </div>

      {!collapsed && !isLegacyView && (
        <>
          {/* Metadata & route rules strip */}
          <div className="syl-meta-strip">
            <label className="field" style={{ marginBottom: 0 }}>
              <span className="field-label">{t("syllabus.part.meta.board")}</span>
              <input
                type="text"
                value={metaDraft.exam_board}
                onChange={(e) => onChangeMeta({ ...metaDraft, exam_board: e.target.value })}
              />
            </label>
            <label className="field" style={{ marginBottom: 0 }}>
              <span className="field-label">{t("syllabus.part.meta.specCode")}</span>
              <input
                type="text"
                value={metaDraft.spec_code}
                onChange={(e) => onChangeMeta({ ...metaDraft, spec_code: e.target.value })}
              />
            </label>
            <label className="field" style={{ marginBottom: 0 }}>
              <span className="field-label">{t("syllabus.part.meta.specVersion")}</span>
              <input
                type="text"
                value={metaDraft.spec_version}
                onChange={(e) => onChangeMeta({ ...metaDraft, spec_version: e.target.value })}
              />
            </label>
            <label className="field" style={{ marginBottom: 0, width: 100 }}>
              <span className="field-label">{t("syllabus.part.meta.minOptional")}</span>
              <input
                type="number"
                min={0}
                value={rules.min_optional ?? 0}
                onChange={(e) =>
                  onChangeMeta({
                    ...metaDraft,
                    route_rules: { ...rules, min_optional: Math.max(0, Number(e.target.value) || 0) },
                  })
                }
              />
            </label>
            <label className="field" style={{ marginBottom: 0, width: 100 }}>
              <span className="field-label">{t("syllabus.part.meta.maxOptional")}</span>
              <input
                type="number"
                min={0}
                value={maxOptVal === null ? "" : String(maxOptVal)}
                onChange={(e) => {
                  const val = e.target.value.trim();
                  onChangeMeta({
                    ...metaDraft,
                    route_rules: {
                      ...rules,
                      max_recommended_optional: val === "" ? null : Math.max(0, Number(val) || 0),
                    },
                  });
                }}
              />
            </label>
            <label className="syl-inline-check syl-meta-checkbox">
              <input
                type="checkbox"
                checked={rules.allow_extra_optional !== false}
                onChange={(e) =>
                  onChangeMeta({
                    ...metaDraft,
                    route_rules: { ...rules, allow_extra_optional: e.target.checked },
                  })
                }
              />
              <span>{t("syllabus.part.meta.allowExtra")}</span>
            </label>
          </div>

          {/* Part draft cards/table in independent scroll container */}
          <div className="syl-table-scroll">
            <table className="syl-part-table">
              <thead>
                <tr>
                  <th style={{ width: 90 }}>{t("syllabus.part.col.code")}</th>
                  <th style={{ minWidth: 150 }}>{t("syllabus.part.col.title")}</th>
                  <th style={{ width: 120 }}>{t("syllabus.part.col.papers")}</th>
                  <th style={{ width: 120 }}>{t("syllabus.part.col.req")}</th>
                  <th style={{ width: 96 }}>{t("syllabus.part.col.group")}</th>
                  <th style={{ width: 130 }}>{t("syllabus.part.col.requires")}</th>
                  <th style={{ minWidth: 290 }}>{t("syllabus.part.col.ranges")}</th>
                  <th style={{ width: 70 }}>{t("common.actions")}</th>
                </tr>
              </thead>
              <tbody>
                {partsDraft.length === 0 ? (
                  <tr>
                    <td colSpan={8} className="muted">
                      {t("syllabus.part.empty")}
                    </td>
                  </tr>
                ) : (
                  partsDraft.map((part, idx) => {
                    const otherParts = partsDraft.filter((p) => p.id !== part.id);
                    const reqLabels = (part.requires_part_ids || [])
                      .map((rid) => partCodeById.get(rid) || rid)
                      .filter(Boolean);
                    const pickerOpen = prereqPickerId === part.id;
                    return (
                      <tr key={part.id || idx}>
                        <td>
                          <input
                            type="text"
                            value={part.part_code}
                            onChange={(e) => updatePart(idx, { part_code: e.target.value })}
                          />
                        </td>
                        <td>
                          <input
                            type="text"
                            value={part.title}
                            onChange={(e) => updatePart(idx, { title: e.target.value })}
                          />
                        </td>
                        <td>
                          <input
                            type="text"
                            placeholder={t("syllabus.part.papersPlaceholder")}
                            value={(part.paper_codes || []).join(", ")}
                            onChange={(e) =>
                              updatePart(idx, {
                                paper_codes: e.target.value
                                  .split(",")
                                  .map((s) => s.trim())
                                  .filter(Boolean),
                              })
                            }
                          />
                        </td>
                        <td>
                          <CustomSelect
                            compact
                            value={part.requirement}
                            options={[
                              { value: "compulsory", label: t("syllabus.part.req.compulsory") },
                              { value: "optional", label: t("syllabus.part.req.optional") },
                              { value: "shared_meta", label: t("syllabus.part.req.shared_meta") },
                            ]}
                            onChange={(val) =>
                              updatePart(idx, {
                                requirement: val as SyllabusPart["requirement"],
                              })
                            }
                          />
                        </td>
                        <td>
                          <input
                            type="text"
                            value={part.option_group || ""}
                            onChange={(e) => updatePart(idx, { option_group: e.target.value })}
                          />
                        </td>
                        <td>
                          <div className="syl-prereq-cell">
                            <button
                              type="button"
                              className="syl-prereq-trigger"
                              onClick={() => setPrereqPickerId(pickerOpen ? "" : part.id)}
                            >
                              {reqLabels.length > 0 ? reqLabels.join(", ") : t("syllabus.part.noPrereq")}
                            </button>
                            {pickerOpen && otherParts.length > 0 && (
                              <div className="syl-prereq-list">
                                {otherParts.map((op) => (
                                  <label key={op.id} className="syl-prereq-option">
                                    <input
                                      type="checkbox"
                                      checked={(part.requires_part_ids || []).includes(op.id)}
                                      onChange={() => togglePrereq(idx, op.id)}
                                    />
                                    <span>{op.part_code || op.id}</span>
                                  </label>
                                ))}
                              </div>
                            )}
                          </div>
                        </td>
                        <td>
                          <div className="syl-ranges-list">
                            {(part.page_ranges || []).map((rng, rIdx) => (
                              <div key={rIdx} className="syl-range-row">
                                <input
                                  type="number"
                                  min={1}
                                  className="syl-range-page-input"
                                  value={rng.start_pdf_page}
                                  onChange={(e) =>
                                    updateRange(idx, rIdx, {
                                      start_pdf_page: Math.max(1, Number(e.target.value) || 1),
                                    })
                                  }
                                />
                                <span className="muted">–</span>
                                <input
                                  type="number"
                                  min={1}
                                  className="syl-range-page-input"
                                  value={rng.end_pdf_page}
                                  onChange={(e) =>
                                    updateRange(idx, rIdx, {
                                      end_pdf_page: Math.max(1, Number(e.target.value) || 1),
                                    })
                                  }
                                />
                                <CustomSelect
                                  compact
                                  className="syl-range-role-select"
                                  value={rng.role}
                                  options={[
                                    { value: "content", label: t(roleLabelKey("content")) },
                                    { value: "glossary", label: t(roleLabelKey("glossary")) },
                                    { value: "reference", label: t(roleLabelKey("reference")) },
                                  ]}
                                  onChange={(val) =>
                                    updateRange(idx, rIdx, {
                                      role: val as SyllabusPageRange["role"],
                                    })
                                  }
                                />
                                <button
                                  type="button"
                                  className="syl-range-btn"
                                  disabled={!hasRawMd}
                                  onClick={() => onPreviewPage(rng.start_pdf_page || 1)}
                                >
                                  {t("syllabus.part.previewBtn")}
                                </button>
                                <button
                                  type="button"
                                  className="syl-range-btn danger"
                                  title={t("common.remove")}
                                  onClick={() => removeRange(idx, rIdx)}
                                >
                                  ×
                                </button>
                              </div>
                            ))}
                            <button
                              type="button"
                              className="syl-range-add-btn"
                              onClick={() => addRange(idx)}
                            >
                              {t("syllabus.part.addRange")}
                            </button>
                          </div>
                        </td>
                        <td>
                          <button
                            type="button"
                            className="danger"
                            onClick={() =>
                              onChangeParts(partsDraft.filter((_, i) => i !== idx))
                            }
                          >
                            {t("common.remove")}
                          </button>
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>

          {analysisWarnings.length > 0 && (
            <div className="syl-validation-banner syl-validation-banner--warning" style={{ marginTop: 10 }}>
              <strong>{t("syllabus.part.warningsTitle")}</strong>
              {analysisWarnings.map((w, i) => (
                <div key={i} className="syl-validation-item">
                  <span>• {w}</span>
                </div>
              ))}
            </div>
          )}

          {excludedSections.length > 0 && (
            <div className="syl-excluded-box">
              <div className="field-label" style={{ marginBottom: 4 }}>
                {t("syllabus.part.excludedTitle")} ({excludedSections.length})
              </div>
              <div className="syl-excluded-scroll">
                {excludedSections.map((sec, i) => {
                  const label =
                    typeof sec === "string"
                      ? sec
                      : `${sec.title || sec.section || "Section"}${
                          sec.start_pdf_page
                            ? ` (P${sec.start_pdf_page}–P${sec.end_pdf_page || sec.start_pdf_page})`
                            : ""
                        }${sec.reason ? ` — ${sec.reason}` : ""}`;
                  return (
                    <div key={i} className="muted" style={{ fontSize: 12 }}>
                      • {label}
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </>
      )}

      {!collapsed && isLegacyView && (
        <div className="syl-table-scroll">
          <table>
            <thead>
              <tr>
                <th style={{ width: 62 }}>{t("syllabus.step2.col.include")}</th>
                <th style={{ width: 62 }}>{t("syllabus.step2.col.no")}</th>
                <th>{t("syllabus.step2.col.title")}</th>
                <th style={{ width: 88 }}>{t("textbook.stepB2.col.start")}</th>
                <th style={{ width: 88 }}>{t("textbook.stepB2.col.end")}</th>
                <th style={{ width: 76 }}>{t("common.actions")}</th>
              </tr>
            </thead>
            <tbody>
              {tocDraft.length === 0 ? (
                <tr>
                  <td colSpan={6} className="muted">
                    {t("syllabus.step2.empty")}
                  </td>
                </tr>
              ) : (
                tocDraft.map((sec, idx) => (
                  <tr key={idx}>
                    <td style={{ textAlign: "center" }}>
                      <input
                        type="checkbox"
                        checked={!!sec.is_exam_content}
                        onChange={(e) => updateToc(idx, { is_exam_content: e.target.checked })}
                      />
                    </td>
                    <td>
                      <input
                        type="text"
                        value={sec.section_no}
                        onChange={(e) => updateToc(idx, { section_no: e.target.value })}
                      />
                    </td>
                    <td>
                      <input
                        type="text"
                        value={sec.title}
                        onChange={(e) => updateToc(idx, { title: e.target.value })}
                      />
                    </td>
                    <td>
                      <input
                        type="number"
                        value={sec.start_page}
                        onChange={(e) => updateToc(idx, { start_page: Number(e.target.value) })}
                      />
                    </td>
                    <td>
                      <input
                        type="number"
                        value={sec.end_page}
                        onChange={(e) => updateToc(idx, { end_page: Number(e.target.value) })}
                      />
                    </td>
                    <td>
                      <button
                        type="button"
                        className="danger"
                        onClick={() => onChangeToc(tocDraft.filter((_, i) => i !== idx))}
                      >
                        {t("common.remove")}
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
};
