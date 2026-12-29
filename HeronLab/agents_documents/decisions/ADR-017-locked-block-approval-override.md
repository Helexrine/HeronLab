# ADR-017: 经用户逐次批准后允许 Agent 改写锁定段落

- **Status**: Accepted（修订 [ADR-016](ADR-016-updating-card-texts.md) 第 3 条在对话 Agent 场景下的硬拒绝规则）
- **Date**: 2026-12-27
- **Scope**: `backend/modules/knowledge/{agent_tools,store,split}.py`、`frontend/src/components/framework/{MessageCenter.tsx,chat/ToolApprovalCard.tsx}`

## 背景（Context）

`ADR-016` 第 3 条规定补充短文时程序必须无条件拒绝修改手写或手改过的锁定段落，防止后台映射任务悄然覆盖用户笔记。进入知识图谱右侧栏 AI 对话（M6 Batch 4b-2）后，用户经常会在对话里**明确要求** AI 润色、重组或修正某张卡片里的手写段落；若继续一律硬拒绝，对话编辑能力会频繁卡死。

## 决策（Decision）

1. **默认仍保护锁定段落**：无人值守的映射补充流程（`updates.check`）与普通自动写入工具仍严禁触碰锁定段落，维持 `ADR-016` 原边界。
2. **对话显式改写走强审放行（`locked_override`）**：当 Agent 通过 `kg_write_card_body`、`kg_apply_changes`、`kg_split_card` 或 `kg_transfer_materials` 提交的修改触碰或迁出锁定段落（或拆分后未原样保留手写段落）时，`prepare_tool_call` 将审批风险等级抬升至 `locked_override`，附带醒目警示与完整行级 diff。
3. **禁止快捷放行**：`MessageCenter` 对 `locked_override`（及其他非 `normal` 风险）隐藏「允许」按钮，用户必须进入对话查看 diff 后逐次决定批准或拒绝（可附修改意见）。
4. **改写后仍然锁定并留底**：经批准改写后的对应段落继续写入 `sources.hand` 保持锁定；AI 新插入的段落不计入手写、保持可编辑。执行前核对 `basis`（变动即返回 `PLAN_STALE` 且零写入），写入统一经 `store.write_text_conn` 保存 `kg_card_versions` 快照。

## 放弃的备选方案（Rejected Alternatives）

- **对话中也一律硬拒绝改写锁定段落**：用户明确提出润色手写内容时只能手动复制粘贴，破坏对话工作流。
- **改写后解除该段落锁定**：会让原本代表用户意图的核心段落降级为普通 AI 段落，后续映射可能误覆盖。
- **允许在设置里全局开启自动改写锁定段落**：风险过高，单次审批成本远低于误删手写笔记。

## 后果与约束（Consequences）

- **正面收益**：兼顾手写内容防误改与对话场景下的精准协作改写，所有修改均可对照 diff 并随时回滚历史版本。
- **必须遵守的约束**：`locked_override` 不可通过 `agent_guardrails.cross_workspace_write_mode = "auto"` 或工具策略豁免审批；全文覆盖须先读完全部段落且仍受出处完整性校验约束。
