# 大纲探究 Copilot 工作流

- 状态：`active`
- 摘要：梳理 `mode=outline` 的 Copilot 会话、run 执行、tool loop、建议编译与 apply 边界，帮助后续维护大纲探究能力。

## 1. 范围说明

本文只讨论 **Copilot 的“大纲探究”模式**，不讨论普通“大纲管理弹窗”的卷纲/章纲生成 UI。

要区分两条链路：

1. **大纲管理弹窗**
   - 调用 `/api/novels/{novel_id}/outline/generate/stream`
   - 负责生成卷纲、生成章纲、审核卷纲
2. **大纲探究 Copilot**
   - 走通用 `/api/novels/{novel_id}/world/copilot/...`
   - 负责围绕已有 outline systems 做研究、检索、分析、出建议、可选 apply

## 2. 关键事实

### 2.1 会话不是独立系统

前端打开“大纲探究”时，并不会进入独立后端模块，而是创建一个通用 Copilot session：

- `mode='outline'`
- `scope='whole_book'`

关键入口：

- `web/src/components/novel-copilot/CopilotCategoryPicker.tsx`
- `web/src/components/novel-copilot/novelCopilotLauncher.ts`
- `web/src/hooks/novel-copilot/useNovelCopilotSessions.ts`

### 2.2 数据落点仍是 `WorldSystem(display_type='outline')`

大纲探究最终操作的目标仍是世界模型里的 system 行。每卷卷纲对应一条 `display_type='outline'` 的 `WorldSystem`，其 `data` 里保存：

- `volume_number`
- `volume_title`
- `chapter_start`
- `chapter_end`
- `outline_text`
- `chapters[]`

关键文件：

- `app/core/outline_gen.py`
- `app/core/outline_domain.py`
- `app/core/copilot/suggestions.py`
- `app/core/copilot/apply.py`

## 3. 子流程拆解

### 子流程 A：入口与会话创建

1. 用户在 Copilot 分类卡中选择“大纲探究”
2. 前端调用 `openDrawer({ mode: 'outline', scope: 'whole_book' })`
3. 后端 `session_open()` 创建或复用 session
4. `derive_focus_variant()` 把当前 session 归类为 `focus_variant='outline'`
5. `derive_scenario()` 进一步映射为 `scenario='outline'`

注意：

- 因为 scope 还是 `whole_book`，运行 profile 仍是 `broad_exploration`
- 所以它是“全书范围里的大纲专题研究”，不是某一卷局部编辑器

### 子流程 B：run 创建与准入控制

1. 前端调用 `POST /sessions/{session_id}/runs`
2. 后端先做：
   - 小说访问校验
   - 生成 quota 预留
   - session 装载
   - LLM config 决议
3. 后台 `asyncio.create_task(execute_copilot_run(...))`

该阶段的系统边界：

- session 负责“上下文身份”
- run 负责“一次具体研究任务”
- quota 在 run 成功完成后才实际 charge

### 子流程 C：scope snapshot 与 auto-preload

`execute_copilot_run()` 启动后会先同步做一轮上下文准备：

1. `load_scope_snapshot()`
2. `apply_quick_action_prompt()`
3. `classify_turn_intent()`
4. `gather_evidence()`（仅 `task_query` 才 preload）
5. `_persist_preloaded_evidence()`

这里有一个容易误判的点：

- 虽然是 `outline` focus
- 但 auto-preload 仍受 `profile=broad_exploration` 影响
- 所以首轮拿到的是**全书薄概览 + outline systems 样本**，不是只读某一卷全文

### 子流程 D：tool loop 检索与证据扩展

大纲探究的核心不是直接“让模型改大纲”，而是先进入 deterministic tool loop。

可用工具只有 4 个：

1. `load_scope_snapshot`
2. `find`
3. `open`
4. `read`

典型回合：

