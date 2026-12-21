# 交接文档：侧边栏对话 / 会话管理 / Quiz UI / JetPunk 多题型 / LLM 截断 / 挂图推送

> **适用场景**：供下一对话直接作为冷启动执行蓝图，通过「主 Coordinator + 4 个零写冲突并发 Worker」在**单轮对话内**一次闭环解决全部 6 项问题并完成测试、文档同步与桌面端打包。
> **前置必读**：仍须遵循 `AGENTS.md` 硬约束（大改动提交 git、界面简洁、交付人工核验前必须打包、收尾同步 `agents_documents`）。

---

## 1. 性价比最优的任务处理架构（Neon Medium + Helium High）

### 角色与模型分配总览

| 角色 | 推荐模型 | 负责问题 | 选型理由 | 写入范围（严格互斥） |
| --- | --- | --- | --- | --- |
| **Coordinator（主 Agent）** | **Gemini Neon (Medium)** | 派单、契约校验、联调验收、Doc-Sync、Git 提交与桌面打包 | 需统筹跨前后端契约（尤其是问题 6 的资产协议）与最终质量门禁 | `agents_documents/*`（仅收口阶段） |
| **Worker 1（壳层与会话交互）** | **Gemini Helium (High)** | 问题 1（对话滚不上去）+ 问题 5（会话树折叠不保存） | 根因已精确到行号、改动集中在 2 个纯前端文件、无架构歧义，性价比最高 | `frontend/src/components/framework/HarnessChatView.tsx`<br>`frontend/src/modules/sessions/SessionManagerPage.tsx` |
| **Worker 2（Harness 截断 + Quiz MCP 挂图后端）** | **Gemini Neon (Medium)** | 问题 4（LLM 回复截断）+ 问题 6 后端/MCP 挂图链路 | 涉及 SSE 流式状态机、`finish_reason`/`max_tokens`、MCP Schema 与路径安全边界，需强推理 | `backend/core/agent_harness.py`<br>`backend/core/llm_client.py`<br>`frontend/src/api.ts`（仅 `streamAgentChat`）<br>`backend/modules/quiz/{mcp_service,ingestion}.py`<br>对应后端单测 |
| **Worker 3（JetPunk 多题型导入器）** | **Gemini Neon (Medium)** | 问题 3（JetPunk 多题型统一导入架构） | 需将单题型地图解析重构为自动探测 + 策略分流，并保证历史地图单测零回归 | `backend/modules/quiz/importers/jetpunk.py`<br>JetPunk 相关单测 |
| **Worker 4（Quiz 前端 UI + 题目挂图渲染）** | **Gemini Helium (High)** | 问题 2（Quiz UI 全面修复）+ 问题 6 前端挂图渲染 | 改动点清单明确、范围完全隔离在 Quiz 前端与 `.quiz-*` 样式段，执行快且稳 | `frontend/src/modules/quiz/**/*`<br>`frontend/src/styles.css`（仅 `.quiz-*` 段 L5932-6268）<br>`frontend/src/i18n/*`（仅新增 Quiz key） |

### 执行节奏（单轮闭环）
1. **Wave 1（全并发）**：Coordinator 一次性并行启动 Worker 1 ~ Worker 4（四个 Worker 写集合严格不相交，无合并冲突）。
2. **Wave 2（集成验收与收口）**：
   - Coordinator 核对 Worker 2（后端资产入库与路由）与 Worker 4（前端 `item.asset_ref` 加载 URL）的契约一致性；
   - 运行后端全量测试（含 `tests/test_data_contract_invariants.py`）与前端构建 `npm run build`；
   - 按 `agents_documents/MAINTENANCE.md` 更新 `project_state.md`、`modules/quiz/state.md`、`modules/sessions/state.md`、`changelog/UNRELEASED.md`；
   - 提交 git，并按 `project_architecture.md` 顺序执行桌面打包（`npm run build` → `build_sidecar.py` → `tauri build`）。

---

## 2. 跨 Worker 共享契约（派单前锁定，防联调返工）

1. **Quiz 题目配图加载契约（Worker 2 ↔ Worker 4）**：
   - 题项字段沿用 `QuizItemRecord.asset_ref`：
     - Deck 专属素材：`assets/<rel>` → 前端请求 `${backendUrl}/api/modules/quiz/decks/${deck.id}/assets/${rel}`（注意去重 `assets/` 前缀，与 `SvgMapPlayer.tsx` L416-426 保持一致）；
     - 模块共享素材：`shared:<rel>` → 前端请求 `${backendUrl}/api/modules/quiz/shared-assets/${rel}`。
   - 前端对 `.svg` 资产做与 `SvgMapPlayer` 同等的 DOM 清洗后内联展示（保证透明底/暗色适配清晰），对 `.png/.jpg/.webp/.gif` 使用 `<img>` 展示并带加载失败降级提示。
