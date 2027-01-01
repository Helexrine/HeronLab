# 考纲库与考纲解析（`modules/syllabus`）

> 管理考纲：导入、识别、分 Part 提取考点、选修路线、跨教材映射与覆盖率，并发布映射大纲到 Obsidian。设计原因见 `ADR-006`（三层模型）与 `ADR-007`（共享映射）。

**现状**：功能已全部落地。旧的 `/api/modules/textbook/syllabi*` 接口和 `textbook/` 下的兼容文件已删除。

## 从哪里看代码

| 要改什么 | 从这里开始 |
| --- | --- |
| 模块声明与 Agent 预设目标 | `backend/modules/syllabus/manifest.py` |
| 接口 | `router.py`（含 `GET /{syllabus_id}/pdf-page` 原 PDF 页面渲染）、`schemas.py` |
| 考纲增删改、归档、路线、覆盖率、考点迁移 | `library.py` |
| 考纲各表的读写；建表与升级 | `store.py`；`tables.py` |
| Part 识别与考点提取 | `parser.py`、`preprocessor.py`、`prompts.py` |
| AI 配对、重算与大纲发布 | `mapper.py`（材料经材料接口读取，不认识来源模块；见 `frameworks/materials.md`） |
| 映射审核 | `review.py`（归属以映射表为准，见 `frameworks/mapping_review.md`）、`records.py`（`syllabus_mapping_runs`）、`sources.py` |
| 模块设置 | `settings.py` |
| 页面 | `frontend/src/modules/syllabus/SyllabusToolPage.tsx`；从材料映射 `SyllabusMappingStart.tsx`，审核 `SyllabusReviewView.tsx`，覆盖证据 `SyllabusCoverageEvidenceTable.tsx`、`PointEvidence.tsx`，页图弹窗 `SyllabusPagePreviewModal.tsx`（默认「原页」PDF 并支持切换「提取文字」，无 PDF 自动回退） |
| 考点导图和大纲（只能浏览） | `syllabusMap.ts`（考纲转条目与色条，纯函数）、`SyllabusMapView.tsx`、`useSyllabusMapPlace.ts`、`SyllabusPointPanel.tsx`（复用框架 `SidecarPageCard`/`ResizeCorner` 侧挂考纲与教材 PDF 原页）；框架见 `frameworks/map.md` |
| 点开一条映射看正文（导图并排卡片与侧挂教材原页、覆盖表弹窗） | `MappingDetail.tsx`；内容来自 `/api/materials/item-detail`，考纲不认识来源模块 |
| 测试 | `tests/test_syllabus_*.py`（含 `test_syllabus_pdf_page.py`）、`frontend/ui-tests/syllabus-map.test.mjs` |

## 数据流

导入 → OCR 得到 `raw.md` → 识别 Part，用户校对 → 逐 Part 提取考点（可单独重跑一个 Part）→ 从材料映射（按知识点精细 / 按章节目录粗略），AI 给建议，审核归属 → 覆盖率与大纲。没有 Part 的旧考纲仍走 `/slice` 与旧版提取。

- 三层数据：`syllabus_parts`、`syllabus_library_points`、`syllabus_routes`；`syllabus.json` 是同步快照，读取时以数据库为准。
- `parts/<part_id>.json` 缓存单个 Part 的正文，单独重跑后靠它重新拼出全文。
- 有考点时默认进入浏览态，点「编辑 / 维护」才显示各步骤。

## 不能违反的边界

1. **`point_id` 创建后不变**，重跑提取时保留；编号只在同一个 Part 内唯一。
2. **映射只存 `knowledge_mappings`**，不再读教材的 `parsed/mapping.json` 或 `syllabus_kp_links`。
3. **用户拒绝过的映射不自动恢复**，也不计入覆盖数。
4. **路线校验只提示，不阻止保存**。
5. **覆盖率分母**只含当前路线中 `content` 部分的考点，术语表与参考页不算。
6. **删除、改名和考点迁移会同时改目录、数据库与映射**，任一步失败都要全部恢复。
7. **只读接口不创建目录**，包括单页预览与引用查询。
8. **静态路由写在 `/{syllabus_id}` 之前**，否则会被它截走。
9. **打开审核和配过的范围不调用模型**；重新配要用户勾选，已批准和已驳回的不改写。回滚只撤这次任务写入且之后没人动过的行（`mapping_store.revert_mappings`），不要整本恢复快照。

## 已知坑点

- “配过”按记录里的 `asked`（单元 + 路线）或映射表里已有该单元的行判断；换路线会再问一次。
- 旧映射没有 `evidence.confident`，审核页默认不勾选，也不会自动确认。
- 细映射有把握的由程序自动确认（设置 `auto_confirm`，默认 `on`）；重跑会更新它们，用户确认的不动。

- 导图的色条只把**已确认**算作有材料；覆盖率把“建议”也算已覆盖，两处数字可以不同。
- 导图打开时页面用 `registerDirectory(null)` 收起考纲目录，自己画大纲。
- `SnapBoard` 面板 ID（`step1`、`step2`、`step3`、`results`）存在用户的 `localStorage` 里，不要改名。
- 考纲目录可能与标题不同，归属以目录内 `syllabus.json` 的 `syllabus_id` 为准，不要手工移动目录。
- 标题唯一性（忽略大小写与首尾空白，冲突返回 409）只在新建和改名时检查，上传与导入不检查。
- 设置从未保存过时沿用教材模块的默认模型；保存过一次后完全独立，空值也算。映射模型依次取：本次指定 → `mapping_profile_id` → `extract_profile_id`。
- `library.py` 仍为绑定过考纲的教材工作区写入考点副本（`materialize_to_workspace`），改考点时会一并更新。
- 单测要替换 `materialize_to_workspace` 或 `bind_workspace` 时，patch `backend.modules.syllabus.library`；解析函数 patch `backend.modules.syllabus.parser`。
- `U+F0D8` 在 Wingdings 中是箭头，在 Symbol 字体中是 `¬`；`preprocessor.py` 按位置与后文判断，不要直接改 `_PUA_MAP`。

## Pending

（暂无）
