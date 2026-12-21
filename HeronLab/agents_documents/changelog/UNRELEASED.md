# Unreleased

## [Unreleased]

### Added
- 2026-12-21: Anki 模式新增全量「条目管理」视图（`AnkiManagerView.tsx`）：支持按状态（全部 / 待复习 / 排期中 / 已暂停 / 未加入）筛选与关键词搜索、多选批量加入/恢复/暂停 Anki、行内新增/编辑题目（含多维度答案与别名）与二次确认删除，即使待复习队列为空也可直接管理。
- 2026-12-21: Anki 模式全面支持多维度（`dimension`）切换与分维度判题/答案展示（`QuizPlayerView`、`AnkiCardView`、`AnkiListView`），默认优先匹配当前界面语言维度并实时展示当前维度徽章，修复氨基酸等跨语言多维度题库输入英文名却按中文维度判错的问题。
- 2026-12-21: Memory Quiz 主界面新增外部齿轮图标（文件夹展开行位于勾选框左侧，顶层卡片位于左下角）与双标签页「Quiz 设置与题目编辑」弹窗（`QuizDeckSettingsModal.tsx`，统一支持基础信息/默认模式/`meta.i18n` 多语言字段与全题型题目增删改，移除地图 Quiz 内部编辑入口消除与多选冲突）。
- 2026-12-21: Memory Quiz 新增内容级结构化全局国际化（`deck.meta.i18n` 与 `item.payload.i18n` 支持 `zh`/`en` 名称、简介、维度名、题干与解析覆写并平滑回退，判题仍宽容中英全部别名）；Anki 复习全面升级为带作答输入框（回车自动判题并展开答案，空框按 Space 直接揭示）、有图/化学结构式双栏布局（右侧纵向排列输入框、答案与 4 档评分）及横向「列表模式」（`AnkiListView.tsx` 逐行独立判题评分并自动聚焦下一行）；新增全局 Anki 到期复习提醒（左侧/顶部导航栏 Quiz 图标待复习角标 + `GlobalNoticeBar` 可关闭一键跳转提示）。
- 2026-12-21: 逐题模式（`TextRecallPlayer`）新增可配置犯错重试次数、答错旁侧「揭示答案」按钮/快捷键、答对/结算后回车直接进入下一题；Quiz 设置面板新增逐题重试次数、`allow_fuzzy_spelling` 近似拼写判题开关、Anki 默认视图、Anki 提醒开关与 7 项自定义快捷键配置（`appSettings.quizShortcuts`）。
- 2026-12-21: 全局「模型 → LLM」设置支持按模型单独配置并发数（`max_concurrency`）与 Agent 单轮最大执行步数（`agent_max_steps`，留空沿用全局默认、`0` 不限），原常规页中的全局 Agent 最大步数同步迁入模型设置下。
- 2026-12-21: Memory Quiz 前端引入声明式 `PlayMode` 注册表（`modes/registry.ts`）、公共网格结算组件（`VisualGridSummary.tsx`）与第 3 种并列游玩模式「点格填名 `visual_grid_recall`」（`VisualGridRecallPlayer.tsx`：点击/键盘切换未答格子、回车提交后端判分、答对绿框展示答案并自动切至下一未答格）；全局 Quiz 设置新增「带图 Quiz 默认游玩模式」（`default_visual_play_mode`），新建 Quiz 支持单 Deck `meta.default_play_mode` 覆写。
- 2026-12-21: Memory Quiz 主界面新增分区拖拽排序与拖入/拖出文件夹（支持多选批量拖拽与数量角标，调用 `/api/folders/reorder` 持久化）；新增 `PATCH /api/modules/quiz/decks/{deck_id}` 支持 Quiz 重命名（同步更新 `deck.json` 保留目录 `slug`），文件夹与 Quiz 名称旁统一提供铅笔图标按钮触发重命名。
- 2026-12-21: 引入 `openchemlib` 全局化学结构式矢量渲染引擎（`chemRenderer.ts` + `ChemStructureViewer.tsx`）：支持 `MarkdownReader` 与对话区 `HarnessChatView` 自动渲染 ```` ```smiles ```` / ```` ```chem ```` / ```` ```molfile ```` / ```` ```idcode ```` 围栏代码块；Memory Quiz 后端 `schema.py`/`ingestion.py` 与前端 `QuizAssetViewer` 原生支持零文件依赖的 `smiles:` / `ocl:` / `idcode:` 及 `payload.chem` 实时渲染，并内置 22 种天然 L-氨基酸四维度标准预设包 `presets/quiz/natural_amino_acids_22.json`。
- 2026-12-21: 新增 `AgentRunManager` 后台对话任务引擎与全局框架级轻量通知条（`GlobalNoticeBar`）：对话切页/切会话/折叠侧栏后继续在后台运行，切回自动续接实时流与审批卡片，后台完成或待审批时顶部弹出通知条可一键跳转，会话卡片条与会话树同步显示运行中/待审批状态圆点。
- 2026-12-21: 新增通用多维度答案契约（`answer_dimensions`，支持如中英文/三字母/单字母等多维切换，短答案 `<=3` 自动关闭模糊容错防误判）与可复用「视觉平铺匹配」模板（`VisualGridMatchPlayer`：平铺全部图片、顶部出题、选对边框闪绿后切下一题恢复原样防排除法）。
- 2026-12-21: 新增 Quiz 模块功能设置（`GET/PUT /api/modules/quiz/settings` + `QuizSettingsPanel`），默认开启打乱题目顺序与地图点选答对自动切题；新增 Quiz 主界面文件夹原位展开格子（双击原地切换为左三角+标题与可滚动 Quiz 列表）与顶部统一批量管理栏（直角勾选框 + 移入文件夹/批量归档/导出）。
- 2026-12-21: 侧边 LLM（`AgentDock`）在 Quiz 模块新增 4 个绑定当前 Deck 的受控工具（`quiz_get_current_deck`、`quiz_backup_deck`、`quiz_edit_deck`、`quiz_restore_backup`），写操作复用通用审批卡片弹窗确认，确认后先自动在 `<deck>/backups/` 生成时间戳 JSON 快照留底，落库后通过 `workspace_mutated` 事件实时刷新前端视图。
- 2026-12-21: 全局设置新增 `agent_max_steps`（默认 12，设为 0 表示不限制）及触顶一键「继续执行」按钮；地图 `type_to_fill` 答案区升级为 JetPunk 风格多列对齐固定表格（未答留空、已答填入、放弃补全）。
- 2026-12-21: 后台任务新增真实分项进度（`progress_current`/`progress_total`/`progress_unit`）与诚实不确定态（`indeterminate` 流动进度条 + 每秒刷新实时耗时），并新增通用协作式取消端点 `POST /api/jobs/{job_id}/cancel`；考纲多书/重算映射任务支持取消时弹窗选择「保留目前已有结果」或「回滚本次已写入映射」。
- 2026-12-21: 教材解构模块新增「浏览态 / 维护态」分离（`TextbookHeaderBar.tsx` + `TextbookBrowseView.tsx`）：有章节/精炼产物时默认全宽浏览态（极简顶栏 + 只读考纲引用条 + 左侧章节目录与版本切换 + 右侧直读精炼 Markdown 笔记），空工作区自动进维护态（保留 `SnapBoard` 导入/切章/精炼工作台），低频操作收入 `⋯` 菜单。
- 2026-12-21: JetPunk 本地 HTML 导入支持 4 级地图 SVG 回退（内联地图 SVG → 同级 `*_files/` 目录 → 只读 GET `svgUrl` → 手动补选本地 `.svg` 文件），并在导入面板新增可选本地 SVG 选择器与 `SVG_MISSING` 双语提示。
- 2026-12-21: JetPunk 导入器升级为多题型统一架构（自动探测 + 策略分流），新增支持 Text 表格打字题（`text_recall`）与 Picture 看图打字题（`text_recall` + 本地 `<stem>_files/` 图片打包为 `assets[]`），暂不支持题型返回明确 `UNSUPPORTED_JETPUNK_QUIZ_TYPE` 错误，并返回 `detected_quiz_kind`。
- 2026-12-21: Quiz MCP（`quiz_validate_payload` / `quiz_upsert_deck`）补齐完整 JSON Schema 并在 `agent_dock` 通道新增安全、低 Token 的 `assets[].workspace_source_path` 挂图机制；前端新增 `QuizAssetViewer` 在文本题与 Anki 卡片正面安全渲染 SVG（DOM 清洗 + 暗色浅底托盘）及位图素材。