2. **文件写入边界**：
   - 除 Worker 2 外，其余 Worker **禁止修改** `frontend/src/api.ts`；
   - 除 Worker 4 外，其余 Worker **禁止修改** `frontend/src/styles.css`；
   - 所有 Worker **禁止修改** `agents_documents/*`，统一由 Coordinator 在收口阶段更新。

---

## 3. 各 Worker 详细任务书（可直接作为 Prompt 派发）

### Worker 1（`Gemini Helium (High)`）：对话滚动修复 + 会话树折叠持久化

- **写入白名单**：
  - `HeronLab/frontend/src/components/framework/HarnessChatView.tsx`
  - `HeronLab/frontend/src/modules/sessions/SessionManagerPage.tsx`
- **任务 1（问题 1：侧边栏对话被强行往下拽）**：
  - **现状根因**：`HarnessChatView.tsx` L420-422 在每次 `messages`、`liveTrace?.reasoning`、`liveTrace?.content_preview` 变化时无条件执行 `scrollEndRef.current?.scrollIntoView({ behavior: "smooth" })`，流式输出和 Trace 轮询期间用户无法上滚。
  - **改造要求**：
    1. 给 `.harness-messages` 绑定 `ref` 和 `onScroll`，维护 `isStickyBottomRef`（如 `scrollHeight - scrollTop - clientHeight <= 48` 视为贴底）；
    2. 仅当 `isStickyBottomRef.current === true` 时才自动滚底，且流式期间使用 `scrollTop = scrollHeight`（即时贴底，避免 `behavior: "smooth"` 队列打架）；
    3. 用户主动上滚后保持阅读位置不被拉回；切换会话或用户主动发送新消息时重新置为贴底；
    4. 可选：在离开底部且正在流式输出时，于消息区底部提供一个轻量「回到底部」按钮（遵守 `ui_design.md` 无多余阴影规范）。
- **任务 2（问题 5：会话管理折叠状态不保存）**：
  - **现状根因**：`SessionManagerPage.tsx` L87-92 的 `expandedModules`、`expandedFolders`、`expandedWorkspaces` 是纯内存 `useState`，且 L426/557/586 默认 `?? true`，切走标签页卸载后全部重置展开。
  - **改造要求**：
    1. 新增 `localStorage` 持久化键（如 `heron.sessionsTreeExpanded.v1`），保存/恢复 `modules`、`folders`、`workspaces` 三个折叠映射表（参考同文件 `loadSessionsSidebarPrefs` 的容错写法）；
    2. 保持与现有 `sidebarPrefs` 互不干扰，切换模块标签页再返回后折叠状态完整保留。

---

### Worker 2（`Gemini Neon (Medium)`）：LLM 截断根治 + Quiz 挂图后端/MCP 链路

- **写入白名单**：
  - `HeronLab/backend/core/agent_harness.py`
  - `HeronLab/backend/core/llm_client.py`
  - `HeronLab/frontend/src/api.ts`（仅 `streamAgentChat` 函数）
  - `HeronLab/backend/modules/quiz/mcp_service.py`
  - `HeronLab/backend/modules/quiz/ingestion.py`（按需微调，保持路径安全与原子回滚）
  - 相关后端测试文件（`HeronLab/tests/test_folders_storage_agent.py`、`HeronLab/tests/test_quiz_mcp.py`、`HeronLab/tests/test_quiz_ingestion.py`）
- **任务 1（问题 4：LLM 回复被莫名截断）**：
  - **现状根因**：
    1. `agent_harness.py` L427-448 未传 `max_tokens` 且完全忽略 `choices[0].finish_reason`，触发 `"length"` 截断时静默标记 `status="done"`；tool_calls 参数被截断时 L521 降级为 `{"_raw": ...}`。
    2. `MAX_AGENT_STEPS = 12`（L21/L404）用完后直接退出循环发 `done`，无任何提示。
    3. `agent_harness.py` L455-484 与 `llm_client.py` L294-318 的 `<think>` / `</think>` 解析未处理跨 chunk 拆分，且未闭合标签会把后续正文全部吞进 `reasoning`。
    4. `frontend/src/api.ts` L1894-1915 `streamAgentChat` 在 `done: true` 时未 flush `TextDecoder` 且丢弃 `buf` 尾包。
  - **改造要求**：
    1. 记录流式 `finish_reason`：若为 `"length"`，在持久化消息或 SSE 中给出明确的截断提示/状态，避免静默丢失；对 tool_call JSON 解析失败（尤其伴随 `finish_reason == "length"`）返回可读错误，让模型或用户知道参数因长度超限被截断。
    2. 达到 `MAX_AGENT_STEPS` 上限时，向会话追加并推送一条明确提示（如已达最大步数上限，请继续指令），而非静默结束。
    3. 重构 `<think>` / `</think>` 流式解析器，支持跨 chunk 边界尾部保留缓冲（tail carry），并在流结束时 flush 缓冲；仅当开标签位于流式思维起始语境或成对闭合时才吞入 reasoning，避免正文被误吞。
    4. 修复 `api.ts` `streamAgentChat`：循环结束后调用 `buf += decoder.decode()` 并解析残留事件块。
    5. 补充单元测试覆盖 `finish_reason="length"`、步数上限提示、跨 chunk `<think>` 解析。
