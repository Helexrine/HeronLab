import React from "react";
import { useMappingText } from "../../mappingText";
import type { StartMapping } from "../types";
import { type IsTabVisible, useMaterialModules, useModuleName } from "./useMaterialModules";

/** On a page with material: one button for every module that maps it. */
export const MapToButtons: React.FC<{
  /** The module the page belongs to. */
  module: string;
  containerId: string;
  /** What is ticked on the page; it is ticked in the picker as well. */
  unitKeys?: string[];
  /** The kinds of material this place on the page stands for; all of the module's by default. */
  kinds?: string[];
  isTabVisible?: IsTabVisible;
  onStartMapping?: (tabId: string, start: StartMapping) => void;
}> = ({ module, containerId, unitKeys = [], kinds, isTabVisible, onStartMapping }) => {
  const mt = useMappingText();
  const nameOf = useModuleName();
  const modules = useMaterialModules(isTabVisible);
  const offered = (modules.find((m) => m.id === module)?.materials ?? []).filter((k) => !kinds || kinds.includes(k));
  return (
    <>
      {modules.map((target) => {
        const kind = offered.find((k) => target.mapping_target?.accepts.includes(k));
        return kind ? (
          <button
            key={target.id}
            type="button"
            onClick={() => onStartMapping?.(target.id, { module, kind, containerId, unitKeys })}
          >
            {mt("mapTo", { target: nameOf(target) })}
          </button>
        ) : null;
      })}
    </>
  );
};

/** On the page of a module that maps material: shown while another module offers what it accepts. */
export const MapFromButton: React.FC<{
  module: string;
  isTabVisible?: IsTabVisible;
  onClick: () => void;
}> = ({ module, isTabVisible, onClick }) => {
  const mt = useMappingText();
  const modules = useMaterialModules(isTabVisible);
  const accepts = modules.find((m) => m.id === module)?.mapping_target?.accepts ?? [];
  if (!modules.some((m) => m.materials.some((kind) => accepts.includes(kind)))) return null;
  return (
    <button type="button" onClick={onClick}>
      {mt("fromBooks")}
    </button>
  );
};
