# Unreleased

## [Unreleased]

### Fixed
- 2026-12-22: Quiz 卡组归档时一并保存题目、作答记录与 FSRS 排程（`.heron_archive_state.json`），恢复时完整写回；覆盖恢复时被替换的卡组同样可再恢复。此前生成的归档不含这些数据，仍只能恢复卡组本身。
- 2026-12-22: 迁移母数据目录时同步更新 Quiz 卡组路径，并迁移 `assets/` 共享素材。
- 2026-12-22: 文件夹级 `Agents.md` 现在对 Quiz 卡组生效；读取改走模块注册表，不再按模块逐个判断。
- 2026-12-22: 本地后端不再接受任意网站的请求：新增 `backend/core/local_access.py`，仅放行 Tauri / Vite 来源、同源页面与不带 `Origin` 的非浏览器客户端，并校验 `Host` 为本机地址（防 DNS 重绑定），其余返回 403；CORS 白名单同步收紧。
- 2026-12-22: 考纲预处理不再把 Wingdings 箭头项目符号（`U+F0D8`）误转为 `¬`：位于列表符号位置且后接正文时转为 `▸`，公式中的逻辑非仍转为 `¬`；已入库的考纲需重新切分才会更新。
- 2026-12-22: `chapter_harness.py` 移除仅 Python 3.12+ 支持的 f-string 写法，恢复对声明的 Python 3.11 的支持。
- 2026-12-22: 同一 Deck 有多个会话同时运行时，`quiz_edit_deck` / `quiz_restore_backup` 的审批卡片固定发往发起会话；Agent 工具分发统一收口到 `agent_tools.execute_tool`。
