# Graphiti 入图资产级断点续传与 DBIOManager 计划（已由 M7 退役）

> 2026-07-17：Dagster native orchestration M7 删除 checkpoint
> planner/read/write 与表。本文件仅保留历史设计记录。

## 目标

让 Graphiti 单章入图管线在任一 Dagster asset 失败后，下一次重跑能从**失败的 Dagster asset 节点**继续，而不是每次都从 `graphiti_source_chapters` 重新读取与重新计算；同时确认并规划用数据库持久化 asset 产出的 `DBIOManager`，替换当前测试/运行路径里的内存 IOManager，作为断点续传的数据基础。

成功标准：

- 某章在 `chapter_graph_payload` 的 LLM 调用失败后，重跑只执行 `chapter_graph_payload -> graphiti_ingest_result -> graphiti_ingest_status`，从 DB 读取已完成的 `graphiti_episode_requests`，不重新执行 `graphiti_source_chapters`。
- 某章在 `graphiti_ingest_result` 的 Neo4j 写入失败后，重跑只执行 `graphiti_ingest_result -> graphiti_ingest_status`，从 DB 读取已完成的 `chapter_graph_payload`，不重新调用 LLM。
- 每个 asset 的完成/失败/失效状态可查询、可展示、可按章节隔离。
- 章节正文变化后，旧 checkpoint 不会被误用；下一次运行会从源头或失效点重新计算。
- 不把 Dagster run storage、app DB 状态、Graphiti/Neo4j 写侧幂等性混为一谈。

## 范围

### 包含

- Graphiti 入图链路的 6 个 Dagster asset：
  1. `graphiti_source_chapters`
  2. `chapter_summary_payload`
  3. `graphiti_episode_requests`
  4. `chapter_graph_payload`
  5. `graphiti_ingest_result`
  6. `graphiti_ingest_status`
- 单章 `novel_id + chapter_number` 粒度的 checkpoint、asset output 持久化与重跑选择。
- `run_pipeline(...)` / `_GraphitiJobAdapter.build(...)` 的 resume 选择逻辑。
- `DBIOManager` 的最小实现与迁移表设计。
- Pipeline API / viewer 能读取每章每 asset 的 checkpoint summary。
- 单测、集成测试与失败注入测试。

### 不包含

- 本轮不实现 world CRUD 投影（仍只做 Graphiti 入图 + 原始抽取结果保存）。
- 不新增外置图谱 HTTP 服务；继续复用 `GraphitiService.add_episode()`。
- 不在 P0 重构所有 Dagster assets 为动态分区资产；P0 可用显式 `novel_id/chapter_number` scope 实现，P1 再评估 `DynamicPartitionsDefinition`。
- 不把任意 Python 对象长期 pickle 后无约束存储为唯一格式；Graphiti P0 优先用 JSON 可读格式，必要时保留 serializer 字段。

## 当前上下文检索结论

