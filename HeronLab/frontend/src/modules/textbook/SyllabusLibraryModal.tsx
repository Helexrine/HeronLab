import React, { useEffect, useState } from "react";
import { api, SyllabusCoverage, SyllabusDetail, SyllabusPoint, SyllabusSummary } from "../../api";
import { ConfirmModal } from "../../components/ConfirmModal";
import { useI18n } from "../../i18n";

interface Props {
  open: boolean;
  onClose: () => void;
  onChanged?: () => void;
}

type LibTab = "coverage" | "points";

export const SyllabusLibraryModal: React.FC<Props> = ({ open, onClose, onChanged }) => {
  const { t } = useI18n();
  const [list, setList] = useState<SyllabusSummary[]>([]);
  const [activeId, setActiveId] = useState("");
  const [tab, setTab] = useState<LibTab>("coverage");
  const [detail, setDetail] = useState<SyllabusDetail | null>(null);
  const [coverage, setCoverage] = useState<SyllabusCoverage | null>(null);
  const [name, setName] = useState("");
  const [subject, setSubject] = useState("");
  const [points, setPoints] = useState<SyllabusPoint[]>([]);
  const [msg, setMsg] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);

  const loadList = async (keepId?: string) => {
    const items = await api.listSyllabi();
    setList(items);
    const next = keepId && items.some((s) => s.id === keepId) ? keepId : items[0]?.id || "";
    setActiveId(next);
    if (!next) {
      setDetail(null);
      setCoverage(null);
    }
  };

  const loadActive = async (id: string) => {
    const [d, c] = await Promise.all([api.getSyllabus(id), api.syllabusCoverage(id)]);
    setDetail(d);
    setCoverage(c);
    setName(d.title);
    setSubject(d.subject);
    setPoints(d.points);
  };

  useEffect(() => {
    if (open) {
      setMsg("");
      loadList(activeId).catch((e) => setMsg(e instanceof Error ? e.message : String(e)));
    }
  }, [open]);

  useEffect(() => {
    if (open && activeId) {
      loadActive(activeId).catch((e) => setMsg(e instanceof Error ? e.message : String(e)));
    }
  }, [open, activeId]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !confirmDelete) onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, confirmDelete, onClose]);

  if (!open) return null;

  const updatePoint = (idx: number, patch: Partial<SyllabusPoint>) =>
    setPoints((prev) => prev.map((p, i) => (i === idx ? { ...p, ...patch } : p)));

  const handleSave = async () => {
    if (!activeId) return;
    try {
      await api.updateSyllabus(activeId, { title: name, subject, points });
      setMsg(t("textbook.library.saved"));
      await loadList(activeId);
      await loadActive(activeId);
      onChanged?.();
    } catch (e) {
      setMsg(e instanceof Error ? e.message : String(e));
    }
  };

  const handleDelete = async () => {
    setConfirmDelete(false);
    if (!activeId) return;
    await api.deleteSyllabus(activeId);
    await loadList();
    onChanged?.();
  };

  const pct = coverage && coverage.total ? Math.round((coverage.covered / coverage.total) * 100) : 0;
  const statusLabel = (s: "refined" | "coarse" | "uncovered") =>
    s === "refined"
      ? t("textbook.library.refined")
      : s === "coarse"
        ? t("textbook.library.coarse")
        : t("textbook.library.uncovered");

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={t("textbook.library.title")}
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="modal-dialog">
        <div className="modal-header">
          <span className="modal-title-badge">{t("textbook.library.title")}</span>
          <button type="button" className="modal-close-btn" aria-label={t("common.close")} onClick={onClose}>
            ×
          </button>
        </div>
        <div className="modal-body">
          {msg && <div className="status-inline status-inline--success">{msg}</div>}
          {list.length === 0 ? (
            <div className="muted">{t("textbook.library.empty")}</div>
          ) : (
            <div className="library-layout">
              <div className="library-list">
                {list.map((s) => (
                  <button
                    key={s.id}
                    type="button"
                    className={`ws-card ${s.id === activeId ? "active" : ""}`}
                    onClick={() => setActiveId(s.id)}
                  >
                    <div className="ws-card-top">
                      <span className="ws-card-title" title={s.title}>
                        {s.title}
                      </span>
                      <span className={`badge ${s.status}`}>{s.point_count}</span>
                    </div>
                    <div className="ws-card-path">
                      {s.subject} · {s.books.length} {t("textbook.library.books")}
                    </div>
                  </button>
                ))}
              </div>

              <div className="library-main">
                {detail && coverage && (
                  <>
                    <div className="modal-tabs" role="tablist" style={{ marginBottom: 12 }}>
                      {(["coverage", "points"] as LibTab[]).map((id) => (
                        <button
                          key={id}
                          type="button"
                          role="tab"
                          aria-selected={tab === id}
                          className={`modal-tab-btn ${tab === id ? "active" : ""}`}
                          onClick={() => setTab(id)}
                        >
                          {t(`textbook.library.tab.${id}`)}
                        </button>
                      ))}
                      <button type="button" className="danger" style={{ marginLeft: "auto" }} onClick={() => setConfirmDelete(true)}>
                        {t("common.delete")}
                      </button>
                    </div>

                    {tab === "coverage" && (
                      <>
                        <div className="row" style={{ marginBottom: 8 }}>
                          <strong>
                            {t("textbook.library.covered")} {coverage.covered}/{coverage.total} ({pct}%)
                          </strong>
                          <span className="muted">
                            {t("textbook.library.refined")} {coverage.refined} · {t("textbook.library.uncovered")}{" "}
                            {coverage.uncovered}
                          </span>
                        </div>
                        <div className="progress-track progress-done">
                          <div className="progress-fill" style={{ width: `${pct}%` }} />
                        </div>
                        <div className="row" style={{ margin: "10px 0" }}>
                          <span className="muted">{t("textbook.library.books")}:</span>
                          {coverage.books.length === 0 ? (
                            <span className="muted">{t("textbook.library.noBooks")}</span>
                          ) : (
                            coverage.books.map((b) => (
                              <span key={b.id} className="badge">
                                {b.title}
                              </span>
                            ))
                          )}
                        </div>
                        <table>
                          <thead>
                            <tr>
                              <th style={{ width: 70 }}>{t("textbook.library.col.code")}</th>
                              <th>{t("textbook.library.col.title")}</th>
                              <th style={{ width: 90 }}>{t("textbook.library.col.status")}</th>
                              <th>{t("textbook.library.col.books")}</th>
                            </tr>
                          </thead>
                          <tbody>
                            {coverage.points.map((p) => (
                              <tr key={p.code}>
                                <td>{p.code}</td>
                                <td>{p.title}</td>
                                <td>
                                  <span className={`badge ${p.status === "refined" ? "done" : p.status === "coarse" ? "running" : ""}`}>
                                    {statusLabel(p.status)}
                                  </span>
                                </td>
                                <td className="muted">
                                  {p.covered_by
                                    .map((h) => `${h.book_title} (Ch ${h.chapters.join(", ")}${h.kp_count ? ` · ${h.kp_count} KP` : ""})`)
                                    .join(" ; ") || "-"}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </>
                    )}

                    {tab === "points" && (
                      <>
                        <div className="grid-2">
                          <label className="field">
                            {t("textbook.library.nameLabel")}
                            <input type="text" value={name} onChange={(e) => setName(e.target.value)} />
                          </label>
                          <label className="field">
                            {t("textbook.library.subjectLabel")}
                            <input type="text" value={subject} onChange={(e) => setSubject(e.target.value)} />
                          </label>
                        </div>
                        <div className="row" style={{ marginBottom: 8 }}>
                          <button
                            type="button"
                            onClick={() => setPoints([...points, { code: "", title: "", description: "", parent_code: "" }])}
                          >
                            {t("textbook.library.addPoint")}
                          </button>
                          <button type="button" className="primary" onClick={handleSave}>
                            {t("textbook.library.saveBtn")}
                          </button>
                        </div>
                        <table>
                          <thead>
                            <tr>
                              <th style={{ width: 90 }}>{t("textbook.library.col.code")}</th>
                              <th>{t("textbook.library.col.title")}</th>
                              <th>{t("textbook.library.col.desc")}</th>
                              <th style={{ width: 80 }}>{t("common.actions")}</th>
                            </tr>
                          </thead>
                          <tbody>
                            {points.map((p, idx) => (
                              <tr key={idx}>
                                <td>
                                  <input type="text" value={p.code} onChange={(e) => updatePoint(idx, { code: e.target.value })} />
                                </td>
                                <td>
                                  <input type="text" value={p.title} onChange={(e) => updatePoint(idx, { title: e.target.value })} />
                                </td>
                                <td>
                                  <input
                                    type="text"
                                    value={p.description || ""}
                                    onChange={(e) => updatePoint(idx, { description: e.target.value })}
                                  />
                                </td>
                                <td>
                                  <button type="button" className="danger" onClick={() => setPoints(points.filter((_, i) => i !== idx))}>
                                    {t("common.remove")}
                                  </button>
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </>
                    )}
                  </>
                )}
              </div>
            </div>
          )}
        </div>
      </div>

      <ConfirmModal
        open={confirmDelete}
        title={t("textbook.library.deleteConfirmTitle")}
        message={t("textbook.library.deleteConfirmMsg")}
        detail={detail?.title}
        confirmLabel={t("common.delete")}
        cancelLabel={t("common.cancel")}
        danger
        onConfirm={handleDelete}
        onCancel={() => setConfirmDelete(false)}
      />
    </div>
  );
};