1. LLM 看到 system prompt、workflow hint、auto-preload
2. 决定发起 tool calls
3. 后端串行执行 pending tool calls
4. 把 tool result 回填成 `role=tool` 消息
5. 持久化 workspace / journal
6. 进入下一轮 LLM
7. 最终在无工具调用或强制 `tool_choice='none'` 的结尾轮给出 JSON 答案

大纲探究的 workflow hint 明确要求模型：

1. 先看 auto-preload 中的 outline systems 和薄概览
2. 用 `find(query=<卷名/关键剧情>, scope='all')`
3. 用 `read(target_refs=[{type:'system', id:<outline-system-id>}])`
4. 用 `open(pack_id)` 展开关键证据
5. 再输出 `update_outline_volume` / `update_outline_chapters`

### 子流程 E：建议编译

LLM 原始 suggestions 并不会直接入库，而是先被后端编译。

outline 模式只允许 3 类 suggestion：

- `update_outline_volume`
- `update_outline_chapters`
- `review_outline_issue`

编译阶段会检查：

1. `target_id` 对应的 system 是否存在
2. `display_type` 是否真的是 `outline`
3. delta 是否能转成可 apply patch

结果：

- 前两类在目标有效时变成 `apply_action`
- `review_outline_issue` 永远是 non-actionable
- 若 system 缺失或类型不匹配，也会降级为 non-actionable

### 子流程 F：用户 apply 与 outline 数据合并

当用户采纳 suggestion 时，走的是 Copilot 通用 apply 端点，不是 outline API。

apply 分两种：

1. `update_outline_volume`
   - 只合并卷级字段
   - 保留已有 `chapters`
2. `update_outline_chapters`
   - 按 `chapter_number` 合并章纲项
   - 只覆盖本次提供的字段

最终统一调用 `stage_update_system()` 落回 `WorldSystem.data`。

### 子流程 G：降级与异常

大纲探究有几条关键保护线：

- 如果模型不支持 tool calls，run 会退化为 `one_shot_unsupported`
- 如果没有可用的 outline system，prompt 规则要求只输出 `review_outline_issue` 或文字说明
- 如果目标 system 在 apply 前已消失，返回 stale / not_actionable
- tool loop 中如果 lease 丢失，workspace 持久化与结果写回都会中止

## 4. Mermaid：总览流程图

```mermaid
flowchart TD
    A[用户选择 大纲探究] --> B[前端 openDrawer mode=outline scope=whole_book]
    B --> C[POST Copilot Session]
    C --> D[session_open 创建/复用 session]
    D --> E[POST Run]
    E --> F[run_create 预留 quota / 决定 llm_config]
    F --> G[后台 execute_copilot_run]
    G --> H[load_scope_snapshot + derive_scenario]
    H --> I[apply_quick_action_prompt]
    I --> J[classify_turn_intent]
    J --> K{是否 preload}
    K -- 是 --> L[gather_evidence + persist_preloaded_evidence]
    K -- 否 --> M[跳过 preload]
    L --> N[进入 tool loop]
    M --> N
    N --> O{模型支持 tool calls?}
    O -- 否 --> P[降级 one-shot]
    O -- 是 --> Q[generate_with_tools]
    Q --> R{有 tool calls?}
    R -- 是 --> S[执行 find/open/read/load_scope_snapshot]
    S --> T[persist workspace + tool journal]
    T --> Q
    R -- 否 --> U[解析最终 JSON answer/suggestions]
    P --> U
    U --> V[compile_suggestions]
    V --> W[持久化 run 完成结果]
    W --> X[前端展示 answer/evidence/suggestion cards]
    X --> Y{用户 apply?}
    Y -- 是 --> Z[Copilot apply endpoint]
    Z --> AA[merge outline volume/chapters patch]
    AA --> AB[stage_update_system 写回 outline system]
```

## 5. Mermaid：tool loop 子流程

