# 测试覆盖补齐 — 分析报告

## 1. 上下文检索摘要

- `dagster_pipeline/` 9 个源文件，8 个 `__all__` 导出，5 个 asset 函数
- `app/core/graphiti/` 5 个源文件：`service.py` (193 行)、`lifecycle.py` (138 行)、`graph_model.py` (95 行)、`prompts.py` (4 行)、`__init__.py`
- 现有测试：`tests/dagster_pipeline/` 2 文件 24 用例 + `tests/graphiti/` 5 文件 51 用例
- 覆盖率运行结果确认：dagster_pipeline 72%、graphiti 90%、lifecycle.py 73%

## 2. 缺口分析（按方法论 §16 决策树分类）

### P0 — 新功能必测 (Step 1A: 新 asset/函数 集成测试)

| 目标 | 当前覆盖 | 本次新增 |
|------|:---:|------|
| `writer_context_asset` (graphiti_assets.py:227-248) | 0% | InMemory 单测 2 个 + monkeypatch 异常降级 1 个 |
| `LiveGraphitiExtractor._parse_response` (静态方法) | 0% | 纯函数单测 3 个：`</think>` 前缀、最后 ```json 块、JSON 解析失败 |

### P1 — Live 资源双轨完整性 (§5.5)

| 目标 | 当前覆盖 | 本次新增 |
|------|:---:|------|
| `LiveGraphitiEpisodeWriter.setup/teardown/ingest_episode/model_name` | 0% | mock event loop 单测 3 个 |
| `GraphitiServiceResource.setup/teardown/assemble` | 0% | mock event loop 单测 3 个 |
| `SessionFactoryGraphitiChapterSource` chapter_id 路径 | 未覆盖 | 单测 1 个 |

### P2 — 编排函数单测 (§1.2 冷路径)

| 目标 | 当前覆盖 | 本次新增 |
|------|:---:|------|
| `get_graphiti_service` 单例/线程安全 | 0% | 纯 DB 单测 3 个 |
| `init_graphiti_service` / `close_graphiti_service` | 0% | mock GraphitiService 单测 2 个 |
| `run_pipeline()` | 0% | mock materialize 单测 2 个 |
| `update_chapter` graphiti 副作用 | 0% | TestClient 集成测试 6 个 |

### P3 — 契约测试 (§13.1)

| 目标 | 当前覆盖 | 本次新增 |
|------|:---:|------|
| `all_defs.py` | 0% | 构造契约 1 个 |
| `build_writer_context_definitions` | 0% | 构造契约 1 个 |

### 不列入

- `LiveGraphitiEpisodeWriter.ingest_episode` 的 **真实 Neo4j 写入路径**和 `LiveGraphitiExtractor.extract` 的 **真实 LLM 调用路径**：已由 `test_live_graphiti_writer_ingests_extracted_payload` 和 `test_live_graphiti_extractor_extracts_real_entities`（network）覆盖，不需要额外的 mock event loop 测试
- `graph_model.py` 标签契约：已 100% 覆盖
- `enqueue_graphiti_ingest` / `run_graphiti_ingest_for_pending`：内部逻辑被 `update_chapter` 的 TestClient 集成测试间接覆盖，ROI 低于直接测 HTTP 层

## 3. Mock 策略

| 被测目标 | Mock 方案 | 理由 |
|---------|----------|------|
| `writer_context_asset` | `InMemoryGraphitiExtractor` + `InMemoryGraphitiEpisodeWriter` (已有 pattern) | Dagster materialize InMemory 双轨 |
| `LiveGraphitiEpisodeWriter.setup/teardown` | `monkeypatch.setattr` mock `asyncio.new_event_loop` + `GraphitiService` | 纯状态迁移测试 |
| `GraphitiServiceResource.setup/teardown` | 同上 | 同上 |
| `get_graphiti_service` 单例 | 真实 `GraphitiService` 实例（不 mock），仅 mock `get_settings` | 验证双重检查锁 |
| `run_pipeline` | `monkeypatch.setattr("dagster.materialize", ...)` + mock `get_dagster_instance` | 边界在 dagster 外部 API，不跨层 mock |
| `update_chapter` | TestClient + `dependency_overrides[get_db]` + `monkeypatch.setattr("app.api.novels._schedule_graphiti_ingest", ...)` | 集成优先 |
