import React, { useEffect, useState } from "react";
import { syllabusApi, SyllabusPart, SyllabusRoute, SyllabusRouteRules, SyllabusRouteValidation } from "./api";
import { ConfirmModal } from "../../components/ConfirmModal";
import { CustomSelect } from "../../components/CustomSelect";
import { picked, useDragPick } from "../../components/framework/useDragPick";
import { useI18n } from "../../i18n";
import { requirementLabelKey } from "./SyllabusShared";

export const RouteValidationBanner: React.FC<{ validation?: SyllabusRouteValidation | null }> = ({
  validation,
}) => {
  const { t } = useI18n();
  if (!validation || !validation.warnings || validation.warnings.length === 0) return null;
  const hasWarning = validation.warnings.some((w) => w.severity !== "info");

  const formatWarningText = (w: NonNullable<SyllabusRouteValidation["warnings"]>[number]): string => {
    const anyW = w as Record<string, any>;
    switch (w.code) {
      case "missing_compulsory":
        return `${t("syllabus.route.warn.missingCompulsory")}${anyW.part_code || anyW.part_id || w.message}`;
      case "missing_prerequisite":
        return `${t("syllabus.route.warn.missingPrereq")}${anyW.part_code || ""} → ${anyW.requires_part_code || anyW.requires_part_id || ""}`;
      case "below_min_optional":
        return t("syllabus.route.warn.belowMin")
          .replace("{count}", String(anyW.optional_count ?? 0))
          .replace("{min}", String(anyW.min_optional ?? 0));
      case "over_selected":
        return (
          anyW.allow_extra_optional
            ? t("syllabus.route.warn.overSelectedAllowed")
            : t("syllabus.route.warn.overSelected")
        )
          .replace("{count}", String(anyW.optional_count ?? 0))
          .replace("{max}", String(anyW.max_recommended_optional ?? 0));
      case "unknown_part":
        return t("syllabus.route.warn.unknownPart");
      default:
        return w.message || w.code;
    }
  };

  return (
    <div
      className={`syl-validation-banner ${
        hasWarning ? "syl-validation-banner--warning" : "syl-validation-banner--info"
      }`}
      role="status"
    >
      {validation.warnings.map((w, idx) => (
        <div key={`${w.code}-${idx}`} className="syl-validation-item">
          <span>• {formatWarningText(w)}</span>
        </div>
      ))}
    </div>
  );
};

export interface SyllabusRouteBarProps {
  routes: SyllabusRoute[];
  activeRouteId: string;
  validation?: SyllabusRouteValidation | null;
  routeRules?: SyllabusRouteRules;
  onSelectRoute: (routeId: string) => void;
  onOpenManage: () => void;
}

export const SyllabusRouteBar: React.FC<SyllabusRouteBarProps> = ({
  routes,
  activeRouteId,
  validation,
  routeRules,
  onSelectRoute,
  onOpenManage,
}) => {
  const { t } = useI18n();
  const options = [
    ...routes.map((r) => ({
      value: r.id,
      label: r.is_active ? `${r.name} (${t("syllabus.route.activeBadge")})` : r.name,
    })),
    ...(routes.length === 0
      ? [{ value: "", label: t("syllabus.route.allParts") }]
      : []),
  ];

  const ruleParts: string[] = [];
  if (routeRules) {
    if (typeof routeRules.min_optional === "number" && routeRules.min_optional > 0) {
      ruleParts.push(`${t("syllabus.route.ruleMin")}: ${routeRules.min_optional}`);
    }
    const maxOpt =
      routeRules.max_recommended_optional ??
      routeRules.recommended_optional ??
      routeRules.max_optional;
    if (typeof maxOpt === "number" && maxOpt > 0) {
      ruleParts.push(`${t("syllabus.route.ruleMax")}: ${maxOpt}`);
    }
    if ("allow_extra_optional" in routeRules || "allow_extra" in routeRules) {
      const allowed = Boolean(routeRules.allow_extra_optional ?? routeRules.allow_extra);
      ruleParts.push(
        allowed ? t("syllabus.route.ruleExtraAllowed") : t("syllabus.route.ruleExtraDiscouraged")
      );
    }
  }

  return (
    <div className="syl-route-bar-wrap">
      <div className="syl-route-bar form-row-aligned">
        <label className="field syl-route-select-field">
          <span className="field-label">{t("syllabus.route.label")}</span>
          <CustomSelect
            value={activeRouteId || (routes[0]?.id ?? "")}
            options={options}
            onChange={(val) => {
              if (val) onSelectRoute(val);
            }}
            ariaLabel={t("syllabus.route.label")}
          />
        </label>
        <button type="button" className="form-row-btn" onClick={onOpenManage}>
          {t("syllabus.route.manageBtn")}
        </button>
        {ruleParts.length > 0 && (
          <span className="muted syl-route-rules-hint">
            {t("syllabus.route.rulesHint")}: {ruleParts.join(" · ")}
          </span>
        )}
      </div>
      <RouteValidationBanner validation={validation} />
    </div>
  );
};

