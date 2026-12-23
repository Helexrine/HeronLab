# ADR-013: 复习从测验拆出，排期做成框架

- **Status**: Accepted（取代 `ADR-008` 中“Anki 复习属于测验”的部分）
- **Date**: 2026-12-23
- **Scope**: `backend/core/{review,review_fsrs,module_registry,db}.py`, `backend/modules/{review,quiz,knowledge}/`, `frontend/src/modules/{review,quiz,knowledge}/`

## 背景（Context）

间隔复习原来写在测验模块里，别的内容用不上。用户希望知识卡片也能隔几天整张回忆一次，问答式和回忆式放在同一个地方复习。

## 决策（Decision）

1. 排期放在 `backend/core/review.py`，按（模块 id，条目 id）记录，评分三档。
2. 复习是一个可关闭的普通模块；首页、评分、快捷键和撤销在这里。
3. 来源模块在 manifest 声明 `ReviewSource`，在前端提供 `reviewFace`，自己画内容。
4. 同一个队列有单张和列表两种视图。生词这类短条目一张张看太累，列表一屏能过很多项。
5. 新表 `review_schedule`、`review_log`。旧的 `review_cards` 原样留着但不再读写；里面只有测试数据，不迁移。

## 放弃的备选方案（Rejected Alternatives）

- **各模块自己做复习**：同样的排期和界面要写几遍，每天要去几个地方。
- **复习模块直接读来源模块的表**：违反模块之间不互相依赖的约定。
- **把旧排期迁到新表**：评分档数和归属都变了，现有数据不是真实学习记录。

## 后果与约束（Consequences）

- 关掉复习模块时，各处“加入复习”按钮一起隐藏。
- 来源模块删除、合并、换编号条目时必须同时处理排期。
