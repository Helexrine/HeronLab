import React, { useMemo, useState } from "react";
import type {
  JobRecord,
  MappingStatus,
  SyllabusCoverage,
  SyllabusDetail,
  SyllabusPoint,
  SyllabusRoute,
} from "../../api";
import { CoverageProgress } from "../../components/CoverageProgress";
import { MarkdownReader } from "../../components/MarkdownReader";
import { InlineJobProgress } from "../../components/TaskProgressCenter";
import { useI18n } from "../../i18n";
import { SyllabusCoverageEvidenceTable } from "./SyllabusCoverageEvidenceTable";
import { SyllabusRouteBar } from "./SyllabusRouteBar";
import {
  CollapseHeading,
  formatPointCode,
  requirementLabelKey,
} from "./SyllabusShared";

export type BrowseTab = "points" | "coverage" | "reader";
export type PointsView = "map" | "list";
type MdKind = "points" | "toc" | "raw";

export interface SyllabusBrowseViewProps {
  detail: SyllabusDetail;
  coverage: SyllabusCoverage | null;
  routes: SyllabusRoute[];
  activeRouteId: string;
  mdKind: MdKind;
  mdContent: string;
  jobs: JobRecord[];
  tab: BrowseTab;
  onChangeTab: (tab: BrowseTab) => void;
  pointsView: PointsView;
  onChangePointsView: (view: PointsView) => void;
  /** Missing while there are no points to draw. The map puts the switch on its own top line. */
  renderMap?: (viewSwitch: React.ReactNode) => React.ReactNode;
  busyMappingId: string;
  publishingOutline: boolean;
  onSelectRoute: (routeId: string) => void;
  onOpenRouteManager: () => void;
  onSwitchMdKind: (kind: MdKind) => void;
  onOpenMappingModal: () => void;
  onRecomputeStale: () => void;
  onPublishOutline: () => void;
  onUpdateMappingStatus: (mappingId: string, status: MappingStatus) => void;
  onRecomputeChapter: (workspaceId: string, chapterNo: string) => void;
}

