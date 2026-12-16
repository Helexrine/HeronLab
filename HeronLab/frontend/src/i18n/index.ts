import React, { createContext, useContext } from "react";
import type { AppLanguage } from "../settings/appSettings";

const zh = {
  // Brand & Topbar
  "brand.subtitle": "学习工作台",
  "nav.settings": "设置",
  "tab.textbook": "教材解构",

  // Common
  "common.yes": "是",
  "common.no": "否",
  "common.save": "保存",
  "common.cancel": "取消",
  "common.close": "关闭",
  "common.delete": "删除",
  "common.remove": "移除",
  "common.refresh": "刷新",
  "common.loading": "加载中...",
  "common.confirm": "确认",
  "common.status": "状态",
  "common.actions": "操作",
  "common.test": "测试",
  "common.testing": "测试中...",

  // Settings Modal
  "settings.title": "设置",
  "settings.tab.general": "通用",
  "settings.tab.theme": "主题",
  "settings.tab.storage": "存储",
  "settings.tab.llm": "LLM 模型池",

  // General Tab
  "settings.language.title": "界面语言",
  "settings.language.zh": "中文（简体）",
  "settings.language.en": "English",

  // Theme Tab
  "settings.theme.modeTitle": "昼夜模式",
  "settings.theme.system": "跟随系统",
  "settings.theme.day": "白天 · 景泰蓝",
  "settings.theme.night": "夜间 · 深夜钴蓝",
  "settings.theme.dayShort": "白天",
  "settings.theme.nightShort": "夜间",
  "settings.fonts.title": "字体设置",
  "settings.fonts.reset": "恢复默认字体",
  "settings.fonts.resetConfirmTitle": "恢复默认字体",
  "settings.fonts.resetConfirmMsg": "是否确认恢复默认字体？",
  "settings.fonts.role.heading": "标题字体",
  "settings.fonts.role.ui": "界面字体",
  "settings.fonts.role.badge": "徽章字体",
  "settings.fonts.role.mono": "等宽代码字体",
  "settings.fonts.enLabel": "英文字体",
  "settings.fonts.zhLabel": "中文字体",
  "fontPicker.presets": "推荐预设",
  "fontPicker.localToggle": "本机已安装字体",
  "fontPicker.loading": "正在读取本机字体...",
  "fontPicker.searchPlaceholder": "搜索本机字体...",
  "fontPicker.empty": "未找到匹配的字体",

  // Storage Tab
  "settings.storage.title": "母数据目录与 Obsidian 知识库",
  "settings.storage.dataRoot": "Heron 母数据目录（workspaces/ 与 heron.db）",
  "settings.storage.vaultPath": "Obsidian 知识库根目录（留空则仅保存在本地）",
  "settings.storage.vaultPlaceholder": "例如 D:\\Obsidian\\StudyVault",
  "settings.storage.saveBtn": "保存并初始化目录",
  "settings.storage.saved": "存储与 Obsidian 路径已保存。",
  "settings.storage.vaultReady": "已就绪",
  "settings.storage.vaultCreate": "保存时自动创建",
  "settings.storage.vaultUnset": "未配置",

  // LLM Tab
  "settings.llm.title": "全局 LLM API 模型池（OpenAI 兼容）",
  "settings.llm.name": "配置名称",
  "settings.llm.namePlaceholder": "例如 DeepSeek-V3 / Gemini-2.5-Pro",
  "settings.llm.model": "模型 ID",
  "settings.llm.modelPlaceholder": "例如 deepseek-chat / gemini-2.5-pro",
  "settings.llm.baseUrl": "Base URL",
  "settings.llm.apiKey": "API Key",
  "settings.llm.maxConcurrency": "最大并发数",
  "settings.llm.supportsVision": "支持视觉（可用于 VLM OCR）",
  "settings.llm.addBtn": "添加模型配置",
  "settings.llm.added": "已添加 LLM 模型配置。",
  "settings.llm.empty": "暂未配置任何 LLM 模型。",
  "settings.llm.col.name": "名称",
  "settings.llm.col.model": "模型",
  "settings.llm.col.baseUrl": "地址",
  "settings.llm.col.key": "密钥",
  "settings.llm.col.vision": "视觉",
  "settings.llm.col.concurrency": "并发",
  "settings.llm.deleteConfirmTitle": "删除模型配置",
  "settings.llm.deleteConfirmMsg": "确定要删除该 LLM 模型配置吗？",

  // Textbook Workbench — Left Sidebar
  "textbook.workspaces": "教材工作区",
  "textbook.sort.default": "默认",
  "textbook.sort.time": "时间",
  "textbook.sort.name": "名称",
  "textbook.newWorkspace": "新建",
  "textbook.subjectPlaceholder": "学科（如 AL-Mathematics）",
  "textbook.titlePlaceholder": "教材名称（如 Pure Math Year 2）",
  "textbook.createBtn": "创建工作区",
  "textbook.emptyWorkspaces": "暂无工作区，点击右上角 + 创建。",
  "textbook.selectPrompt": "请在左侧选择或新建一个教材工作区。",

  // Textbook Workbench — Header & Actions
  "textbook.toolSettings": "教材设置",
  "textbook.syncObsidian": "同步到 Obsidian",
  "textbook.openMapObsidian": "在 Obsidian 打开地图",

  // Textbook Steps
  "textbook.stepA.title": "步骤 A · 考纲数字化",
  "textbook.stepA.points": "已提取考点",
  "textbook.stepA.upload": "上传考纲 PDF / Markdown",
  "textbook.stepA.localPlaceholder": "或粘贴本地路径 (.pdf / .md / middle_json.json)",
  "textbook.importLocal": "本地导入",

  "textbook.stepB.title": "步骤 B · 教材全文数字化",
  "textbook.stepB.pages": "页数",
  "textbook.stepB.chapters": "章节数",
  "textbook.stepB.pageOffset": "页码偏移 (PDF - 印刷页)",
  "textbook.stepB.upload": "上传教材 PDF / MD / middle_json",
  "textbook.stepB.localPlaceholder": "或粘贴本地路径（如 D:\\StudyLab\\...\\middle_json.json）",

  "textbook.stepB2.title": "步骤 B2 · 确认目录并切分章节",
  "textbook.stepB2.addRow": "+ 新增章节",
  "textbook.stepB2.confirmSlice": "确认目录并生成粗粒度映射",
  "textbook.stepB2.empty": "请先导入教材，或手动添加章节行。",
  "textbook.stepB2.col.ch": "章号",
  "textbook.stepB2.col.title": "章节标题",
  "textbook.stepB2.col.start": "起始页",
  "textbook.stepB2.col.end": "结束页",
  "textbook.stepB2.removeConfirmTitle": "移除目录章节",
  "textbook.stepB2.removeConfirmMsg": "确定要从当前目录草稿中移除该章节吗？",

  "textbook.stepC.title": "步骤 C · 按需章节精炼工作台",
  "textbook.stepC.preset": "提取预设（英文输出）",
  "textbook.stepC.feedback": "实时学习反馈 / 结构微调（可选）",
  "textbook.stepC.feedbackPlaceholder": "例如：展开每个分部积分推导步骤，并为每个公式附带 2 道例题",
  "textbook.stepC.refineBtn": "精炼所选章节",
  "textbook.stepC.col.pick": "选择",
  "textbook.stepC.col.ch": "章",
  "textbook.stepC.col.title": "标题",
  "textbook.stepC.col.pages": "页码",
  "textbook.stepC.col.status": "状态",
  "textbook.stepC.col.ver": "版本 / 知识点",
  "textbook.stepC.col.preset": "所用预设",
  "textbook.stepC.col.preview": "预览",
  "textbook.stepC.viewMd": "查看 MD",
  "textbook.stepC.openObsidian": "在 Obsidian 打开",
  "textbook.stepC.notRefined": "（该章节尚未精炼）",

  "textbook.stepD.title": "步骤 D · 渐进式考纲-教材映射大纲",
  "textbook.stepD.rebuild": "重建映射",
  "textbook.stepD.covered": "已覆盖考点",
  "textbook.stepD.uncovered": "教材未覆盖",
  "textbook.stepD.beyond": "超纲知识点",
  "textbook.stepD.empty": "（切分目录并解析考纲后，此处将显示映射大纲。）",

  "textbook.jobs.title": "后台任务与日志",
  "textbook.jobs.empty": "当前工作区尚无后台任务记录。",

  // Textbook Settings Modal
  "textbook.settings.title": "教材工具设置",
  "textbook.settings.ocrTitle": "1. OCR 引擎配置",
  "textbook.settings.ocrProvider": "当前 OCR 引擎",
  "textbook.settings.ocrMineru": "本地 MinerU 服务（推荐本地 GPU）",
  "textbook.settings.ocrVlm": "视觉大模型 API OCR（将 PDF 渲染为图片）",
  "textbook.settings.ocrManual": "仅手动导入（已有 .md / middle_json.json）",
  "textbook.settings.mineruExe": "MinerU 可执行文件路径",
  "textbook.settings.host": "主机",
  "textbook.settings.port": "端口",
  "textbook.settings.tier": "档位",
  "textbook.settings.checkMineru": "检测 MinerU 状态",
  "textbook.settings.vlmProfile": "视觉模型配置",
  "textbook.settings.selectProfile": "-- 选择模型配置 --",
  "textbook.settings.renderDpi": "渲染 DPI",
  "textbook.settings.routingTitle": "2. 角色模型路由（来自全局模型池）",
  "textbook.settings.tocModel": "考纲与目录提取模型",
  "textbook.settings.chapterModel": "章节精炼 Sub-agent 模型",
  "textbook.settings.mappingModel": "考纲映射模型",
  "textbook.settings.concurrency": "章节并发数",
  "textbook.settings.saveRouting": "保存 OCR 与模型路由",
  "textbook.settings.presetsTitle": "3. 英文提取预设（Prompt 模板）",
  "textbook.settings.newPreset": "+ 新建预设",
  "textbook.settings.presetId": "预设 ID",
  "textbook.settings.presetName": "显示名称",
  "textbook.settings.reqGlossary": "要求集中术语表",
  "textbook.settings.reqDerivation": "要求推导与证明",
  "textbook.settings.reqExamples": "要求每条公式配例题",
  "textbook.settings.systemPrompt": "System Prompt（英文）",
  "textbook.settings.extraInstructions": "补充指令（英文）",
  "textbook.settings.savePreset": "保存当前预设",
  "textbook.settings.saved": "教材工具设置已保存。",
} as const;