```mermaid
flowchart TD
    A[构造 tool-loop system prompt] --> B[附加 auto-preload 摘要]
    B --> C[LLM generate_with_tools]
    C --> D{response.tool_calls 是否为空}
    D -- 否 --> E[parse_llm_response 直接收尾]
    D -- 是 --> F[把 tool_calls 记入 workspace.pending_tool_calls]
    F --> G[逐个执行 pending tool calls]
    G --> H{tool name}
    H -->|find| I[按 scope 检索 evidence packs]
    H -->|open| J[展开 pack 全文]
    H -->|read| K[读取 live world rows]
    H -->|load_scope_snapshot| L[刷新 snapshot]
    I --> M[追加 tool message]
    J --> M
    K --> M
    L --> M
    M --> N[记录 tool_journal 并 persist workspace]
    N --> O{轮次是否耗尽}
    O -- 否 --> C
    O -- 是 --> P[最后一轮 tool_choice=none]
    P --> E
```

## 6. Mermaid：apply 子流程

```mermaid
flowchart TD
    A[用户点击 Apply Suggestion] --> B[POST /copilot/.../apply]
    B --> C[load_run + 校验 run.status=completed]
    C --> D[apply_suggestions]
    D --> E{suggestion kind}
    E -->|update_outline_volume| F[_merge_outline_volume_data]
    E -->|update_outline_chapters| G[_merge_outline_chapters]
    E -->|review_outline_issue| H[non-actionable 直接返回]
    F --> I[_stage_outline_system_update]
    G --> I
    I --> J[world_crud.stage_update_system]
    J --> K[更新 suggestion.status=applied]
```

## 7. 工具调用表

### 7.1 Quick Actions（前端快捷研究入口）

| Quick Action ID | 作用 | 对后端的真实影响 |
| --- | --- | --- |
| `generate_volume_outlines` | 引导模型补全卷纲结构 | 只是给 prompt 加研究重点前缀，不直接调用 outline API |
| `generate_chapter_outlines` | 引导模型补全章纲列表 | 同上 |
| `review_outline` | 审查主线、节奏、转折和伏笔 | 同上 |

### 7.2 Tool Loop Tools（模型可调用工具）

| Tool | 输入 | 典型用途 | 输出 |
| --- | --- | --- | --- |
| `load_scope_snapshot` | 无 | 刷新世界模型快照 | 最新 snapshot 摘要 |
| `find` | `query`, `scope` | 搜索大纲/正文/世界模型证据 | evidence packs 列表 |
| `open` | `pack_id`, `expand_chars` | 展开某个 pack 全文 | 更长证据内容 |
| `read` | `target_refs[]` | 读取 outline system 当前结构 | live world rows |

### 7.3 Apply Types（用户采纳后真正执行的动作）

| Apply Type | 目标 | Patch 语义 |
| --- | --- | --- |
| `update_outline_volume` | 某个 outline system | 合并卷号、卷名、章节范围、卷纲正文 |
| `update_outline_chapters` | 某个 outline system | 按 `chapter_number` 合并章纲数组 |

## 8. 约束与注意事项

1. **不是直接改 prompt 模板**
   - 大纲探究是 Copilot run，不是 `PromptManagementPage` 的模板编辑
2. **不是直接调用 outline 生成接口**
   - Quick action 只改变研究重点，不会直接触发 `/outline/generate/stream`
3. **run profile 与 focus_variant 不同**
   - `profile=broad_exploration`
   - `focus_variant=outline`
4. **可 apply 的建议必须命中真实 outline system**
   - 否则只能给 review 类建议或纯文字答复
5. **续写只消费 confirmed outline**
   - Copilot apply 改完后如果仍处于未确认态，续写不会自动注入

## 9. Copilot 数据流转（持久化视角）

这一节只看 **Copilot 模块自身的数据如何流转并写表**，不展开普通 outline 生成 API。

### 9.1 写入主线

1. `session_open`
   - 写 / 复用 `copilot_sessions`
2. `run_create`
   - 预留 quota，写 `quota_reservations`
   - 创建 `copilot_runs(status='queued')`
