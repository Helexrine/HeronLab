# M6 前三批代码级实施计划（Batch 1 → 2a → 2b → 3）

> 配套总设计见 [M6-knowledge-graph-v2-and-notifications.md](M6-knowledge-graph-v2-and-notifications.md)。每批独立 PR、PR 栈深度 ≤ 2、CI 全绿后再合入；PR 2a / 2b / 3 建议各开**全新对话**执行，避免上下文压缩丢细节。

## Batch 1：教材 B2 表格与全站拖选框修复（1 个小 PR）

- **教材步骤 B2 表格与 PDF 解耦**：
  - `frontend/src/modules/textbook/TextbookToolPage.tsx`：删除监听滚动的 `updateFromScroll` `useEffect` 及仅为其服务的 `pickLockedRef` / `lockPick`。PDF 仅在点击章节行（`pickRow`）、手动翻页或回目录时切换；保留 `ChapterPreview.tsx` / `ContentsReader.tsx` 各自独立的 `wheelTurns`。
  - `frontend/src/modules/textbook/textbook.css`：覆盖全局 `controls.css` 的 `border-collapse: collapse`（会吞掉粘性表头边框），为 `.chapter-table-scroll table` 改为 `border-collapse: separate; border-spacing: 0;`（去掉末列右描边与末行底描边防双外框），吸顶 `thead th` 保持 2px 底描边与列分隔线。
- **全站拖选框增强**：
  - `frontend/src/components/framework/dragPick.css`：`.drag-pick-box` 改用四边 `repeating-linear-gradient` + `@keyframes` 动态虚线（marching ants）。
  - `[data-picked]` 保留连续选中行 2px 黄色外框（兼容 `drag-pick.test.mjs`），恢复淡黄半透明底色 `color-mix(in srgb, var(--color-accent) 12%, transparent)`。
- **验证与收口**：
  - 更新 `frontend/ui-tests/textbook-preview.test.mjs`（断言滚表格不改页、点击行切页、滚动后表头底描边仍在）。
  - 跑 `pytest tests/test_css_contract.py tests/test_checkbox_contract.py`、`npm run build`、`node --test ui-tests/textbook-preview.test.mjs ui-tests/drag-pick.test.mjs ui-tests/pick-lists.test.mjs`。
  - 同步 `ui_design.md`、`modules/textbook/README.md`、`changelog/UNRELEASED.md`、`BOARD.md`。

## PR 2a：原书页图侧挂、缩放复原、插图、第 4 步修补与短文拆分

- **侧挂页图卡 + 缩放复原**：
  - `KnowledgePage.tsx` 补传 `onHeight(height, totalWidth)` 给 `ItemMap.tsx`（框架已原生支持并排宽度避让）。
  - `CardReader.tsx` 替换阻塞弹窗 `PageImageModal` 为水平虚线侧挂 `PageImageCard`：同卡点新页码原地替换未钉住卡并保留已调尺寸；点「钉住（Pin）」可并排多开；不同文字卡互不干扰；关父卡同步关未钉住页图卡。
  - 新增右下角直角三角形 `ResizeCorner`（挂文字卡与页图卡，按画布 `scale` 换算拖拽增量且不触发平移）；双击角标或顶栏「复原」恢复默认；会话级尺寸记忆。
- **短文插图（3 项）**：
  - `backend/modules/knowledge/router.py` 新增 `/api/knowledge/cards/{card_id}/assets`（上传图片 + PyMuPDF 按 `workspace_id/page/[x0,y0,x1,y1]` 裁剪）与 `GET` 读取，存 `<HERON_DATA_ROOT>/assets/knowledge/<card_id>/`。
  - `PageImageCard` 框选截图一键插入并自动附 `[书名缩写 p.XX](#src/<ws>/<page>)`；`CardReader.tsx` 编辑态接 `Ctrl+V` 贴图与上传（参考题库 `ManualEntry.tsx`）；`ai.py` 的 `draft`/`update` prompt 启用 ```` ```smiles ```` / ```` ```chem ````（`MarkdownReader.tsx` 已接 OpenChemLib）。
- **映射第 4 步补齐**：
  - `DraftStep.tsx` + `mapping_router.py`：读卡头部支持行内改卡片名（复用 `store.rename_card` 全库查重并刷新运行记录）；「没用上的条目」改为逐条列表 + `MarkdownBody` KaTeX 渲染 + 可点击页码链接。
- **短文拆分（双入口 × 双模式）**：
  - 新建 `backend/modules/knowledge/split.py` + `POST /api/knowledge/cards/{card_id}/split/{preview,apply}`：`mode="ai"` 输出父卡综述 + N 子卡（含全库重名校验与条目分配）；`mode="headings"` 按 `## ` 零模型消耗拆分；`apply` 单事务原子执行：父卡写综述并在 `kg_card_versions` 留底 → 建子卡挂 `child` 分支 → 经 `core/mapping_store.py` 迁移 `knowledge_mappings` → 同步刷新 `kg_runs`。
  - 新建 `SplitCardDialog.tsx`，接入 `CardReader.tsx` 与 `DraftStep.tsx`，支持改名/增删/调归属后确认执行。
