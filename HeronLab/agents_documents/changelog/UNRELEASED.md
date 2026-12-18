# Unreleased

## [Unreleased] - 2026-12-18

### Added
- 大模型对话栏 Token 用量改为真实数据：后端从流式响应采集每步 usage，经 SSE `usage` 事件推送并随助手消息持久化；前端按完整助手回合汇总总量、缓存命中/未命中、输出 Token 与缓存命中率。
- 顶部标签模式支持与左侧功能栏一致的长按拖拽排序，并共享模块标签顺序持久化。
- 章节精炼工作台支持点击超链接章节标题直接预览，多版本章节弹窗列出各历史版本（版本号、预设、知识点数、时间）并支持 `?version=` 按版本读取归档 Markdown。
- `DirectorySidebarRegistration` 新增 `disableHoverExpand`，教材工作区关闭悬停展开；`SessionCardStrip` 新增 `collapsible` 单行模式（新建对话首格 + 下方长条展开按钮）。
- 左侧功能栏（`LeftModuleRail`）支持展开状态下长按图标拖拽排序功能格子并持久化至 `localStorage`。
- 新增 `agents_documents/ui_design.md` 全局 UI 视觉与交互约束规范，并在 `MAINTENANCE.md` 中补充 Pending 条目登记、读取与收尾删除工作流。
- Textbook 章节精炼支持旧版本自动归档（`output/chapters/chNN/archive/` 与 `parsed/kp/archive/`），并在 `state.json` 记录 `versions` 历史版本元数据。
- 建立 `HeronLab/agents_documents/` 分层 Agent 引导库（总地图、框架架构、全局状态、4 篇核心 ADR、自维护与 Swarm 协作手册，以及 `textbook` / `syllabus` / `sessions` 模块三件套文档）。
- 升级根目录 `AGENTS.md` 并新增 `HeronLab/AGENTS.md` 独立克隆薄入口，固化冷启动导航与任务收尾文档同步门禁。
- Sessions 页支持虚拟文件夹级 `Agents.md`：文件夹行可选中、显示 `Agents.md` 徽标并复用编辑器完成新建/模板/保存/预览；新增 `GET/PUT /api/agent/folder-agents-md` 与 `data_root/folders/<module_type>/<folder_id>/Agents.md` 持久化，Agent 每步按“基础约束 → 文件夹 → 工作区 → preset”注入，文件夹删除与数据迁移同步清理/保留。

### Changed
- 会话管理页左侧会话树改为贴边全高、可折叠（48px）、可拖拽调宽的侧栏（实验性），宽度与折叠状态持久化于 `heron.sessionsSidebar.v1`；保留模块→文件夹→工作区→会话层级、归档筛选与 `Agents.md` 入口，详情保持内部滚动，窄工作区展开态回退为上下布局。
- 工作区表单行按钮改为与相邻输入框/下拉框控件本体对齐，覆盖普通、紧凑与换行布局，并在 `ui_design.md` 固化规则。
- `DirectorySidebar` 展开/收起增加宽度与内容过渡；顶部标签三角按钮尺寸与折叠态工作区左栏对齐；折叠三角悬停/按下统一为无方形投影、无位移。
- 跨书覆盖进度条改为已精炼（绿）、目录级（黄）、未覆盖（底色）分段并增加图例与目录级数量，考纲页与教材考纲库弹窗共用 `CoverageProgress`；考纲页码表、考点编辑表与跨书覆盖表支持折叠/展开。
- Swarm 协作协议改为 Worker 在独立分支/worktree 内完工即提交 git，Coordinator 逐个审核合并并支持按 Worker 合并提交局部回退；同步更新 `MAINTENANCE.md`、总地图与根 `AGENTS.md`。
- 强化人工核验门禁：即使不发版，涉及代码或运行时行为改动交付前也必须完成桌面打包（纯文档变更除外）；同步更新 `AGENTS.md`、`MAINTENANCE.md` 与 `RELEASE.md`。

### Fixed
- 修复会话管理会话卡片条收起态格子放大、新建对话位于条外及鼠标滚轮无法横向滚动的问题；统一格子尺寸并让新建对话位于首格，AgentDock 的 strip 布局保持兼容。
- 完成 `syllabus`（3/3）、`textbook`（5/5）、`sessions`（2/2）全部剩余 pending：考纲库目录改为可读考纲名称；创建教材/考纲移除“学科”字段并去掉工作区灰字，教材格子以绿/红徽标展示已绑定考纲名或“未绑定”；考纲界面默认打开且前置“跨书覆盖”；教材绑定/解绑对齐、移除考纲预览、解绑改为红色按钮并加二次确认；切分章节列表与精炼列表支持折叠；会话管理页对话面板锁定视口高度以启用独立滚动条，并放大层级折叠三角且去除悬停阴影。
- 修复框架与公共 UI 待办（9/9）：放大左侧功能栏/目录栏展开三角并融入容器去边框阴影；工作区拖拽条改为六圆点视觉；统一全局直角滚动条（尖锐三角箭头）与直角正方形勾选框；重构 `MarkdownReader` 工具条消除双层描边并移除复制按钮、整合左侧下拉操作菜单与最左无框悬停变黄折叠三角；重构 `HarnessChatView` 输入区（可拖动调节高度、模型/权限紧凑上移、Token 用量面板）并移除右侧预设快捷按钮；修复 `SessionCardStrip` / `AgentDockPanel` 在任务结束后仍残留显示“运行思维链”的 bug。
- 修复 `chapter_harness.py` 末尾 Formula Quick Reference 表格硬编码反引号 `` `${expr}$` `` 导致数学公式无法渲染的问题，并批量清理现有 3 份精炼文档中的 84 处公式表格反引号。
- 修复 `chapter_harness.py` 忽略预设开关（`require_glossary` / `require_derivation` / `require_formula_examples`）的问题，现已在 Prompt 与 Markdown 渲染层双重生效。
- 清理 `D:\HeronLabData\workspaces\textbook\pure-math-year{1,2}\raw\` 中冗余的旧版考纲 PDF 残留（原文件已在全局 `syllabi/` 库中维护）。
- 修复窗口化模式窄宽度下拖动 LLM 停靠栏挤压工作区导致的按钮重叠：壳层增加工作区/停靠栏/目录栏保底宽度，工作区按实际可用宽度切换响应式断点，操作按钮组与表单行允许换行。
- 修复全屏/宽屏下顶栏未对齐窗口左右：`.topbar-inner` 改为全宽；顶部功能条悬停其他功能时不再收起当前激活功能，而是同时展开悬停目标；工作区目录侧栏折叠后支持鼠标悬停展开、移出恢复与点击锁定展开。