export type TranslationKey = keyof typeof zh;

const en: Record<TranslationKey, string> = {
  // Brand & Topbar
  "brand.subtitle": "Learning Toolbox",
  "nav.settings": "Settings",
  "tab.textbook": "Textbook Deconstruction",

  // Common
  "common.yes": "Yes",
  "common.no": "No",
  "common.save": "Save",
  "common.cancel": "Cancel",
  "common.close": "Close",
  "common.delete": "Delete",
  "common.remove": "Remove",
  "common.refresh": "Refresh",
  "common.loading": "Loading...",
  "common.confirm": "Confirm",
  "common.status": "Status",
  "common.actions": "Actions",
  "common.test": "Test",
  "common.testing": "Testing...",

  // Settings Modal
  "settings.title": "Settings",
  "settings.tab.general": "General",
  "settings.tab.theme": "Theme",
  "settings.tab.storage": "Storage",
  "settings.tab.llm": "LLM Pool",

  // General Tab
  "settings.language.title": "Language",
  "settings.language.zh": "中文（简体）",
  "settings.language.en": "English",

  // Theme Tab
  "settings.theme.modeTitle": "Day / Night Mode",
  "settings.theme.system": "System",
  "settings.theme.day": "Day · Cloisonné Blue",
  "settings.theme.night": "Night · Midnight Cobalt",
  "settings.theme.dayShort": "Day",
  "settings.theme.nightShort": "Night",
  "settings.fonts.title": "Typography",
  "settings.fonts.reset": "Reset Fonts",
  "settings.fonts.resetConfirmTitle": "Reset Fonts",
  "settings.fonts.resetConfirmMsg": "Reset fonts to default?",
  "settings.fonts.role.heading": "Heading Font",
  "settings.fonts.role.ui": "UI Font",
  "settings.fonts.role.badge": "Badge Font",
  "settings.fonts.role.mono": "Monospace Font",
  "settings.fonts.enLabel": "English Font",
  "settings.fonts.zhLabel": "Chinese Font",
  "fontPicker.presets": "Presets",
  "fontPicker.localToggle": "Installed local fonts",
  "fontPicker.loading": "Loading local fonts...",
  "fontPicker.searchPlaceholder": "Search local fonts...",
  "fontPicker.empty": "No matching fonts",

  // Storage Tab
  "settings.storage.title": "Mother Data Workspace & Obsidian Vault",
  "settings.storage.dataRoot": "Heron Mother Data Directory (workspaces/ & heron.db)",
  "settings.storage.vaultPath": "Obsidian Vault Root Path (leave empty for local only)",
  "settings.storage.vaultPlaceholder": "e.g. D:\\Obsidian\\StudyVault",
  "settings.storage.saveBtn": "Save & Initialize Directories",
  "settings.storage.saved": "Storage & Obsidian settings saved.",
  "settings.storage.vaultReady": "Ready",
  "settings.storage.vaultCreate": "Will be created on save",
  "settings.storage.vaultUnset": "Not configured",

  // LLM Tab
  "settings.llm.title": "Global LLM API Profile Pool (OpenAI-Compatible)",
  "settings.llm.name": "Profile Name",
  "settings.llm.namePlaceholder": "e.g. DeepSeek-V3 / Gemini-2.5-Pro",
  "settings.llm.model": "Model ID",
  "settings.llm.modelPlaceholder": "e.g. deepseek-chat / gemini-2.5-pro",
  "settings.llm.baseUrl": "Base URL",
  "settings.llm.apiKey": "API Key",
  "settings.llm.maxConcurrency": "Max Concurrency",
  "settings.llm.supportsVision": "Supports Vision (VLM OCR)",
  "settings.llm.addBtn": "Add Profile",
  "settings.llm.added": "Added LLM API profile.",
  "settings.llm.empty": "No LLM profiles configured yet.",
  "settings.llm.col.name": "Name",
  "settings.llm.col.model": "Model",
  "settings.llm.col.baseUrl": "Base URL",
  "settings.llm.col.key": "Key",
  "settings.llm.col.vision": "Vision",
  "settings.llm.col.concurrency": "Conc.",
  "settings.llm.deleteConfirmTitle": "Delete LLM Profile",
  "settings.llm.deleteConfirmMsg": "Delete this LLM API profile?",

  // Textbook Workbench — Left Sidebar
  "textbook.workspaces": "Workspaces",
  "textbook.sort.default": "Default",
  "textbook.sort.time": "Time",
  "textbook.sort.name": "Name",
  "textbook.newWorkspace": "New",
  "textbook.subjectPlaceholder": "Subject (e.g. AL-Mathematics)",
  "textbook.titlePlaceholder": "Book Title (e.g. Pure Math Year 2)",
  "textbook.createBtn": "Create",
  "textbook.emptyWorkspaces": "No workspaces yet. Click + to create one.",
  "textbook.selectPrompt": "Select or create a workspace on the left.",

  // Textbook Workbench — Header & Actions
  "textbook.toolSettings": "Tool Settings",
  "textbook.syncObsidian": "Sync Obsidian",
  "textbook.openMapObsidian": "Open Map",

  // Textbook Steps
  "textbook.stepA.title": "Step A · Syllabus Digitization",
  "textbook.stepA.points": "Extracted Points",
  "textbook.stepA.upload": "Upload Syllabus PDF or Markdown",
  "textbook.stepA.localPlaceholder": "Or paste local path (.pdf / .md / middle_json.json)",
  "textbook.importLocal": "Import Local",

  "textbook.stepB.title": "Step B · Full Textbook Digitization",
  "textbook.stepB.pages": "Pages",
  "textbook.stepB.chapters": "Chapters",
  "textbook.stepB.pageOffset": "Page Offset (pdf - printed)",
  "textbook.stepB.upload": "Upload Textbook PDF / MD / middle_json",
  "textbook.stepB.localPlaceholder": "Or paste local path (e.g. D:\\StudyLab\\...\\middle_json.json)",

  "textbook.stepB2.title": "Step B2 · Confirm TOC & Slice Chapters",
  "textbook.stepB2.addRow": "+ Add Row",
  "textbook.stepB2.confirmSlice": "Confirm TOC & Build Coarse Map",
  "textbook.stepB2.empty": "Digitize a textbook first, or add chapter rows manually.",
  "textbook.stepB2.col.ch": "Ch #",
  "textbook.stepB2.col.title": "Chapter Title",
  "textbook.stepB2.col.start": "Start Pg",
  "textbook.stepB2.col.end": "End Pg",
  "textbook.stepB2.removeConfirmTitle": "Remove Chapter Row",
  "textbook.stepB2.removeConfirmMsg": "Remove this chapter row from the TOC draft?",

  "textbook.stepC.title": "Step C · Chapter Refinement Workbench",
  "textbook.stepC.preset": "Extraction Preset (English)",
  "textbook.stepC.feedback": "Learning Feedback / Structural Override (optional)",
  "textbook.stepC.feedbackPlaceholder": "e.g. Expand every derivation step and include 2 worked examples per formula",
  "textbook.stepC.refineBtn": "Refine Selected",
  "textbook.stepC.col.pick": "Pick",
  "textbook.stepC.col.ch": "Ch",
  "textbook.stepC.col.title": "Title",
  "textbook.stepC.col.pages": "Pages",
  "textbook.stepC.col.status": "Status",
  "textbook.stepC.col.ver": "Ver / KPs",
  "textbook.stepC.col.preset": "Preset",
  "textbook.stepC.col.preview": "Preview",
  "textbook.stepC.viewMd": "View MD",
  "textbook.stepC.openObsidian": "Open in Obsidian",
  "textbook.stepC.notRefined": "(Not refined yet)",

  "textbook.stepD.title": "Step D · Progressive Syllabus–Textbook Mapping",
  "textbook.stepD.rebuild": "Rebuild Map",
  "textbook.stepD.covered": "Covered",
  "textbook.stepD.uncovered": "Uncovered",
  "textbook.stepD.beyond": "Beyond Syllabus",
  "textbook.stepD.empty": "(Mapping outline will appear after TOC slicing & syllabus parsing.)",

  "textbook.jobs.title": "Background Jobs & Logs",
  "textbook.jobs.empty": "No jobs executed for this workspace yet.",

  // Textbook Settings Modal
  "textbook.settings.title": "Textbook Tool Settings",
  "textbook.settings.ocrTitle": "1. OCR Engine",
  "textbook.settings.ocrProvider": "Active OCR Provider",
  "textbook.settings.ocrMineru": "Local MinerU Service (recommended for GPU)",
  "textbook.settings.ocrVlm": "Vision LLM API OCR (PDF to PNG)",
  "textbook.settings.ocrManual": "Manual Import Only (.md / middle_json.json)",
  "textbook.settings.mineruExe": "MinerU Executable Path",
  "textbook.settings.host": "Host",
  "textbook.settings.port": "Port",
  "textbook.settings.tier": "Tier",
  "textbook.settings.checkMineru": "Check MinerU",
  "textbook.settings.vlmProfile": "Vision LLM Profile",
  "textbook.settings.selectProfile": "-- Select Profile --",
  "textbook.settings.renderDpi": "Render DPI",
  "textbook.settings.routingTitle": "2. LLM Role Routing",
  "textbook.settings.tocModel": "Syllabus & TOC Model",
  "textbook.settings.chapterModel": "Chapter Sub-agent Model",
  "textbook.settings.mappingModel": "Syllabus Mapping Model",
  "textbook.settings.concurrency": "Concurrency",
  "textbook.settings.saveRouting": "Save OCR & Routing",
  "textbook.settings.presetsTitle": "3. English Extraction Presets",
  "textbook.settings.newPreset": "+ New Preset",
  "textbook.settings.presetId": "Preset ID",
  "textbook.settings.presetName": "Display Name",
  "textbook.settings.reqGlossary": "Require Glossary",
  "textbook.settings.reqDerivation": "Require Derivations",
  "textbook.settings.reqExamples": "Require Formula Examples",
  "textbook.settings.systemPrompt": "System Prompt (English)",
  "textbook.settings.extraInstructions": "Extra Instructions (English)",
  "textbook.settings.savePreset": "Save Preset",
  "textbook.settings.saved": "Textbook tool settings saved.",
};

const DICTS: Record<AppLanguage, Record<TranslationKey, string>> = { zh, en };

interface I18nContextValue {
  lang: AppLanguage;
  t: (key: TranslationKey) => string;
}

const I18nContext = createContext<I18nContextValue>({
  lang: "zh",
  t: (key) => zh[key],
});

export const I18nProvider: React.FC<{ lang: AppLanguage; children: React.ReactNode }> = ({
  lang,
  children,
}) => {
  const dict = DICTS[lang] || zh;
  const t = (key: TranslationKey) => dict[key];
  return React.createElement(I18nContext.Provider, { value: { lang, t } }, children);
};

export function useI18n(): I18nContextValue {
  return useContext(I18nContext);
}
