# 逆向设计：Copilot `run_tool_loop` 运行时内核

> Change ID: `reverse-run-tool-loop-plan`  
> 性质：**逆向既有架构**（文档化设计意图），**非**实现改造计划  
> 证据源：`tool_loop.py` / `__init__.py` / `workspace.py` / `run_store.py` / `tests/copilot/test_runtime.py` / `docs/design-docs/copilot-tool-loop-runtime.md`

## 1. 目标 / 范围 / 非目标

- **目标**：把 `run_tool_loop` 还原成可执行的设计说明（边界、状态机、不变量、数据落点），并按 plan-spec 层 A 落盘；供后续改造/对照时当作契约。
- **范围**：
  - 内核：`app/core/copilot/tool_loop.py`
  - 接线：`__init__.py::_run_tool_loop` / `execute_copilot_run` 中 resume·follow-up 选择
  - 状态：`workspace.py`（含 `build_follow_up_workspace_seed`）
  - 持久化/租约：`run_store.py`
  - 测试编码的不变量：`tests/copilot/test_runtime.py`
- **非目标**：
  - 不改代码、不改 API、不做 one-shot/suggestion/apply 重构
  - 不重画全仓 Copilot 产品白皮书
  - 不展开具体 find/open/read 检索算法

## 2. 代码架构（涉及层级）

```text
API/worker
  └─ execute_copilot_run          [编排·生命周期]
        ├─ preload evidence / session_data 快照
        ├─ resume? workspace_json : follow-up seed+prior_msgs
        ├─ _run_tool_loop         [组装 ToolLoopDeps]
        │     └─ run_tool_loop    [纯运行时内核]
        │           ├─ Workspace  [检查点状态机]
        │           ├─ AIClient.generate_with_tools
        │           ├─ dispatch_tool / load_scope_snapshot
        │           └─ renew_run_lease + persist_running_workspace
        └─ one_shot degrade / compile suggestions / persist_completed
```

| 层 | 路径 | 变更类型 | 职责一句 |
|----|------|----------|----------|
| 编排 | `app/core/copilot/__init__.py` | 既有·读 | run 生命周期、resume/follow-up 分流、降级、终态落库 |
| 运行时内核 | `app/core/copilot/tool_loop.py` | 既有·读 | 多轮 LLM+串行 tool+预算+lease 检查点循环 |
| 依赖契约 | `ToolLoopDeps` | 既有·读 | 冻结 prompt/tool/slot/persist/lease/parse 可替换边界 |
| 状态 | `app/core/copilot/workspace.py` | 既有·读 | Workspace 序列化；seed 剥离 run 作用域字段 |
| 存储 | `app/core/copilot/run_store.py` | 既有·读 | lease 续租；workspace+trace 心跳持久化 |
| 外部 | `app/core/ai_client.py` | 既有·读 | `generate_with_tools` / `ToolCall` |
| 配置 | `settings.copilot_max_tool_rounds` 等 | 既有·读 | 轮次预算、lease 秒数 |

**设计原则（逆向结论）**：内核只做“回合怎么跑”；编排只做“这次为什么跑、跑完后怎样”。测试替身通过 `ToolLoopDeps` 接管外围。

## 3. 逻辑活动图

```mermaid
flowchart TD
  A[execute_copilot_run 进入 tool 模式] --> B{run.workspace_json<br/>含可恢复现场?}
  B -->|是 resume| C[inherited_workspace 直传]
  B -->|否| D[prior_messages + workspace_seed]
  C --> E[run_tool_loop 初始化 Workspace]
  D --> E
  E --> F{pending_tool_calls?}
  F -->|有| G[_execute_pending_tool_calls 串行补完]
  F -->|无| H[进入 remaining_rounds 循环]
  G --> H
  H --> I[ensure_lease → acquire_slot → LLM]
  I --> J{response.tool_calls?}
  J -->|无| K[parse_llm_response → return]
  J -->|有| L[append assistant tool msg<br/>set pending → persist]
  L --> M[_execute_pending_tool_calls]
  M --> N{还有 round?}
  N -->|是| I
  N -->|否| O[LLM tool_choice=none wrap-up]
  O --> K
  I -.lease false.-> X[lease_lost_error]
  G -.lease/persist false.-> X
```

## 4. 数据活动图

