# Changelog

本文件遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 规范。未定版本号的变更统一记录在 `[Unreleased]` 下并标注日期；发版时归档到对应版本号下。

## [Unreleased] - 2026-12-18

### Added
- 章节精炼工作台支持点击超链接章节标题直接预览，多版本章节弹窗列出各历史版本（版本号、预设、知识点数、时间）并支持 `?version=` 按版本读取归档 Markdown。
- `DirectorySidebarRegistration` 新增 `disableHoverExpand`，教材工作区关闭悬停展开；`SessionCardStrip` 新增 `collapsible` 单行模式（右侧固定新增按钮 + 下方长条展开按钮）。
- 左侧功能栏（`LeftModuleRail`）支持展开状态下长按图标拖拽排序功能格子并持久化至 `localStorage`。
- 新增 `agents_documents/ui_design.md` 全局 UI 视觉与交互约束规范，并在 `MAINTENANCE.md` 中补充 Pending 条目登记、读取与收尾删除工作流。
- Textbook 章节精炼支持旧版本自动归档（`output/chapters/chNN/archive/` 与 `parsed/kp/archive/`），并在 `state.json` 记录 `versions` 历史版本元数据。
- 建立 `HeronLab/agents_documents/` 分层 Agent 引导库（总地图、框架架构、全局状态、4 篇核心 ADR、自维护与 Swarm 协作手册，以及 `textbook` / `syllabus` / `sessions` 模块三件套文档）。
- 升级根目录 `AGENTS.md` 并新增 `HeronLab/AGENTS.md` 独立克隆薄入口，固化冷启动导航与任务收尾文档同步门禁。
- Sessions 页支持虚拟文件夹级 `Agents.md`：文件夹行可选中、显示 `Agents.md` 徽标并复用编辑器完成新建/模板/保存/预览；新增 `GET/PUT /api/agent/folder-agents-md` 与 `data_root/folders/<module_type>/<folder_id>/Agents.md` 持久化，Agent 每步按“基础约束 → 文件夹 → 工作区 → preset”注入，文件夹删除与数据迁移同步清理/保留。

### Fixed
- 完成 `syllabus`（3/3）、`textbook`（5/5）、`sessions`（2/2）全部剩余 pending：考纲库目录改为可读考纲名称；创建教材/考纲移除“学科”字段并去掉工作区灰字，教材格子以绿/红徽标展示已绑定考纲名或“未绑定”；考纲界面默认打开且前置“跨书覆盖”；教材绑定/解绑对齐、移除考纲预览、解绑改为红色按钮并加二次确认；切分章节列表与精炼列表支持折叠；会话管理页对话面板锁定视口高度以启用独立滚动条，并放大层级折叠三角且去除悬停阴影。
- 修复框架与公共 UI 待办（9/9）：放大左侧功能栏/目录栏展开三角并融入容器去边框阴影；工作区拖拽条改为六圆点视觉；统一全局直角滚动条（尖锐三角箭头）与直角正方形勾选框；重构 `MarkdownReader` 工具条消除双层描边并移除复制按钮、整合左侧下拉操作菜单与最左无框悬停变黄折叠三角；重构 `HarnessChatView` 输入区（可拖动调节高度、模型/权限紧凑上移、预留 Token 用量面板）并移除右侧预设快捷按钮；修复 `SessionCardStrip` / `AgentDockPanel` 在任务结束后仍残留显示“运行思维链”的 bug。
- 修复 `chapter_harness.py` 末尾 Formula Quick Reference 表格硬编码反引号 `` `${expr}$` `` 导致数学公式无法渲染的问题，并批量清理现有 3 份精炼文档中的 84 处公式表格反引号。
- 修复 `chapter_harness.py` 忽略预设开关（`require_glossary` / `require_derivation` / `require_formula_examples`）的问题，现已在 Prompt 与 Markdown 渲染层双重生效。
- 清理 `D:\HeronLabData\workspaces\textbook\pure-math-year{1,2}\raw\` 中冗余的旧版考纲 PDF 残留（原文件已在全局 `syllabi/` 库中维护）。
- 修复窗口化模式窄宽度下拖动 LLM 停靠栏挤压工作区导致的按钮重叠：壳层增加工作区/停靠栏/目录栏保底宽度，工作区按实际可用宽度切换响应式断点，操作按钮组与表单行允许换行。
- 修复全屏/宽屏下顶栏未对齐窗口左右：`.topbar-inner` 改为全宽；顶部功能条悬停其他功能时不再收起当前激活功能，而是同时展开悬停目标；工作区目录侧栏折叠后支持鼠标悬停展开、移出恢复与点击锁定展开。

## [0.6.7] - 2026-12-18

### Added
- 章节精炼工作台支持点击超链接章节标题直接预览，多版本章节弹窗列出各历史版本（版本号、预设、知识点数、时间）并支持 `?version=` 按版本读取归档 Markdown。
- `DirectorySidebarRegistration` 新增 `disableHoverExpand`，教材工作区关闭悬停展开；`SessionCardStrip` 新增 `collapsible` 单行模式（右侧固定新增按钮 + 下方长条展开按钮）。
- 框架级能力：左侧 `DirectorySidebar` 文件夹分组与指针拖拽排序、左/顶双模式模块导航、`SnapBoard` 可拖拽分栏布局、母数据目录与 Obsidian 存储迁移、右侧 `AgentDockPanel` 流式 Harness 与 `SessionManagerPage` 会话管理页。
- 支持 MinerU 4.1.7 `middle_json` 解析与 `raw.md` 自动恢复，新增实时 `ReasoningPanel`。

### Fixed
- 完成 `syllabus`（3/3）、`textbook`（5/5）、`sessions`（2/2）全部剩余 pending：考纲库目录改为可读考纲名称；创建教材/考纲移除“学科”字段并去掉工作区灰字，教材格子以绿/红徽标展示已绑定考纲名或“未绑定”；考纲界面默认打开且前置“跨书覆盖”；教材绑定/解绑对齐、移除考纲预览、解绑改为红色按钮并加二次确认；切分章节列表与精炼列表支持折叠；会话管理页对话面板锁定视口高度以启用独立滚动条，并放大层级折叠三角且去除悬停阴影。
- 优化滚动条样式、`CustomSelect`、`FilePickerInput` 国际化、侧栏指针拖拽、顶栏悬停态与表单对齐。
