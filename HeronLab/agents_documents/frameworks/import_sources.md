# 导入来源（frameworks/import_sources）

> 各模块共用一个导入窗口：左边选来源，右边按「选内容 → 检查 → 完成」走，没问题的直接入库，有问题的留在「待处理」。用不到的来源可以关掉。

## 要提供什么

| 我想要 | 用什么 |
| --- | --- |
| 声明模块有哪些来源 | manifest 的 `import_sources=ImportSources(list_ids, usage)`，`uses` 加 `"import_sources"`；`usage` 返回每个来源已导入的数量和上次时间 |
| 拒绝已停用的来源 | 每个接收新内容的入口（接口、MCP）先调 `require_enabled(db, 模块, 来源)`，它抛 `SourceDisabledError` |
| 打开导入窗口 | `ImportDialog`：传模块 id、来源列表、待处理的内容 |
| 画一个来源的界面 | 来源的 `panel` 返回 `ImportStep`：`step` 写第几步，`footer` 里的按钮会放到窗口底栏，第一个靠左 |
| 在「待处理」里也用窗口底栏 | 把按钮包进 `ImportFooter` |
| 让外部 AI 工具把内容送进来 | manifest 的 `mcp=` 返回 `McpModule`（`backend/core/mcp.py`）；界面用 `McpImport`，配置从 `/api/mcp-config/<模块>` 取 |
| 选一个本机文件 | `components/LocalPathField.tsx`，后端按路径读 |
| 在模块设置里放同一张开关表 | `ImportSourcesSettings` |

后端在 `backend/core/import_sources.py`（接口 `/api/import-sources/<模块>`），前端在 `frontend/src/components/framework/import/`。

## 规则

1. 来源的 id 前后端一致；名称、分组、界面归模块的前端，框架不认识任何来源。
2. 停用等于窗口里不显示、不再接收新内容。已导入的不动；已经在跑的任务做完。
3. 停用的来源存在 `global_settings` 的 `import_sources.<模块>`，只记停用的，所以新加的来源默认启用。
4. 没有 `panel` 的来源（内容由外部送来）只出现在开关表里。
5. 有问题的内容放进「待处理」，不丢掉。题库是入库并带标记，记忆测验是留成草案；没问题的直接入库。
6. 长任务在第 2 步显示进度，关掉窗口不影响；再打开时接着显示。

7. AI 工具启动的是安装包里的 `heron-backend.exe mcp <模块>`（开发时是 `backend/sidecar_entry.py`），直接写数据库，不需要 HeronLab 开着。配置只带数据指针目录，搬了数据也不用改。它开着时安装程序不能替换这个文件。

## 例子

题库：`backend/modules/past_papers/manifest.py`、`mcp_service.py`；`frontend/src/modules/past_papers/BankImportDialog.tsx`、`WebsiteImport.tsx`、`PastPapersSettingsPanel.tsx`。

记忆测验（先成草案再入库）：`backend/modules/quiz/sources.py`；`frontend/src/modules/quiz/QuizImportDialog.tsx`。