export interface SyllabusRouteManagerModalProps {
  open: boolean;
  syllabusId: string;
  parts: SyllabusPart[];
  routes: SyllabusRoute[];
  routeRules?: SyllabusRouteRules;
  onClose: () => void;
  onChanged: (nextActiveRouteId?: string, message?: string) => void;
}

export const SyllabusRouteManagerModal: React.FC<SyllabusRouteManagerModalProps> = ({
  open,
  syllabusId,
  parts,
  routes,
  onClose,
  onChanged,
}) => {
  const { t } = useI18n();
  const [editingId, setEditingId] = useState<string>("");
  const [name, setName] = useState("");
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [setActive, setSetActive] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [deleteTarget, setDeleteTarget] = useState<SyllabusRoute | null>(null);
  const [previewValidation, setPreviewValidation] = useState<SyllabusRouteValidation | null>(null);

  const startNew = () => {
    setEditingId("");
    setName("");
    setSelectedIds(
      parts
        .filter((p) => p.requirement === "compulsory")
        .map((p) => p.id)
    );
    setSetActive(routes.length === 0);
    setError("");
    setPreviewValidation(null);
  };

  const startEdit = (route: SyllabusRoute) => {
    setEditingId(route.id);
    setName(route.name);
    setSelectedIds(route.part_ids || []);
    setSetActive(Boolean(route.is_active));
    setError("");
    setPreviewValidation(route.validation || null);
  };

  useEffect(() => {
    if (!open) return;
    const active = routes.find((r) => r.is_active) || routes[0];
    if (active) {
      startEdit(active);
    } else {
      startNew();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !deleteTarget) onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose, deleteTarget]);

  const dragPick = useDragPick((ids, on) => setSelectedIds((prev) => [...picked(new Set(prev), ids, on)]));

  if (!open) return null;

  const partCodeById = new Map(parts.map((p) => [p.id, p.part_code || p.id]));

  const togglePart = (partId: string) => {
    setSelectedIds((prev) =>
      prev.includes(partId) ? prev.filter((id) => id !== partId) : [...prev, partId]
    );
  };

  const handleSave = async () => {
    if (!name.trim()) return;
    setSaving(true);
    setError("");
    try {
      const payload = {
        name: name.trim(),
        part_ids: selectedIds,
        is_active: setActive,
      };
      const res = editingId
        ? await syllabusApi.updateSyllabusRoute(syllabusId, editingId, payload)
        : await syllabusApi.createSyllabusRoute(syllabusId, payload);
      setPreviewValidation(res.validation);
      setEditingId(res.route.id);
      onChanged(res.route.is_active ? res.route.id : undefined, t("syllabus.route.saved"));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  };

  const handleActivate = async (route: SyllabusRoute) => {
    setSaving(true);
    setError("");
    try {
      const res = await syllabusApi.activateSyllabusRoute(syllabusId, route.id);
      setPreviewValidation(res.validation);
      onChanged(res.route.id, `${t("syllabus.route.activated")}${route.name}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  };

  const handleConfirmDelete = async () => {
    if (!deleteTarget) return;
    const target = deleteTarget;
    setDeleteTarget(null);
    setSaving(true);
    setError("");
    try {
      await syllabusApi.deleteSyllabusRoute(syllabusId, target.id);
      if (editingId === target.id) startNew();
      onChanged(undefined, t("syllabus.route.deleted"));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={t("syllabus.route.modalTitle")}
      onMouseDown={(e) => {
        if (e.target === e.currentTarget && !deleteTarget) onClose();
      }}
    >
      <div className="modal-dialog syl-modal-wide">
        <div className="modal-header">
          <span className="modal-title-badge">{t("syllabus.route.modalTitle")}</span>
          <button
            type="button"
            className="modal-close-btn"
            aria-label={t("common.close")}
            onClick={onClose}
          >
            ×
          </button>
        </div>

        <div className="modal-body syl-route-modal-body">
          <div className="syl-route-modal-grid">
            <div className="syl-route-list-col">
              <div className="row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
                <strong>{t("syllabus.route.label")}</strong>
                <button type="button" onClick={startNew}>
                  {t("syllabus.route.newBtn")}
                </button>
              </div>
              <div className="syl-route-list-scroll">
                {routes.length === 0 ? (
                  <div className="muted">{t("syllabus.route.empty")}</div>
                ) : (
                  routes.map((r) => (
                    <div
                      key={r.id}
                      className={`syl-route-list-item ${editingId === r.id ? "is-selected" : ""}`}
                    >
                      <button
                        type="button"
                        className="syl-route-list-select"
                        onClick={() => startEdit(r)}
                      >
                        <span>{r.name}</span>
                        {r.is_active && (
                          <span className="badge done">{t("syllabus.route.activeBadge")}</span>
                        )}
                      </button>
                      <div className="syl-route-list-actions">
                        {!r.is_active && (
                          <button
                            type="button"
                            disabled={saving}
                            onClick={() => handleActivate(r)}
                          >
                            {t("syllabus.route.activate")}
                          </button>
                        )}
                        <button
                          type="button"
                          className="danger"
                          disabled={saving}
                          onClick={() => setDeleteTarget(r)}
                        >
                          {t("common.delete")}
                        </button>
                      </div>
                    </div>
                  ))
                )}
              </div>
            </div>

            <div className="syl-route-editor-col">
              <label className="field">
                <span className="field-label">{t("syllabus.route.nameLabel")}</span>
                <input
                  type="text"
                  value={name}
                  placeholder={t("syllabus.route.namePlaceholder")}
                  onChange={(e) => setName(e.target.value)}
                />
              </label>

              <div className="field-label" style={{ marginBottom: 6 }}>
                {t("syllabus.route.selectParts")}
              </div>
              <div className="syl-route-parts-scroll" ref={dragPick}>
                {parts.map((p) => {
                  const checked = selectedIds.includes(p.id);
                  const prereqs = (p.requires_part_ids || [])
                    .map((rid) => partCodeById.get(rid) || rid)
                    .filter(Boolean);
                  return (
                    <label key={p.id} className="syl-route-part-row" data-pick-id={p.id}>
                      <input
                        type="checkbox"
                        data-tick="row"
                        checked={checked}
                        onChange={() => togglePart(p.id)}
                      />
                      <span className="syl-mono-code">{p.part_code}</span>
                      <span className="syl-route-part-title">{p.title}</span>
                      <span className="badge">{t(requirementLabelKey(p.requirement))}</span>
                      {prereqs.length > 0 && (
                        <span className="muted syl-route-prereq">
                          {t("syllabus.route.requires")}: {prereqs.join(", ")}
                        </span>
                      )}
                    </label>
                  );
                })}
              </div>

              <label className="row" style={{ marginTop: 10, cursor: "pointer" }}>
                <input
                  type="checkbox"
                  data-tick="single"
                  checked={setActive}
                  onChange={(e) => setSetActive(e.target.checked)}
                />
                <span>{t("syllabus.route.setActive")}</span>
              </label>

              <RouteValidationBanner validation={previewValidation} />
              {error && <div className="status-inline status-inline--error">{error}</div>}
            </div>
          </div>
        </div>

        <div className="modal-footer">
          <button type="button" onClick={onClose}>
            {t("common.close")}
          </button>
          <button
            type="button"
            className="primary"
            disabled={saving || !name.trim()}
            onClick={handleSave}
          >
            {t("common.save")}
          </button>
        </div>
      </div>

      <ConfirmModal
        open={Boolean(deleteTarget)}
        title={t("syllabus.route.deleteConfirmTitle")}
        message={t("syllabus.route.deleteConfirmMsg")}
        detail={deleteTarget?.name}
        confirmLabel={t("common.delete")}
        cancelLabel={t("common.cancel")}
        danger
        onConfirm={handleConfirmDelete}
        onCancel={() => setDeleteTarget(null)}
      />
    </div>
  );
};
