# Copilot `run_tool_loop` 运行时剖析

- 状态：active
- 关注代码：`app/core/copilot/tool_loop.py`
- 相关入口：`app/core/copilot/__init__.py::_run_tool_loop`、`app/core/copilot/__init__.py::execute_copilot_run`
- 相关支撑：`app/core/copilot/prompting.py`、`research_tools.py`、`workspace.py`、`run_store.py`、`tracing.py`

## 1. 这段代码解决什么问题

`run_tool_loop()` 是 Copilot 工具模式的纯运行时内核。

它负责把一次 Copilot run 拆成“**多轮 LLM 决策 + 串行工具执行 + 可恢复 workspace 持久化**”的循环，但**不负责**：

1. 创建 / 排队 run
2. 预取初始 evidence
3. fallback 到 one-shot
4. suggestion compile / apply
5. 持久化最终 completed 结果

这些事情都在 `app/core/copilot/__init__.py` 的外层编排里完成；`run_tool_loop()` 只专注于“工具回合本身怎么跑”。

## 2. 依赖注入边界

`ToolLoopDeps` 把运行时需要的外部能力都抽成依赖，`tool_loop.py` 本身因此不直接绑定具体 prompt、具体工具实现或具体持久化细节。

### 2.1 Prompt / LLM 侧

- `build_system_prompt()`：构造 tool-loop system prompt
- `build_auto_preload()`：生成首轮附加的薄摘要
- `should_preload_world_context()`：决定当前 turn 是否走 preload
- `extract_llm_kwargs()`：从 `llm_config` 提取 `base_url / api_key / model / billing_source_hint`
- `parse_llm_response()`：把最终文本解析成 `{"answer", "suggestions"}`
- `client_factory()`：默认是 `AIClient`

### 2.2 数据 / 工具侧

- `load_scope_snapshot()`：重新拉取 scope 快照
- `dispatch_tool()`：真正执行 `find/open/read`
- `tool_load_scope_snapshot()`：把快照转成工具结果字符串
- `evidence_from_workspace()`：把 workspace 里的 evidence packs 合并回前端 evidence 列表

### 2.3 运行控制侧

- `acquire_llm_slot()` / `release_llm_slot()`：控制并发槽位
- `persist_workspace()`：把 running workspace 持久化到 run 行
- `renew_run_lease()`：续租运行所有权
- `lease_lost_error_factory()`：租约丢失时抛出的异常类型

这个设计的价值是：`run_tool_loop()` 可以被测试替身完全接管，测试只验证循环语义，不必每次真的走完整业务栈。

## 3. 输入 / 输出契约

### 输入

核心输入除了 `deps` 以外，还有三组：

1. **业务上下文**
   - `novel_id`
   - `session_data`（至少包含 `mode/scope/context_json/interaction_locale`，通常还带 `display_title`）
   - `prompt`
   - `snapshot`
   - `scenario`
   - `turn_intent`

2. **运行态控制**
   - `llm_config`
   - `user_id`
   - `run_id`
   - `worker_id`
   - `db_factory`

3. **恢复 / 追问态**
   - `inherited_workspace`：中断 run 的完整恢复
   - `prior_messages`：上一轮已完成 run 的对话记忆
   - `workspace_seed`：从上一轮带入的 research memory（主要是 evidence packs）

### 输出

返回三元组：

1. `parsed_answer`：最终解析后的 LLM JSON
2. `final_evidence`：把 workspace 中新增 evidence pack 合并后的 evidence 列表
3. `workspace`：完整运行现场，可用于 trace、恢复、follow-up 和最终落库

## 4. 三种启动路径

### 4.1 Fresh run

没有 `inherited_workspace` 时，函数会：

1. 新建 `Workspace()` 或从 `workspace_seed` 初始化
2. 清空 `tool_journal/messages/pending_tool_calls/tool_call_count/round_count/final_answer_draft`
3. 调 `build_system_prompt()` 生成 system prompt
4. 视 `turn_intent` 决定是否把 `build_auto_preload()` 结果拼到 user message
5. 组装：`system -> prior_messages(可选) -> current user`

注意：`workspace_seed` 只保留跨 run 可复用记忆，不保留轮次和待执行工具；这使 follow-up run 有“前情记忆”，但不会继承脏的运行现场。

### 4.2 Resume interrupted run

如果有 `inherited_workspace.messages`，则视为**中断恢复**：

- 直接 `Workspace.from_dict()`
- 直接复用 `workspace.messages`
- `rounds_used = workspace.round_count`
- 不重建 system prompt
- 不重建 user message

这意味着恢复后接着原始对话继续跑，而不是开启一轮新研究。

### 4.3 Follow-up run with memory seed

外层如果发现当前 run 不是 resume，而是“同 session 的追问”，会提前把：

- 历史 `user/assistant` 对话转成 `prior_messages`
- 上一个已完成 run 的 evidence packs 转成 `workspace_seed`

于是新 run 会有：

- **新预算**（`round_count/tool_call_count/pending_tool_calls` 重新开始）
- **旧记忆**（evidence pack / opened packs / snapshot fingerprint）
- **旧对话**（prior messages）