3. `execute_copilot_run`
   - claim run，更新 `copilot_runs.status='running'`
   - preload evidence，写 `evidence_json`
   - tool loop 中间态，持续写 `workspace_json`、`trace_json`
4. `persist_completed_run`
   - 写 `answer`
   - 覆盖 `evidence_json`
   - 写 `suggestions_json`
   - 写完成态 `trace_json`
   - 清空 lease，写 `finished_at`
   - 结算 `quota_reservations`
5. `apply_suggestions`
   - 只更新 `copilot_runs.suggestions_json[].status`
   - 真正的世界模型改动落到 `world_systems`

### 9.2 Mermaid：Copilot 持久化数据流

```mermaid
flowchart TD
    A[POST session_open] --> B[copilot_sessions]
    B -->|返回 session_id/signature| C[POST run_create]
    C --> D[open_quota_reservation]
    D --> E[quota_reservations]
    C --> F[create_run status=queued]
    F --> G[copilot_runs]
    G --> H[execute_copilot_run claim]
    H --> I[update status=running lease_owner lease_expires_at trace_json]
    I --> J[persist_preloaded_evidence]
    J --> K[update evidence_json]
    K --> L[tool loop persist_running_workspace]
    L --> M[update workspace_json trace_json]
    M --> N[persist_completed_run]
    N --> O[update answer evidence_json suggestions_json trace_json finished_at]
    O --> P[settle_quota_reservation]
    P --> E
    O --> Q[前端 poll run_to_response]
    Q --> R{用户 apply/dismiss?}
    R -- apply --> S[apply_suggestions]
    S --> T[update copilot_runs.suggestions_json status]
    S --> U[update world_systems]
    R -- dismiss --> V[dismiss_suggestions]
    V --> T
```

### 9.3 运行态 vs 持久态

| 维度 | 运行时对象 | 持久化落点 |
| --- | --- | --- |
| 会话身份 | `mode/scope/context/locale` | `copilot_sessions` |
| 单次任务 | prompt / quick action / resume workspace | `copilot_runs` |
| 检索证据 | `EvidenceItem[]`、`EvidencePack[]` | `evidence_json`、`workspace_json.evidence_packs` |
| 工具调用过程 | tool journal / pending calls / messages | `workspace_json`、`trace_json` |
| 最终建议 | `CompiledSuggestion[]` | `suggestions_json` |
| 用户采纳结果 | apply result + world model patch | `suggestions_json.status` + `world_systems.data` |
| 配额扣减 | reservation / charge / refund | `quota_reservations` |

## 10. 表结构字段映射

### 10.1 `copilot_sessions`

| 字段 | 来源 / 写入函数 | 含义 |
| --- | --- | --- |
| `id` | DB 自增 | 会话主键 |
| `session_id` | `open_or_reuse_session()` 生成 UUID | 给前端暴露的稳定 session 标识 |
| `novel_id` | session_open 路径参数 | 会话绑定到哪本小说 |
| `user_id` | 当前登录用户 | 会话所属用户 |
| `mode` | `CopilotSessionOpenRequest.mode` | 如 `outline` / `research` |
| `scope` | `CopilotSessionOpenRequest.scope` | 如 `whole_book` / `current_tab` |
| `context_json` | `canonicalize_session_context(context)` | UI 上下文快照，Atlas 会做 tab 化规整 |
| `interaction_locale` | `CopilotSessionOpenRequest.interaction_locale` | Copilot 交互语言，不等于 novel language |
| `signature` | `build_session_signature()` | 会话去重键，由 `mode/scope/identity-context/locale` 派生 |
| `display_title` | 请求中的 display title | 前端显示标题 |
| `model_id` | 请求中的可选模型 ID | 绑定到具体 `llm_provider_models.id` |
| `created_at` | DB 默认值 | 创建时间 |
| `last_active_at` | 复用 session 时更新 | 最近活跃时间 |

**关键约束**

