## [2026-07-15 13:16] | Task: 切换 Copilot entity/relationship 读路径至 Graphiti

### 🤖 Execution Context

- **Agent ID**: claude-opus-4-8 (HAPI session)
- **Base Model**: opus 4.8
- **Runtime**: uv `.venv` / Python 3.13

### 📥 User Query

> Copilot 对 entity/relationship 的读与检索主源改为 Graphiti（与 Atlas 同真相）；`run_tool_loop` 状态机语义不变；id 使用 Graphiti uuid 字符串。

### 🛠 Changes Overview

**Scope:** `app/core/copilot/*`、`app/core/graphiti/service.py`、`tests/copilot/*`

**Key Actions:**

- **新增图读网关** `graph_read.py`：`CopilotGraphReadGateway`（有界只读 catalog/search/get-by-uuid/neighborhood）+ `GraphEntityView`/`GraphRelationshipView` + `CopilotGraphError`；图 uuid 行投影为瞬态 `WorldEntity`/`WorldRelationship`（不入 session、`.id`=uuid）
- **GraphitiService 补 3 读方法**：`get_node_by_uuid`、`get_edge_by_uuid`、`list_graph_edges_for_group`
- **scope 装载切图谱源**：三个 `_load_*_snapshot` 转 async，entity/rel 走 gateway 投影，systems 仍 RDB；draft entity/rel 恒空（P4）；focus 中心收 uuid（旧 int 报错）
- **research_tools**：`read.target_refs[].id` schema integer→string；`dispatch_tool`/`_tool_read` 转 async；`_tool_read` entity/rel 走 gateway，legacy int→`legacy_ref_unsupported`，system 仍 RDB
- **await 缝**：`ToolLoopDeps` 的 load_scope_snapshot/dispatch_tool 加 `Awaitable`；`_execute_pending_tool_calls` 转 async；`run_tool_loop` 219/277 await；`__init__.py` 977/1090 await（状态机 FIFO/lease/budget/resume 不变）
- **P3**：`__init__.py` except 链前置 `except CopilotGraphError: raise`，图读失败显式失败，不进 one_shot_fallback
- **P5**：`suggestions._compile_one` entity/rel 卡片恒 `actionable=false` + `SUGGESTION_REASON_GRAPH_READ_ONLY`
- **可观测**：gateway 装载处 `source=graphiti` debug 日志

### 🧠 Design Intent (Why)

- **同真相**：前端 Atlas 已 Graphiti，Copilot 读 RDB entity/rel 形成双真相，改为图谱单一真相
- **最小侵入**：`ScopeSnapshot` 深度 ORM 耦合（40+ 属性访问），不改其结构，而把装载层从 RDB 换成「gateway→View→瞬态 ORM 投影」，下游零改动
- **id 协议**：读路径纯内存下游，`_find_*` 直接从内存对象发射 source_refs，故选 uuid 填瞬态 `.id`（Option A），让 source_refs 自动携带 uuid
- **硬失败**：图谱不可用时显式失败，禁止静默降级回 RDB 脏读

### 📁 Files Modified

- `app/core/copilot/graph_read.py`（新）
- `app/core/copilot/scope.py`
- `app/core/copilot/research_tools.py`
- `app/core/copilot/tool_loop.py`
- `app/core/copilot/__init__.py`
- `app/core/copilot/suggestions.py`
- `app/core/copilot/messages.py`
- `app/core/graphiti/service.py`
- `tests/copilot/conftest.py`（新，fake async loader）
- `tests/copilot/test_runtime.py`（删旧 RDB/写契约测试、转 async）
- `tests/copilot/test_graph_read.py`（新，图谱语义回归）
- `pyproject.toml`（`asyncio_mode = "auto"`）

### ✅ Verification

- 全量 `tests/copilot/ + tests/graphiti/`：`8 failed, 293 passed`
- 8 失败**全部是预先存在的 `TestApplyContract` 写门闩红基线**（`world_entity_rel_writes_enabled=False`），与本任务无关，维持
- grep 确认 copilot 读路径（scope/research_tools）零 `WorldEntity`/`WorldRelationship` RDB 查询；`WorldSystem` 查询保留
- 前端 `source_refs` 已是 `Array<Record<string,unknown>>`，int→uuid 在前端兼容，无需跟改
