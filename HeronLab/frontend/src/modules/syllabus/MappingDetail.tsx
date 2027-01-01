import React, { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { api, type MaterialItemDetail } from "../../api";
import type { CoverageHit, MappingStatus } from "./api";
import { MarkdownBody } from "../../components/MarkdownReader";
import { ModalDialog } from "../../components/ModalDialog";
import { PageImageModal, type PageRef } from "../../components/PageImage";
import { useI18n } from "../../i18n";
import { formatEvidenceDetail, mappingStatusBadgeClass } from "./PointEvidence";

type OpenSource = (moduleId: string, containerId: string) => void;

/** What one mapping points at, read from the source as it is now. */
function useDetail(hit: CoverageHit) {
  const [state, setState] = useState<{ detail?: MaterialItemDetail; error?: string }>({});
  const level = hit.match_level || hit.level;
  useEffect(() => {
    let cancelled = false;
    setState({});
    api
      .getMaterialItemDetail({
        source_type: hit.source_type || "",
        match_level: level,
        container: hit.workspace_id,
        item: hit.source_id || "",
      })
      .then((detail) => !cancelled && setState({ detail }))
      .catch(
        (err: unknown) =>
          !cancelled && setState({ error: err instanceof Error ? err.message : String(err) })
      );
    return () => {
      cancelled = true;
    };
  }, [hit.source_type, hit.source_id, hit.workspace_id, level]);
  return state;
}

function titleOf(hit: CoverageHit, detail?: MaterialItemDetail): string {
  return detail?.title || formatEvidenceDetail(hit).primary;
}

export interface MaterialPageOpenRef {
  workspaceId: string;
  title: string;
  page: number;
  find?: string;
}

const Body: React.FC<{
  hit: CoverageHit;
  detail?: MaterialItemDetail;
  error?: string;
  onOpenPage?: (ref: MaterialPageOpenRef) => void;
}> = ({ hit, detail, error, onOpenPage }) => {
  const { t } = useI18n();
  const [source, setSource] = useState<PageRef | null>(null);
  const status = (hit.status || "suggested") as MappingStatus;
  const auto = status === "confirmed" && hit.evidence?.confirmed_by === "auto";
  const pages: unknown = hit.evidence?.pages;
  // Without the item, the mapping still says where it was.
  const page = detail?.page || Number(Array.isArray(pages) ? pages[0] : 0) || 0;
  const chapter = detail?.chapter_no || hit.chapter_no || "";
  const updated = Boolean(
    detail?.version && hit.source_version && detail.version !== hit.source_version
  );
  const bookTitle = detail?.container_title || hit.book_title || hit.workspace_id;
  const open = () => {
    if (onOpenPage) {
      onOpenPage({ workspaceId: hit.workspace_id, title: bookTitle, page });
    } else {
      setSource({ workspaceId: hit.workspace_id, page });
    }
  };
  const note = typeof hit.evidence?.note === "string" ? hit.evidence.note : "";

  return (
    <>
      <div className="syl-detail-where muted">
        <span>{detail?.container_title || hit.book_title}</span>
        {chapter && <span>· {t("syllabus.detail.chapter", { chapter })}</span>}
        {page > 0 && (
          <button type="button" className="syl-detail-page" onClick={open}>
            {t("syllabus.detail.page", { page })}
          </button>
        )}
        <span className={mappingStatusBadgeClass(status)}>
          {t(`syllabus.mapping.status.${auto ? "auto" : status}`)}
        </span>
      </div>
      {updated && <div className="syl-detail-notice">{t("syllabus.detail.updated")}</div>}
      {error && (
        <>
          <div className="syl-detail-notice">{error}</div>
          {note && <MarkdownBody className="md-inline" markdown={note} />}
        </>
      )}
      {!detail && !error && <div className="muted">{t("common.loading")}</div>}
      {detail?.sections.map((section) => (
        <section key={section.key}>
          <strong>{t(`syllabus.detail.${section.key}`)}</strong>
          <MarkdownBody className="md-inline" markdown={section.markdown} />
        </section>
      ))}
      {page > 0 && (
        <button type="button" className="syl-ev-btn syl-detail-image" onClick={open}>
          {t("syllabus.detail.image")}
        </button>
      )}
      {source &&
        createPortal(<PageImageModal source={source} onClose={() => setSource(null)} />, document.body)}
    </>
  );
};

/** The card beside a point on the map. */
export const MappingCard: React.FC<{
  hit: CoverageHit;
  onClose: () => void;
  onOpenSource: OpenSource;
  onOpenPage?: (ref: MaterialPageOpenRef) => void;
}> = ({ hit, onClose, onOpenSource, onOpenPage }) => {
  const { t } = useI18n();
  const { detail, error } = useDetail(hit);
  const title = titleOf(hit, detail);
  return (
    <div
      className="kg-reader syl-detail-card"
      role="region"
      aria-label={title}
      onKeyDown={(e) => {
        if (e.key !== "Escape") return;
        e.stopPropagation();
        onClose();
      }}
    >
      <div className="kg-reader-bar">
        <strong className="kg-reader-title" title={title}>
          {title}
        </strong>
        {detail && (
          <button
            type="button"
            className="kg-reader-btn"
            onClick={() => onOpenSource(detail.module, hit.workspace_id)}
          >
            {t("syllabus.detail.open")}
          </button>
        )}
        <button
          type="button"
          className="kg-reader-btn"
          aria-label={t("common.close")}
          title={t("common.close")}
          onClick={onClose}
        >
          ×
        </button>
      </div>
      <div className="kg-reader-body syl-point-panel syl-detail-body">
        <Body hit={hit} detail={detail} error={error} onOpenPage={onOpenPage} />
      </div>
    </div>
  );
};

/** The same in a window, for the list of points. */
export const MappingDialog: React.FC<{
  hit: CoverageHit;
  onClose: () => void;
  onOpenSource: OpenSource;
}> = ({ hit, onClose, onOpenSource }) => {
  const { t } = useI18n();
  const { detail, error } = useDetail(hit);
  return (
    <ModalDialog open title={titleOf(hit, detail)} onClose={onClose}>
      <div className="syl-point-panel syl-detail-body">
        <Body hit={hit} detail={detail} error={error} />
        {detail && (
          <button
            type="button"
            className="syl-ev-btn"
            onClick={() => onOpenSource(detail.module, hit.workspace_id)}
          >
            {t("syllabus.detail.open")}
          </button>
        )}
      </div>
    </ModalDialog>
  );
};
