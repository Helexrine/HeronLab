import React, { useMemo, useState } from "react";
import type { MappingStatus } from "../../api";
import { ItemMap } from "../../components/framework/map/ItemMap";
import { type MapNode, ROOT_KEY } from "../../components/framework/map/mapLayout";
import type { MapLabels } from "../../components/framework/map/types";
import { useI18n } from "../../i18n";
import {
  coverageOf,
  evidenceOf,
  pointState,
  SYLLABUS_ROOT,
  summarize,
  type SyllabusMapData,
} from "./syllabusMap";
import { MappingCard } from "./MappingDetail";
import { SyllabusPointPanel } from "./SyllabusPointPanel";
import type { useSyllabusMapPlace } from "./useSyllabusMapPlace";

export const SYLLABUS_STORAGE_KEY = "heron.syllabus";

export function useSyllabusMapLabels(): MapLabels {
  const { t } = useI18n();
  return useMemo(
    () => ({
      current: t("syllabus.map.current"),
      upper: t("syllabus.map.upper"),
      linkedFrom: t("syllabus.map.linkedFrom"),
      noneBelow: t("syllabus.map.noneBelow"),
      noMatch: t("syllabus.map.noMatch"),
      allItems: t("syllabus.map.allItems"),
      scope: t("syllabus.map.scope"),
    }),
    [t]
  );
}

interface SyllabusMapViewProps {
  syllabusId: string;
  data: SyllabusMapData;
  viewSwitch: React.ReactNode;
  /** Whether the map has the whole page to itself. */
  full: boolean;
  onToggleFull: () => void;
  map: ReturnType<typeof useSyllabusMapPlace>;
  busyMappingId: string;
  onPreviewPage: (page: number) => void;
  onUpdateMappingStatus: (mappingId: string, status: MappingStatus) => void;
  onRecomputeChapter: (workspaceId: string, chapterNo: string) => void;
  onReview: (pointId: string) => void;
  onOpenSource: (moduleId: string, containerId: string) => void;
}

/** What the item in the centre is, for the line above the map. */
function scopeOf(data: SyllabusMapData, id: string) {
  if (id === SYLLABUS_ROOT) return "syllabus";
  if (data.points.has(id)) return "point";
  return id.startsWith("part:") ? "part" : "topic";
}

/** The exam points of a syllabus as a map. It can only be browsed. */
export const SyllabusMapView: React.FC<SyllabusMapViewProps> = ({
  syllabusId,
  data,
  viewSwitch,
  full,
  onToggleFull,
  map,
  busyMappingId,
  onPreviewPage,
  onUpdateMappingStatus,
  onRecomputeChapter,
  onReview,
  onOpenSource,
}) => {
  const { t } = useI18n();
  const labels = useSyllabusMapLabels();
  const { place, byId } = map;
  // One mapping is open at a time, beside the point it belongs to.
  const [shown, setShown] = useState<{ pointId: string; mappingId: string } | null>(null);
  const counts = useMemo(() => place && summarize(data, place.center), [data, place?.center]);
  if (!place || !counts) return null;

  const center = byId.get(place.center);
  const scope = t(`syllabus.map.scope.${scopeOf(data, place.center)}`);
  const summary = t(data.coverage.size > 0 ? "syllabus.map.summary" : "syllabus.map.total", {
    scope,
    ...counts,
  });

  const renderPoint = (
    node: MapNode,
    actions: { onHeight: (height: number, width?: number) => void; onClose: () => void }
  ) => {
    const id = node.item?.id;
    const point = id ? data.points.get(id) : undefined;
    if (!id || !point) return null;
    const coverage = coverageOf(data, id);
    const hit =
      shown?.pointId === id && coverage
        ? evidenceOf(coverage).find((h) => h.mapping_id === shown.mappingId)
        : undefined;
    return (
      <SyllabusPointPanel
        key={node.key + id}
        syllabusId={syllabusId}
        syllabusTitle={byId.get(SYLLABUS_ROOT)?.title}
        expandSide={node.side === "left" ? "left" : "right"}
        point={point}
        coverage={coverage}
        title={node.title}
        busyMappingId={busyMappingId}
        onEnter={node.key === ROOT_KEY ? undefined : () => map.enter(id)}
        onReview={pointState(coverage ? evidenceOf(coverage) : []).pending > 0 ? () => onReview(id) : undefined}
        onClose={actions.onClose}
        onHeightChange={actions.onHeight}
        onPreviewPage={onPreviewPage}
        onUpdateMappingStatus={onUpdateMappingStatus}
        onRecomputeChapter={onRecomputeChapter}
        selectedId={hit?.mapping_id}
        selectedHit={hit}
        onCloseDetail={() => setShown(null)}
        onOpenSource={onOpenSource}
        onSelect={(next) => setShown({ pointId: id, mappingId: next.mapping_id || "" })}
      />
    );
  };

  return (
    <>
      <div className="syl-points-view syl-map-summary">
        {viewSwitch}
        {map.backTo && (
          <button
            type="button"
            className="page-header-back"
            title={t("syllabus.map.back", { title: map.backTo.title })}
            aria-label={t("syllabus.map.back", { title: map.backTo.title })}
            onClick={map.goBack}
          >
            ←
          </button>
        )}
        {place.center !== SYLLABUS_ROOT && center && <h3>{center.title}</h3>}
        <span className="muted">{summary}</span>
        <button type="button" className="syl-map-full-btn" onClick={onToggleFull}>
          {t(full ? "syllabus.map.exitFull" : "syllabus.map.full")}
        </button>
      </div>
      <div className="syl-map-canvas">
        <ItemMap
          // Another syllabus or route is another map; a canvas of another size is fitted again.
          key={`${syllabusId}/${place.routeId}/${full}`}
          items={byId}
          centerId={place.center}
          expanded={place.expanded}
          labels={labels}
          storageKey={SYLLABUS_STORAGE_KEY}
          openItems={place.open}
          renderOpen={renderPoint}
          onOpen={(key, id) => {
            // Headings have nothing to open.
            if (data.points.has(id)) map.open(key, id);
          }}
          onClose={map.close}
          onCloseAll={map.closeAll}
          onToggle={map.toggle}
          onEnter={map.enter}
        />
      </div>
    </>
  );
};
