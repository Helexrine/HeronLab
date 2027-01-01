import React, { useEffect, useRef, useState } from "react";
import { textbookApi } from "./api";
import { useI18n } from "../../i18n";
import { ZoomPane } from "../../components/framework/ZoomPane";
import { ModalDialog } from "../../components/ModalDialog";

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
        <button type="button" disabled={!ready} onClick={() => void run(() => textbookApi.findContents(workspaceId, ocrProfileId))}>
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
          onClick={() => void run(() => textbookApi.readContents(workspaceId, Number(first), Number(last), ocrProfileId))}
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

/** A page of the source PDF, opened at ``pages[0]`` and turned by the arrows or a typed number. */
export const ContentsImage: React.FC<{
  workspaceId: string;
  pages: number[];
  pageCount?: number;
  onUserPage?: () => void;
  /** Scrolling on beyond the end of a page turns to the next one, and back likewise. */
  wheelTurns?: boolean;
}> = ({ workspaceId, pages, pageCount, onUserPage, wheelTurns }) => {
  const { t } = useI18n();
  const [page, setPage] = useState(pages[0]);
  const [typed, setTyped] = useState(String(pages[0]));
  const [image, setImage] = useState("");
  const [popout, setPopout] = useState(false);

  useEffect(() => setPage(pages[0]), [workspaceId, pages[0]]);
  useEffect(() => setTyped(String(page)), [page]);
  const last = pageCount || Number.MAX_SAFE_INTEGER;
  const turnTo = (wanted: number) => {
    onUserPage?.();
    setPage(wanted);
  };
  const root = useRef<HTMLDivElement | null>(null);
  const turned = useRef(0);
  const wheel = useRef<(e: WheelEvent) => void>(() => undefined);
  wheel.current = (e: WheelEvent) => {
    const view = root.current?.querySelector<HTMLElement>(".page-image-scroll");
    if (!view || e.ctrlKey || e.metaKey || !e.deltaY || !view.contains(e.target as Node)) return;
    const down = e.deltaY > 0;
    const atEnd = down ? view.scrollTop + view.clientHeight >= view.scrollHeight - 2 : view.scrollTop <= 0;
    if (!atEnd || (down ? page >= last : page <= 1)) return;
    e.preventDefault();
    // One turn of the wheel sends many events.
    if (Date.now() - turned.current < 500) return;
    turned.current = Date.now();
    view.scrollTop = 0;
    turnTo(page + (down ? 1 : -1));
  };
  // React's own wheel listener cannot keep the window from scrolling.
  useEffect(() => {
    const box = root.current;
    if (!wheelTurns || !box) return;
    const onWheel = (e: WheelEvent) => wheel.current(e);
    box.addEventListener("wheel", onWheel, { passive: false });
    return () => box.removeEventListener("wheel", onWheel);
  }, [wheelTurns]);
  const goToTyped = () => {
    const wanted = Math.min(Math.round(Number(typed)), last);
    if (wanted >= 1 && wanted !== page) turnTo(wanted);
    setTyped(String(wanted >= 1 ? wanted : page));
  };
  useEffect(() => {
    let current = true;
    setImage("");
    textbookApi
      .getPdfPageImage(workspaceId, page)
      .then((r) => current && setImage(r.image))
      .catch(() => undefined);
    return () => {
      current = false;
    };
  }, [workspaceId, page]);

  return (
    <div ref={root}>
      <div className="page-image-bar">
        <button type="button" disabled={page <= 1} onClick={() => turnTo(page - 1)}>
          ‹
        </button>
        <label className="page-image-number">
          <span>{t("textbook.contents.pdfBefore")}</span>
          <input
            type="number"
            min={1}
            max={pageCount}
            aria-label={t("textbook.contents.pdfNumber")}
            value={typed}
            onChange={(e) => setTyped(e.target.value)}
            onBlur={goToTyped}
            onKeyDown={(e) => e.key === "Enter" && goToTyped()}
          />
          <span>
            {pageCount
              ? t("textbook.contents.pdfAfterOf").replace("{count}", String(pageCount))
              : t("textbook.contents.pdfAfter")}
          </span>
        </label>
        <button type="button" disabled={page >= last} onClick={() => turnTo(page + 1)}>
          ›
        </button>
      </div>
      <ZoomPane
        defaultFit="page"
        resizable
        storageKey="heron.textbook.previewHeight"
        extraActions={
          <button type="button" className="zoom-fit-btn" onClick={() => setPopout(true)}>
            {t("textbook.preview.popout")}
          </button>
        }
      >
        {image && <img src={image} alt={`PDF ${page}`} />}
      </ZoomPane>
      {popout && (
        <ModalDialog
          open
          title={`${t("textbook.contents.pdfBefore")} ${page}${t("textbook.contents.pdfAfter")}`}
          className="modal-dialog--wide"
          onClose={() => setPopout(false)}
        >
          <div className="page-image-bar">
            <button type="button" disabled={page <= 1} onClick={() => turnTo(page - 1)}>
              ‹
            </button>
            <strong>
              {t("textbook.contents.pdfBefore")} {page}
              {pageCount
                ? ` ${t("textbook.contents.pdfAfterOf").replace("{count}", String(pageCount))}`
                : t("textbook.contents.pdfAfter")}
            </strong>
            <button type="button" disabled={page >= last} onClick={() => turnTo(page + 1)}>
              ›
            </button>
          </div>
          <ZoomPane defaultFit="page" className="zoom-pane--modal">
            {image && <img src={image} alt={`PDF ${page} modal`} />}
          </ZoomPane>
        </ModalDialog>
      )}
    </div>
  );
};