这是“继续研究”，不是“恢复中断”。

## 5. 运行前半段：预算、恢复与 pending batch

函数开头先做三件事：

1. 读取 `settings.copilot_max_tool_rounds`
2. 用 `deps.client_factory()` 创建客户端
3. 用 `extract_llm_kwargs()` 解析模型配置

随后计算：

- `rounds_used`
- `remaining_rounds = max(0, max_rounds - rounds_used)`

如果恢复出来的 workspace 里已经有 `pending_tool_calls`，会**先补完这批工具**，再发下一次 LLM 请求。

这是一个很关键的语义：

> 一个 assistant tool-call turn 对应的一整批工具，要么完整执行完，要么在恢复后优先补完；不会跳过剩余工具直接问下一轮 LLM。

## 6. `_execute_pending_tool_calls()` 的确定性批处理

这个 helper 是 `run_tool_loop()` 的“工具执行器”。它的行为是严格串行的：

1. 每次循环先 `_ensure_run_lease()`
2. 取 `pending_tool_calls[0]`
3. `workspace.tool_call_count += 1`
4. 安全解析 `tool_call.arguments`
   - JSON 正常：得到 `tool_args`
   - JSON 异常：退化成 `{}`，不让整轮直接炸掉
5. 为当前工具新开一个 `tool_db = db_factory()`
6. 分支执行：
   - `load_scope_snapshot`：刷新快照，再把快照摘要化
   - 其他工具：交给 `dispatch_tool()`
7. 追加一条 `role=tool` message
8. 记录 `tool_journal`
9. 从 `pending_tool_calls` 弹出已执行项
10. 更新 `workspace.messages`
11. 若有 `run_id`，立刻 `persist_workspace()`

### 6.1 为什么每个工具都独立开 DB session

因为 tool loop 本身是异步运行的，外层又有 run lease 和恢复逻辑，所以这里显式避免把长生命周期 ORM session 绑在整个工具循环上。每个工具单独开关 DB，能把：

- snapshot refresh
- `find/open/read`
- resume 后的补跑

都隔离成短事务。

### 6.2 journal 的作用

`build_tool_journal_entry()` 会写入：

- `step_id`
- `kind`
- `status`
- `summary`
- `tool`
- `args`
- `result_summary`
- `round`

后续 `run_store.persist_running_workspace()` / `persist_completed_run()` 会把这些 journal 转成前端 trace。

## 7. 主循环：LLM 决策 -> 工具执行 -> 再决策

主循环 `for round_idx in range(remaining_rounds)` 的每一轮都做同样的骨架：

1. 设置 `workspace.round_count`
2. `_ensure_run_lease()`
3. `await acquire_llm_slot()`
4. 调 `client.generate_with_tools()`
5. `finally` 中 `release_llm_slot()`
6. 再次 `_ensure_run_lease()`
7. 分流处理结果

调用 LLM 时固定参数：

- `messages=messages`
- `tools=deps.tool_schemas`
- `max_tokens=4000`
- `temperature=0.4`
- `role="default"`
- `user_id=user_id`
- `**llm_kwargs`

### 7.1 无工具调用：直接收尾

如果 `response.tool_calls` 为空：

1. 用 `parse_llm_response()` 解析 `response.content`
2. 把原始文本存到 `workspace.final_answer_draft`
3. 若有文本，则追加一条 assistant message
4. 更新 `workspace.messages`
5. 返回 `(parsed, merged_evidence, workspace)`

也就是说：**只要模型主动停止调工具，循环就立即结束**，不会再额外多跑一轮。

### 7.2 有工具调用：把 assistant 决策显式写回消息流

如果模型返回 tool calls：

1. 用 `build_assistant_tool_call_message()` 生成 assistant message
2. 把 `response.tool_calls` 序列化到 `workspace.pending_tool_calls`
3. 更新 `workspace.messages`
4. 若有 `run_id`，先持久化一次 workspace
5. 调 `_execute_pending_tool_calls()` 串行跑完整批工具
6. 回到下一轮 LLM

其中第 1 步很关键，因为恢复时必须能重建：

- assistant 当时发了哪些 tool calls
- 哪些 tool results 已回填
- 哪些 tool calls 还 pending

## 8. 预算耗尽后的强制收尾

如果所有 `remaining_rounds` 都被用完，函数不会直接失败，而是做一次**禁止继续调工具**的 wrap-up：

1. `_ensure_run_lease()`
2. 再拿一次 LLM 槽位
3. 调 `generate_with_tools(..., tool_choice="none")`
4. 解析最终文本
5. 写入 `workspace.final_answer_draft`
6. 返回最终结果

这条路径保证了：

- tool budget 用尽时仍能给用户一个最终答复
- resume 时如果 `round_count` 已经耗尽，也会直接走这条路径

## 9. run lease 与持久化保护线

`run_tool_loop()` 到处插着 `_ensure_run_lease()`，主要在四类位置：

1. 每轮 LLM 前
2. 每轮 LLM 后
3. 每个工具调用前
4. wrap-up 收尾前后

