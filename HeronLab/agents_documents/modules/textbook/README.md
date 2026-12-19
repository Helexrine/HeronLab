# Textbook 模块 — 小地图（README）

> **一句话定位**：教材解构工作台——将教材 PDF/本地文件数字化切章、按需调用章节子 Agent 精炼笔记、与考纲渐进式映射，并发布至 Obsidian Vault。

## 核心入口文件

| 层级 | 路径 | 职责 |
| --- | --- | --- |
| 后端路由 | `backend/modules/textbook/router.py` | `/api/modules/textbook/*` 工作区、导入、切章、精炼、映射、发布路由 |
| 后端流水线 | `backend/modules/textbook/book_ingestor.py` | 教材导入、OCR 调用与 TOC 切章 |
| 后端精炼 | `backend/modules/textbook/chapter_harness.py` | 按章子 Agent 精炼与 Preset 注入 |
| 后端映射 | `backend/modules/textbook/mapper.py` | 粗粒度与渐进式考纲-知识点映射及 `output/` 生成 |
| 后端状态/配置 | `backend/modules/textbook/state.py`, `settings.py` | 工作区 `state.json` 原子读写与内置提取 Preset 管理 |
| 前端页面 | `frontend/src/modules/textbook/TextbookToolPage.tsx` | 主工作台（注册为 `HERON_TABS` 的 `textbook`） |
| 前端子组件 | `frontend/src/modules/textbook/TextbookSettingsPanel.tsx`, `SyllabusLibraryModal.tsx` | 模块配置面板与考纲绑定弹窗 |
| 自动化测试 | `tests/test_chapter_slicing_and_gate.py`, `tests/test_progressive_mapping_and_vault.py`, `tests/test_api_routes.py` | 切章、精炼、映射与路由回归测试 |

## 跨模块交互边界

- **依赖 `syllabus`**：通过 `bind` 接口引用全局考纲库的 `syllabus_id`；当前 `syllabus` 的后端路由也暂写在 `backend/modules/textbook/router.py`（`/syllabi*` 路由段）。
- **依赖框架层**：`HeronDB`、`jobs`、`ocr_providers`、`llm_client`、`vault_publisher`、`DirectorySidebar`、`SnapBoard`、`AgentDockPanel`。

## Swarm 隔离提示

修改本模块时，只需读本目录 `architecture.md` + `state.md`；**无需读取** `modules/sessions/*` 或 `modules/syllabus/*`（除非改动 `router.py` 的共享区域）。
