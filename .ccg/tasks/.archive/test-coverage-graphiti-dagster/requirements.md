# 需求：dagster_pipeline + graphiti + update_chapter 测试覆盖补齐

> 任务 ID: test-coverage-graphiti-dagster
> 评分: 10/10
> 日期: 2026-07-08

## 目标

基于 `docs/design-docs/testing-methodology.md` 分层模型补齐三处测试缺口，提升覆盖率与信心密度。

## 范围（三块）

### A. dagster_pipeline/ (72% → ~85%)

- `graphiti_resources.py` (60%): Live 资源 setup/teardown、`_parse_response` 纯函数、`SessionFactoryGraphitiChapterSource` chapter_id 路径、`WriterContextInputResource.load`、`GraphitiServiceResource` 全套
- `graphiti_assets.py::writer_context_asset` (0%): InMemory 单测 + 异常降级
- `all_defs.py` (0%): 构造契约测试
- `definitions.py::build_writer_context_definitions` (未测)

### B. app/core/graphiti/lifecycle.py (73%)

- `get_graphiti_service` 单例 + 双重检查锁线程安全
- `init_graphiti_service` / `close_graphiti_service` lifespan
- `run_pipeline` 执行入口（mock materialize + instance）
- `enqueue_graphiti_ingest` / `run_graphiti_ingest_for_pending` 编排入口

### C. app/api/novels.py::update_chapter HTTP 集成测试（7 用例）

1. update content → graph_status="stale", graph_ready=False
2. update content → graph_revision 自增
3. update content → DerivedAssetJob 行入库（asset_kind/chapter_number/target_revision）
4. update title only → 不触发 graphiti 链
5. update content → _schedule_graphiti_ingest 被调用（monkeypatch 捕获）
6. update novel 不存在 → 404
7. update → record_event("chapter_save")

## 约束

- 纯测试新增，不改生产代码
- 遵循现有 fixture：SQLite :memory: + StaticPool、monkeypatch、InMemory/Live 双轨
- network marker 隔离真实 Neo4j/LLM
- 测试类组织（§12）：`# ===` 分隔，`Test<主题>` 命名
- 修复 DB 连接泄漏 ResourceWarning

## 验收

- 新测试全部通过
- `scripts/backend_checks.sh` 绿（ruff + pytest）
- 覆盖率：dagster_pipeline ≥85%，lifecycle ≥85%
- 无新增 ResourceWarning
