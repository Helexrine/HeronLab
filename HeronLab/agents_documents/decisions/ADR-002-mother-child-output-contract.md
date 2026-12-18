# ADR-002: Mother/Child `output/manifest.json` 隔离与 `heron_managed` 保护

- **Status**: Accepted
- **Date**: 2026-12-18（回填自既有架构）
- **Scope**: `backend/core/vault_publisher.py`, `heron_data/workspaces/<module>/<slug>/output/`

## 背景（Context）

各学习模块在加工过程中会产生大量中间产物（原始 PDF、OCR JSON、切片文本、`state.json` 等）。如果直接把工作区目录挂载进用户的 Obsidian Vault，不仅会污染知识库，还存在覆盖用户手写笔记的数据丢失风险。

## 决策（Decision）

1. **Mother/Child 契约**：每个模块工作区将中间产物隔离在 `raw/`、`ocr/`、`parsed/`、`state.json` 内，仅向 `output/` 目录输出最终成品 Markdown、图片及 `output/manifest.json`。
2. **单一发布入口**：`backend/core/vault_publisher.py` 严格只读取 `output/manifest.json` 将文档投影到 Obsidian Vault（按学科与模块目录 `00_Syllabus_Maps`、`10_Textbooks`、`20_Media_Notes`、`30_Question_Bank` 组织）。
3. **写前保护门禁**：若 Obsidian 目标路径已存在文件，仅当其头部前 600 字符包含 `heron_managed: true` 时才允许覆盖；否则跳过并上报 `skipped`，绝不破坏用户手写内容。

## 放弃的备选方案（Rejected Alternatives）

- **直接在 Obsidian Vault 内创建工作区**：中间文件与缓存会严重污染 Obsidian 图谱和全文搜索。
- **强制覆盖同步**：一旦用户在 Obsidian 中手动编辑或创建同名笔记，会造成不可逆的数据丢失。

## 后果与约束（Consequences）

- 任何未来模块（如 `past_papers`、`video_notes`）只要产出符合 `output/manifest.json` 规范的目录，即可零改动复用 Obsidian 发布器。
- **必须遵守**：模块生成的待发布 Markdown 必须在 frontmatter 中写入 `heron_managed: true`；禁止绕过 `vault_publisher.py` 直接向 Obsidian Vault 写文件。
