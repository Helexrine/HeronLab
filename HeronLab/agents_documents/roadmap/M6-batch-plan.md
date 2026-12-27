# M6 分批代码级实施计划（Batch 1–3 已合入 → Batch 4a → Batch 4b）

> 配套总设计见 [M6-knowledge-graph-v2-and-notifications.md](M6-knowledge-graph-v2-and-notifications.md)。每批独立 PR、PR 栈深度 ≤ 2、CI 全绿后再合入；**Batch 4a 与 Batch 4b 各自开全新对话执行**。

## 已完成并合入 `master`
- **Batch 1**：教材 B2 独立滚轮与粘性表头描边修复 + 全站拖选框动态虚线与淡黄底色（已合入）。
- **Batch 2（2a + 2b）**：侧挂页图卡、缩放角标、短文插图 3 项、短文拆分双入口×双模式、映射第 4 步、空分支/临时游离卡/Canvas 连接点（已合入）。
- **Batch 3**：知识图谱工作区（`kg_workspaces` / `kg_workspace_cards`、老库惰性迁移、归档恢复）+ 跨区灰色小字 + 侧栏（已合入）。

## Batch 4a：知识图谱体验修复、视觉统一、四向吸附与文件树重构（PR 4a）

### 1. 卡片阅读器、侧挂页图与缩放/截图核心 Bug 修复
- **消除侧挂页图导致的卡片无限变宽回环**（`CardReader.tsx`、`map.css`、`knowledge.css`、`ItemMap.tsx`）：
  - 主文字卡使用独立显式宽度（默认 `560px` 或 `mainSize.width`），禁止在 `.kg-reader-group` 内被 `width: 100%` 撑开；`onHeightChange(height, totalWidth)` 仅向上汇报外层总尺寸，复位按钮与双击角标同时重置**宽与高**（含同步清掉 `ItemMap` 中缓存的 `readerSizes` 宽/高）。
- **缩放时内容区同步自适应填满**（`CardReader.tsx`、`PageImageCard.tsx`、`map.css`、`knowledge.css`）：
  - `.kg-reader` 设为 `display: flex; flex-direction: column;`，内部 `.kg-reader-body` / `.kg-reader-editor` / `.kg-page-card-content` 改为 `flex: 1 1 0; min-height: 0; max-height: none; overflow: auto;`（不再被固定 `max-height` 截断导致放大后出现空白）。
- **缩放角标视觉与热区优化**（`ResizeCorner.tsx`、`knowledge.css`）：右下角缩放角标改为**与卡片边框同色的纯净实心直角三角形**（去掉内部斜线），透明点击热区扩至 `24×24px` 以上（`padding` 或伪元素扩展），并加入清晰悬停高亮反馈。
- **修复页图卡框选截图**（`PageImageCard.tsx`）：
  - 拖选完成松手后锁定选区，不再因再次点击直接重置框选；选区操作条（「插入短文 / 重选 / 取消」）放在独立高 `z-index` 层或页图顶栏下方，点击事件不穿透回绘制层；进入截图模式时，截图按钮持续高亮并给出明确模式状态提示。
- **修复「适应整页」缩放逻辑**（`ZoomPane.tsx`）：
  - 「适应整页」改为严格**适应当前可视容器高度**（`availH`）计算比例，等容器具备真实高度后再计算（避免初始化 `clientHeight` 极小时被夹成 `25%` 超小图），且支持卡片缩放后重新按新高度自适应。
- **按所在方位向外展开，不遮挡另一侧**（`ItemMap.tsx`、`mapLayout.ts`、`CardReader.tsx`）：
  - 右侧卡片向右展开、侧挂页图卡挂在右侧；左侧卡片向左展开、侧挂页图卡反向挂在左侧；中心卡向右展开并把右侧分支整体自动推开，绝不遮挡左侧分支。

### 2. 视觉风格全面统一（严守 `ui_design.md` 与 `test_css_contract.py`）
- **方形连接点**：四边连接点由圆点改为**直角正方形**（`border-radius: 0`），匹配全站几何风格。
- **卡片顶栏按钮与图标统一**：修复卡片顶栏按钮无悬停高光的问题；重构「恢复 / 圈选 / 截图 / 钉住」按钮样式与线框图标（放弃 emoji 与异类样式），统一采用全局描边、直角、悬停底色与激活态高亮。
- **缩放条风格统一**（`ZoomPane.tsx`、`mapping.css` / `controls.css`）：重写缩放条外观以契合全站视觉语言，修复加减号按钮边框与相邻边框重叠的双线/错位问题。

### 3. 四向分区吸附、上级语义与箭头连线
- **四向高光吸附区**（`ItemMap.tsx`、`mapLayout.ts`、`map.css`）：
  - 拖动时类似 Windows 窗口贴边高光：**上方吸附区为贴顶窄条、黄色高光（`var(--color-accent)`），专属「上级卡片」**；**左 / 右 / 下三个分支吸附区按斜线平分、绿色高光（`var(--color-success)`）**。
  - 普通分支只能吸附到左 / 右 / 下三侧并**持久化固定方位**；点「自动整理」时保留各分支已吸附方位、按该方位内自动排布逻辑重新排齐间距。
