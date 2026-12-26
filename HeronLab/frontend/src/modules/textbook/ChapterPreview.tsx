import React from "react";
import { useI18n } from "../../i18n";
import { ContentsImage } from "./ContentsReader";

/** The chapter row last chosen; ``turn`` grows with each choice so the preview jumps back to it. */
export interface Picked {
  index: number;
  turn: number;
}

/** Beside the chapter table: the chosen chapter's first page, else the contents pages. */
export const ChapterPreview: React.FC<{
  workspaceId: string;
  chapter?: any;
  turn: number;
  offset: number;
  pageCount: number;
  contentsPages: number[];
  onShowContents: () => void;
  /** The user turned to another page. */
  onTurnPage?: () => void;
}> = ({ workspaceId, chapter, turn, offset, pageCount, contentsPages, onShowContents, onTurnPage }) => {
  const { t } = useI18n();
  if (!chapter) {
    return (
      <div className="chapter-preview">
        <div className="chapter-preview-note">{t("textbook.preview.hint")}</div>
        <ContentsImage
          workspaceId={workspaceId}
          pages={contentsPages}
          pageCount={pageCount}
          onUserPage={onTurnPage}
          wheelTurns
        />
      </div>
    );
  }
  const printed = Number(chapter.start_page);
  const wanted = Number(chapter.pdf_start) || printed + offset;
  const page = Math.min(Math.max(wanted, 1), pageCount || wanted);
  const key = chapter.pdf_start ? "recordedAt" : page === wanted ? "guessedAt" : "outside";
  const note = t(`textbook.preview.${key}`)
    .replace("{no}", String(chapter.chapter_no))
    .replace(/\{printed\}/g, String(printed))
    .replace("{offset}", String(offset))
    .replace("{pdf}", String(wanted));
  return (
    <div className="chapter-preview">
      <div className="chapter-preview-note" role="status">
        <span>{note}</span>
        {contentsPages.length > 0 && (
          <button type="button" onClick={onShowContents}>
            {t("textbook.preview.contents")}
          </button>
        )}
      </div>
      <ContentsImage
        key={`${turn}-${page}`}
        workspaceId={workspaceId}
        pages={[page]}
        pageCount={pageCount}
        onUserPage={onTurnPage}
        wheelTurns
      />
    </div>
  );
};
