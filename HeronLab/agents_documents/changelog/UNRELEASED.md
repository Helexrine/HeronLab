# Unreleased

## [Unreleased]

### Added
- 2026-12-21: 后台任务新增真实分项进度（`progress_current`/`progress_total`/`progress_unit`）与诚实不确定态（`indeterminate` 流动进度条 + 每秒刷新实时耗时），并新增通用协作式取消端点 `POST /api/jobs/{job_id}/cancel`；考纲多书/重算映射任务支持取消时弹窗选择「保留目前已有结果」或「回滚本次已写入映射」。
- 2026-12-21: 教材解构模块新增「浏览态 / 维护态」分离（`TextbookHeaderBar.tsx` + `TextbookBrowseView.tsx`）：有章节/精炼产物时默认全宽浏览态（极简顶栏 + 只读考纲引用条 + 左侧章节目录与版本切换 + 右侧直读精炼 Markdown 笔记），空工作区自动进维护态（保留 `SnapBoard` 导入/切章/精炼工作台），低频操作收入 `⋯` 菜单。
- 2026-12-21: JetPunk 本地 HTML 导入支持 4 级地图 SVG 回退（内联地图 SVG → 同级 `*_files/` 目录 → 只读 GET `svgUrl` → 手动补选本地 `.svg` 文件），并在导入面板新增可选本地 SVG 选择器与 `SVG_MISSING` 双语提示。

### Changed
- 2026-12-21: 会话管理卡片条（`SessionCardStrip`）移除旧「展开全部会话」按钮，改为底部可拖拽手柄与水平虚线栏位吸附（最小 1 栏，向下拖对齐 2 栏/3 栏…，自动封顶在实际所需行数内绝不展开空白行，并持久化到 `localStorage`）。
- 2026-12-21: 考纲与教材标题栏的重命名按钮统一改为简洁铅笔 SVG 图标按钮（无阴影、克制悬停）。

### Fixed
- 2026-12-21: 修复 JetPunk 真实本地 HTML 解析失败（补齐 `var _page =` 匹配、`answers[].path` 区域 ID 提取、`recommendedTypeins` 别名合并及过滤图标雪碧图/浏览器插件 Shadow DOM SVG）。
- 2026-12-21: 修复 Memory Quiz 作答页点击小卡抽屉导致整页白屏崩溃（`SideCardDrawer.tsx` 中 `useEffect` 位于 `if (!open) return null` 之后违反 React Hooks 规则）。
- 2026-12-21: 修复桌面端连续点击「选择文件」导致应用未响应崩溃（`src-tauri/src/lib.rs` 中 `pick_file`/`pick_folder` 改为 `async fn` + `spawn_blocking` 并加全局原子防重入锁，`FilePickerInput` 同步增加 `picking` 禁用锁）。