- 同一 `(novel_id, user_id, signature)` 唯一
- `surface/stage` 这类纯 UI 连续性字段不会参与 signature 去重

### 10.2 `copilot_runs`

| 字段 | 来源 / 写入函数 | 含义 |
| --- | --- | --- |
| `id` | DB 自增 | run 主键 |
| `run_id` | `create_run()` 生成 UUID | 给前端轮询的 run 标识 |
| `copilot_session_id` | `session.id` | 所属 session |
| `novel_id` | `session.novel_id` | 冗余快照，便于严格 scoped 查询 |
| `user_id` | 当前用户 | 冗余快照，便于并发 / 权限控制 |
| `quota_reservation_id` | `open_quota_reservation()` 返回值 | 关联本次 run 的 quota 账本 |
| `quick_action_id` | `CopilotRunCreateRequest.quick_action_id` | 如 `generate_volume_outlines` |
| `status` | `queued -> running -> completed/error/interrupted` | run 生命周期状态 |
| `prompt` | `CopilotRunCreateRequest.prompt` | 用户输入原文 |
| `context_json` | `canonicalize_session_context(session.context_json)` | enqueue 时冻结的上下文快照 |
| `answer` | `persist_completed_run()` | 最终自然语言回答 |
| `trace_json` | claim / running workspace / completed trace | 面向前端 step trace 的摘要 |
| `evidence_json` | preload 或最终 evidence | 面向前端 evidence 列表 |
| `suggestions_json` | `serialize_compiled_suggestions()` | 面向前端 suggestion cards 与 apply 数据 |
| `workspace_json` | resume seed / tool loop 中间态 / final workspace | 可恢复运行态，包括 messages、packs、journal 等 |
| `error` | `_fail_run()` / 中断逻辑 / completed 清空 | 终态错误信息 |
| `lease_owner` | `_claim_run_for_execution()` | 当前 worker 所有权 |
| `lease_expires_at` | queue / running 续租逻辑 | 防 stale reclaim |
| `started_at` | claim 成功时写入 | 实际开始执行时间 |
| `finished_at` | completed / error / interrupted 时写入 | 实际终止时间 |
| `created_at` | DB 默认值 | run 创建时间 |
| `updated_at` | DB 自动更新 | 最近写入时间 |

**关键约束**

- 同一 session 同时最多一个 `queued/running` run
- `workspace_json` 是 resume 的核心材料；没有它就不能 resume interrupted run
- `context_json` 是 run 级快照，避免 session 后续复用时“漂移重定向”

### 10.3 `workspace_json` 内部字段映射

`workspace_json` 不是独立表，但它承载了 Copilot 工具循环的大部分中间态。

| `workspace_json` 字段 | 来源 | 作用 |
| --- | --- | --- |
| `evidence_packs` | `find/open` 结果 | 保存 pack 级证据缓存 |
| `tool_journal` | `build_tool_journal_entry()` | 工具执行日志 |
| `messages` | system / user / assistant / tool 对话 | resume 或 follow-up 的消息历史 |
| `opened_pack_ids` | `open(pack_id)` | 标记哪些证据已展开 |
| `pending_tool_calls` | 工具调用未消费完时写入 | 支持中途中断后恢复 |
| `tool_call_count` | tool loop 递增 | trace 统计 |
| `round_count` | tool loop 轮次计数 | 轮次上限控制 |
| `snapshot_fingerprint` | scope snapshot 派生 | 用于后续一致性 / 复用 |
| `final_answer_draft` | 最终 assistant 内容草稿 | 结束前暂存 |

### 10.4 `suggestions_json` 内部字段映射

每一条 suggestion 由 `CompiledSuggestion` 序列化后写入 `copilot_runs.suggestions_json`。

