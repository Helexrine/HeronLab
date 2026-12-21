# Unreleased

## [Unreleased]

### Added
- 2026-12-21: 后台任务新增真实分项进度（`progress_current`/`progress_total`/`progress_unit`）与诚实不确定态（`indeterminate` 流动进度条 + 每秒刷新实时耗时），并新增通用协作式取消端点 `POST /api/jobs/{job_id}/cancel`；考纲多书/重算映射任务支持取消时弹窗选择「保留目前已有结果」或「回滚本次已写入映射」。
- 2026-12-21: 教材解构模块新增「浏览态 / 维护态」分离（`TextbookHeaderBar.tsx` + `TextbookBrowseView.tsx`）：有章节/精炼产物时默认全宽浏览态（极简顶栏 + 只读考纲引用条 + 左侧章节目录与版本切换 + 右侧直读精炼 Markdown 笔记），空工作区自动进维护态（保留 `SnapBoard` 导入/切章/精炼工作台），低频操作收入 `⋯` 菜单。
- 2026-12-21: JetPunk 本地 HTML 导入支持 4 级地图 SVG 回退（内联地图 SVG → 同级 `*_files/` 目录 → 只读 GET `svgUrl` → 手动补选本地 `.svg` 文件），并在导入面板新增可选本地 SVG 选择器与 `SVG_MISSING` 双语提示。
- 2026-12-21: JetPunk 导入器升级为多题型统一架构（自动探测 + 策略分流），新增支持 Text 表格打字题（`text_recall`）与 Picture 看图打字题（`text_recall` + 本地 `<stem>_files/` 图片打包为 `assets[]`），暂不支持题型返回明确 `UNSUPPORTED_JETPUNK_QUIZ_TYPE` 错误，并返回 `detected_quiz_kind`。
- 2026-12-21: Quiz MCP（`quiz_validate_payload` / `quiz_upsert_deck`）补齐完整 JSON Schema 并在 `agent_dock` 通道新增安全、低 Token 的 `assets[].workspace_source_path` 挂图机制；前端新增 `QuizAssetViewer` 在文本题与 Anki 卡片正面安全渲染 SVG（DOM 清洗 + 暗色浅底托盘）及位图素材。

### Changed
- 2026-12-21: 会话管理卡片条（`SessionCardStrip`）移除旧「展开全部会话」按钮，改为底部可拖拽手柄与水平虚线栏位吸附（最小 1 栏，向下拖对齐 2 栏/3 栏…，自动封顶在实际所需行数内绝不展开空白行，并持久化到 `localStorage`）。
- 2026-12-21: 考纲与教材标题栏的重命名按钮统一改为简洁铅笔 SVG 图标按钮（无阴影、克制悬停）。
- 2026-12-21: 会话管理左侧树节点（模块/文件夹/工作区）折叠状态持久化到 `localStorage`（`heron.sessionsTreeExpanded.v1`），切换模块标签页后完整保留。

### Fixed
- 2026-12-21: 修复 JetPunk 真实本地 HTML 解析失败（补齐 `var _page =` 匹配、`answers[].path` 区域 ID 提取、`recommendedTypeins` 别名合并及过滤图标雪碧图/浏览器插件 Shadow DOM SVG）。
- 2026-12-21: 修复 Memory Quiz 作答页点击小卡抽屉导致整页白屏崩溃（`SideCardDrawer.tsx` 中 `useEffect` 位于 `if (!open) return null` 之后违反 React Hooks 规则）。
- 2026-12-21: 修复桌面端连续点击「选择文件」导致应用未响应崩溃（`src-tauri/src/lib.rs` 中 `pick_file`/`pick_folder` 改为 `async fn` + `spawn_blocking` 并加全局原子防重入锁，`FilePickerInput` 同步增加 `picking` 禁用锁）。
- 2026-12-21: 修复侧边栏与会话页流式输出时强制滚底导致无法上滚查看历史消息（`HarnessChatView` 改为贴底检测 + 即时滚底 + 轻量「回到底部」按钮）。
- 2026-12-21: 根治 Agent Harness 流式回复莫名截断：新增共享 `ThinkTagStreamParser`（支持跨 chunk `<think>` 尾缓冲与未闭合防吞正文）、捕获 `finish_reason="length"` 并显式提示文本与工具参数截断、达到 `MAX_AGENT_STEPS` 上限时推送可读继续提示、修复前端 `streamAgentChat` 结束时未 flush `TextDecoder` 丢尾包问题。
- 2026-12-21: 全面修复 Quiz 页面 UI 缺陷：修正错误 CSS 变量与暗色对比度、统一顶栏/筛选栏/弹窗按钮高度与 `CustomSelect`、修复草案别名输入吞逗号 Bug、JSON 导入替换裸 `<input type="file">` 为 `FilePickerInput`、补齐窄屏与三栏并存堆叠布局及 `SvgMapPlayer` 非 passive `wheel` 防滚动穿透，清理 `JetPunkImportPanel` 硬编码双语文案。
