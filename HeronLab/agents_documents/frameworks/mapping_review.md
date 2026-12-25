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

归属默认存在审核记录里，整条一起批准。要存在别处时，实现 `HomeRecord` 的 `read` 和 `write`，传给 `ReviewTargets.homes`。

**以映射表为准**：用 `HomesInTable(target_type, ids, scope_id).targets`。每个“材料—目标”各自待审、批准、驳回、待更新，批准时带上 `cid`，只改动过的行。没有单独的审核草稿，别处改了状态，审核页跟着变。材料已经不在的条目传 `ref["gone"]` 快照：照常显示、可驳回，不能批准。

左侧目标多时给 `group`，`TargetSidebar` 和“改归属”按组显示；超过 12 个目标时“改归属”可以搜索。

## 自动确认

`store_proposal(..., auto_confirm=True)` 在存下提议后调用 `confirm_by_rule()`；自己写映射表的模块逐行用 `passes_rule()`。要同时满足：

- 模型有把握；不是粗映射；材料还在且是当前版本；文字没有待核对的存疑。
- 用户没有驳回或撤回过这一对。
- 重复条目：有把握且判为“相同”。

状态仍是 `confirmed`，`evidence.confirmed_by: "auto"`；没有这个字段的都是用户确认。用户批准后去掉标记；`reopen` 恢复待审，并在 `evidence.no_auto` 记住。判断用 `mapping_store.is_auto()`，不要把所有 `confirmed` 当成用户的决定。

页面把 `count_by_rule()` 的数字传给 `byRule`，大于 0 时出现“按规则处理已有的”。任务结束的说明用 `outcome()`。

## 和目标上原有的条目比较

目标模块可以把这次以外的条目放进 `run["others"]`（编号接在自己的后面，带 `book`；材料已不在的用 `gone` 写明剩下的文字）。`resolve_items()` 会一起读出，但它们没有归属。重复组可以同时含两边的编号，确认规则相同；页面把它们经 `otherItems` 传给 `MappingReview`。只处理重复用 `confirm_repeats_by_rule()`。例子见 `backend/modules/knowledge/runs.py`。

## 文字核对的规则

- 有**没把握且没决定**的存疑：不预先勾选，不能批准，显示“先核对文字”。后端同样拦截。
- 成批批准会跳过这些条目，并告诉用户跳过了几条。“改归属”可以保存，但不算批准。
- 有把握的改动照常勾选和批准，可以点“看改动”查看或撤回。
- 决定写回材料，文字在每次读取时重新算；已经批准的保持批准。
- 位置已丢失的旧存疑（`history`）只显示，不拦截。

## 看哪里的例子

- 归属存在审核记录里：`backend/modules/knowledge/runs.py`、`frontend/src/modules/knowledge/mapping/MappingView.tsx`
- 以映射表为准：`backend/modules/syllabus/review.py`、`frontend/src/modules/syllabus/SyllabusReviewView.tsx`
- 测试：`tests/test_materials_and_review.py`、`tests/test_auto_confirm.py`、`frontend/ui-tests/mapping-review.test.mjs`、`auto-confirm.test.mjs`

## 常见的坑

- 审核记录里的字段名不能改，用户的旧记录靠它们打开（`tests/fixtures/mapping_runs_before_framework.json` 由改动前的程序生成，不要重新生成）。
- 旧记录没有写来源模块，由 `_FORMER_SOURCE` 补上，这是框架里唯一允许出现模块名的地方。
- 一次审核只改自己批准过的映射（`evidence.run_id`），其它审核或手动建立的不动。
- 归属存在审核记录里时，移走还没批准过的条目会在映射表留一行 `rejected`，以后的审核靠它知道用户不要这一对。
- 文字核对后要重新读取审核记录（`onTextChanged`），勾选和数量才会跟着变。
