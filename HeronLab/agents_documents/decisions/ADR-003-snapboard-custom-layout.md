# ADR-003: 自研轻量指针拖拽分栏 `SnapBoard` 替代第三方停靠库

- **Status**: Accepted
- **Date**: 2026-12-18（回填自既有架构）
- **Scope**: `frontend/src/components/framework/SnapBoard.tsx`, `frontend/src/components/framework/types.ts`

## 背景（Context）

各模块工作台由若干步骤卡片（如导入、切分、精炼、预览）组成，用户希望自由拖拽重组或并排对照，同时需要在 WebView2 桌面端保持低体积、可控的交互手感与稳定的主题/双语样式。

## 决策（Decision）

1. 自研轻量布局组件 `SnapBoard`，采用受控的 **行模型（`SnapRow`: `full` 单栏行 / `split` 左右双栏行）** 与 Pointer Events 指针拖拽（支持 `left` / `right` / `center` 与顶/底边吸附预览）。
2. 通过 `normalizeRows()` 在加载时自动对账持久化布局与当前 `blocks` 定义，保证新增或删除面板时不会出现孤儿 ID 或白屏。
3. 按 `boardId` 持久化至 `localStorage`（前缀 `heron.snapBoard.v1.`），并提供 `resetSnapBoardLayout(boardId)` 一键重置。

4. （2026-12-22 补充）`split` 行的左右两侧改为「列」，每列可叠放多个面板，并保存列宽 `leftShare` 与面板高度 `size`；旧布局中 `left` / `right` 为单个 ID 的写法仍可读取。只支持两列，不做任意嵌套。

## 放弃的备选方案（Rejected Alternatives）

- **引入 FlexLayout / GoldenLayout / React-Grid-Layout**：依赖重、样式覆写成本高，在 WebView2 下拖拽行为与自定义双色主题/滚动条难以完全贴合，且自由网格容易产生碎片空白。
- **固定静态排版**：无法满足用户在不同屏幕宽度下并排对照（如目录 + 预览）的需求。

## 后果与约束（Consequences）

- 零额外运行时依赖，布局状态数据结构极简、可预测且自动容错。
- **必须遵守**：新模块接入 `SnapBoard` 时只需提供稳定的 `boardId`、`blocks: SnapBlockDef[]` 和 `defaultRows: SnapRow[]`；不要随意修改已上线模块的 `block.id`，以免触发用户本地布局回退。