如果 `renew_run_lease()` 返回 False，就抛出 `lease_lost_error_factory(run_id)`。

对持久化也有两层语义：

- `persist_workspace()` 返回 `False`：视为 ownership 丢失，直接抛 lease-lost
- `persist_workspace()` 内部普通异常：`run_store.py` 会记 warning 后返回 `True`，即“持久化退化但运行继续”

所以这里区分了两种失败：

1. **所有权失败**：必须立刻停
2. **观测面失败**：允许继续跑，避免把 trace 故障误判成 run ownership 丢失

## 10. 证据是如何从 workspace 回流给最终结果的

`run_tool_loop()` 自己不会修改最初传入的 `evidence` 列表，而是在收尾时调用：

`deps.evidence_from_workspace(workspace, evidence, interaction_locale)`

它会把 `workspace.evidence_packs` 中的 pack 编译成新的 `EvidenceItem`，再与原始 evidence 合并。这样前端最终看到的 evidence 有两类来源：

1. 外层 preload / gather 阶段已有的 evidence
2. tool loop 过程中通过 `find/open/read` 新发现或展开的 evidence packs

## 11. 与外层编排的职责分界

`run_tool_loop()` 的上游 `_run_tool_loop()` 只是把真实实现注入 `ToolLoopDeps`；真正的业务决策在更外层：

- `execute_copilot_run()` 先准备 `session_data/prompt/snapshot/evidence/scenario/turn_intent`
- 调 `_run_tool_loop()`
- 捕获：
  - `ToolCallUnsupportedError` -> one-shot unsupported
  - 其他异常 -> one-shot fallback
  - `RunLeaseLostError` -> 放弃结果落库
- 最后用 fresh snapshot compile suggestions，并持久化 completed run

因此要理解 `run_tool_loop()`，要把它看成：

> Copilot run 中的“中段引擎”，不是完整业务总控。

## 12. Mermaid：fresh / resume / follow-up 总览

```mermaid
flowchart TD
    A[进入 run_tool_loop] --> B{有 inherited_workspace.messages?}
    B -- 是 --> C[完整恢复 workspace/messages/round_count]
    B -- 否 --> D{有 workspace_seed?}
    D -- 是 --> E[带 research memory 新建 workspace]
    D -- 否 --> F[全新 workspace]
    E --> G[重建 system + prior_messages + current user]
    F --> G
    C --> H[计算 remaining_rounds]
    G --> H
    H --> I{有 pending_tool_calls?}
    I -- 是 --> J[先补完 pending tool batch]
    I -- 否 --> K[进入 LLM 主循环]
    J --> K
```

## 13. Mermaid：主循环与工具批处理

```mermaid
sequenceDiagram
    participant Caller as execute_copilot_run
    participant Loop as run_tool_loop
    participant LLM as AIClient.generate_with_tools
    participant Tool as _execute_pending_tool_calls
    participant Store as persist_workspace / renew_run_lease

    Caller->>Loop: _run_tool_loop(...)
    Loop->>Store: renew lease
    Loop->>LLM: generate_with_tools(messages, tools)
    LLM-->>Loop: tool_calls 或 final JSON

    alt 返回 final JSON
        Loop->>Loop: parse_llm_response
        Loop-->>Caller: parsed + merged_evidence + workspace
    else 返回 tool_calls
        Loop->>Store: persist workspace(pending tool batch)
        Loop->>Tool: 串行执行整批工具
        Tool->>Store: renew/persist after each tool
        Tool-->>Loop: 更新 snapshot/messages/journal
        Loop->>LLM: 下一轮继续
    end
```

## 14. 当前语义最值得关注的点

1. **恢复语义分两种**：`inherited_workspace` 是“中断续跑”，`workspace_seed + prior_messages` 是“追问继承记忆”。
2. **tool batch 必须完整执行**：同一 assistant turn 的多工具调用不会只跑一半就进入下一次 LLM。
3. **预算耗尽也会给最终答复**：最后一轮强制 `tool_choice="none"`。
4. **租约保护比 trace 更硬**：ownership 丢了必须停，trace 持久化失败可继续。
5. **最终 evidence 是增量合并**：workspace 不是只为恢复存在，也决定最后前端能看到哪些新证据。

## 15. 相关测试用例（建议阅读）

`tests/copilot/test_runtime.py` 里已经覆盖了这几个关键语义：

- `test_happy_path_auto_preload_then_find_then_answer`
- `test_executes_all_tool_calls_from_single_model_turn`
- `test_budget_exhaustion_forces_wrap_up`
- `test_workspace_persisted_after_each_step`
- `test_smalltalk_turn_skips_auto_preload_dump`
- `test_resumed_loop_uses_inherited_messages_and_reduced_budget`
- `test_resumed_loop_finishes_pending_tool_batch_before_next_llm_call`
- `test_follow_up_loop_uses_prior_conversation_but_fresh_budget`
- `test_resumed_loop_budget_exhaustion_still_forces_wrapup`

这些测试基本就是这份文档的可执行版语义说明。
