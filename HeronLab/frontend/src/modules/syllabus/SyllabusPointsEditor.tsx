import React, { useMemo, useState } from "react";
import type { SyllabusPart, SyllabusPoint } from "../../api";
import { CustomSelect } from "../../components/CustomSelect";
import { useI18n } from "../../i18n";
import { CollapseHeading } from "./SyllabusShared";

export interface SyllabusPointsEditorProps {
  editTitle: string;
  editSubject: string;
  editPoints: SyllabusPoint[];
  parts: SyllabusPart[];
  saving: boolean;
  onChangeTitle: (title: string) => void;
  onChangeSubject: (subject: string) => void;
  onChangePoints: (points: SyllabusPoint[]) => void;
  onSave: () => void;
  onRequestDeleteExisting: (point: SyllabusPoint) => void;
}

export const SyllabusPointsEditor: React.FC<SyllabusPointsEditorProps> = ({
  editTitle,
  editSubject,
  editPoints,
  parts,
  saving,
  onChangeTitle,
  onChangeSubject,
  onChangePoints,
  onSave,
  onRequestDeleteExisting,
}) => {
  const { t } = useI18n();
  const [collapsed, setCollapsed] = useState(false);
  const [filterPartId, setFilterPartId] = useState("");
  const [addPartId, setAddPartId] = useState(parts[0]?.id || "");

  const isV2 = parts.length > 0;
  const partById = useMemo(() => new Map(parts.map((p) => [p.id, p])), [parts]);

  const effectiveAddPartId =
    addPartId && partById.has(addPartId) ? addPartId : parts[0]?.id || "";

  const visibleIndices = useMemo(() => {
    const out: number[] = [];
    editPoints.forEach((p, idx) => {
      if (!filterPartId || p.part_id === filterPartId) {
        out.push(idx);
      }
    });
    return out;
  }, [editPoints, filterPartId]);

  const updatePoint = (idx: number, patch: Partial<SyllabusPoint>) => {
    onChangePoints(editPoints.map((p, i) => (i === idx ? { ...p, ...patch } : p)));
  };

  const handleAddRow = () => {
    const targetPart = isV2 ? partById.get(effectiveAddPartId) : undefined;
    onChangePoints([
      ...editPoints,
      {
        part_id: targetPart?.id,
        part_code: targetPart?.part_code,
        topic_code: "",
        code: "",
        parent_code: "",
        title: "",
        description: "",
      },
    ]);
  };

  return (
    <div className="syl-points-editor">
      <div className="grid-2" style={{ marginBottom: 10 }}>
        <label className="field" style={{ marginBottom: 0 }}>
          <span className="field-label">{t("textbook.library.nameLabel")}</span>
          <input
            type="text"
            value={editTitle}
            onChange={(e) => onChangeTitle(e.target.value)}
          />
        </label>
        <label className="field" style={{ marginBottom: 0 }}>
          <span className="field-label">{t("textbook.library.subjectLabel")}</span>
          <input
            type="text"
            value={editSubject}
            onChange={(e) => onChangeSubject(e.target.value)}
          />
        </label>
      </div>

      <div className="row form-row-aligned" style={{ marginBottom: 10 }}>
        {isV2 && (
          <label className="field" style={{ width: 200, marginBottom: 0 }}>
            <span className="field-label">{t("syllabus.points.addTargetPart")}</span>
            <CustomSelect
              value={effectiveAddPartId}
              options={parts.map((p) => ({
                value: p.id,
                label: `${p.part_code} · ${p.title}`,
              }))}
              onChange={setAddPartId}
            />
          </label>
        )}
        <button type="button" className="form-row-btn" onClick={handleAddRow}>
          {t("textbook.library.addPoint")}
        </button>
        <button
          type="button"
          className="primary form-row-btn"
          disabled={saving}
          onClick={onSave}
        >
          {t("textbook.library.saveBtn")}
        </button>
        {isV2 && parts.length > 1 && (
          <label className="field" style={{ width: 190, marginBottom: 0, marginLeft: "auto" }}>
            <span className="field-label">{t("syllabus.points.col.part")}</span>
            <CustomSelect
              value={filterPartId}
              options={[
                { value: "", label: t("syllabus.route.allParts") },
                ...parts.map((p) => ({
                  value: p.id,
                  label: `${p.part_code} · ${p.title}`,
                })),
              ]}
              onChange={setFilterPartId}
            />
          </label>
        )}
      </div>

      <div className="panel-header-bar" style={{ marginBottom: collapsed ? 0 : 10 }}>
        <CollapseHeading
          collapsed={collapsed}
          title={t("textbook.library.tab.points")}
          onToggle={() => setCollapsed((v) => !v)}
          suffix={<span className="badge">{visibleIndices.length}</span>}
        />
      </div>

      {!collapsed && (
        <div className="syl-table-scroll">
          <table>
            <thead>
              <tr>
                {isV2 && <th style={{ width: 78 }}>{t("syllabus.points.col.part")}</th>}
                {isV2 && <th style={{ width: 74 }}>{t("syllabus.points.col.topic")}</th>}
                <th style={{ width: 92 }}>{t("textbook.library.col.code")}</th>
                <th style={{ width: "26%" }}>{t("textbook.library.col.title")}</th>
                <th>{t("textbook.library.col.desc")}</th>
                <th style={{ width: 84 }}>{t("common.actions")}</th>
              </tr>
            </thead>
            <tbody>
              {visibleIndices.length === 0 ? (
                <tr>
                  <td colSpan={isV2 ? 6 : 4} className="muted">
                    {t("syllabus.browse.noPoints")}
                  </td>
                </tr>
              ) : (
                visibleIndices.map((idx) => {
                  const p = editPoints[idx];
                  const isExisting = Boolean(p.point_id);
                  return (
                    <tr key={p.point_id || `new-${idx}`}>
                      {isV2 && (
                        <td>
                          <span className="badge" title={p.point_id || t("syllabus.points.newUnsaved")}>
                            {p.part_code || partById.get(p.part_id || "")?.part_code || "-"}
                          </span>
                        </td>
                      )}
                      {isV2 && (
                        <td>
                          <input
                            type="text"
                            value={p.topic_code || ""}
                            onChange={(e) => updatePoint(idx, { topic_code: e.target.value })}
                          />
                        </td>
                      )}
                      <td>
                        <input
                          type="text"
                          value={p.code}
                          onChange={(e) => updatePoint(idx, { code: e.target.value })}
                        />
                      </td>
                      <td>
                        <input
                          type="text"
                          value={p.title}
                          onChange={(e) => updatePoint(idx, { title: e.target.value })}
                        />
                      </td>
                      <td>
                        <input
                          type="text"
                          value={p.description || ""}
                          onChange={(e) => updatePoint(idx, { description: e.target.value })}
                        />
                      </td>
                      <td>
                        <button
                          type="button"
                          className="danger"
                          onClick={() => {
                            if (isExisting) {
                              onRequestDeleteExisting(p);
                            } else {
                              onChangePoints(editPoints.filter((_, i) => i !== idx));
                            }
                          }}
                        >
                          {t("common.delete")}
                        </button>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
};
