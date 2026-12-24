import type { Translate } from "../../i18n";

export function seriesName(series: string, t: Translate): string {
  const [year, month] = series.split("-");
  if (month === "06") return t("papers.seriesJune", { year });
  if (month === "10" || month === "11") return t("papers.seriesOctober", { year });
  return t("papers.seriesOther", { year, month: Number(month) });
}

/** "01" → "Paper 1", "31" → "Paper 31", matching the codes printed on the papers. */
export function paperShortName(code: string): string {
  return /^\d+$/.test(code) ? `Paper ${Number(code)}` : code;
}

/** A set's own title, or for exam papers the sitting and the paper. */
export function setName(set: { title: string; series: string; paper_code: string }, t: Translate): string {
  if (set.title) return set.title;
  return `${seriesName(set.series, t)} · ${paperShortName(set.paper_code)}`;
}