| 发现 | 证据 | 对计划的影响 |
| --- | --- | --- |
| 当前 Graphiti 链路已有 6 个 asset，且语义边界清楚。 | `dagster_pipeline/graphiti_assets.py` 定义 `graphiti_source_chapters -> {chapter_summary_payload, graphiti_episode_requests -> chapter_graph_payload -> graphiti_ingest_result} -> graphiti_ingest_status`。 | 可以在现有 asset 边界上做 checkpoint，不必先重切业务步骤。 |
| `SessionFactoryGraphitiChapterSource` 已支持 `chapter_number` / `chapter_id` 过滤。 | `dagster_pipeline/graphiti_resources.py` 的 DB source resource。 | 单章粒度已具备输入侧基础；P0 应强制 resume path 必须带 `chapter_number`。 |
| 当前运行路径每次 materialize 全链路，且显式使用 `InMemoryIOManager`。 | `app/core/graphiti/lifecycle.py::run_pipeline()` 曾传入完整 asset 链路且无 `selection`，并设置 `InMemoryIOManager.store = {}`。 | 这是不能断点续传的直接原因：无持久输出、无失败点选择。 |
| `DerivedAssetJob` 现在是 `asset_kind + chapter_number` 粒度，不是 Dagster asset 节点粒度。 | `app/models.py::DerivedAssetJob`，唯一键为 `(novel_id, asset_kind, chapter_number)`。 | 可继续做工作流级队列/租约，但需要新增 per-Dagster-asset checkpoint 表。 |
| `Chapter.graph_status` 只表达最终图谱状态。 | `Chapter.graph_ready/graph_status/graph_error` 与 `_GraphitiJobAdapter.persist_success/failure()`。 | 不能只靠 `Chapter.graph_status` 判断从哪个 asset 继续。 |
| Graphiti 写入已有“同 group+name 先删后写”契约。 | `app/core/graphiti/service.py::add_episode()`。 | Neo4j 写失败后的重跑理论上可幂等，但仍需在测试中覆盖删除后失败/重复 episode 风险。 |
| 当前 Pipeline API 能读 Dagster run/event 和手动触发。 | `app/api/pipeline.py`。 | 可以扩展 checkpoint summary；不必先做全新 API。 |
| Dagster `materialize` 支持 `selection`，并可把 upstream asset 定义带入但只 materialize 选中的资产。 | 本地 Dagster 1.13.12 `materialize` docstring。 | 断点续传的执行方式应是“传入完整资产定义 + selection 从失败 asset 开始”。 |
| Dagster IOManager 的职责就是 `handle_output` 存储输出、`load_input` 加载上游输出。 | 本地 Dagster 1.13.12 `ConfigurableIOManager` / `IOManager` docstring。 | `FilesystemIOManager` 可以替换为 `DBIOManager`；但 IOManager 本身不决定跳过哪些 asset。 |

## 关键判断：DBIOManager 能否替换 FilesystemIOManager？

**可以替换，而且这是实现断点续传的推荐基础设施。**

Dagster 的 asset 计算与产物持久化通过 IOManager 分离：

- `handle_output(context, obj)`：asset/op 成功产出时保存对象。
- `load_input(context)`：下游 asset 需要上游输入但上游本次未被 materialize 时，从持久化介质读取对象。
- 在 `resources={"io_manager": ...}` 下注册即可作为默认 IOManager。

但要注意：

1. **DBIOManager 只负责保存/读取产出，不会自动断点续传。** 断点续传还需要 `run_pipeline` 根据 checkpoint 计算 `selection`。
2. **Dagster run/event storage 与 asset output storage 是两件事。** 当前 `DagsterInstance` 继续负责 run history/event log；DBIOManager 负责业务产物。
3. **当前不是 FilesystemIOManager，而是 InMemoryIOManager。** `run_pipeline()` 显式传入并清空 `InMemoryIOManager`，所以进程内也不会保留可复用输出。
4. **如果直接用默认 FilesystemIOManager 也要先解决 key 隔离。** 未分区 asset 默认按 asset key 覆盖；对多小说/多章节不安全。DBIOManager 必须把 `novel_id/chapter_number/input_fingerprint` 纳入 key。

## nifty-cooking-goose 方案吸收记录

已交叉分析 `/root/.claude/plans/nifty-cooking-goose.md`，详细归档见 `.ccg/tasks/graphiti-asset-checkpoint-resume-plan/research/nifty-cooking-goose-cross-analysis.md`。

吸收内容：

- 单章粒度、不重构既有 Graphiti pipeline 主干、不改 `DerivedAssetJob` claim loop。
- `run_pipeline()` 以 checkpoint 计算 resume selection。
- `mark_chapter_graph_stale()` 需要让该章 checkpoint 失效。
- 测试先覆盖 DBIOManager round-trip、partial resume、全部完成跳过、章节变更失效。

修正内容：