- **任务 2（问题 6 后端：侧边栏生成并推送带图 Quiz 失败）**：
  - **现状根因**：
    1. `mcp_service.py` L48-97 中 `quiz_upsert_deck` / `quiz_validate_payload` 的 `payload` schema 仅为裸 `{"type": "object"}`，完全未告知模型 `assets[]`（`ref` / `content_text` / `content_base64` / `mime_type`）和 `items[].asset_ref` 的格式。
    2. 侧边栏 Agent 一次性把 20 张氨基酸结构式 SVG 塞进单次 `quiz_upsert_deck` 参数极易触顶截断；而先 `write_file` 写文件再传 `asset_ref` 会因未内联进 `payload.assets` 且工作区目录不同被 `ingestion.py` 报 `MISSING_ASSET`。
  - **改造要求**：
    1. 在 `mcp_service.py` 中完善 `quiz_validate_payload` 和 `quiz_upsert_deck` 的工具描述与 schema 示例，清晰声明 `items[].asset_ref`、`assets[]`（含 `content_text` 写 SVG、`content_base64` 写位图）以及禁止外部 URL 的约束。
    2. 设计安全、低 Token 消耗的本地资产接入机制（严格遵守 `ADR-008` 安全红线：零路径穿越、零外部 URL、零静默覆盖）：例如允许通过受控方式将当前工作区沙箱内由 `write_file` 生成的相对路径 SVG/图片素材，在 `agent_dock` 通道调用 `quiz_upsert_deck` 时按 `workspace_source_path`（或白名单资产注册）安全读入并复制到目标 Deck 的 `assets/` 目录，从根本上避免 20 张大图塞进单次 JSON 参数导致的截断。
    3. 补充 MCP 挂图推送单测（覆盖内联 SVG、工作区生成 SVG 挂载、路径穿越拦截、外部 URL 拦截）。

---

### Worker 3（`Gemini Neon (Medium)`）：JetPunk 多题型统一导入模块升级

- **写入白名单**：
  - `HeronLab/backend/modules/quiz/importers/jetpunk.py`
  - `HeronLab/tests/test_quiz_jetpunk_importer.py`（及新建或扩充的 JetPunk 多题型测试）
- **改造要求（问题 3）**：
  1. **保留单一 `jetpunk` 导入模块与现有 API 端点**（`/importers/jetpunk/fetch-url`、`/importers/jetpunk/import-local`），内部重构为「公共提取层 + 题型自动探测 + 策略分流」：
     - **Map 策略（`svg_map_click`）**：当页面存在地图 SVG / `svgUrl` / 地图元数据或显式传入 `svg_path` 时，完全沿用现有 4 级 SVG 解析、区域匹配与国家小卡生成逻辑，确保历史测试 100% 通过。
     - **Text 表格打字题策略（`text_recall`）**：无地图 SVG 且存在表格/列表 `answers` 时，提取每行提示列作为 `prompt`（多列可合并或将分组列写入 `section_title`，辅助提示写入 `payload.hint`），`answers` + `recommendedTypeins` 清洗为 `answer_canonical` 与 `aliases`，`card_type` 设为 `"generic"`（不强行套 `"country"`）。
     - **Picture 看图打字题策略（`text_recall` + 本地化 `assets[]`）**：识别图片题的题干图片引用，在本地 HTML 导入时优先从 `<stem>_files/` 解析对应图片并编码为 `assets[]`（`content_text` / `content_base64`）与 `item.asset_ref`，在线抓取时按只读 GET 拉取（遇反爬立即提示回退本地 HTML，绝不绕过验证码）。
     - **暂未支持题型（Multiple Choice / Tile Select 等）**：探测到对应题型标识且无可用文本/地图答案结构时，抛出明确的 `QuizValidationError`（说明识别到的 JetPunk 题型及当前支持范围），不再误报 `SVG_MISSING`。
  2. 在响应摘要 / `source_meta` 中返回识别到的 `detected_quiz_kind`（如 `map` / `text_table` / `picture`），便于草案校对与前端展示。
  3. 补充针对 Text 表格题、Picture 题、暂不支持题型及原有 Map 题的完整单元测试。

---

### Worker 4（`Gemini Helium (High)`）：Quiz 前端 UI 全面修复 + 题目挂图渲染

