import React, { useEffect, useState } from "react";
import type { LLMProfile, MaterialUnitRef } from "../../api";
import { syllabusApi, type SyllabusMappingSummary } from "./api";
import { CustomSelect } from "../../components/CustomSelect";
import { MaterialPicker } from "../../components/framework/materials/MaterialPicker";
import type { IsTabVisible } from "../../components/framework/materials/useMaterialModules";
import type { StartMapping } from "../../components/framework/types";
import { useReviewText } from "./reviewText";
import type { ReviewSelection } from "./SyllabusReviewView";

interface Props {
  syllabusId: string;
  title: string;
  routeId: string;
  routeName?: string;
  start: StartMapping | null;
  isTabVisible?: IsTabVisible;
  llmProfiles: LLMProfile[];
  defaultProfileId: string;
  onClose: () => void;
  onOpen: (selection: ReviewSelection) => void;
}

const unitName = (u: MaterialUnitRef) => `${u.module}/${u.kind}/${u.workspace_id}/${u.key}`;

/** Which material to map onto the syllabus; what was asked about before is only opened. */
export const SyllabusMappingStart: React.FC<Props> = ({
  syllabusId,
  title,
  routeId,
  routeName,
  start,
  isTabVisible,
  llmProfiles,
  defaultProfileId,
  onClose,
  onOpen,
}) => {
  const rt = useReviewText();
  const [summary, setSummary] = useState<SyllabusMappingSummary | null>(null);
  const [units, setUnits] = useState<MaterialUnitRef[]>([]);
  const [remap, setRemap] = useState(false);
  const [model, setModel] = useState(defaultProfileId);
  const [error, setError] = useState("");

  useEffect(() => {
    syllabusApi.getSyllabusMappingSummary(syllabusId, routeId).then(setSummary, (e) => setError(String(e.message || e)));
  }, [syllabusId, routeId]);

  const known = new Map((summary?.units ?? []).map((u) => [unitName(u), u]));
  const asking = units.filter((u) => remap || !known.get(unitName(u))?.asked);

  const recompute = async () => {
    try {
      await syllabusApi.recomputeStaleMappings(syllabusId, { llm_profile_id: model });
      onOpen({ everything: true, units: [], routeId: "" });
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  return (
    <MaterialPicker
      target="syllabus"
      start={start}
      isTabVisible={isTabVisible}
      hint={rt("chooseHint")}
      confirmLabel={asking.length ? rt("askAndReview") : rt("openReview")}
      noteOf={(u) => {
        const unit = known.get(unitName(u));
        return unit?.mapped ? rt("mapped", { mapped: unit.mapped, pending: unit.pending }) : "";
      }}
      onChoose={setUnits}
      onConfirm={async (chosen) => {
        if (asking.length) {
          await syllabusApi.runSyllabusMappings(syllabusId, {
            units: chosen,
            remap,
            llm_profile_id: model,
            route_id: routeId,
          });
        }
        onOpen({ everything: false, units: chosen, routeId });
      }}
      onClose={onClose}
    >
      <div className="map-options">
        {error && <div className="status-inline status-inline--error">{error}</div>}
        <div className="map-row">
          <strong>{rt("syllabus", { title })}</strong>
          <span className="muted">{rt("route", { name: routeName || rt("allParts") })}</span>
        </div>
        <div className="map-row">
          <span>{rt("model")}</span>
          <CustomSelect
            value={model}
            placeholder={rt("defaultModel")}
            options={[
              { value: "", label: rt("defaultModel") },
              ...llmProfiles.map((p) => ({ value: p.id, label: `${p.name} (${p.model})` })),
            ]}
            onChange={setModel}
          />
        </div>
        <div className="map-spread">
          <label className="map-row">
            <input type="checkbox" data-tick="single" checked={remap} onChange={(e) => setRemap(e.target.checked)} />
            {rt("remap")}
          </label>
          {summary && summary.stale > 0 && (
            <button type="button" onClick={() => void recompute()}>
              {rt("recomputeStale", { count: summary.stale })}
            </button>
          )}
        </div>
      </div>
    </MaterialPicker>
  );
};
