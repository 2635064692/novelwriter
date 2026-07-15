# run_tool_loop entity/relationship 读路径切换 Graphiti — Implementation Tasks

> Change ID: run-tool-loop-graphiti-entity-rel  
> currentPhase: 3-plan  
> plan: plan.md（Codex 闭合版）

---

### Phase 1: 上下文与需求冻结

- **current_phase**: `3-plan`
- **task_phase**: `1`
- **Parallel ID**: ``
- **depends-on**: 无

- [x] **1.1** 检索触点 + reverse/Atlas 先例 — depends-on: 无
- [x] **1.2** creative-explore + 用户想法写入 requirements — depends-on: 1.1
- [x] **1.3** Codex 审查 + P1–P5 裁决写入 — depends-on: 1.2
- [x] **1.4** plan.md 按 Codex REJECT 项闭合 — depends-on: 1.3

---

### Phase 2: 测试基线

- **current_phase**: `2-baseline`
- **task_phase**: `2`
- **Parallel ID**: ``
- **depends-on**: 无

- [x] **2.1** 跑 `uv run pytest tests/copilot/test_research_tools.py tests/copilot/test_runtime.py -q` 记录基线 — depends-on: 无
  - 基线：`9 failed, 177 passed`（uv `.venv` / py3.13）
  - 9 失败全在 `TestApplyContract` + `E2E::test_current_entity_enrichment_full_flow`，均为 apply **写路径**断言成功，但写门闩 `world_entity_rel_writes_enabled=False`（apply.py:392）→ 403。**预先存在的红基线**（门闩关后测试未同步），非本任务引入
  - `test_research_tools.py` 全绿（读路径核心区干净）
  - 验证环境：`uv run --no-sync python -m pytest`（裸 `python`/`/usr/local/bin/pytest` 缺 openai，不可用）
- [x] **2.2** 列出依赖 RDB entity/rel 与 evidence int id 的用例/前端断言 — depends-on: 2.1
  - 后端受影响：`test_runtime.py`(TestApplyContract 9)、`test_research_tools.py`、`test_e2e_llm.py`、`test_api_responses.py`
  - 前端：`source_refs` 已是 `Array<Record<string,unknown>>`（copilot.ts:121），`copilotApi.ts:140-141` 用 `expectRecord` 不锁 id 类型 → **int→uuid 在前端兼容，无需跟改**

---

### Phase 3: 实现

- **current_phase**: `4-execute`
- **task_phase**: `3`
- **Parallel ID**: ``
- **depends-on**: 无

- [×] **3.1** 新增 `CopilotGraphReadGateway` + `GraphEntityView`/`GraphRelationshipView` + `CopilotGraphError` — depends-on: 无
- [×] **3.2** GraphitiService 补 get_node/get_edge（或等价）与有界 catalog/search 封装 — depends-on: 3.1
- [×] **3.3** tool schema / evidence `source_refs.id` / read 结果改为 uuid string — depends-on: 3.1
- [×] **3.4** `_find_from_world_rows` + find(world_rows\|all) 切 Gateway；禁 WorldEntity/Rel SQL — depends-on: 3.2
- [×] **3.5** `_tool_read` entity/rel 走 Gateway；legacy int 错误；system 仍 RDB — depends-on: 3.3
- [×] **3.6** drafts entity/rel 空；window_index 名表来自 catalog — depends-on: 3.4
- [×] **3.7** `scope.py` ScopeSnapshot 持 Views；load 剖面 whole_book/focus（P4） — depends-on: 3.2
- [×] **3.8** `tool_loop`/`ToolLoopDeps`：dispatch 与 load_scope 可 await；pending 批语义不变 — depends-on: 3.5
- [×] **3.9** `__init__.py`：await 预载/刷新；`CopilotGraphError` 不进 one_shot_fallback（P3） — depends-on: 3.8
- [×] **3.10** `suggestions.py`：entity/rel 卡片 actionable=false（P5） — depends-on: 3.7
- [×] **3.11** 可观测：trace/log `source=graphiti` — depends-on: 3.4
- [×] **3.12** 测试：形状/legacy/失败/无 RDB 查询/await loop/Appendix B 具名 + 必要前端 id 类型；真调读 `novel_{id}`、写 `test_novel_{id}` — depends-on: 3.9

---

### Phase 4: 验证

- **current_phase**: `5-verify`
- **task_phase**: `4`
- **Parallel ID**: ``
- **depends-on**: 无

- [×] **4.1** 全量相关 pytest 对比基线（含 3.12） — depends-on: 无
- [×] **4.2** history/文档条目（docs/histories） — depends-on: 4.1

---

## 总计

**Total Tasks**: 20（Phase1 完成 4；待执行 16）
