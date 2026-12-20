import React, { useState } from "react";
import type { JobRecord, LLMProfile, SyllabusDetail, SyllabusPart } from "../../api";
import { CustomSelect } from "../../components/CustomSelect";
import { InlineJobProgress } from "../../components/TaskProgressCenter";
import { useI18n } from "../../i18n";
import { partStatusBadgeClass, requirementLabelKey } from "./SyllabusShared";

export interface SyllabusStep3PanelProps {
  detail: SyllabusDetail;
  parts: SyllabusPart[];
  llmProfiles: LLMProfile[];
  llmProfileId: string;
  jobs: JobRecord[];
  onChangeLlmProfile: (id: string) => void;
  onExtractAll: () => void;
  onExtractPart: (part: SyllabusPart) => void;
}

export const SyllabusStep3Panel: React.FC<SyllabusStep3PanelProps> = ({
  detail,
  parts,
  llmProfiles,
  llmProfileId,
  jobs,
  onChangeLlmProfile,
  onExtractAll,
  onExtractPart,
}) => {
  const { t } = useI18n();
  const [expandedWarnings, setExpandedWarnings] = useState<Record<string, boolean>>({});
  const hasParts = parts.length > 0;

  return (
    <div className="panel">
      <h3>{t("syllabus.step3.title")}</h3>
      <div className="muted" style={{ marginBottom: 10 }}>
        {t("common.status")}: <span className={`badge ${detail.status}`}>{detail.status}</span> ·{" "}
        {t("textbook.stepA.points")}: <strong>{detail.point_count}</strong>
      </div>
      {!hasParts && (
        <div className="muted" style={{ fontSize: 12, marginBottom: 8 }}>
          {t("syllabus.step3.legacyModeHint")}
        </div>
      )}
      <div className="row form-row-aligned">
        <label className="field" style={{ flex: 1, marginBottom: 0, minWidth: 0 }}>
          <span className="field-label" title={t("syllabus.step3.llmModel")}>
            {t("syllabus.step3.llmModel")}
          </span>
          <CustomSelect
            value={llmProfileId}
            placeholder={t("textbook.settings.selectProfile")}
            options={[
              { value: "", label: t("textbook.settings.selectProfile") },
              ...llmProfiles.map((p) => ({
                value: p.id,
                label: `${p.name} (${p.model})`,
              })),
            ]}
            onChange={onChangeLlmProfile}
          />
        </label>
        <button
          type="button"
          className="primary form-row-btn"
          disabled={!detail.has_raw_md || !llmProfileId}
          onClick={onExtractAll}
        >
          {hasParts ? t("syllabus.step3.extractAllBtn") : t("syllabus.step3.extractBtn")}
        </button>
      </div>

      {hasParts && (
        <div className="syl-step3-parts">
          <div className="field-label" style={{ marginBottom: 6 }}>
            {t("syllabus.step3.partStatusTitle")}
          </div>
          <div className="syl-step3-parts-scroll">
            {parts.map((part) => {
              const warnings = part.extract_warnings || [];
              const warnOpen = Boolean(expandedWarnings[part.id]);
              return (
                <div key={part.id} className="syl-step3-part-item">
                  <div className="syl-step3-part-row">
                    <span className="syl-mono-code">{part.part_code}</span>
                    <span className="syl-step3-part-title" title={part.title}>
                      {part.title}
                    </span>
                    <span className="badge">{t(requirementLabelKey(part.requirement))}</span>
                    <span className={partStatusBadgeClass(part.extract_status)}>
                      {part.extract_status || "pending"}
                    </span>
                    {warnings.length > 0 && (
                      <button
                        type="button"
                        className="syl-warn-toggle"
                        onClick={() =>
                          setExpandedWarnings((prev) => ({
                            ...prev,
                            [part.id]: !prev[part.id],
                          }))
                        }
                      >
                        {warnings.length} {t("syllabus.step3.warningsCount")}
                      </button>
                    )}
                    <button
                      type="button"
                      className="syl-range-btn"
                      disabled={!detail.has_raw_md || !llmProfileId || part.extract_status === "running"}
                      onClick={() => onExtractPart(part)}
                    >
                      {t("syllabus.step3.rerunPart")}
                    </button>
                  </div>
                  {warnOpen && warnings.length > 0 && (
                    <div className="syl-step3-warnings-list">
                      {warnings.map((w, i) => (
                        <div key={i} className="muted" style={{ fontSize: 11.5 }}>
                          • {w}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}

      <InlineJobProgress jobs={jobs} kinds={["syllabus_extract", "syllabus_extract_part"]} />
    </div>
  );
};
