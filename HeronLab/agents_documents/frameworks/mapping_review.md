# 映射审核（`mapping_review`）

> AI 提议“这一条归到哪个目标”，用户逐条或成批批准后才写进 `knowledge_mappings`。文字拿不准的条目要先核对，核对就在审核页里完成。设计原因见 `ADR-014`。

## 什么时候用

- 材料来自材料接口（见 `materials.md`），目标是你的模块里的东西。
- 不适合：AI 没有参与、用户直接手动建立的对应关系，直接用 `mapping_store.py`。

## 模块要提供什么

| 部分 | 做什么 |
| --- | --- |
| 声明 | `uses` 写 `mapping_review`，另有 `mapping_target` |
| 存审核记录 | 在 `db.py` 建一张自己的表，交给 `RunStore(表名, 编号前缀)` |
| 开始 | `choose_units()` 核对所选单元；自己组成记录并保存 |
| 目标 | `ReviewTargets(target_type, ids, scope_id, homes)`；`ids` 把审核用的编号换成写入映射表的编号 |
| AI 提议 | 自己写提示词和调用，结果交给 `store_proposal()` |
| 用户的决定 | 接口转交给 `change_homes()`（返回跳过了几条）和 `change_duplicates()` |
| 页面 | `MappingReview` 传入条目、目标、归属和操作；左侧目标列表用 `TargetSidebar` |

`MappingReview` 不传 `onNewTarget` 就没有“新建”按钮，不传 `onDuplicates` 就没有“重复”页。目标叫什么由 `targetWord` 决定。

归属默认存在审核记录里。要存在别处时，实现 `HomeRecord` 的 `read` 和 `write`，传给 `ReviewTargets.homes`。

## 文字核对的规则

- 有**没把握且没决定**的存疑：不预先勾选，不能批准，显示“先核对文字”。后端同样拦截。
- 成批批准会跳过这些条目，并告诉用户跳过了几条。“改归属”可以保存，但不算批准。
- 有把握的改动照常勾选和批准，可以点“看改动”查看或撤回。
- 决定写回材料，文字在每次读取时重新算；已经批准的保持批准。
- 位置已丢失的旧存疑（`history`）只显示，不拦截。

## 看哪里的例子

- 后端：`backend/modules/knowledge/runs.py`、`mapping_router.py`
- 页面：`frontend/src/modules/knowledge/mapping/MappingView.tsx`
- 测试：`tests/test_materials_and_review.py`、`frontend/ui-tests/mapping-review.test.mjs`

## 常见的坑

- 审核记录里的字段名不能改，用户的旧记录靠它们打开（`tests/fixtures/mapping_runs_before_framework.json` 由改动前的程序生成，不要重新生成）。
- 旧记录没有写来源模块，由 `_FORMER_SOURCE` 补上，这是框架里唯一允许出现模块名的地方。
- 一次审核只改自己批准过的映射（`evidence.run_id`），其它审核或手动建立的不动。
- 文字核对后要重新读取审核记录（`onTextChanged`），勾选和数量才会跟着变。