- `materialize()` 必须传入完整 asset definitions，并用 `selection=` 选择后缀链路。
- checkpoint key 必须包含 `asset_kind/input_fingerprint/schema_version`，不能只用 `(novel_id, chapter_number, asset_key)`。
- 正式实现走 app DB + Alembic；独立 SQLite 只作为本地 PoC 参考。
- Graphiti P0 默认 JSON serializer，pickle/msgpack 仅作为未来受控后备。
- DBIOManager 只做 IO；跳过策略由 `CheckpointPlanner` 决定。

## 推荐设计

### 1. 保持 `DerivedAssetJob` 为工作流级队列，新增 asset 级 checkpoint

新增模型建议命名：`PipelineAssetCheckpoint`（或 `DerivedAssetCheckpoint`）。

字段建议：

| 字段 | 说明 |
| --- | --- |
| `id` | 主键 |
| `novel_id` | 小说 ID |
| `asset_kind` | 当前为 `graphiti` |
| `chapter_number` | 必须非空；P0 只支持单章 resume |
| `dagster_asset_key` | 如 `chapter_graph_payload` |
| `status` | `missing/running/completed/failed/stale/skipped` |
| `input_fingerprint` | 当前 asset 输入指纹；用于失效判断 |
| `upstream_fingerprints` | JSON，记录依赖的上游 output 指纹 |
| `output_id` | 指向 output 表最新可用产物 |
| `dagster_run_id` | 最近一次运行 ID |
| `attempt_count` | 尝试次数 |
| `error` | 脱敏错误；底层异常仅进日志 |
| `metadata` | 模型名、实体数、关系数、耗时等 |
| `started_at/finished_at/created_at/updated_at` | 生命周期时间 |

唯一约束：

```text
(novel_id, asset_kind, chapter_number, dagster_asset_key)
```

说明：checkpoint 表只保留“当前最新状态”。历史由 Dagster event log 和 output 表版本记录承担。

### 2. 新增 DBIOManager 持久化 asset output

新增模型建议命名：`PipelineAssetOutput`。

字段建议：

| 字段 | 说明 |
| --- | --- |
| `id` | 主键 |
| `novel_id` / `asset_kind` / `chapter_number` | 与 checkpoint scope 一致 |
| `dagster_asset_key` | 输出来自哪个 asset |
| `input_fingerprint` | 与 checkpoint 对齐 |
| `payload_json` | Graphiti P0 优先 JSON 存储 |
| `payload_blob` | 可选，未来泛型 serializer 用 |
| `serializer` | `json:v1` / `pickle:v1` / `msgpack:v1` |
| `schema_version` | 输出结构版本 |
| `payload_hash` | 输出内容 hash，给下游 fingerprint 使用 |
| `dagster_run_id` | 产出 run |
| `metadata` | JSON metadata |
| `created_at` | 产出时间 |

唯一/索引建议：

```text
UNIQUE(novel_id, asset_kind, chapter_number, dagster_asset_key, input_fingerprint)
INDEX(novel_id, asset_kind, chapter_number, dagster_asset_key, created_at)
```

`GraphitiDBIOManager` 行为：

- `handle_output`：
  - 从 run scope 读取 `novel_id/asset_kind/chapter_number`。
  - 根据 asset key 和当前输入指纹写 `PipelineAssetOutput`。
  - upsert 对应 `PipelineAssetCheckpoint(status=completed, output_id=...)`。
- `load_input`：
  - 从 `context.upstream_output.asset_key` 找上游 key。
  - 按当前 run scope + 上游 input fingerprint 查 checkpoint/output。
  - 找不到或状态非 completed 时抛明确异常，例如 `MissingPipelineAssetOutput`。
  - 反序列化为下游 asset 需要的 Python 对象。

序列化策略：

- P0 对 Graphiti 链路写专用 JSON serializer：
  - `GraphitiChapterInput` ↔ dict
  - `GraphitiExtractionResult` ↔ dict
  - `list[GraphitiExtractionResult]` ↔ list[dict]
  - `dict[str, Any]` 原样 JSON
- 不把 SQLAlchemy Session、GraphitiService、OpenAI client 这类边界对象写入 output。
- 如果后续复用到更多 asset，再加受控 `pickle/msgpack` serializer，并限制只用于可信本地对象。

