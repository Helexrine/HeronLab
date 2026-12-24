import React, { useEffect, useState } from "react";
import { api, type MappingRunSummary } from "../../../api";
import { MaterialPicker } from "../../../components/framework/materials/MaterialPicker";
import type { IsTabVisible } from "../../../components/framework/materials/useMaterialModules";
import type { StartMapping } from "../../../components/framework/types";
import { useCardText } from "./cardText";
import { StartModels } from "./StartModels";

interface Props {
  start: StartMapping | null;
  isTabVisible?: IsTabVisible;
  onClose: () => void;
  onOpen: (runId: string) => void;
}

/** Step 1: which material to map; earlier passes can be taken up again. */
export const MappingStart: React.FC<Props> = ({ start, isTabVisible, onClose, onOpen }) => {
  const mt = useCardText();
  const [runs, setRuns] = useState<MappingRunSummary[]>([]);
  useEffect(() => {
    api.listMappingRuns().then(setRuns, () => undefined);
  }, []);

  return (
    <MaterialPicker
      target="knowledge"
      start={start}
      isTabVisible={isTabVisible}
      confirmLabel={mt("listCards")}
      onConfirm={async (units) => onOpen((await api.createMappingRun(units)).run_id)}
      onClose={onClose}
    >
      <StartModels isTabVisible={isTabVisible} />
      {runs.length > 0 && (
        <div className="map-box">
          <strong>{mt("resume")}</strong>
          {runs.map((run) => (
            <div key={run.id} className="map-spread">
              <span className="muted">
                {run.created_at.slice(0, 10)} · {run.sections.join(" · ")}
              </span>
              <span className="map-row">
                <button type="button" onClick={() => onOpen(run.id)}>
                  {mt("openRun")}
                </button>
                <button
                  type="button"
                  title={mt("forgetHint")}
                  onClick={() =>
                    void api.deleteMappingRun(run.id).then(() => setRuns((r) => r.filter((x) => x.id !== run.id)))
                  }
                >
                  {mt("forget")}
                </button>
              </span>
            </div>
          ))}
        </div>
      )}
    </MaterialPicker>
  );
};
