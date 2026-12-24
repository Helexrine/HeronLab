# 框架：复习排期（`review`）

## 什么时候用

模块里有“隔几天再看一次”或“隔几天再答一次”的东西。排期、每日上限、评分按钮、快捷键、撤销和首页汇总都由框架和复习模块提供，模块只说明每一项怎么列出、怎么显示。

## 要提供什么

1. manifest：`uses` 加 `"review"`，并声明 `review=ReviewSource(mode=…, describe=…)`。
   - `mode="recall"`：先回想，翻开后自评。`mode="answer"`：先作答。
   - `describe(db, item_ids) -> dict[str, ReviewItem]`：给出标题、分组、副标题。认不出的编号直接不返回，它会被跳过，排期保留。
   - `ReviewItem.listable=True` 表示这一项能在列表里占一行。
   - `ReviewItem.tile=True`（同时 `listable`）表示这一项带图片，列表视图按分组排成图片网格。
2. 加入与暂停：模块自己的接口调用 `backend/core/review.py` 的 `add`、`pause`、`resume`。编号用模块 id 和条目 id 这一对。
   - 复习的管理页也用 `describe` 取标题和分组（按标题搜索靠它），几千项时要快。
3. 前端 `HERON_TABS` 里声明 `reviewFace`，属性见 `ReviewFaceProps`：
   - 按 `itemId` 用自己的接口读内容；`revealed` 为假时不能露出答案。
   - 作答类在用户提交后调用 `onSuggest(1|2|3)` 和 `onReveal()`。
   - `layout` 为 `card` 时一屏一项，为 `row` 时只占列表里的一行，为 `tile` 时是图片网格的一格：图片至少 180 像素、可放大，只判一次。网格和评分按钮由复习页提供。
4. 模块页面只在 `reviewAvailable` 为真时显示“加入复习”“暂停复习”。
5. “打开原处”会调用 `onNavigateTab(<模块 id>, "item:<条目 id>")`，页面按 `initialWorkspaceId` 定位。

## 条目变化时要跟着处理

| 发生了什么 | 调用 |
| --- | --- |
| 条目删除 | `review.remove` |
| 删除可以撤销 | 删之前 `review.snapshot`，撤销时 `review.restore` |
| 复制或重新导入后换了编号 | `review.restore(…, id_map=…)` |
| 两项合并成一项 | `review.transfer` |

这些函数都接收 `conn`，和模块自己的改动放在同一个事务里提交。

## 例子

- 回忆类：`backend/modules/knowledge/store.py`（`describe_for_review`、`set_review`、`merge_cards`、`delete_card`、`restore_card`），页面 `frontend/src/modules/knowledge/KnowledgeReviewFace.tsx`。
- 作答类：`backend/modules/quiz/review_items.py`、`repository.py`（归档与恢复），页面 `frontend/src/modules/quiz/QuizReviewFace.tsx`。

## 常见的坑

- 复习页同时打开多个模块的内容。复习面的样式类名要带模块前缀，键盘事件只处理自己输入框里的。
- 哪些模块开着只有页面知道。查询接口由页面传 `modules`；角标用 `ModuleAttention.parts` 扣掉关掉的模块。
- 评分时要带上页面看到的 `reps`，否则连按会记两次。
- 不要读写 `review_schedule`、`review_log` 表，也不要让模块之间互相导入。
- 一天从本机时间 04:00 开始（可设置），不是零点。
