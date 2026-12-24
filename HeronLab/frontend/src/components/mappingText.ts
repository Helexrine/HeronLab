import { useCallback } from "react";
import { useI18n } from "../i18n";

/** Key to [Chinese, English]; `{name}` is filled in. */
export type Wording = Record<string, [string, string]>;

/** Wording that every mapping page shares. */
export const MAPPING_TEXT = {
  stepD: ["步骤 D · 按小节提取条目", "Step D · Extract items by section"],
  stepDHint: [
    "把原文拆成带页码的条目。条目目前只进知识图谱。",
    "Split the text into page-numbered items. For now they go to the knowledge graph only.",
  ],
  stepCDest: ["这里的知识点用于映射到考纲。", "The knowledge points made here are mapped to syllabuses."],
  mapTo: ["映射到{target}", "Map to {target}"],
  extract: ["提取所选小节（{count}）", "Extract selected ({count})"],
  pick: ["选择", "Pick"],
  section: ["小节", "Section"],
  pages: ["页码", "Pages"],
  status: ["状态", "Status"],
  noSections: ["还没有可提取的小节，请先完成教材数字化。", "No sections yet. Digitize the book first."],
  notExtracted: ["未提取", "Not extracted"],
  partly: ["部分提取", "Partly extracted"],
  extracted: ["已提取 {count} 条", "{count} items"],
  toCheck: ["{count} 处待核对", "{count} to check"],
  check: ["核对", "Check"],
  checkTitle: ["核对识别：{title}", "Check recognition: {title}"],
  checkMeta: ["第 {pages} 页 · {count} 条，{pending} 处待核对", "Pages {pages} · {count} items, {pending} to check"],
  backToSections: ["返回小节列表", "Back to sections"],
  pageImage: ["原书页图", "Original page"],
  pageNo: ["第 {page} 页", "Page {page}"],
  errors: ["可能的识别错误（{count}）", "Possible recognition errors ({count})"],
  noErrors: ["没有发现可能的错误。", "No suspected errors."],
  apply: ["确定", "Apply"],
  items: ["条目", "Items"],
  kind_fact: ["事实", "Fact"],
  kind_reaction: ["反应", "Reaction"],
  kind_data: ["数据", "Data"],
  kind_definition: ["定义", "Definition"],
  kind_method: ["方法", "Method"],
  kind_example: ["例题", "Example"],
  kind_other: ["其他", "Other"],
  kind_kp: ["知识点", "Point"],
  kind_chapter: ["章节", "Chapter"],
  outdated: ["待更新", "Out of date"],
  gone: ["材料已更新", "Material changed"],
  rejectedCount: ["已驳回 {count}", "Rejected {count}"],
  findTarget: ["按编号或名称查找", "Find by number or name"],

  fromBooks: ["从材料映射", "Map from material"],
  startHint: ["选材料和小节。没提取过的会先提取。", "Choose sections. Unextracted ones are extracted first."],
  selected: ["已选 {count} 节，{items} 条", "{count} sections, {items} items"],
  extracting: ["正在提取条目…", "Extracting items…"],
  findSection: ["按标题或编号查找，如 ammonia、15.5", "Find by title or number, e.g. ammonia, 15.5"],
  unread: ["未识别", "Not recognized"],
  ungrouped: ["未分组", "Ungrouped"],
  openRun: ["继续", "Open"],
  forget: ["删除记录", "Forget"],
  settings: ["映射设置", "Mapping settings"],
  nItems: ["{count} 条", "{count}"],
  homes: ["归属 {count}", "Homes {count}"],
  dups: ["重复 {count}", "Duplicates {count}"],
  selectAll: ["全选", "All"],
  homesHint: ["AI 建议归入 {title}，已选 {selected} / {count}", "Suggested for {title}: {selected} / {count} selected"],
  moveOut: ["移出所选", "Remove selected"],
  approve: ["批准所选（{count}）", "Approve ({count})"],
  approved: ["已批准", "Approved"],
  auto: ["自动确认", "Auto-confirmed"],
  onlyAuto: ["只看自动确认的（{count}）", "Only auto-confirmed ({count})"],
  confirm: ["确认所选（{count}）", "Confirm ({count})"],
  reopen: ["恢复待审（{count}）", "Back to review ({count})"],
  byRule: ["按规则处理已有的（{count}）", "Apply the rule to these ({count})"],
  byRuleHint: [
    "有 {count} 条有把握、文字也没有疑问，可以一次确认。",
    "{count} are certain and have no open doubts. They can be confirmed at once.",
  ],
  autoSetting: ["有把握的自动确认", "Confirm certain ones automatically"],
  autoSettingHint: [
    "模型有把握、文字没有待核对的地方、材料没有变过，才会自动确认。随时可以恢复待审。",
    "Only if the model is certain, the text has no open doubts and the material has not changed. You can always take it back.",
  ],
  type: ["类型", "Type"],
  item: ["条目", "Item"],
  source: ["出处", "Source"],
  alsoIn: ["同时归入", "Also in"],
  changeHome: ["改归属", "Move"],
  flagged: ["识别待核对", "Unchecked"],
  unassigned: ["没有归属（{count}）", "Unassigned ({count})"],
  moveTo: ["归入…", "Move to…"],
  newTarget: ["新建{target}", "New {target}"],
  targetName: ["{target}名称", "Name of the {target}"],
  drop: ["不收", "Discard"],
  dropped: ["已不收", "Discarded"],
  restore: ["恢复", "Restore"],
  dupHint: ["AI 建议 {count} 组重复，已选 {selected} 组。没批准的按各自独立处理。", "{count} suggested groups, {selected} selected. Unapproved items stay separate."],
  same: ["相同", "Same"],
  differs: ["数值不同", "Values differ"],
  sameHint: ["写一次，标两个出处", "Written once, both sources cited"],
  differsHint: ["数值并列，不替你选", "Values shown side by side"],
  notDup: ["不是重复", "Not a duplicate"],
  makeDiffers: ["改为数值不同", "Mark as differing"],
  makeSame: ["改为相同", "Mark as same"],
  rejected: ["不是重复", "Rejected"],
  noDups: ["这里没有重复条目。", "No duplicates here."],
  s_item: ["提取条目", "Extract items"],
  model: ["模型", "Model"],
  prompt: ["提示词", "Prompt"],
  restoreDefault: ["恢复默认", "Restore default"],
  changed: ["已修改", "changed"],
  firstModel: ["默认（模型池第一个）", "Default (first in pool)"],
  promptNote: ["返回格式和出处检查由程序固定，不会因为修改提示词而失效。", "The answer format and source checks are fixed by the program."],
  checkFirst: ["先核对文字", "Check the text first"],
  seeChanges: ["看改动", "See changes"],
  closeCheck: ["收起", "Close"],
  skipped: ["跳过了 {count} 条：先核对文字，才能批准。", "Skipped {count}: check their text before approving."],
} satisfies Wording;

export type MappingTextKey = keyof typeof MAPPING_TEXT;

/** Looks up the wording of a page in the chosen language. */
export function useWording<T extends Wording>(wording: T) {
  const { lang } = useI18n();
  return useCallback(
    (key: keyof T, params: Record<string, string | number> = {}) =>
      wording[key][lang === "zh" ? 0 : 1].replace(/\{(\w+)\}/g, (_m, name: string) => String(params[name] ?? "")),
    [lang, wording]
  );
}

export const useMappingText = () => useWording(MAPPING_TEXT);
