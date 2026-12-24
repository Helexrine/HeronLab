import React from "react";
import { useI18n } from "../../i18n";
import type { PdfRange } from "./ChapterPages";

/** Fields of a chapter row that recognition may fill in while the table is being edited. */
const PDF_FIELDS = ["pdf_start", "pdf_end", "pdf_source"];

const edited = (row: any) =>
  JSON.stringify(Object.entries(row).filter(([k, v]) => k !== "recognized" && v !== undefined).sort());

/**
 * The chapter table after a job changed it on disk. Unsaved edits stay; only what was
 * recognized is taken over, and only for rows whose printed pages are unchanged.
 */
export function mergeToc(draft: any[], before: any[], disk: any[]): any[] {
  if (draft.length === before.length && draft.every((row, i) => edited(row) === edited(before[i]))) return disk;
  const find = (rows: any[], row: any) => rows.find((r) => String(r.chapter_no) === String(row.chapter_no));
  return draft.map((row) => {
    const now = find(disk, row);
    if (!now || now.start_page !== row.start_page || now.end_page !== row.end_page) return row;
    const old = find(before, row);
    const typed = PDF_FIELDS.some((k) => row[k] !== old?.[k]);
    const next = { ...row, recognized: now.recognized };
    if (!typed || now.recognized) PDF_FIELDS.forEach((k) => (next[k] = now[k]));
    return next;
  });
}

/** First and last page of a chapter, two numbers in one cell. */
export const PageRange: React.FC<{
  label: string;
  values: [number | undefined, number | undefined];
  placeholders?: [number, number];
  readOnly?: boolean;
  onChange: (at: 0 | 1, value: number | undefined) => void;
}> = ({ label, values, placeholders, readOnly, onChange }) => (
  <div className="toc-range">
    {([0, 1] as const).map((at) => (
      <React.Fragment key={at}>
        {at === 1 && <span aria-hidden="true">–</span>}
        <input
          type="number"
          aria-label={`${label} ${at + 1}`}
          value={values[at] ?? ""}
          placeholder={placeholders ? String(placeholders[at]) : undefined}
          readOnly={readOnly}
          onChange={(e) => onChange(at, e.target.value === "" ? undefined : Number(e.target.value))}
        />
      </React.Fragment>
    ))}
  </div>
);

/** The PDF pages of a chapter. Grey numbers are a guess from the default offset and are not saved. */
export const PdfPages: React.FC<{
  row: any;
  range: PdfRange;
  offset: number;
  onChange: (patch: PdfRange & { pdf_source: "user" }) => void;
}> = ({ row, range, offset, onChange }) => {
  const { t } = useI18n();
  const complete = Boolean(range.pdf_start && range.pdf_end);
  return (
    <>
      <PageRange
        label={`${row.chapter_no} ${t("textbook.stepB2.col.pdf")}`}
        values={[range.pdf_start, range.pdf_end]}
        placeholders={[Number(row.start_page) + offset, Number(row.end_page) + offset]}
        readOnly={Boolean(row.recognized)}
        onChange={(at, value) =>
          onChange({
            pdf_start: range.pdf_start,
            pdf_end: range.pdf_end,
            [at === 0 ? "pdf_start" : "pdf_end"]: value,
            pdf_source: "user",
          })
        }
      />
      {complete && (
        <span className="muted toc-range-note">
          {t(row.pdf_source === "user" ? "textbook.stepB2.pdfYours" : "textbook.stepB2.pdfChecked")}
        </span>
      )}
    </>
  );
};
