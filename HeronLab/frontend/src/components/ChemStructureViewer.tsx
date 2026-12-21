import React, { useMemo } from "react";
import { useI18n } from "../i18n";
import { renderChemToSvg, type ChemSpec } from "../utils/chemRenderer";

export interface ChemStructureViewerProps {
  smiles?: string;
  molfile?: string;
  idcode?: string;
  label?: string;
  alt?: string;
  compact?: boolean;
  className?: string;
}

export const ChemStructureViewer: React.FC<ChemStructureViewerProps> = ({
  smiles,
  molfile,
  idcode,
  label,
  alt,
  compact = false,
  className = "",
}) => {
  const { lang } = useI18n();
  const spec: ChemSpec = useMemo(
    () => ({ smiles, molfile, idcode, label }),
    [smiles, molfile, idcode, label]
  );

  const rendered = useMemo(
    () => renderChemToSvg(spec, { compact }),
    [spec, compact]
  );

  if (!rendered) {
    return (
      <div className={`heron-chem-error ${className}`.trim()} role="alert">
        {lang === "zh" ? "化学结构式解析失败" : "Failed to render chemical structure"}
      </div>
    );
  }

  return (
    <div
      className={`heron-chem-viewer${compact ? " heron-chem-viewer--compact" : ""} ${className}`.trim()}
      role="img"
      aria-label={alt || label || "Chemical structure"}
    >
      <div
        className="heron-chem-svg-host"
        dangerouslySetInnerHTML={{ __html: rendered.svg }}
      />
      {label && !compact && <div className="heron-chem-caption">{label}</div>}
    </div>
  );
};