- **写入白名单**：
  - `HeronLab/frontend/src/modules/quiz/**/*`
  - `HeronLab/frontend/src/styles.css`（**仅限** `.quiz-*` 区块，L5932-6268）
  - `HeronLab/frontend/src/i18n/*`（仅增补 Quiz 缺失 key）
- **必读约束**：动手前必须先读 `HeronLab/agents_documents/ui_design.md`。
- **任务 1（问题 6 前端：文本题与 Anki 模式渲染 `item.asset_ref`）**：
  - 在 `TextRecallPlayer.tsx` 与 `QuizPlayerView.tsx`（Anki 模式卡片正面）增加统一的题干素材渲染组件（如 `QuizAssetViewer.tsx`）：
    - 当 `item.asset_ref` 非空时，按共享契约拼接 `decks/{deckId}/assets/...` 或 `shared-assets/...`；
    - SVG 文件拉取文本并经安全 DOM 清洗后内联展示（适配日/夜主题背景与清晰对比度，限制最大宽高不撑破卡片）；
    - PNG/JPG/WebP 等位图以 `<img>` 渲染，带 `max-width: 100%; max-height: 280px; object-fit: contain;` 及加载失败错误提示；
    - 确保“天然氨基酸看结构式写名称”在 Quiz 逐题作答与 Anki 复习正面都能完整显示结构式。
- **任务 2（问题 2：Quiz 页面 UI 缺陷逐项清零）**：
  1. **修复错误 CSS 变量与暗色适配**：将 `var(--accent)` → `var(--color-accent)`、`var(--danger)` → `var(--color-danger)`、`var(--border)` → `var(--color-border)`、`var(--bg-subtle)` → `var(--bg-surface-alt)`；`.quiz-segmented-bar > button.active` 改为 `color: var(--text-on-accent)`；清理 `SvgMapPlayer.tsx` 和 `JetPunkImportPanel.tsx` 中在暗色模式下对比度失常的硬编码浅色值。
  2. **统一高度、阴影与控件对齐**：顶栏操作行、筛选栏、导入弹窗底部操作行统一按 `ui_design.md` 第 6 节收口（`36px` 或统一紧凑行高、`box-sizing: border-box`、`margin: 0`、表格与紧凑按钮无阴影偏移）；筛选栏与弹窗下拉尽量复用 `CustomSelect` 或统一对齐样式。
  3. **修复草案别名输入 Bug**：`QuizImportModal.tsx` L677-695 改为保留原始输入字符串（如 `aliasesText`），避免每次按键 `.split().trim().filter()` 吞掉逗号和空格；保存/提交时再转为数组。
  4. **修复桌面端 JSON 文件选择**：`QuizImportModal.tsx` L454-462 替换掉裸 `<input type="file">`，统一使用桌面端兼容的 `FilePickerInput`（或提供标准按钮样式 + 桌面 `pick_file` 读取）。
  5. **修复窄屏/三栏布局与地图交互**：
     - `.quiz-player-workspace` 在窄宽下将 `.quiz-side-card-drawer` 切换为下方堆叠或可收缩宽度，避免与右侧 `AgentDock` 同时打开时压扁作答区；
     - `.quiz-fsrs-rating-bar` 增加窄屏 2x2 回退；
     - `SvgMapPlayer.tsx` 地图容器改为自适应高度（`min-height` + 合理 `max-height`），用原生非 passive `wheel` 监听替换 React `onWheel` 防止滚轮缩放穿透滚动页面；
     - 清理 `JetPunkImportPanel.tsx` 中硬编码同时展示中英文的文案，全部走 `t(...)` i18n。

---

## 4. 下一对话最终验收清单（Coordinator 执行）

1. **后端自动化测试**：
   ```powershell
   .\.venv\Scripts\python.exe -m pytest -v
   ```
   确认 `tests/test_data_contract_invariants.py`、Agent Harness、Quiz Ingestion/MCP/JetPunk 单测全部通过。
2. **前端类型检查与构建**：
   ```powershell
   cd frontend; npm run build; cd ..
   ```
3. **文档同步门禁（Doc-Sync Closeout Gate）**：
   - 更新 `HeronLab/agents_documents/project_state.md`
   - 更新 `HeronLab/agents_documents/modules/quiz/state.md`（及必要时 `architecture.md`）
   - 更新 `HeronLab/agents_documents/modules/sessions/state.md`
   - 追加 `HeronLab/agents_documents/changelog/UNRELEASED.md`
4. **Git 提交与桌面端打包**（`AGENTS.md` 硬约束）：
   ```powershell
   .\.venv\Scripts\python.exe .\scripts\build_sidecar.py
   .\frontend\node_modules\.bin\tauri.cmd build
   ```
5. **收尾清理**：任务全部完成后，可删除本交接文档或归档。
