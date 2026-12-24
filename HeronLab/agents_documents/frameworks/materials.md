# 材料接口（`materials`）

> 一个模块把自己的内容作为“材料”交出来，另一个模块把它映射到自己的目标。两边互不认识，按钮、选材料窗口和原书页图由框架生成。设计原因见 `ADR-014`。

## 什么时候用

- 你的模块有可以逐条引用的内容（条目、题目、笔记），想让别的模块映射：声明**材料来源**。
- 你的模块有目标（卡片、考点），想接收材料：声明**映射目标**，审核另见 `mapping_review.md`。
- 不适合：只是跳到别的模块的页面，用 `onNavigateTab` 和 `isTabVisible` 就够了。

## 来源模块要提供什么

manifest 的 `uses` 写 `materials`，`materials=(MaterialSource(...),)`。字段说明写在 `backend/core/materials.py` 里。

| 部分 | 必须 | 做什么 |
| --- | --- | --- |
| `kind`、`mapping_source_type`、`match_level` | 是 | 材料种类；写进映射表的两个字段 |
| `list_containers`、`list_units`、`load_items` | 是 | 容器（一本书）、目录树、条目的当前文字 |
| `prepare` | 否 | 把还没准备好的单元变成条目，返回后台任务 |
| `label`、`unavailable_label`、`hint` | 否 | 选材料窗口里的分组名、用不了的单元的标记和说明，都写成（中文, 英文） |
| `page_image` | 否 | 原页图片，并框出指定文字 |
| `item_detail` | 否 | 一条材料的全部内容，按 `core`、`derivation`、`formulas`、`pitfalls` 分段（Markdown）。没有时细粒度条目只显示 `text`，粗映射不显示正文 |
| `decide_doubt` | 否 | 保存用户对存疑文字的决定；条目带 `doubts` 时要有 |
| `get_settings`、`save_settings` | 否 | 准备时用的模型和提示词，显示在映射设置里 |

页面上放 `MapToButtons`，每个接收这种材料的模块会各得到一个“映射到……”按钮。页面上不同步骤各出各的材料时，用 `kinds` 限定这一处代表哪几种。同一模块有几种材料时按钮仍只有一个，选材料窗口里按种类分组。`MaterialItem.details` 是给提示词用的结构化内容，不写进映射表。

## 目标模块要提供什么

manifest 写 `mapping_target=MappingTarget(target_type, accepts)`。`accepts` 为空表示只登记目标类型。页面上放 `MapFromButton`（没有可用来源时自动隐藏）和 `MaterialPicker`，并接收 `startMapping`。`MaterialPicker` 先准备好所选单元，再调用 `onConfirm`；失败时窗口和勾选都保留。目标可以用 `children` 放自己的选项，用 `noteOf` 在单元后标注状态，用 `onChoose` 跟着勾选变化。

## 看哪里的例子

- 来源：`backend/modules/textbook/materials.py`；最小的例子 `tests/example_module/materials.py`
- 来源（一个模块两种材料）：`backend/modules/textbook/chapter_materials.py`
- 目标：`frontend/src/modules/knowledge/mapping/MappingStart.tsx`、`modules/syllabus/SyllabusMappingStart.tsx`
- 按钮：`frontend/src/modules/textbook/SectionItemsPanel.tsx`
- 测试：`tests/test_materials_and_review.py`、`frontend/ui-tests/textbook-mapping.test.mjs`

## 常见的坑

- 条目编号写进映射表后就不能改格式；内容变了改 `version`。
- `load_items` 遇到已经不存在的单元要跳过，不要报错，审核页会显示缺了几条。
- 不存在用 `LookupError`，做不到用 `ValueError`，后者的文字会直接给用户看。
- `Unit.key` 为空的行只是标题，不能勾选；`unavailable` 表示知道有这部分内容，但现在还用不了。
- 引用链接 `#src/<容器>/<页码>` 不含模块名，框架按容器编号找来源，所以容器编号要全局唯一。
- 关闭来源模块只隐藏入口，已有的映射和审核记录都保留。
- 从材料页跳来时，页面上的勾选对得上就选中这些；否则选中这本书里已经准备好的全部单元（该模块接收的各种类都算），不会自动送去提取。
