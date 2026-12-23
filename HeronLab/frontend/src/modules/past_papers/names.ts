import type { Translate } from "../../i18n";

export function seriesName(series: string, t: Translate): string {
  const [year, month] = series.split("-");
  if (month === "06") return t("papers.seriesJune", { year });
  if (month === "10" || month === "11") return t("papers.seriesOctober", { year });
  return t("papers.seriesOther", { year, month: Number(month) });
}

/** "01" → "Paper 1", "31" → "Paper 31", matching the codes printed on the papers. */
export function paperShortName(code: string): string {
  return `Paper ${Number(code)}`;
}