```mermaid
flowchart LR
  U[user prompt / session_data] --> M[messages: system→prior→user]
  S[ScopeSnapshot] --> T[tool 读库]
  LLM[generate_with_tools] --> TC[ToolCall 批]
  TC --> P[pending_tool_calls 队列]
  P --> T
  T --> TR[role=tool content]
  TR --> M
  T --> EP[evidence_packs]
  T --> J[tool_journal]
  M --> WS[Workspace.to_dict]
  EP --> WS
  J --> WS
  WS --> DB[(CopilotRun.workspace_json)]
  J --> TRC[trace_json 运行中进度]
  EP --> EV[evidence_from_workspace 合并列表]
  LLM --> ANS[final_answer_draft / parsed answer]
  ANS --> DONE[(completed: answer+workspace+trace)]
```

**关键结构（名即可）**：`Workspace`、`ToolCall`、`ToolLoopDeps`、`EvidencePack`、`EvidenceItem`、`CopilotRun.workspace_json|trace_json|lease_owner`。

## 5. 接口协议

（本任务无 HTTP/RPC 契约变更 — 整节省略）

## 6. 逻辑细节矩阵（逆向·契约）

| 函数/方法 | 入参 | 响应/副作用 | 方法级注释（职责·约束·不变量） | 文件 |
|-----------|------|-------------|-------------------------------|------|
| `ToolLoopDeps` | 多 Callable 字段 | frozen dataclass | **职责**：把 prompt/tool/slot/persist/lease/parse 外置。**约束**：内核不 import 具体业务实现。**不变量**：测试可整包替换。 | `tool_loop.py` |
| `build_assistant_tool_call_message` | `tool_calls`, `content` | OpenAI 形 assistant dict | **职责**：把模型 tool 决策写回 messages。**不变量**：resume 时必须能重建 tool_calls 列表。 | `tool_loop.py` |
| `_ensure_run_lease` | deps, db_factory, run_id, worker_id | 无 / raise | **职责**：续租失败即失权。**约束**：run_id 与 worker_id 皆空时跳过。 | `tool_loop.py` |
| `_execute_pending_tool_calls` | deps, workspace, messages, … | 更新后的 `ScopeSnapshot` | **职责**：FIFO 串行清空 pending。**约束**：每 tool 独立 `db_factory()`；args JSON 失败→`{}`。**不变量**：每 tool 后 pop+persist；`load_scope_snapshot` 可刷新 snapshot。 | `tool_loop.py` |
| `run_tool_loop` | deps, session_data, prompt, snapshot, inherited_workspace / prior_messages / workspace_seed, run_id, worker_id, … | `(parsed, evidence, workspace)` | **职责**：多轮决策+工具+预算收口。**约束**：`remaining=max(0,max_rounds-rounds_used)`；resume 不重建 prompt。**不变量**：有 pending 先补完再 LLM；耗尽则 `tool_choice=none` 仍返回。 | `tool_loop.py` |
| `_run_tool_loop` | 业务参数（无 deps） | 同上 | **职责**：组装 `ToolLoopDeps` 后调 impl。**约束**：唯一生产接线口。 | `__init__.py` |
| `execute_copilot_run`（tool 段） | run/session ORM 上下文 | 终态 completed / interrupted / degrade | **职责**：await 前拍扁 session_data；`workspace_json`→resume，否则 follow-up messages+seed；捕获 unsupported→one_shot。 | `__init__.py` |
| `Workspace.to_dict/from_dict` | payload | dict / Workspace | **职责**：检查点序列化。**不变量**：字段全集可往返。 | `workspace.py` |
| `build_follow_up_workspace_seed` | prior workspace dict | 瘦 seed dict / None | **职责**：只继承 packs/opened/fingerprint。**不变量**：pending/round/tool_count/draft/messages **不**跨 run。 | `workspace.py` |
| `serialize/deserialize_tool_call` | ToolCall / dict | dict / ToolCall | **职责**：pending 队列元素编解码。 | `workspace.py` |
| `renew_run_lease` | db_factory, run_id, worker_id | bool | **职责**：status=running 且 owner 匹配才续期。False=失权。 | `run_store.py` |
| `persist_running_workspace` | db_factory, run_id, workspace, worker_id | bool | **职责**：写 workspace_json+trace_json 并心跳 lease。**约束**：所有权失败→False；其它异常 log 后 **True**（不伪装失权）。 | `run_store.py` |
| `persist_completed_run` | answer, evidence, suggestions, workspace… | bool | **职责**：终态；清 lease_owner。 | `run_store.py` |
| `evidence_from_workspace` | workspace, base_evidence, locale | 合并 evidence 列表 | **职责**：packs→前端 evidence；去重 pack_id。 | `workspace.py` |