### 3. 用 `selection` 从失败 asset 继续

保持 materialize 时传入完整 6 个 asset 定义，但根据 checkpoint 选择从哪里开始：

| 状态 | 下次 selection | 预期跳过 |
| --- | --- | --- |
| 无 checkpoint 或 source stale | 全链路 6 个 asset | 无 |
| `graphiti_source_chapters` completed，`chapter_summary_payload` failed/missing | `chapter_summary_payload+` | 跳过 source |
| `chapter_summary_payload` completed，`graphiti_episode_requests` failed/missing | `graphiti_episode_requests+` | 跳过 source + summary |
| `graphiti_episode_requests` completed，`chapter_graph_payload` failed/missing | `chapter_graph_payload+` | 跳过 source + summary + episode request |
| `chapter_graph_payload` completed，`graphiti_ingest_result` failed/missing | `graphiti_ingest_result+` | 跳过 LLM |
| `graphiti_ingest_result` completed，`graphiti_ingest_status` failed/missing | `graphiti_ingest_status` | 跳过 Neo4j 写入 |
| 全部 completed 且 fingerprint fresh | 不运行，直接返回 fresh | 全部跳过 |

实现入口：

```python
run_pipeline(
    novel_id=novel_id,
    chapter_number=chapter_number,
    resume=True,
    from_asset=None,  # 手动强制从某资产开始时可传
)
```

内部流程：

1. `chapter_number` 必填；如果调用方要全小说重跑，外层按章节循环创建/执行多个单章 job。
2. 读取 `Chapter` 当前正文/标题/更新时间，计算 `source_fingerprint`。
3. 调用 `CheckpointPlanner.plan(...)`：
   - 标记不匹配当前 fingerprint 的 checkpoint 为 `stale`。
   - 找到第一个需要运行的 asset。
   - 生成 Dagster `selection`。
4. 调用 `materialize(all_assets, selection=planned_selection, resources={"io_manager": GraphitiDBIOManager(...)}, tags={...})`。
5. 从 `ExecuteInProcessResult` 的事件/输出汇总每个 asset 状态，更新 checkpoint。
6. `_GraphitiJobAdapter.persist_success()` 继续负责 `Chapter.graph_status` 的最终状态投影。

### 4. 指纹与失效规则

P0 指纹建议：

- `graphiti_source_chapters`：`sha256(novel_id, chapter_id, chapter_number, title, content, chapter.updated_at, graphiti_asset_schema_version)`。
- `graphiti_episode_requests`：上游 `payload_hash + request_schema_version`。
- `chapter_graph_payload`：上游 `payload_hash + graphiti_llm_model + extraction_prompt_version + parser_version`。
- `graphiti_ingest_result`：上游 `payload_hash + graphiti_schema_version + writer_version + group_id + episode_name`。
- `graphiti_ingest_status`：上游 `payload_hash + status_schema_version`。

章节正文变更时：

- 保持现有 `mark_chapter_graph_stale(...)` 行为。
- 同步将该章 `asset_kind=graphiti` 的 checkpoint 标记为 `stale`，或至少让新 fingerprint 查询不到旧 output。
- Pipeline UI 显示“源输入已变更，需从 source 重新计算”。

### 5. 业务失败与技术失败分层

当前 `chapter_graph_payload` 对 parse error 的处理是：asset 成功返回 `GraphitiExtractionResult(parse_error=...)`，下游 ingest 跳过。断点续传后建议区分：

- **技术失败**：LLM API 异常、Neo4j 写入异常、DBIOManager 写入异常；Dagster asset failed。
- **业务失败**：LLM 返回不可解析 JSON、实体关系为空且违反规则等；asset 可以产出诊断 payload，但 checkpoint 应标为 `failed` 或 `completed_with_error`，默认下次从该 asset 重试。

P0 推荐：

- parse error 的 raw response 存入 output 表用于诊断。
- checkpoint 标为 `failed`，`reusable=false`。
- 下次 resume 从 `chapter_graph_payload` 重试，不把 parse_error payload 当作可用上游交给 `graphiti_ingest_result`。

