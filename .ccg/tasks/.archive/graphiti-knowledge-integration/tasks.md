# Graphiti 知识图谱接入：正文自动入图 + dagster 同步检索 — Implementation Tasks

> Change ID: graphiti-knowledge-integration
> currentPhase: 1
> 策略: full-collaborate
> 依据: `docs/exec-plans/active/graphiti-knowledge-integration.md`（需求边界）、`docs/design-docs/graphiti-integration-design.md`（图解设计）
> 已完成: Slice 1（schema + migration 037，已验证）

---

### Phase 1: 基础设施（graphiti 单例 + dagster 对齐）

- **current_phase**: `1`
- **task_phase**: `1`
- **Parallel ID**: ``
- **depends-on**: 无

- [x] **1.1** Slice 1：Chapter.graph_ready/status/error + Novel.graph_revision + migration 037（已完成，验证通过） — depends-on: 无
- [×] **1.2** Slice 2：新建 `app/core/graphiti/lifecycle.py`（`get_graphiti_service` lazy 单例、`graph_group_id(novel_id)=f"novel:{novel_id}"`、`init/close_graphiti_service`）；`app/config.py` 加 `graphiti_enabled/context_top_k/query_chars`；`app/main.py` lifespan init/close — depends-on: 1.1
- [×] **1.3** Slice 3a：对齐已有 dagster 代码——`graphiti_assets.py` 的 `_graph_group_id` 改为 `novel_{id}`（R11）；确认 `LiveGraphitiEpisodeWriter`/`SessionFactoryGraphitiChapterSource`/`build_graphiti_definitions` 可复用；`pyproject.toml` dagster 从 dev 提为 `[project.optional-dependencies] graphiti` — depends-on: 1.2
- [×] **1.4** Slice 3b：新增 `writer_context_asset`（检索占位，返回空 writer_ctx dict）+ 对应 `WriterContextInput`/`WriterContextInputResource`；注册到 `build_graphiti_definitions` — depends-on: 1.3

---

### Phase 2: 入图编排接入运行时

- **current_phase**: `2`
- **task_phase**: `2`
- **Parallel ID**: ``
- **depends-on**: 无

- [×] **2.1** Slice 4：`app/core/graphiti/lifecycle.py` 加 `_GraphitiJobAdapter`（`build` 调 `dagster.materialize` 跑入图资产链、`persist_success` 置 `graph_ready=True`、`persist_failure` 置 failed、`sanitize_error`）+ `GRAPHITI_JOB_ADAPTER` + `mark_chapter_graph_stale`/`mark_novel_graph_inputs_changed`/`enqueue_graphiti_ingest`/`run_graphiti_ingest_for_pending`；`derived_assets/__init__.py` 导出 `DERIVED_ASSET_KIND_GRAPHITI` — depends-on: 1.4
- [×] **2.2** Slice 4 测试：`tests/graphiti/test_graphiti_adapter.py` offline（mock dagster materialize + mock GraphitiService），断言 build/persist_success/persist_failure — depends-on: 2.1
- [×] **2.3** Slice 5：`app/api/novels.py` 加 `_schedule_graphiti_ingest`；`update_chapter` 的 content 更新分支加 `mark_chapter_graph_stale` + `mark_novel_graph_inputs_changed` + `enqueue_graphiti_ingest` + `_schedule_graphiti_ingest`（后台异步，不阻塞响应）。无独立入图 API — depends-on: 2.1

---

### Phase 3: 续写检索接入 dagster

- **current_phase**: `3`
- **task_phase**: `3`
- **Parallel ID**: ``
- **depends-on**: 无

- [×] **3.1** Slice 6：`app/core/context_assembly.py` 抽 `_load_writer_systems(db, novel_id)`；新增 `assemble_writer_context_via_dagster(db, novel_id, chapter_text)` 同步入口，调 `dagster.materialize([writer_context_asset])` 获取上下文（检索逻辑占位）；`service.py` search 的 `config.limit=10` 改 `num_results` — depends-on: 2.3
- [×] **3.2** Slice 7：`app/api/novels.py` `_prepare_continuation_context` 改调 `assemble_writer_context_via_dagster`（保持同步签名，不改 async）；去除 graph_ready 门控；调用点（continue/stream）保持 `run_in_threadpool` — depends-on: 3.1
- [×] **3.3** Slice 6/7 测试：`tests/graphiti/test_graph_context_assembly.py`（mock SearchResults → 断言 writer_ctx 形状）；续写 endpoint 测试（dagster mock → 200） — depends-on: 3.2

---

### Phase 4: 收尾（文档 + 烟测）

- **current_phase**: `4`
- **task_phase**: `4`
- **Parallel ID**: ``
- **depends-on**: 无

- [×] **4.1** Slice 8：扩展 `tests/graphiti/test_neo4j_smoke.py`（真实入图一章 → search 返回节点）；更新 `docs/design-docs/graphiti-integration.md` 与 `graphiti-dagster-evaluation.md`（含检索逻辑占位 TODO、group_id=novel:{id}、自动入图触发） — depends-on: 3.3
- [×] **4.2** 全量验证：`uv run pytest tests/graphiti/ tests/test_context_assembly.py tests/dagster_pipeline/ -q`；alembic upgrade/downgrade 验证；更新 exec-plan 进度记录 — depends-on: 4.1

---

## 总计

**Total Tasks**: 12（含已完成 1.1）
- Phase 1: 4（1.1 已完成）
- Phase 2: 3
- Phase 3: 3
- Phase 4: 2

## 关键约束

- **延续已有代码**：`dagster_pipeline/graphiti_*.py` 已有入图 4 资产链 + writer resource，对齐 group_id 后复用，不重写
- **入图触发**：跟随 `PUT /chapters/{n}` 后台异步自动，无手动 API
- **检索走 dagster 同步**：`writer_context_asset` 检索逻辑占位，后续补充
- **无 graph_ready 门控**：续写不校验，用当前图谱状态
- **dagster lazy import**：所有 app 代码内 dagster import 在方法体内（optional-extra）
