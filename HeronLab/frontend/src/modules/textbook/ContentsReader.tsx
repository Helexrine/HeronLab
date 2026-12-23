import React, { useEffect, useState } from "react";
import { api } from "../../api";
import { useI18n } from "../../i18n";

interface Props {
  workspaceId: string;
  ocrProfileId: string;
  hasModel: boolean;
  busy: boolean;
  onStarted: () => void;
  onError: (message: string) => void;
}

/** Reads the chapters of a scanned book from its printed contents pages. */
export const ContentsReader: React.FC<Props> = ({
  workspaceId,
  ocrProfileId,
  hasModel,
  busy,
  onStarted,
  onError,
}) => {
  const { t } = useI18n();
  const [first, setFirst] = useState("");
  const [last, setLast] = useState("");

  const start = async () => {
    try {
      await api.readContents(workspaceId, Number(first) || null, Number(last) || null, ocrProfileId);
      onStarted();
    } catch (e) {
      onError(e instanceof Error ? e.message : String(e));
    }
  };

  return (
    <div style={{ marginBottom: 10 }}>
      <div className="map-row">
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
        <button type="button" disabled={busy || !hasModel || !ocrProfileId} onClick={() => void start()}>
          {t("textbook.contents.read")}
        </button>
        <span className="muted">{t("textbook.contents.auto")}</span>
      </div>
      {!hasModel && <div className="status-inline status-inline--error">{t("textbook.contents.noModel")}</div>}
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
