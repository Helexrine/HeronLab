import React, { useEffect, useMemo, useRef, useState } from "react";
import { hostBridge } from "../../../api/hostBridge";
import { ChemStructureViewer } from "../../../components/ChemStructureViewer";
import { useI18n } from "../../../i18n";
import {
  extractChemSpecFromPayload,
  parseChemAssetRef,
  type ChemSpec,
} from "../../../utils/chemRenderer";
import { isSvgAssetRef, resolveQuizAssetUrl, sanitizeSvgString } from "./quizAssetUtils";

export interface QuizAssetViewerProps {
  assetRef?: string | null;
  chem?: ChemSpec | null;
  payload?: Record<string, unknown> | null;
  deckId?: string;
  alt?: string;
  compact?: boolean;
  hideErrorRef?: boolean;
}

export const QuizAssetViewer: React.FC<QuizAssetViewerProps> = ({
  assetRef,
  chem,
  payload,
  deckId,
  alt,
  compact = false,
  hideErrorRef = false,
}) => {
  const { t } = useI18n();
  const trimmedRef = (assetRef || "").trim();
  const chemSpec = useMemo(
    () => chem || parseChemAssetRef(trimmedRef) || extractChemSpecFromPayload(payload),
    [chem, trimmedRef, payload]
  );
  const isSvg = !chemSpec && isSvgAssetRef(trimmedRef);

  const svgHostRef = useRef<HTMLDivElement | null>(null);
  const [resolvedUrl, setResolvedUrl] = useState("");
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoadError(false);
    setResolvedUrl("");
    if (svgHostRef.current) {
      svgHostRef.current.innerHTML = "";
    }
    if (chemSpec || !trimmedRef) {
      setLoading(false);
      return;
    }

    setLoading(true);
    hostBridge
      .getBackendUrl()
      .then((base) => {
        if (cancelled) return;
        const url = resolveQuizAssetUrl(trimmedRef, deckId, base);
        if (!url) {
          setLoadError(true);
          setLoading(false);
          return;
        }
        setResolvedUrl(url);
        if (!isSvg) {
          setLoading(false);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setLoadError(true);
          setLoading(false);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [chemSpec, trimmedRef, deckId, isSvg]);

  useEffect(() => {
    if (!isSvg || !resolvedUrl) return;
    let cancelled = false;
    setLoading(true);
    setLoadError(false);

    fetch(resolvedUrl)
      .then(async (res) => {
        if (!res.ok) {
          throw new Error(`HTTP ${res.status}`);
        }
        return res.text();
      })
      .then((rawSvg) => {
        if (cancelled) return;
        const svgEl = sanitizeSvgString(rawSvg, { preserveDimensions: true });
        svgEl.setAttribute("role", "img");
        if (alt) {
          svgEl.setAttribute("aria-label", alt);
        }
        const host = svgHostRef.current;
        if (host) {
          host.innerHTML = "";
          host.appendChild(svgEl);
        }
      })
      .catch(() => {
        if (!cancelled) {
          if (svgHostRef.current) svgHostRef.current.innerHTML = "";
          setLoadError(true);
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [isSvg, resolvedUrl, alt]);

  if (chemSpec) {
    return (
      <div className={`quiz-asset-viewer${compact ? " quiz-asset-viewer--compact" : ""}`}>
        <ChemStructureViewer
          smiles={chemSpec.smiles}
          molfile={chemSpec.molfile}
          idcode={chemSpec.idcode}
          label={chemSpec.label}
          alt={alt}
          compact={compact}
        />
      </div>
    );
  }

  if (!trimmedRef) return null;

  return (
    <div className={`quiz-asset-viewer${compact ? " quiz-asset-viewer--compact" : ""}`}>
      {loadError ? (
        <div className="quiz-asset-error" role="alert">
          <span>{t("quiz.asset.loadFailed")}</span>
          {!hideErrorRef && <span className="muted quiz-asset-error-ref">{trimmedRef}</span>}
        </div>
      ) : isSvg ? (
        <div className="quiz-asset-svg-frame">
          {loading && <div className="muted quiz-asset-loading">{t("common.loading")}</div>}
          <div ref={svgHostRef} className="quiz-asset-svg-host" />
        </div>
      ) : resolvedUrl ? (
        <div className="quiz-asset-img-frame">
          <img
            src={resolvedUrl}
            alt={alt || t("quiz.asset.alt")}
            className="quiz-asset-img"
            loading="lazy"
            decoding="async"
            onError={() => setLoadError(true)}
          />
        </div>
      ) : loading ? (
        <div className="muted quiz-asset-loading">{t("common.loading")}</div>
      ) : null}
    </div>
  );
};