- **上级关系连线箭头**：上级连线使用方向箭头 **`A ← B`**（指向 A，表示 A 是 B 的上级）；下级分支保留原直线样式。
- **建立上级关系的交互**（连接点三选一 + 拖到上方黄色区）：
  - 同工作区方形连接点弹窗升级为**三选一**：「拉虚线关联 / 设为下级（放入分支）/ 设为上级」。
  - 无论通过「拖入上方黄色吸附区」还是连接点选「设为上级」（把 C 设为 B 的上级），均**不弹选分支小窗**，而是以**柔和过渡动画**进入 C 的画布，将 B 作为**临时游离卡片**放入 C 画布且视图**自动聚焦在 B 上**；用户在 C 中手动把 B 拖入目标分支后点顶栏左侧返回键回 B；若未归类直接返回则不添加上级关系。

### 4. 工作区侧栏精简、图谱文件树重构与触摸板手势
- **删除「单树嵌套式」**（`KnowledgeSidebar.tsx`）：移除双模式切换开关与嵌套树代码，仅保留并打磨**「工作区切入式」**。
- **图谱文件树按真实结构展开**（`ItemOutline.tsx`、`outlineData.ts`、`KnowledgeSidebar.tsx`）：
  - 彻底移除无主次逻辑的「也在 XXX」与「位于」前缀；多归属副标题直接平权显示 `A、B`。
  - 展开任意卡片（如「氮」）时，严格按**「卡片 › 分支 › 子卡片」**真实层级逐层展开，包含**空分支**；相关（虚线）分支标灰或收在末尾，不再把叶子卡和有子卡的卡拆成两堆。
- **触摸板与鼠标手势分离**（`ItemMap.tsx`）：
  - **双指捏合**（`e.ctrlKey` 精细 `deltaY`）= 缩放画布（校准灵敏度）；**双指滑动** = 平移画布；**外接鼠标滚轮**仍直接缩放画布。

### 5. Batch 4a Round 1（PR #83 已合入 `master`）与 Round 2 跟进（`feat/m6-batch4a-r2`）
- Round 1 完成上述 1–4 项并已合入 `master`；验证涵盖 `test_css_contract.py`、`test_checkbox_contract.py`、`test_i18n_keys.py`、`test_module_contract.py`、`test_knowledge_graph.py`、`test_knowledge_workspaces.py` 及 6 组 Playwright UI 测试。
- Round 2 跟进修复（PR 4a-r2）：桌面端 `/api/` 图片渲染解析 + 阅读模式段落间隙插入选择器；对称虚线关联（`auto` 默认阈值 `6` / `direct` / `branch`）与直连相关卡片绿色三向吸附；展开卡片四向连接点仅连线悬停显现；修复上级箭头灰圈；`ModalDialog` Portal 化与 `SplitCardDialog` 段落切分线 + 人工编辑（移除 AI 选项卡）；双行（默认）/单行展开卡表头防溢出；抽取框架 `SidecarPageCard`/`ResizeCorner` 并为考纲导图与预览弹窗接入 PDF 原页预览。

## Batch 4b：框架级「模块管理 › AI 工具」（含 MCP）与图谱右侧栏 AI 对话窗（PR 4b）

- **框架级「模块管理 › 模块详情 › AI 工具」**：
  - 列出模块注册的内置 AI 工具与共享框架工具（标只读/写入），提供**独立开关**（关闭后从模型 Tool Schema 剔除省 token）与**单工具权限（`auto`/`ask`/`disabled`）**，同页统一纳管该模块对外推送的 **MCP 工具**（`backend/core/mcp.py` / `ModuleManifest.mcp`）。
- **知识图谱右侧栏 AI 对话窗**（复用 `AgentDockPanel` + `HarnessChatView`）：
  - 按工作区隔离会话与 `Agents.md`；每轮动态注入 <100 token 轻量画布焦点（中心卡 `id+标题+分支标题` + 已展开卡 `id+标题`）。
  - 完整图谱读写编排工具（含原 `SplitCardDialog` 移交过来的「**AI 辅助拆分短文**」工具，复用后端 `split.py` 拆分预览与应用逻辑）+ 经 `backend/core/materials.py` 三步渐进式只读材料检索（遵守模块不互引用红线）。
  - 复合变更单一次审批 + 删卡/删分支/合并/覆盖长文强制审批并写 `kg_card_versions` 快照；全部跨区读写护栏参数在设置页开放手动调试，跨区写合并授权与 diff 为单张醒目审批卡。
- **验证**：`test_module_contract.py`、`test_materials_and_review.py`、`test_data_contract_invariants.py`、`test_i18n_keys.py` 及对应前后端单测与 UI 测试。
