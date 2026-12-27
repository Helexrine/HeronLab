# 导图与大纲框架（`frontend/src/components/framework/map`）

> 只有前端。在 manifest 的 `uses` 里写 `map`。

## 什么时候用

内容是一层层的条目（可以共用、可以互相关联），要能缩放浏览，左侧配一个跟着走的大纲。

## 要提供什么

- 条目 `MapItem[]`（`types.ts`）：`id`、`title`、`branches`、`hasBody`，可选 `aliases`、`eyebrow`（标题上方一行灰色小字，用于跨组提示）、`badge`，以及 `mark`（模块自己的小图标，节点和大纲行都显示）。用 `useMemo` 生成，否则每次渲染都重新排版。
- 界面词 `MapLabels`；`storageKey`，本机记住的内容用它做前缀，定了不要改。
- 当前中心条目、展开了哪些节点（节点键 `root/<分支>/<id>`）、返回历史都由模块保管。
- `ItemMap` 和 `ItemOutline`。大纲放在页面里，布局照图谱页。

## 按需给出的操作

没给的就没有对应的按钮和手势：

| 属性 | 不给时 |
| --- | --- |
| `menuFor` / `itemMenu` / `branchMenu` | 没有“…”按钮 |
| `pins` + `onPin` + `onResetPins` | 节点不能拖动，没有“恢复自动排布” |
| `onTrash` | 没有垃圾桶 |
| `onDrop`、`onAdd`、`onCreate` | 大纲不能拖、没有加号和新建 |
| `onCreateBranch` | 大纲「当前」底部没有新建分支按钮 |
| `onDropToBranch` | 不能从大纲拖到画布分支框或空白处生成临时游离卡 |
| `onSetParent` / `initialFloating` | 不显示上方黄色上级吸附区，也不支持柔和切入目标卡并聚焦游离卡 |
| `onConnect` / `isCrossGroup` | 卡片节点没有四边方形连接点，不触发跨组判断 |
| `similar` | 大纲没有“待整理”筛选 |
| `footer`（`ItemOutline`） | 侧栏底部不渲染额外入口（如「已归档」链接） |
| `renderOpen` | 点击条目直接进入 |

## 例子

- 知识图谱（可编辑）：`modules/knowledge/KnowledgePage.tsx`，转换在 `cardItems.ts`。
- 考纲（只能浏览）：`modules/syllabus/syllabusMap.ts`、`SyllabusMapView.tsx`、`useSyllabusMapPlace.ts`。

## 常见的坑

- `renderOpen` 的内容放在 `.kg-reader` 框里（样式在 `map.css`），滚动区用 `.kg-reader-body`（缩放后加 `.is-resized` 自动填满高度），否则滚轮会变成缩放。打开的内容比一张卡片宽时（并排两张），`onHeight` 的第二个参数给出总宽度。
- 根分支只占右/左/下三侧（上方保留给上级卡片箭头 `A ← B`）；`dx=0, dy=0` 的 pin 仅保留方位并参与自动排布。
- 大纲「全部」视图按「卡片 › 分支 › 子卡片」真实层级递归展开（含空分支，关联分支收在末尾标灰），多归属副标题直接显示 `A、B`。
- 根节点即使 `hasBody` 为假也会调用 `onOpen`；没有内容可开的条目，模块忽略即可。
- 换了一整套内容（换一本、换一个目录）时，给 `ItemMap` 和 `ItemOutline` 换 `key`。
- 展开状态由模块决定，想默认展开就在进入条目时填好节点键。
- 带 `badge` 或 `eyebrow` 的节点高 58（`BADGED_HEIGHT`），`mapLayout.ts` 已在布局与拖动换算（`baseHeight`）中统一计入；`ItemOutline` 在 `centerId` 不在当前条目列表时会自动展示全部条目并隐藏视图切换。
- 类名保留 `kg-` 前缀，界面测试依赖它。
