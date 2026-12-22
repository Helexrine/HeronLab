# Swarm 多 Agent 协作协议（SWARM）

> 仅在用户要求多个 Agent 并行开发时读取，日常任务不需要。收尾与文档同步规则见 `MAINTENANCE.md`。

## 1. 分支隔离与写入权隔离
- **分支隔离**：Coordinator 派单前必须为每个 Worker 准备独立分支（推荐命名 `swarm/<task>/<worker>`）；并行 Worker 必须使用各自独立的 git worktree，禁止共用工作树或直接在 `master` 上提交。环境无法隔离时改为串行派发。
- **Coordinator 独占写入**：`README.md`、`project_architecture.md`、`project_state.md`、`changelog/*`、`RELEASE.md`、`SWARM.md`、`decisions/*`。
- **Worker 独占写入**：仅限被指派模块的 `modules/<name>/README.md`。**Worker 严禁编辑顶层文档或其他模块的任何文档与代码。**
- **Worker 完工提交**：Worker 完成代码修改、模块文档更新与相关自测后，只在自身分支暂存 `Allowed Write Scope` 内文件并提交，禁止 push、禁止 merge。提交信息使用 `swarm(<module>): <summary>`，回报必须附带 commit hash、验证结果与 `Doc-Sync Summary`。不得把无关工作区改动混入提交。

## 2. Coordinator 派单标准模板
Coordinator 拆单前仅读 `README.md` + `project_state.md` + 目标模块 `modules/<name>/README.md`，向每个 Worker 派单时必须包含以下字段：

```markdown
- **Target Module**: `<module_name>`
- **Task**: <合并拆分后的明确目标与验收标准>
- **Git Branch**: `swarm/<task>/<worker>`（并行 Worker 使用独立 worktree）
- **Allowed Read Docs**: `HeronLab/agents_documents/modules/<module_name>/README.md`（如需框架契约，仅指明 `project_architecture.md` 的具体章节）
- **Allowed Write Scope**: `<代码路径清单>` + `HeronLab/agents_documents/modules/<module_name>/*`
- **Forbidden Scope**: 严禁读取或修改其他模块（`modules/<other>/*` 及对应源码），严禁修改 `changelog/*`、`RELEASE.md`、`project_state.md`、`README.md`、`project_architecture.md`。
- **Commit Requirement**: 完工后仅在自身分支提交 Allowed Write Scope 内改动并回报 commit hash；禁止 push/merge，禁止提交工作区其他改动。
- **Closeout Requirement**: 完工后更新本模块文档、提交 git，并在回复末尾附带 commit hash 与标准 `Doc-Sync Summary`。
```

## 3. Worker 交付 `Doc-Sync Summary` 标准格式
每个 Worker 完工回报必须附带以下 4 行摘要，供 Coordinator 无痛收口：

```markdown
### Doc-Sync Summary
- **Module**: `<module_name>`
- **Module Docs Updated**: `<已更新的模块文档或 None>`
- **Cross-Module / Contract Impact**: `<None 或 简述影响的共享契约/路由>`
- **Suggested Changelog Entry**: `<Added/Changed/Fixed: 一句话描述>`
```

## 4. Coordinator 审核合并与统一收口
1. 收集每个 Worker 的 commit hash、验证结果与 `Doc-Sync Summary`，先审查各自 diff；禁止直接合并未经检查或验证失败的提交。
2. 按依赖顺序逐个把 Worker 分支合并回 `master`（`git merge --no-ff <worker-branch>` 或 `git cherry-pick <commit>`）；冲突只能由 Coordinator 解决，每次合并后运行相关测试。
3. **局部回档**：某部分不满意时，未合并的直接退回对应 Worker 分支返修或弃用该分支；已合并的只回退该 Worker 的合并提交（`git revert -m 1 <merge-commit>`）。不得 `reset` 共享分支或整仓覆盖，确保其他 Worker 的改动不受影响。
4. 全部合并完成后，再单独提交顶层文档更新：`changelog/UNRELEASED.md` 与 `project_state.md`（若模块现状或跨模块坑点变化），以及必要的 `project_architecture.md` / ADR。
5. 运行完整测试/构建验证后完成最终提交；交付人工核验前按 `MAINTENANCE.md` 第 2.3 节完成打包。除非用户明确要求，不 push，也不清理尚未验收的 Worker 分支。