### 6. Neo4j 写入幂等性补强

`GraphitiService.add_episode()` 已有同 `group+name` 先删后写逻辑。为配合 `graphiti_ingest_result` 级重试，需要补强测试与小修：

- 删除同名 episode 时处理所有匹配结果，而不只删第一条，避免历史重复积累。
- `graphiti_ingest_result` 成功后可选回查 `search_chapter_in_graph(group, name)`，确认目标 episode 存在再标 checkpoint completed。
- 如果 Neo4j 写入发生在删除之后、添加之前失败，下一次 retry 仍应能重新添加。

## 实施阶段

### Phase 0：契约收敛与测试夹具

- 固定 Graphiti asset 顺序常量，例如 `GRAPHITI_INGEST_ASSET_ORDER`。
- 新增 serializer 函数测试：`GraphitiChapterInput` / `GraphitiExtractionResult` JSON round-trip。
- 定义 `CheckpointPlanner` 的纯函数契约，不接 DB，先用内存状态测试 selection 结果。

验收：planner 能覆盖“无状态、上游完成下游失败、输入变更、全部 fresh、手动 from_asset”场景。

### Phase 1：DB schema + DBIOManager

- 新增 Alembic 迁移与 SQLAlchemy 模型：`PipelineAssetCheckpoint` / `PipelineAssetOutput`。
- 新增 `dagster_pipeline/io_managers.py` 或 `app/core/pipeline_io.py`：`GraphitiDBIOManager`。
- `GraphitiDBIOManager` 只负责 IO，不承担业务跳过策略。

验收：用 in-memory SQLite 运行 `handle_output/load_input`，能跨 materialize run 读取上游输出。

### Phase 2：run_pipeline resume selection

- `run_pipeline()` 增加 `resume`、`from_asset`、`io_manager` 注入参数。
- materialize 改为：传入完整资产定义，并设置 `selection=planned_selection`。
- resources 中替换 `InMemoryIOManager` 为 `GraphitiDBIOManager`；测试中仍允许 fake/in-memory DBIOManager。
- `_GraphitiJobAdapter.build()` 根据 result/checkpoint 汇总 ingested/failed，不再在 `result.success=False` 时粗暴把所有 pending 都标 failed；应定位到失败 asset。

验收：

- LLM asset 失败后重跑不重新执行 source。
- Neo4j writer 失败后重跑不重新调用 extractor。
- 单章未 pending 时仍短路 fresh。

### Phase 3：状态投影与 API/UI

- `DerivedAssetJob.result` 增加 `asset_checkpoints`、`resume_from_asset`、`last_failed_asset`。
- `GET /api/pipeline/runs` 或新增章节 pipeline 状态接口返回 per-asset checkpoint summary。
- Pipeline viewer 在运行详情里展示：每个 asset 是 loaded-from-cache、materialized、failed、stale 还是 skipped。
- 手动触发接口支持 `from_asset` 或 `force=true`，但默认使用自动 resume。

验收：前端/接口能清楚解释“本次从哪个 asset 继续”。

### Phase 4：幂等性、失效与清理策略

- `mark_chapter_graph_stale()` 同步 checkpoint stale。
- `GraphitiService.remove_exist_episode()` 改为清理所有同名 episode 或增加测试确认不会重复。
- 增加 output retention 策略：默认保留最近 N 个版本或最近 30 天；raw LLM response 可较大，需避免 app DB 无界膨胀。

验收：章节修改后不会复用旧 LLM payload；重复 Neo4j retry 不产生重复 episode。

### Phase 5：文档与回归

- 更新 `dagster_pipeline/README.md`：说明 DBIOManager、resume、selection、运行命令。
- 更新父计划 `docs/exec-plans/active/dagster-memory-extraction-pipeline.md` 的进度/决策。
- 必要时更新 `docs/ARCHITECTURE.md` 的 Dagster/Graphiti 边界。

## 当前阶段状态（2026-07-09 校准）

