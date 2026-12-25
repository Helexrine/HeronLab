# 复习（`modules/review`）

> 每天到期的东西集中在这里过一遍：测验题先作答，知识卡片整张回忆。哪些模块能加入复习由它们自己声明（`frameworks/review.md`），设计原因见 `decisions/ADR-013`。

**现状**：首页汇总、单张与列表两种视图、撤销、暂停、设置和管理页已可用；可在模块管理里关闭，排期保留。

## 从哪里看代码

| 要改什么 | 从这里开始 |
| --- | --- |
| 排期、每日上限、今天的队列、撤销 | `backend/core/review.py`；算法 `review_fsrs.py`（FSRS-5） |
| 设置、首页汇总、队列接口、到期提醒 | `backend/modules/review/`（`/api/modules/review/*`） |
| 页面与首页 | `frontend/src/modules/review/ReviewPage.tsx`、`ReviewHome.tsx` |
| 一轮复习（单张、列表、快捷键、撤销） | `ReviewSession.tsx` |
| 管理页（全部排期，筛选与批量操作） | `ReviewManage.tsx`，接口 `/items`、`/batch`、`/batch/undo` |
| 设置页 | `ReviewSettingsPanel.tsx` |
| 每一项怎么显示 | 来源模块的 `reviewFace` |
| 测试 | `tests/test_review.py`、`frontend/ui-tests/review*.test.mjs` |

表结构见 `DATA_SCHEMA.md`。

## 不能违反的边界

1. **不导入、不点名任何来源模块**：来源只从模块声明里取。
2. **关掉来源模块只是不显示**，排期原样保留，重开后继续。
3. **评分和撤销只改排期与记录**，不改来源模块的内容。只复习一组时，撤销只撤这一组今天的上一次评分；一次按建议记下的几项一起撤销；撤销的项显示不出来时要说出标题（多项时说条数）。
4. **管理页只改排期**，不改也不删原内容；批量操作只作用于筛选后勾选的项，每种都能撤销。
5. 快捷键在应用设置的 `reviewShortcuts`；测验自己的快捷键是另一组。

## 已知坑点

- 从消息点“去复习”总是到“今天”（`attention.opens: "home"`），从导航栏进来仍回到上次的标签。
- 每天的新条目上限是所有来源共用的。关掉一个来源后，角标数字可能和首页差几项。
- 「改为今天到期」不动未开始的项（它们按每日新条目上限进来）；超过每日复习上限的仍要排队。
- 管理页一次读全部条目、分批显示（每批 200）。5000 项时接口约 60 毫秒。
- 上次用的视图记在浏览器本地存储 `heron.review.view`。

## Pending

（暂无）
