import React, { useEffect, useState } from "react";
import { api } from "../../api";
import { useI18n } from "../../i18n";

interface Props {
  workspaceId: string;
  ocrProfileId: string;
  hasModel: boolean;
  busy: boolean;
  /** First and last PDF page of the contents, once found or read. */
  found: number[];
  /** Whether to show those two pages here; with a chapter table they stand beside it. */
  preview: boolean;
  onStarted: () => void;
  onError: (message: string) => void;
}

/** Two steps for a scanned book: find its contents pages, then turn them into chapters. */
export const ContentsReader: React.FC<Props> = ({
  workspaceId,
  ocrProfileId,
  hasModel,
  busy,
  found,
  preview,
  onStarted,
  onError,
}) => {
  const { t } = useI18n();
  const [first, setFirst] = useState("");
  const [last, setLast] = useState("");

  useEffect(() => {
    setFirst(found[0] ? String(found[0]) : "");
    setLast(found[1] ? String(found[1]) : "");
  }, [workspaceId, found[0], found[1]]);

  const run = async (action: () => Promise<unknown>) => {
    try {
      await action();
      onStarted();
    } catch (e) {
      onError(e instanceof Error ? e.message : String(e));
    }
  };
  const ready = !busy && Boolean(ocrProfileId);
  const range = Number(first) > 0 && Number(last) >= Number(first);

  return (
    <div style={{ marginBottom: 10 }}>
      <div className="map-row">
        <button type="button" disabled={!ready} onClick={() => void run(() => api.findContents(workspaceId, ocrProfileId))}>
          {t("textbook.contents.find")}
        </button>
        <span>{t("textbook.contents.pages")}</span>
        <input
          type="number"
          min={1}
          style={{ width: 90 }}
          aria-label={t("textbook.contents.first")}
          value={first}
          onChange={(e) => setFirst(e.target.value)}
        />
        <span>–</span>
        <input
          type="number"
          min={1}
          style={{ width: 90 }}
          aria-label={t("textbook.contents.last")}
          value={last}
          onChange={(e) => setLast(e.target.value)}
        />
        <span>{t("textbook.contents.pagesEnd")}</span>
        <button
          type="button"
          disabled={!ready || !hasModel || !range}
          onClick={() => void run(() => api.readContents(workspaceId, Number(first), Number(last), ocrProfileId))}
        >
          {t("textbook.contents.read")}
        </button>
      </div>
      {!hasModel && <div className="status-inline status-inline--error">{t("textbook.contents.noModel")}</div>}
      {preview && range && (
        <div className="map-cols" style={{ marginTop: 8 }}>
          <ContentsImage workspaceId={workspaceId} pages={[Number(first)]} />
          <ContentsImage workspaceId={workspaceId} pages={[Number(last)]} />
        </div>
      )}
    </div>
  );
};

/** The contents pages of the PDF, to check the chapter table against. */
export const ContentsImage: React.FC<{ workspaceId: string; pages: number[] }> = ({ workspaceId, pages }) => {
  const { t } = useI18n();
  const [page, setPage] = useState(pages[0]);
  const [image, setImage] = useState("");

  useEffect(() => setPage(pages[0]), [workspaceId, pages[0]]);
  useEffect(() => {
    let current = true;
    setImage("");
    api
      .getPdfPageImage(workspaceId, page)
      .then((r) => current && setImage(r.image))
      .catch(() => undefined);
    return () => {
      current = false;
    };
  }, [workspaceId, page]);

  return (
    <div>
      <div className="page-image-bar">
        <button type="button" disabled={page <= 1} onClick={() => setPage(page - 1)}>
          ‹
        </button>
        <span>{t("textbook.contents.pdfPage").replace("{page}", String(page))}</span>
        <button type="button" onClick={() => setPage(page + 1)}>
          ›
        </button>
      </div>
      <div className="page-image-scroll">
        {image && <img src={image} alt={`PDF ${page}`} style={{ display: "block", width: "100%" }} />}
      </div>
    </div>
  );
};