| Phase | 状态 | 说明 |
| --- | --- | --- |
| Phase 0 | 100% | 契约收敛、nifty 方案吸收、测试夹具与 planner 契约已完成。 |
| Phase 1 | 100% | app DB schema、Alembic 040、`GraphitiDBIOManager` 与 JSON serializer 已完成。 |
| Phase 2 | 100% | `run_pipeline()` 已改为 `materialize(all_assets, selection=...)`，支持单章 asset 级 resume。 |
| Phase 3 | 100% | 已新增 `/api/pipeline/checkpoints`、`/api/pipeline/runs` checkpoint 摘要字段，并在 PipelinePage 详情页展示 per-asset checkpoint summary。 |
| Phase 4 | 100% | 已完成 stale 失效、Neo4j 同名 episode 全量删除、以及 app DB output retention（按最近版本数保留）。 |
| Phase 5 | 70% | README、history、active plan 已更新；父计划/架构边界可继续补充，但不阻塞本轮交付。 |

### Phase 3 剩余任务

- 后端：新增或扩展 pipeline 状态查询接口，返回每章每 asset 的 checkpoint summary。
- 后端：`POST /api/pipeline/runs` 返回 `resume_from_asset`、`skipped_assets`、`last_failed_asset` 等摘要。
- 前端：Pipeline viewer 运行详情展示 loaded-from-cache / materialized / failed / stale / skipped。
- 测试：按测试方法论补 API 集成测试（TestClient + DB 副作用）与前端服务层/组件测试。

### Phase 4 剩余任务

- Neo4j 幂等：`GraphitiService.remove_exist_episode()` 删除所有同 group+name 的历史 episode，而不是只删第一条。
- Neo4j 成功确认：`graphiti_ingest_result` 成功后可选回查目标 episode 存在，再标 checkpoint completed。
- Retention：为 `PipelineAssetOutput` 制定并实现保留策略（例如每 scope 最近 N 个版本或 30 天）。
- 测试：覆盖删除后添加失败、重复 episode 清理、retention 删除旧版本但保留 checkpoint 当前 output。

## 主要风险

| 风险 | 影响 | 缓解 |
| --- | --- | --- |
| DBIOManager 误复用旧章节输出 | 写入过期知识图谱 | 每个 asset key 绑定 input fingerprint；章节修改标 stale。 |
| 未分区 asset 多章节互相覆盖 | A 章节读到 B 章节产物 | DB key 必含 `novel_id/chapter_number`；P0 禁止无 chapter_number 的 resume run。 |
| parse error 被当成可用产物 | 下游跳过但用户以为成功 | checkpoint 区分 `completed` 与 `failed/reusable=false`。 |
| Neo4j 写入半成功 | 重试重复/缺失 episode | 保持先删后写，补“删除全部同名 + 成功回查”测试。 |
| app DB 存储 raw LLM response 膨胀 | 数据库压力 | retention、压缩/Blob、只保留最新可用 + 最近失败诊断。 |
| `DerivedAssetJob` 与 checkpoint 状态冲突 | UI/重试语义混乱 | 明确：`DerivedAssetJob` 是工作流租约，checkpoint 是 Dagster asset 节点状态，`Chapter.graph_status` 是最终业务投影。 |

## 验证方式

### 自动化测试

- `uv run pytest tests/dagster_pipeline/ -q`
- `uv run pytest tests/graphiti/ -q`
- 新增建议：
  - `tests/dagster_pipeline/test_graphiti_db_io_manager.py`
  - `tests/graphiti/test_asset_resume_planner.py`
  - `tests/graphiti/test_graphiti_resume_integration.py`

关键用例：

1. `chapter_graph_payload` 抛异常：首次 run 保存 source/request outputs；二次 run 从 payload 开始，source resource 不被调用。
2. `graphiti_ingest_result` 抛异常：二次 run 从 ingest 开始，extractor 不被调用。
3. parse error：raw response 可查，但 checkpoint failed，二次 run 重新调用 extractor。
4. 章节正文变化：旧 checkpoint stale，二次 run 从 source 开始。
5. chapter 1 和 chapter 2 的 checkpoint/output 完全隔离。
6. 手动 `from_asset=chapter_graph_payload` 能覆盖自动 planner，但仍校验上游 output 存在。

