import React, { useEffect, useState } from "react";
import { api, type PageImageData } from "../api";
import { ZoomPane } from "./framework/ZoomPane";
import { ModalDialog } from "./ModalDialog";
import { useMappingText } from "./mappingText";
import "./mapping.css";

/** A page of the original book, with the places of `find` outlined. */
export const PageImage: React.FC<{
  workspaceId: string;
  page: number;
  find?: string;
  onPage: (page: number) => void;
}> = ({ workspaceId, page, find = "", onPage }) => {
  const mt = useMappingText();
  const [data, setData] = useState<PageImageData | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    setData(null);
    setError("");
    api
      .getMaterialPage(workspaceId, page, find)
      .then((next) => !cancelled && setData(next))
      .catch((e) => !cancelled && setError(e instanceof Error ? e.message : String(e)));
    return () => {
      cancelled = true;
    };
  }, [workspaceId, page, find]);

  return (
    <div className="page-image">
      <div className="page-image-bar">
        <button type="button" onClick={() => onPage(page - 1)} aria-label="previous page">
          ‹
        </button>
        <strong>{mt("pageNo", { page })}</strong>
        <button type="button" onClick={() => onPage(page + 1)} aria-label="next page">
          ›
        </button>
      </div>
      {error && <div className="muted">{error}</div>}
      <ZoomPane focusKey={data}>
        {data && (
          <>
            <img src={data.image} alt={mt("pageNo", { page: data.page })} />
            {data.boxes.map(([x0, y0, x1, y1], i) => (
              <span
                key={i}
                className="page-image-box"
                style={{
                  left: `${x0 * 100}%`,
                  top: `${y0 * 100}%`,
                  width: `${(x1 - x0) * 100}%`,
                  height: `${(y1 - y0) * 100}%`,
                }}
              />
            ))}
          </>
        )}
      </ZoomPane>
    </div>
  );
};

export interface PageRef {
  workspaceId: string;
  page: number;
  find?: string;
}

/** A compact clickable preview of a page with `find` outlined. */
export const PageThumb: React.FC<{
  workspaceId: string;
  page: number;
  find?: string;
  label?: string;
  onOpen: (ref: PageRef) => void;
}> = ({ workspaceId, page, find = "", label, onOpen }) => {
  const mt = useMappingText();
  const [data, setData] = useState<PageImageData | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    setData(null);
    setError("");
    api
      .getMaterialPage(workspaceId, page, find)
      .then((next) => !cancelled && setData(next))
      .catch((e) => !cancelled && setError(e instanceof Error ? e.message : String(e)));
    return () => {
      cancelled = true;
    };
  }, [workspaceId, page, find]);

  if (error) return <div className="muted map-thumb-fallback">{error}</div>;
  if (!data) return <div className="muted map-thumb-fallback">…</div>;
  return (
    <button
      type="button"
      className="map-thumb-btn"
      title={label || mt("pageImage")}
      aria-label={label || mt("pageNo", { page: data.page })}
      onClick={() => onOpen({ workspaceId, page: data.page, find })}
    >
      <span className="page-image-sheet">
        <img src={data.image} alt={mt("pageNo", { page: data.page })} />
        {data.boxes.map(([x0, y0, x1, y1], i) => (
          <span
            key={i}
            className="page-image-box"
            style={{
              left: `${x0 * 100}%`,
              top: `${y0 * 100}%`,
              width: `${(x1 - x0) * 100}%`,
              height: `${(y1 - y0) * 100}%`,
            }}
          />
        ))}
      </span>
    </button>
  );
};

/** The page behind a citation link (`#src/<workspace>/<page>`), if the click was on one. */
export function citationAt(event: React.MouseEvent): PageRef | null {
  const link = (event.target as HTMLElement).closest?.('a[href^="#src/"]');
  if (!link) return null;
  event.preventDefault();
  const [, workspaceId, page] = (link.getAttribute("href") || "").split("/");
  return { workspaceId: decodeURIComponent(workspaceId), page: Number(page) };
}

export const PageImageModal: React.FC<{ source: PageRef | null; onClose: () => void }> = ({
  source,
  onClose,
}) => {
  const mt = useMappingText();
  const [page, setPage] = useState(0);
  useEffect(() => setPage(source?.page ?? 0), [source]);
  if (!source || !page) return null;
  return (
    <ModalDialog open title={mt("pageImage")} onClose={onClose}>
      <PageImage
        workspaceId={source.workspaceId}
        page={page}
        find={page === source.page ? source.find : ""}
        onPage={setPage}
      />
    </ModalDialog>
  );
};
