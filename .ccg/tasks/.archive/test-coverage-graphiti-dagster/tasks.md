# 测试覆盖补齐 — Implementation Tasks

> Change ID: test-coverage-graphiti-dagster
> currentPhase: 3

---

### Phase 1: P0 新功能必测 → test_graphiti_resources_live.py (新建)

- **current_phase**: `3`
- **task_phase**: `1`
- **Parallel ID**: `p1`
- **depends-on**: 无

- [×] **1.1** 新建 `tests/graphiti/test_graphiti_resources_live.py` — `LiveGraphitiExtractor._parse_response` 纯函数单测 3 个: `</think>` 前缀剥离 / 最后 ```json 块 / JSON 解析失败 — depends-on: 无
- [×] **1.2** `LiveGraphitiEpisodeWriter` setup/teardown 单测 — mock event loop + GraphitiService，验证 `_service`/`_loop` 生命周期 — depends-on: 1.1
- [×] **1.3** `LiveGraphitiEpisodeWriter` ingest_episode/model_name/未初始化抛错 单测 — mock `_service.add_episode`，验证返回 msg — depends-on: 1.2
- [×] **1.4** `LiveGraphitiExtractor` setup/teardown/extract/未初始化抛错 单测 — mock AsyncOpenAI + event loop — depends-on: 1.3
- [×] **1.5** `GraphitiServiceResource` setup/teardown/assemble/未初始化抛错 单测 — mock GraphitiService + event loop — depends-on: 1.4
- [×] **1.6** `SessionFactoryGraphitiChapterSource` chapter_id 筛选单测 — 内存 SQLite → 正确隔离 — depends-on: 1.5
- [×] **1.7** `WriterContextInputResource.load` 单测 — 验证 input 结构 — depends-on: 1.6

---

### Phase 2: P1 Live 资源双轨 → test_dagster_pipeline 追加 + test_lifecycle.py 新建

- **current_phase**: `3`
- **task_phase**: `2`
- **Parallel ID**: `p1`
- **depends-on**: 无

- [×] **2.1** `tests/dagster_pipeline/test_graphiti_pipeline.py` 追加 `writer_context_asset` InMemory 单测 2 个: 正常产出 + 异常降级 → empty entities — depends-on: 无
- [×] **2.2** 新建 `tests/graphiti/test_lifecycle.py` — `get_graphiti_service` 单例 + 禁用抛错 + 线程安全 (10线程) — depends-on: 无
- [×] **2.3** `init_graphiti_service` / `close_graphiti_service` 单测 — mock GraphitiService + settings 门控 — depends-on: 2.2
- [×] **2.4** `run_pipeline` 单测 — monkeypatch dagster.materialize + mock DagsterInstance — depends-on: 2.3

---

### Phase 3: P2 HTTP 集成测试 + adapter 边界 → test_chapter_crud.py + test_graphiti_adapter.py

- **current_phase**: `3`
- **task_phase**: `3`
- **Parallel ID**: `p2`
- **depends-on**: `p1`

- [×] **3.1** `tests/test_chapter_crud.py` 追加 `TestUpdateChapterGraphiti` 类 — graph_status stale + graph_revision 自增 — depends-on: 无
- [×] **3.2** `TestUpdateChapterGraphiti` — DerivedAssetJob 行入库 + title-only 不触发 — depends-on: 3.1
- [×] **3.3** `TestUpdateChapterGraphiti` — _schedule_graphiti_ingest 被调用 (monkeypatch) + 404 novel — depends-on: 3.2
- [×] **3.4** `tests/graphiti/test_graphiti_adapter.py` 追加 adapter 边界 6 用例: session_factory cleanup / dagster_run_id / persist_failure 不碰 fresh chapters / enqueue chapter_number 隔离补充 — depends-on: 3.3

---

### Phase 4: P3 契约测试 → test_definitions.py 新建

- **current_phase**: `3`
- **task_phase**: `4`
- **Parallel ID**: `p2`
- **depends-on**: `p1`

- [×] **4.1** 新建 `tests/dagster_pipeline/test_definitions.py` — `all_defs` 构造契约 — depends-on: 无
- [×] **4.2** `build_writer_context_definitions` 注册 writer_context_asset + 资源绑定 — depends-on: 4.1

---

### Phase 5: QA 验证

- **current_phase**: `3`
- **task_phase**: `5`
- **Parallel ID**: `p3`
- **depends-on**: `p2`

- [×] **5.1** 运行 `uv run pytest tests/dagster_pipeline/ tests/graphiti/ tests/test_chapter_crud.py -m "not network" --cov=dagster_pipeline --cov=app/core/graphiti -q` — 全绿 + 覆盖率达标 — depends-on: 无
- [×] **5.2** 运行 `scripts/backend_checks.sh` 全量门禁 — ruff + pytest 全绿 — depends-on: 5.1
- [×] **5.3** 检查 ResourceWarning — grep 输出无 unclosed database — depends-on: 5.2

---

## 总计

**Total Tasks**: 16