### Changed
- 2026-12-21: Memory Quiz 主界面全面对齐 HeronLab 全局视觉风格（顶栏样式与模块管理/工作区统一），并将「Quiz 题库」「待复习 Anki」「概览」重构为 `SnapBoard` 悬浮可拖拽排布区块（支持全宽/左右并排自由重组与一键重置布局）；卡片与文件夹内行统一复用全局 `⚙` 齿轮图标，左上角拖拽三角形贴齐边框并采用 `var(--color-border)` / 选中态 `var(--color-accent)` 边框色。
- 2026-12-21: Memory Quiz 主界面选区交互重构为「单点单选（同步顶部操作栏与 AgentDock）、勾选框累加多选、点击空白清空」；拖拽排序由原生 HTML5 `draggable` 重写为与 `SnapBoard` 一致的 Pointer Events + 左上角三角形手柄，支持文件夹/卡片/文件夹内行重排、拖入拖出文件夹及多选批量拖拽。
- 2026-12-21: 点格填名模式（`VisualGridRecallPlayer`）放弃/结算后改为停留在平铺网格界面直接展示答案（答对绿框 + 下方答案，未答/放弃红框 + 下方答案），顶部显示紧凑统计与一键入 Anki/重来按钮。
- 2026-12-21: 会话界面 Token 消耗改为分层展示：每轮对话结束后在回复下方以单行灰色小字展示本轮消耗（不展开），输入框上方按钮改为展示当前会话累计总消耗。
- 2026-12-21: Quiz 与地图作答计时器改为惰性启动：打开 Quiz 时为 `00:00`，仅在提交第一个答案（无论对错）后开始走表。
- 2026-12-21: 会话管理卡片条（`SessionCardStrip`）移除旧「展开全部会话」按钮，改为底部可拖拽手柄与水平虚线栏位吸附（最小 1 栏，向下拖对齐 2 栏/3 栏…，自动封顶在实际所需行数内绝不展开空白行，并持久化到 `localStorage`）。
- 2026-12-21: 考纲与教材标题栏的重命名按钮统一改为简洁铅笔 SVG 图标按钮（无阴影、克制悬停）。
- 2026-12-21: 会话管理左侧树节点（模块/文件夹/工作区）折叠状态持久化到 `localStorage`（`heron.sessionsTreeExpanded.v1`），切换模块标签页后完整保留。

