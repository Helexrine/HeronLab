import { useWording, type Wording } from "../../components/mappingText";

const TEXT = {
  review: ["审核归属", "Review homes"],
  reviewExisting: ["审核已有映射", "Review mappings"],
  goReview: ["去审核", "Review"],
  back: ["返回考纲", "Back to the syllabus"],
  pointWord: ["考点", "point"],
  sidebar: ["考点", "Points"],
  onlyPending: ["只看待审", "Only to review"],
  pending: ["待审 {count}", "{count} to review"],
  onlyAuto: ["只看有自动确认的", "Only with auto-confirmed"],
  auto: ["自动确认 {count}", "{count} auto-confirmed"],
  total: ["共 {count} 条材料", "{count} items"],
  empty: ["还没有可审核的映射。", "Nothing to review yet."],
  chooseHint: ["选材料和章节。已经配过的不会再问 AI。", "Choose material. What is mapped already is not asked again."],
  mapped: ["已配 {mapped} 条，待审 {pending}", "{mapped} mapped, {pending} to review"],
  syllabus: ["考纲：{title}", "Syllabus: {title}"],
  route: ["当前路线：{name}", "Route: {name}"],
  allParts: ["全部 Part", "All parts"],
  model: ["映射模型", "Mapping model"],
  defaultModel: ["考纲设置里的映射模型", "The syllabus's mapping model"],
  remap: ["重新让 AI 配（已批准和已驳回的不改）", "Ask the AI again (decisions are kept)"],
  askAndReview: ["让 AI 配并审核", "Ask the AI and review"],
  openReview: ["打开审核", "Open review"],
  recomputeStale: ["只重算待更新的（{count}）", "Recompute out of date ({count})"],
} satisfies Wording;

export const useReviewText = () => useWording(TEXT);