**主路径伪码（`run_tool_loop`）**

```text
if inherited_workspace.messages: resume Workspace
else: seed/fresh; clear run-scoped; build system+user(+auto_preload)
if pending: execute_batch()
for r in remaining_rounds:
  lease; slot; generate_with_tools
  if not tool_calls: parse; return
  append assistant tools; pending=serialize; persist; execute_batch()
lease; slot; generate(tool_choice=none); parse; return
```

## 7. 测试四维（摘要）

1. **单测**：`test_resumed_loop_finishes_pending_tool_batch_before_next_llm_call`；`test_resumed_loop_uses_inherited_messages_and_reduced_budget`；`test_resumed_loop_budget_exhaustion_still_forces_wrapup`；`test_completed_follow_up_run_uses_prior_conversation_and_workspace_seed`；`test_budget_exhaustion_forces_wrap_up`；`test_executes_all_tool_calls_from_single_model_turn`。
2. **Mock**：LLM `generate_with_tools` 替身控制 tool_calls / tool_choice；deps 整包注入；不打真实模型。
3. **远端真调**：既有 `tests/copilot/test_e2e_llm.py` 可选路径；需密钥与配额，非本逆向任务强制。
4. **服务启动后**：轮询 run status + `workspace_json`/`trace_json` 落盘；中断后同 prompt resume；follow-up 新 run 预算归零但 packs 可见。

## 8. 风险与开放问题

1. **内核 vs 编排边界**：降级 one-shot 在外层，改内核异常语义会误伤降级契约。
2. **persist 异常返回 True**：与 lease False 语义不对称，运维排障时易误判“仍拥有但未落盘”。
3. **硬编码** `max_tokens=4000` / `temperature=0.4`：产品调参入口不在 deps。
4. **messages 全量落库**：长对话 token/体积膨胀；seed 只带 packs 是缓解，非根治。
5. **双 worker 竞态**：仅靠 lease_owner；时钟与 lease_seconds 配置敏感。

## 9. 执行模式（HARD STOP 选项）

本任务为 **deep-research 纯研究**，默认 **不写生产代码**。

若后续要从本 plan 进入改造，请明确选择：

1. **仅文档** — 同步/修订 `docs/design-docs/copilot-tool-loop-runtime.md`（推荐与现状一致）
2. **Claude 本会话实现** — 小改（如把 max_tokens 注入 deps）
3. **Codex / Agent Teams** — 跨文件行为变更 + 全量 test_runtime

---

## 附录 A — 三种启动模式对照（设计核心）

| 模式 | 触发 | messages | pending/rounds | packs |
|------|------|----------|----------------|-------|
| Fresh | 无 inherited、可无 seed | 新建 | 0 | 空或 seed |
| Resume interrupted | `run.workspace_json` 有 messages | **原样** | **继承** | 继承 |
| Follow-up | 同 session 新 run + 上轮 completed | prior user/assistant 文本链 | **清零** | seed 继承 |

**产品语义**：Resume = 同一研究回合崩溃恢复；Follow-up = 新提问、新预算、带记忆。

## 附录 B — 必须保持的不变量（改造红线）

1. 同一 assistant tool 批：先全部 tool 结果回填，再下一轮 LLM。  
2. Resume 不得重建 system/user（否则模型上下文漂移）。  
3. Seed 不得带回 pending / round_count / tool_call_count / final_answer_draft。  
4. lease 失权必须抛错并保留 interrupted workspace（外层测试：`test_lease_loss_during_execution_preserves_interrupted_state`）。  
5. 预算耗尽仍要 `tool_choice=none` 产出最终答复，禁止空失败。

## 附录 C — 人为设计 vs AI 直出（研究结论）

| 判断 | 结论 | 证据 |
|------|------|------|
| 架构意图 | **人为设计** | DI 边界、resume/seed 分叉、lease 心跳、batch 原子性、测试锁不变量 |
| 实现载体 | **规格约束下 AI 辅助批量落地** 可能性高 | v0.1 整包 foundation 提交；内核日后稳定、外层迭代多 |
| 非 | 无约束 AI 一锅炖 / 多年遗留巨石 | 文件职责清晰、~300 行内核、状态字段自洽 |

**推荐（研究）**：后续任何重构以本 plan 附录 B 为契约测试清单；优先补文档对齐，避免“重写 loop”式改造。