### Fixed
- 2026-12-21: 修复手性分子/氨基酸化学结构式下方多余显示 `this enantiomer` 文本的问题（`chemRenderer.ts` 开启 `suppressChiralText: true`）。
- 2026-12-21: 修复点格填名模式下侧边小卡抽屉揭示解锁失效的问题，以及创建/重命名 Deck 缺少重名校验（返回 HTTP 409）和改名后文件夹内名称不同步的问题。
- 2026-12-21: 修复 Memory Quiz 主界面勾选框选中时同时出现勾和黄色填充（统一使用全局黄色小方块风格），并修复卡片选中时外阴影消失的问题（改为保留并同步切换为黄色硬阴影）。
- 2026-12-21: 修复桌面端 Quiz JSON 导入选择本地 `.json` 文件后提示不支持直读的问题（新增 `POST /api/modules/quiz/importers/json/read-local` 并在 `QuizImportModal` 选完文件后自动载入 JSON 内容）。
- 2026-12-21: 修复氨基酸等 Quiz 的 SVG 图片无法显示（`quizAssetUtils.ts` 删除 `width`/`height` 叠加 `inline-flex` 容器导致 Chromium/WebView2 中 inline SVG 塌陷为 `0×0 px`）。
- 2026-12-21: 修复 Quiz 作答页小卡抽屉白字贴浅底看不见以及顶栏标题、缩放栏无底色裸贴背景的样式错误（补齐 `.quiz-player-shell` 面板表面底色与前景色约束）。
- 2026-12-21: 修复地图 `click_to_locate` 模式袖珍国家点不到（自动为 `getBBox() < 16` 微区域注入圆形点击热区、缩放上限升至 16x、拖动阈值放宽至 8px）及选对后需手动点击「下一个」的问题。
- 2026-12-21: 修复 `db.py` 删除文件夹与重排未覆盖 `quiz_decks` 表的问题。
- 2026-12-21: 修复 JetPunk 真实本地 HTML 解析失败（补齐 `var _page =` 匹配、`answers[].path` 区域 ID 提取、`recommendedTypeins` 别名合并及过滤图标雪碧图/浏览器插件 Shadow DOM SVG）。
- 2026-12-21: 修复 Memory Quiz 作答页点击小卡抽屉导致整页白屏崩溃（`SideCardDrawer.tsx` 中 `useEffect` 位于 `if (!open) return null` 之后违反 React Hooks 规则）。
- 2026-12-21: 修复桌面端连续点击「选择文件」导致应用未响应崩溃（`src-tauri/src/lib.rs` 中 `pick_file`/`pick_folder` 改为 `async fn` + `spawn_blocking` 并加全局原子防重入锁，`FilePickerInput` 同步增加 `picking` 禁用锁）。
- 2026-12-21: 修复侧边栏与会话页流式输出时强制滚底导致无法上滚查看历史消息（`HarnessChatView` 改为贴底检测 + 即时滚底 + 轻量「回到底部」按钮）。
- 2026-12-21: 根治 Agent Harness 流式回复莫名截断：新增共享 `ThinkTagStreamParser`（支持跨 chunk `<think>` 尾缓冲与未闭合防吞正文）、捕获 `finish_reason="length"` 并显式提示文本与工具参数截断、达到 `MAX_AGENT_STEPS` 上限时推送可读继续提示、修复前端 `streamAgentChat` 结束时未 flush `TextDecoder` 丢尾包问题。
- 2026-12-21: 全面修复 Quiz 页面 UI 缺陷：修正错误 CSS 变量与暗色对比度、统一顶栏/筛选栏/弹窗按钮高度与 `CustomSelect`、修复草案别名输入吞逗号 Bug、JSON 导入替换裸 `<input type="file">` 为 `FilePickerInput`、补齐窄屏与三栏并存堆叠布局及 `SvgMapPlayer` 非 passive `wheel` 防滚动穿透，清理 `JetPunkImportPanel` 硬编码双语文案。
