import React from "react";
import { knowledgeApi } from "../api";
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

/** Step 1: which material to map. Earlier passes are in the records. */
export const MappingStart: React.FC<Props> = ({ start, isTabVisible, onClose, onOpen }) => {
  const mt = useCardText();
  return (
    <MaterialPicker
      target="knowledge"
      start={start}
      isTabVisible={isTabVisible}
      confirmLabel={mt("listCards")}
      onConfirm={async (units) => onOpen((await knowledgeApi.createMappingRun(units)).run_id)}
      onClose={onClose}
    >
      <StartModels isTabVisible={isTabVisible} />
    </MaterialPicker>
  );
};