### 手工检查

- 触发单章入图，模拟 LLM 失败后重试，确认运行详情显示从 `chapter_graph_payload` 继续。
- 触发单章入图，模拟 Neo4j 写入失败后重试，确认没有第二次 LLM 调用。
- 修改同一章正文后再触发，确认旧 checkpoint 不再被使用。

### 观测检查

- Dagster event log：每次 run 的 selected assets 符合 planner。
- App DB：`PipelineAssetCheckpoint` 状态与 `PipelineAssetOutput` 版本对应。
- Chapter：最终 `graph_status` 仍只在 workflow 终态更新为 `fresh/failed/stale`。

## 决策记录

- 2026-07-09：P0 以单章为断点续传单元；全小说运行应拆成多个单章 job，而不是一个多章节 list output run。
- 2026-07-09：采用 DBIOManager + checkpoint planner；DBIOManager 负责产物读写，planner 负责从失败 asset 继续。
- 2026-07-09：不把 `DerivedAssetJob` 改造成 per-Dagster-asset 表；保留其工作流级租约职责，新增 checkpoint 表表达 asset 节点状态。
- 2026-07-09：`graphiti_ingest_result` 失败后的重跑必须复用 `chapter_graph_payload`，避免重复 LLM 成本。
- 2026-07-09：parse error 保留诊断输出，但默认不视为可复用成功产物。
- 2026-07-09：吸收 nifty-cooking-goose 的小步 MVP 顺序，但修正为 app DB + Alembic、fingerprint/status checkpoint、JSON serializer、`materialize(all_assets, selection=...)`。
- 2026-07-09：首个实现切片落地；`DerivedAssetJob` 仍是工作流级租约，新增 `PipelineAssetCheckpoint` / `PipelineAssetOutput` 承担 asset 节点状态与输出。
- 2026-07-09：阶段状态校准：Phase 3 为 0%，Phase 4 约 30%；之前的“implementation-slice-complete”仅指 Phase 0/1/2 最小闭环，不代表整体完成。
- 2026-07-09：完成 Phase 3/4：新增 checkpoint summary API 与 UI 展示，完成 Neo4j 同名 episode 全量删除与 output retention。

## 进度记录

- [x] 读取仓库协作、架构、核心理念与 plan 规范。
- [x] 检索当前 Graphiti/Dagster asset、IOManager、DerivedAssetJob、Pipeline API 上下文。
- [x] 确认 DBIOManager 可替换 IOManager，但需要 selection + checkpoint 才能实现断点续传。
- [x] 输出本执行计划。
- [x] 吸收 nifty-cooking-goose 方案并完成交叉分析归档。
- [x] 进入 Phase 0/1 最小闭环实现。
- [x] 新增 app DB checkpoint/output 模型与 Alembic 迁移。
- [x] 新增 `CheckpointPlanner`、`GraphitiDBIOManager` 与 Graphiti JSON serializer。
- [x] 改造 `run_pipeline()` 使用 `materialize(all_assets, selection=...)` 实现单章 asset 级 resume。
- [x] 按测试方法论补充 planner 单测、Dagster 框架集成测试、迁移测试、parse-error 不复用测试和章节 stale 回归测试。
- [x] Phase 3 API/UI checkpoint summary 已完成。
- [x] Phase 4 Neo4j 幂等补强已完成。
- [x] Phase 4 checkpoint/output retention 已完成。

## 外部依据

- Dagster IOManager 文档：`handle_output` 用于保存输出，`load_input` 用于加载上游输出；可自定义 IOManager。
- Dagster `materialize` 契约：可传入完整 asset definitions，并用 `selection` 只 materialize 子集；未选中的上游通过 IOManager 加载。
- 当前本地环境 Dagster 版本：`1.13.12`。