| suggestion 字段 | 来源 | 含义 |
| --- | --- | --- |
| `suggestion_id` | 编译阶段生成 | suggestion 稳定 ID |
| `kind` | LLM 输出 + 后端规范化 | 如 `update_outline_volume` |
| `title` / `summary` | LLM 输出 | 前端展示 |
| `evidence_ids` | 编译阶段从 evidence 绑定 | 支撑该建议的 evidence 列表 |
| `target` | 编译阶段生成 | 前端定位到哪个资源 / tab |
| `preview` | 编译阶段生成 | field delta、证据摘录、是否可 apply |
| `apply` | 编译阶段生成 | 可执行动作；outline 模式里是 `system_id + data patch` |
| `status` | 初始 `pending`，之后可变成 `applied` / `dismissed` | suggestion 生命周期 |

### 10.5 `trace_json` 字段映射

`trace_json` 面向前端轮询展示，不是完整日志，而是压缩后的步骤摘要。

| trace 字段 | 来源 | 含义 |
| --- | --- | --- |
| `step_id` | claim / tool_journal / completed builder | 步骤标识 |
| `kind` | `tool_mode` / `tool_find` / `analyze` 等 | 步骤类别 |
| `status` | `running` / `completed` | 步骤状态 |
| `summary` | i18n 文本生成 | 面向用户的简短说明 |

### 10.6 `quota_reservations` 与 Copilot 的关系

Copilot 本身不独占这张表，但在 hosted 模式下 run 会强依赖它。

| 字段 | Copilot 写入时机 | 含义 |
| --- | --- | --- |
| `id` | `open_quota_reservation()` | reservation 主键 |
| `user_id` | run_create 前 | 哪个用户的 quota 被预留 |
| `reserved_count` | run_create 前 | 预留了多少次生成额度 |
| `charged_count` | run 成功完成后 | 实际扣了多少 |
| `lease_token` | reservation 创建时 | reservation 所有权标识 |
| `released_at` | finalize/settle 时 | 该 reservation 已关闭 |
| `created_at` / `updated_at` | DB 默认 / 自动更新 | 审计时间戳 |

Copilot 通过 `copilot_runs.quota_reservation_id` 串起 run 与 quota ledger。

## 11. API / 表 / 前端响应映射

### 11.1 Session Open

```text
CopilotSessionOpenRequest
  -> open_or_reuse_session()
  -> copilot_sessions
  -> CopilotSessionResponse
```

映射重点：

- 请求里的 `mode/scope/context/interaction_locale/display_title/model_id`
- 最终映射到 `copilot_sessions.*`
- 响应里再回传 `session_id/signature/created`

### 11.2 Run Create / Poll

```text
CopilotRunCreateRequest
  -> create_run()
  -> copilot_runs(status=queued)
  -> execute_copilot_run()
  -> persist_completed_run()
  -> _run_to_response()
  -> CopilotRunResponse
```

映射重点：

- `prompt` -> `copilot_runs.prompt`
- preload / tool loop 结果 -> `evidence_json`, `trace_json`, `workspace_json`
- 最终 answer / suggestions -> `answer`, `suggestions_json`

### 11.3 Apply / Dismiss

```text
CopilotApplyRequest / CopilotDismissRequest
  -> apply_suggestions() / dismiss_suggestions()
  -> copilot_runs.suggestions_json[].status
  -> （apply 时）world_systems.data
```

## 12. 关键文件索引

- 前端入口
  - `web/src/components/novel-copilot/CopilotCategoryPicker.tsx`
  - `web/src/components/novel-copilot/novelCopilotLauncher.ts`
  - `web/src/hooks/novel-copilot/useNovelCopilotSessions.ts`
- Copilot runtime
  - `app/api/copilot.py`
  - `app/core/copilot/__init__.py`
  - `app/core/copilot/tool_loop.py`
  - `app/core/copilot/prompting.py`
  - `app/core/copilot/research_tools.py`
  - `app/core/copilot/suggestions.py`
  - `app/core/copilot/apply.py`
- Outline domain / consume side
  - `app/core/outline_gen.py`
  - `app/core/outline_domain.py`
  - `app/core/generator.py`