export const SyllabusBrowseView: React.FC<SyllabusBrowseViewProps> = ({
  detail,
  coverage,
  routes,
  activeRouteId,
  mdKind,
  mdContent,
  jobs,
  tab,
  onChangeTab,
  pointsView,
  onChangePointsView,
  renderMap,
  busyMappingId,
  publishingOutline,
  onSelectRoute,
  onOpenRouteManager,
  onSwitchMdKind,
  onOpenMappingModal,
  onRecomputeStale,
  onPublishOutline,
  onUpdateMappingStatus,
  onRecomputeChapter,
}) => {
  const { t } = useI18n();
  const [collapsedParts, setCollapsedParts] = useState<Record<string, boolean>>({});
  const [searchQuery, setSearchQuery] = useState("");

  const parts = detail.parts || [];
  const hasParts = parts.length > 0;
  const multiPart = parts.length > 1;
  const activeValidation = coverage?.route_validation ?? detail.route_validation ?? null;
  const staleTotal = coverage?.stale_count ?? 0;

  const togglePart = (key: string) => {
    setCollapsedParts((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  // Group points for read-only checklist by Part -> Topic
  const groupedPoints = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    const filtered = (detail.points || []).filter((p) => {
      if (!q) return true;
      return (
        p.code.toLowerCase().includes(q) ||
        (p.part_code || "").toLowerCase().includes(q) ||
        p.title.toLowerCase().includes(q) ||
        (p.description || "").toLowerCase().includes(q) ||
        (p.topic_title || "").toLowerCase().includes(q)
      );
    });

    const selectedPartIds = (() => {
      const route = routes.find((r) => r.id === activeRouteId);
      if (route && route.part_ids?.length) return new Set(route.part_ids);
      return null;
    })();

    const byPart = new Map<string, { label: string; req: string; topics: Map<string, SyllabusPoint[]> }>();

    if (hasParts) {
      for (const part of parts) {
        if (selectedPartIds && !selectedPartIds.has(part.id)) continue;
        byPart.set(part.id, {
          label: `${part.part_code} · ${part.title}`,
          req: part.requirement,
          topics: new Map(),
        });
      }
    }

    for (const pt of filtered) {
      const partKey = hasParts ? pt.part_id || "__other__" : "__all__";
      if (hasParts && selectedPartIds && pt.part_id && !selectedPartIds.has(pt.part_id)) {
        continue;
      }
      if (!byPart.has(partKey)) {
        byPart.set(partKey, {
          label: hasParts ? pt.part_code || detail.title : detail.title,
          req: "compulsory",
          topics: new Map(),
        });
      }
      const group = byPart.get(partKey)!;
      const topicKey = pt.topic_code
        ? `${pt.topic_code}${pt.topic_title ? ` · ${pt.topic_title}` : ""}`
        : pt.topic_title || t("syllabus.browse.topicUncategorized");
      if (!group.topics.has(topicKey)) {
        group.topics.set(topicKey, []);
      }
      group.topics.get(topicKey)!.push(pt);
    }

    return Array.from(byPart.entries())
      .map(([key, val]) => ({
        key,
        label: val.label,
        req: val.req,
        topics: Array.from(val.topics.entries()),
        count: Array.from(val.topics.values()).reduce((sum, list) => sum + list.length, 0),
      }))
      .filter((g) => g.count > 0);
  }, [detail.points, detail.title, hasParts, parts, routes, activeRouteId, searchQuery, t]);

  const viewSwitch = (
    <div className="syl-view-switch" role="group" aria-label={t("syllabus.map.view")}>
      {(["map", "list"] as PointsView[]).map((view) => (
        <button
          key={view}
          type="button"
          className={pointsView === view ? "primary" : ""}
          aria-pressed={pointsView === view}
          onClick={() => onChangePointsView(view)}
        >
          {t(`syllabus.map.view.${view}`)}
        </button>
      ))}
    </div>
  );

  return (
    <div className="panel syl-browse-panel">
      {hasParts && (
        <SyllabusRouteBar
          routes={routes}
          activeRouteId={activeRouteId}
          validation={activeValidation}
          routeRules={detail.route_rules}
          onSelectRoute={onSelectRoute}
          onOpenManage={onOpenRouteManager}
        />
      )}

      <div className="modal-tabs" role="tablist" style={{ marginBottom: 14 }}>
        {(["points", "coverage", "reader"] as BrowseTab[]).map((tabId) => (
          <button
            key={tabId}
            type="button"
            role="tab"
            aria-selected={tab === tabId}
            className={`modal-tab-btn ${tab === tabId ? "active" : ""}`}
            onClick={() => onChangeTab(tabId)}
          >
            {tabId === "points"
              ? t("syllabus.browse.pointsTitle")
              : t(`syllabus.resultTab.${tabId}`)}
          </button>
        ))}
      </div>

      {tab === "coverage" && coverage && (
        <div className="syl-coverage-browse">
          <div className="syl-coverage-summary-box">
            <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap", gap: 8, marginBottom: 8 }}>
              <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                <strong>
                  {t("syllabus.browse.allPartsSummary")}
                  {coverage.route_name ? ` · ${coverage.route_name}` : ""}
                </strong>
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
              <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                <button type="button" className="primary" onClick={onOpenMappingModal}>
                  {t("syllabus.mapping.openBtn")}
                </button>
                <button
                  type="button"
                  disabled={publishingOutline}
                  onClick={onPublishOutline}
                >
                  {publishingOutline
                    ? t("syllabus.mapping.publishing")
                    : t("syllabus.mapping.publishOutlineBtn")}
                </button>
              </div>
            </div>
            <CoverageProgress
              total={coverage.total}
              covered={coverage.covered}
              refined={coverage.refined}
            />
            <InlineJobProgress jobs={jobs} kinds={["syllabus_mapping", "syllabus_mapping_stale"]} />
          </div>

          {staleTotal > 0 && (
            <div className="syl-stale-banner">
              <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                <span className="badge syl-badge-stale">
                  {t("syllabus.mapping.status.stale")} · {staleTotal}
                </span>
                <span>
                  {staleTotal} {t("syllabus.mapping.staleBanner")}
                </span>
              </div>
              <button type="button" className="syl-range-btn" onClick={onRecomputeStale}>
                {t("syllabus.mapping.recomputeStaleBtn")}
              </button>
            </div>
          )}

          {coverage.parts && coverage.parts.length > 0 ? (
            <div className="syl-parts-cov-list">
              {coverage.parts.map((cp) => {
                const isCollapsed = Boolean(collapsedParts[cp.id]);
                return (
                  <div key={cp.id} className="syl-cov-part-section">
                    <div className="panel-header-bar" style={{ marginBottom: isCollapsed ? 0 : 8 }}>
                      <CollapseHeading
                        collapsed={isCollapsed}
                        title={`${cp.part_code} · ${cp.title}`}
                        onToggle={() => togglePart(cp.id)}
                        suffix={
                          <span className="badge">
                            {t(requirementLabelKey(cp.requirement))}
                          </span>
                        }
                      />
                      <div className="row" style={{ gap: 8 }}>
                        {(cp.stale_count ?? 0) > 0 && (
                          <span className="badge syl-badge-stale">
                            {t("syllabus.mapping.status.stale")} {cp.stale_count}
                          </span>
                        )}
                        <span className="muted" style={{ fontSize: 12 }}>
                          {cp.covered}/{cp.total} {t("textbook.library.covered")}
                        </span>
                      </div>
                    </div>
                    {!isCollapsed && (
                      <>
                        <div style={{ marginBottom: 10 }}>
                          <CoverageProgress
                            total={cp.total}
                            covered={cp.covered}
                            refined={cp.refined}
                          />
                        </div>
                        <SyllabusCoverageEvidenceTable
                          points={cp.points}
                          multiPart={multiPart}
                          compact
                          busyMappingId={busyMappingId}
                          onUpdateStatus={onUpdateMappingStatus}
                          onRecomputeChapter={onRecomputeChapter}
                        />
                      </>
                    )}
                  </div>
                );
              })}
            </div>
          ) : (
            <SyllabusCoverageEvidenceTable
              points={coverage.points}
              multiPart={multiPart}
              busyMappingId={busyMappingId}
              onUpdateStatus={onUpdateMappingStatus}
              onRecomputeChapter={onRecomputeChapter}
            />
          )}
        </div>
      )}

      {tab === "reader" && (
        <div>
          <div className="row" style={{ marginBottom: 10 }}>
            {(["points", "toc", "raw"] as MdKind[]).map((k) => (
              <button
                key={k}
                type="button"
                className={mdKind === k ? "primary" : ""}
                onClick={() => onSwitchMdKind(k)}
              >
                {t(`syllabus.mdKind.${k}`)}
              </button>
            ))}
          </div>
          <MarkdownReader
            markdown={mdContent}
            title={t(`syllabus.mdKind.${mdKind}`)}
            emptyText={t("syllabus.mdEmpty")}
            maxHeight={600}
          />
        </div>
      )}

      {tab === "points" && renderMap && pointsView === "map" && renderMap(viewSwitch)}
      {tab === "points" && renderMap && pointsView === "list" && (
        <div className="syl-points-view">{viewSwitch}</div>
      )}

      {tab === "points" && !(renderMap && pointsView === "map") && (
        <div className="syl-readonly-points">
          <div className="row" style={{ marginBottom: 10 }}>
            <input
              type="text"
              placeholder={t("syllabus.browse.searchPlaceholder")}
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              style={{ flex: 1, minWidth: 0 }}
            />
          </div>

          <div className="syl-readonly-scroll">
            {groupedPoints.length === 0 ? (
              <div className="muted">
                {searchQuery.trim()
                  ? t("syllabus.browse.noMatch")
                  : t("syllabus.browse.noPoints")}
              </div>
            ) : (
              groupedPoints.map((group) => {
                const isCollapsed = Boolean(collapsedParts[`ro-${group.key}`]);
                return (
                  <div key={group.key} className="syl-ro-part-group">
                    <div className="panel-header-bar" style={{ marginBottom: isCollapsed ? 0 : 8 }}>
                      <CollapseHeading
                        collapsed={isCollapsed}
                        title={group.label}
                        onToggle={() => togglePart(`ro-${group.key}`)}
                        suffix={
                          <span className="badge">
                            {group.count} {t("syllabus.browse.partPointsCount")}
                          </span>
                        }
                      />
                      {hasParts && (
                        <span className="badge">{t(requirementLabelKey(group.req))}</span>
                      )}
                    </div>

                    {!isCollapsed &&
                      group.topics.map(([topicLabel, pts]) => (
                        <div key={topicLabel} className="syl-ro-topic-group">
                          <div className="syl-ro-topic-title">{topicLabel}</div>
                          <ul className="syl-ro-point-list">
                            {pts.map((pt) => (
                              <li
                                key={pt.point_id || `${pt.part_code || ""}:${pt.code}`}
                                className="syl-ro-point-item"
                              >
                                <div className="syl-ro-point-head">
                                  <span className="syl-mono-code">
                                    {formatPointCode(pt, multiPart)}
                                  </span>
                                  <strong>{pt.title}</strong>
                                  {pt.pdf_pages && pt.pdf_pages.length > 0 && (
                                    <span className="muted syl-ro-pages">
                                      {t("syllabus.browse.pages")}: {pt.pdf_pages.join(", ")}
                                    </span>
                                  )}
                                </div>
                                {pt.description && (
                                  <div className="syl-ro-point-desc">{pt.description}</div>
                                )}
                                {pt.guidance && (
                                  <div className="syl-ro-point-guidance muted">
                                    {t("syllabus.browse.guidance")}: {pt.guidance}
                                  </div>
                                )}
                              </li>
                            ))}
                          </ul>
                        </div>
                      ))}
                  </div>
                );
              })
            )}
          </div>
        </div>
      )}
    </div>
  );
};
