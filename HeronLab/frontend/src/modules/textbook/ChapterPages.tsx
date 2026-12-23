import React from "react";
import { useI18n } from "../../i18n";
import { ContentsImage } from "./ContentsReader";

export interface PdfRange {
  pdf_start?: number;
  pdf_end?: number;
}

export interface Unlocated extends PdfRange {
  /** The printed first and last page the search was for. */
  pages: [number, number];
}

/** The unmatched result for a row, unless the row's pages were changed since. */
export const unmatched = (row: any, all: Record<string, Unlocated>): Unlocated | undefined => {
  const lost = all[String(row.chapter_no)];
  if (row.recognized || !lost) return undefined;
  return lost.pages[0] === row.start_page && lost.pages[1] === row.end_page ? lost : undefined;
};

/** What the row says, else what the page numbers led to. */
export const pdfRange = (row: PdfRange, found: PdfRange): PdfRange => ({
  pdf_start: row.pdf_start ?? found.pdf_start,
  pdf_end: row.pdf_end ?? found.pdf_end,
});

/** First and last PDF page of a chapter whose page numbers could not be matched. */
export const ChapterPages: React.FC<{
  workspaceId: string;
  pageCount: number;
  range: PdfRange;
  onChange: (range: PdfRange) => void;
}> = ({ workspaceId, pageCount, range, onChange }) => {
  const { t } = useI18n();
  const field = (key: keyof PdfRange, label: string) => (
    <div>
      <label className="map-row" style={{ marginBottom: 6 }}>
        <span>{label}</span>
        <input
          type="number"
          min={1}
          style={{ width: 90 }}
          value={range[key] || ""}
          onChange={(e) => onChange({ ...range, [key]: Number(e.target.value) || 0 })}
        />
      </label>
      {!!range[key] && <ContentsImage workspaceId={workspaceId} pages={[range[key] as number]} pageCount={pageCount} />}
    </div>
  );
  return (
    <div>
      <div className="status-inline status-inline--error">{t("textbook.stepB2.unlocated")}</div>
      <div className="map-cols">
        {field("pdf_start", t("textbook.stepB2.pdfFirst"))}
        {field("pdf_end", t("textbook.stepB2.pdfLast"))}
      </div>
    </div>
  );
};