- **验证**：`test_knowledge_graph.py`、`test_card_material.py`、`test_textbook_to_cards.py`、`test_i18n_keys.py`、`test_css_contract.py` + 新增拆分/插图单测与 UI 测试。

## PR 2b：手动空分支、拖入画布、临时游离卡与 Canvas 四边连接点

- **后端分支编辑补齐**（`store.py`、`router.py`）：
  - 新增 `POST /api/knowledge/cards/{card_id}/branches` 建空分支；扩展 `PATCH /api/knowledge/branches/{branch_id}` 支持改名、切 `child` ↔ `related`（切 `child` 须做 `_is_above` 防环校验）；新增 `PUT /api/knowledge/cards/{card_id}/branches/order` 调序。
- **左侧拖入画布 + 临时动态虚线游离卡**（`useItemDrag.ts`、`ItemMap.tsx`）：
  - 严守 `test_module_contract.py`：框架层禁止出现业务模块名或 `modules/`。
  - 拖到分支框悬停高亮松手加入（唯一入分支方式，空分支可见可接收）；拖到空白处按 `Viewport` 逆变换放成动态虚线临时卡片（纯会话态不入库，可拖位/阅读/拖入分支转正/连线，切中心卡清空）。
- **Obsidian Canvas 四边连接点**（`ItemMap.tsx`、`map.css`）：
  - 仅卡片节点（分支框无连接点）悬停显四边连接点，按住拉临时虚线至另一张卡：若 `isCrossGroup(a, b)` 直接拉 `related` 虚线；同区弹极简二选一（「拉虚线关联」或「新建下级分支并放入」，支持命名与改名）。`map.css` 区分 `related` 虚线与 `child` 实线。
- **验证**：`test_knowledge_graph.py`、`test_module_contract.py`、`test_css_contract.py`、`test_i18n_keys.py` + 拖拽/空分支/连接点 UI 测试。

## Batch 3：知识图谱工作区与双模式侧栏（1 个 PR）

- **老库无损兼容的数据契约**（严守 `test_knowledge_module_move.py` 与 `DATA_SCHEMA.md`）：
  - 不改 `kg_cards` 既有列；在 `backend/core/db_parts/schema.py` 新增幂等表：`kg_workspaces(id, slug UNIQUE, title, subject, folder_id, sort_order, is_default, created_at, updated_at)` 与 `kg_workspace_cards(card_id PRIMARY KEY, workspace_id NOT NULL)`；`kg_card_names` 保持全库唯一。
  - 只读接口对老库零写库、零建目录（老卡逻辑归入虚拟默认区）；首次写操作事务性落盘默认工作区行、归属记录及 `<HERON_DATA_ROOT>/workspaces/knowledge/<slug>/workspace.json`。
  - `manifest.py` 启用 `supports_workspaces=True`，实现 `list_workspaces`、`resolve_workspace_dir`、`get_archive_root`（`workspaces/knowledge/ARCHIVED`）、`restore_handler`（`persist_state_in_archive=True` 写 `.heron_archive_state.json`，恢复遇全库重名返 409 并保全归档，记录并安全处理跨区引用）、`rewrite_stored_paths`、`agent.build_summary` 与预设目标。
  - 新建 `backend/modules/knowledge/workspaces.py` 及工作区 CRUD / 移卡路由；`GET /api/knowledge/graph` 兼容旧字段并附加工作区信息。
- **跨区提示与双模式侧栏**：
  - `map/types.ts` 增加通用 `eyebrow?: string`；`cardItems.ts` 为跨区卡填入所属工作区名；`ItemMap.tsx` 在标题上方显示一行灰色小字（同步修正 `mapLayout.ts` 高度与拖动换算）；接入 `isCrossGroup`。
  - 新建 `KnowledgeSidebar.tsx`（复用 `SidebarFrame`/`SidebarGroup`/`SidebarRow`，不动 `DirectorySidebar`），顶部开关切换「工作区切入式 / 单树嵌套式」（`localStorage` 记忆）；两种模式展开/切换左侧均不跳右侧画布，嵌套式支持同时展开多区跨区拖拽。
- **验证与契约**：更新 `DATA_SCHEMA.md` 及 `tests/test_data_contract_invariants.py`（补齐 `"knowledge"` 只读探针与删除归档恢复用例）；跑 `test_data_contract_invariants.py`、`test_module_contract.py`、`test_knowledge_module_move.py`、`test_knowledge_graph.py`、`test_i18n_keys.py`、`test_css_contract.py` 及工作区/双模式侧栏 UI 测试。
