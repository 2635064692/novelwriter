# 测试覆盖补齐 — 实施计划

## 架构决策

1. **所有新测试纯新增**，不改生产代码
2. **遵循 methodology §16 决策树**：P0 (集成优先) → P1 (双轨补全) → P2 (冷路径单测) → P3 (契约测试)
3. **复用现有 fixture 模式**：`SQLite :memory: + StaticPool` + `monkeypatch.setattr` + `InMemory*` resources
4. **不新增 conftest.py**，测试内自包含 fixture

## 文件变更清单

| 文件 | 操作 | 新增用例 |
|------|------|:---:|
| `tests/dagster_pipeline/test_graphiti_pipeline.py` | 追加 | 5 |
| `tests/dagster_pipeline/test_pipeline.py` | 保持不变 | 0 |
| `tests/graphiti/test_graphiti_service.py` | 保持不变 | 0 |
| `tests/graphiti/test_graphiti_writer_context.py` | 保持不变 | 0 |
| `tests/graphiti/test_graphiti_adapter.py` | 追加 | 6 |
| `tests/graphiti/test_neo4j_smoke.py` | 保持不变 | 0 |
| `tests/test_chapter_crud.py` | 追加 | 6 |
| `tests/graphiti/test_graphiti_resources_live.py` | **新文件** | 15 |
| `tests/graphiti/test_lifecycle.py` | **新文件** | 7 |
| `tests/dagster_pipeline/test_definitions.py` | **新文件** | 4 |

## 分阶段实施

### Phase A: P0 — 新功能必测 (优先级最高)

**文件**: `tests/dagster_pipeline/test_graphiti_pipeline.py` (追加)

1. `test_writer_context_asset_materializes_and_returns_shape` — InMemory resources + `build_writer_context_definitions` → `materialize` 成功，返回 entities/relationships/narrative_summary
2. `test_writer_context_asset_failure_returns_empty_graph` — monkeypatch `GraphitiServiceResource.assemble` 抛异常 → entities/relationships 为空，debug.source="graphiti-error"

**文件**: `tests/graphiti/test_graphiti_resources_live.py` (新建)

3. `test_parse_response_strips_think_prefix` — `LiveGraphitiExtractor._parse_response("</think>\n```json\n[{}]\n```")` → 正确解析
4. `test_parse_response_extracts_last_json_block` — 多个 ```json 块 → 只用最后一个
5. `test_parse_response_returns_empty_on_json_error` — 非法 JSON → `([], [], "JSON parse error: ...")`

### Phase B: P1 — Live 资源双轨

**文件**: `tests/graphiti/test_graphiti_resources_live.py` (新建)

6. `test_live_writer_setup_creates_event_loop_and_initializes_service` — mock `asyncio.new_event_loop` + `GraphitiService.initialize` → `_service` 非 None, `_loop` 非 None
7. `test_live_writer_teardown_closes_service_and_loop` — setup 后调 teardown → `_service` None, `_loop` None
8. `test_live_writer_ingest_episode_calls_service_add_episode` — mock `_service.add_episode` → `ingest_episode` 返回正确 msg
9. `test_live_writer_ingest_episode_raises_when_not_initialized` — `_service=None` → `RuntimeError`
10. `test_live_writer_model_name_returns_settings_value` — 验证 `model_name()` 返回 `_model_name`

11. `test_extractor_setup_creates_client_and_loop` — mock `AsyncOpenAI` → `_client` 非 None
12. `test_extractor_teardown_closes_everything` — setup 后调 teardown → clean state
13. `test_extractor_raises_when_not_initialized` — `_client=None` → `RuntimeError`

14. `test_graphiti_service_resource_setup_initializes` — mock event loop + GraphitiService → `_svc.initialize()` 被调用
15. `test_graphiti_service_resource_teardown_closes` — 同上 teardown
16. `test_graphiti_service_resource_assemble_delegates_to_service` — mock `assemble_writer_context_async` → 返回 dict
17. `test_graphiti_service_resource_assemble_raises_when_not_initialized` — `_loop=None` → `RuntimeError`

18. `test_session_factory_source_filters_by_chapter_id` — 内存 SQLite + 多 chapter → `chapter_id` 筛选正确

### Phase C: P2 — 编排函数 + lifecycle

**文件**: `tests/graphiti/test_lifecycle.py` (新建)

19. `test_get_graphiti_service_enabled_returns_singleton` — mock `get_settings` graphiti_enabled=True → 两次调用返回同一实例
20. `test_get_graphiti_service_disabled_raises` — mock graphiti_enabled=False → `GraphitiServiceError`
21. `test_get_graphiti_service_thread_safety` — 10 线程并发 → 只创建一个实例
22. `test_init_graphiti_service_skips_when_disabled` — mock graphiti_enabled=False → `initialize` 不被调用
23. `test_init_graphiti_service_initializes_when_enabled` — mock graphiti_enabled=True → `initialize` 被调用
24. `test_close_graphiti_service_releases_singleton` — 设置 `_graphiti_service` → `close` → 全局变量为 None
25. `test_run_pipeline_materializes_all_assets` — monkeypatch `dagster.materialize` 返回 mock ExecuteResult → 验证 run_id + result.success

### Phase D: P2 — update_chapter HTTP 集成测试

**文件**: `tests/test_chapter_crud.py` (追加)

26. `test_update_content_marks_graph_stale` — PUT content → `chapter.graph_status == "stale"`, `chapter.graph_ready is False`
27. `test_update_content_bumps_graph_revision` — PUT content → `novel.graph_revision` 自增 1
28. `test_update_content_enqueues_derived_asset_job` — PUT content → `DerivedAssetJob` 行存在（asset_kind="graphiti", chapter_number 匹配, target_revision 匹配）
29. `test_update_title_only_does_not_trigger_graphiti` — PUT title only → graph_status/graph_revision 不变, 无新 DerivedAssetJob
30. `test_update_content_schedules_background_ingest` — monkeypatch `_schedule_graphiti_ingest` 捕获 → 被调用
31. `test_update_novel_not_found_returns_404` — novel_id 不存在 → 404

### Phase E: P3 — 契约测试

**文件**: `tests/dagster_pipeline/test_definitions.py` (新建)

32. `test_all_defs_constructs_without_error` — `from dagster_pipeline.all_defs import defs` → 至少 1 个 asset key
33. `test_all_defs_graphiti_assets_registered` — 验证 graphiti ingest 5 个 asset 已注册
34. `test_build_writer_context_definitions_registers_writer_asset` — `build_writer_context_definitions(...)` → 包含 `writer_context_asset`
35. `test_build_writer_context_definitions_resources_bound` — 验证 graphiti_service + writer_context_input 资源已绑定

**文件**: `tests/graphiti/test_graphiti_adapter.py` (追加)

36-41. lifecycle adapter 已有 18 个用例，补 6 个边界：`test_build_session_factory_cleanup_on_error`、`test_persist_success_sets_dagster_run_id`、`test_persist_failure_does_not_touch_fresh_chapters` 等
