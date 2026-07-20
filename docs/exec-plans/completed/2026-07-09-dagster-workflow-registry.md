# Dagster workflow 注册补齐与 IOManager 统一计划

## 目标

基于 `graphiti-asset-checkpoint-resume-plan` 的后续收口，把当前项目**实际使用中的 Dagster 工作流**统一纳入同一套注册与展示体系，并收敛 IOManager 绑定逻辑，保证：

1. 后端能明确列出当前项目使用的 workflows。
2. ingest / writer-context / viewer definitions 不再各自手搓 IOManager 绑定。
3. 所有已注册 workflow 都能从 pipeline API 暴露，并在前端 viewer 中展示。

## 当前检索结论

当前仓库可识别出 3 类 Dagster workflow：

1. `window-index`：`raw_chapters -> window_index -> index_summary`
   - 位置：`dagster_pipeline/assets.py` / `dagster_pipeline/jobs.py`
   - 状态：PoC / 已注册到默认 `defs`
2. `graphiti-ingest`：`graphiti_source_chapters -> ... -> graphiti_ingest_status`
   - 位置：`dagster_pipeline/graphiti_assets.py` / `graphiti_jobs.py`
   - 状态：生产运行中；viewer 已部分展示
3. `writer-context`：`writer_context_asset`
   - 位置：`dagster_pipeline/graphiti_assets.py` + `app/core/context_assembly.py`
   - 状态：生产运行中；**尚未纳入统一 Definitions / jobs / 前端 workflow 展示**

## 范围

### 包含

- 为 writer-context workflow 增加显式 job 注册。
- 统一 InMemory / DB-backed IOManager 的装配入口，减少 Definitions / materialize 调用处分叉。
- 让 pipeline API 能返回注册的 workflows/job 列表。
- 前端 pipeline 页面新增 workflow 展示。
- 用 Dagster tags 补齐非 DerivedAssetJob run 的最小业务上下文（如 novel_id / workflow_key）。

### 不包含

- 不重写 Graphiti checkpoint / resume 核心逻辑。
- 不引入 Dagit / daemon / gRPC 服务。
- 不把 window-index PoC 改造成真实后台自动任务。

## 最小实现策略

1. 新增共享的 workflow / IOManager 绑定辅助函数，统一返回 `io_manager` resource。
2. `writer_context_asset` 注册为独立 workflow job，并并入 `all_defs.get_definitions()`。
3. `assemble_writer_context_via_dagster()` 改用共享绑定，并写入持久化 DagsterInstance + tags。
4. pipeline API 暴露 workflow 列表；run 列表对无 `DerivedAssetJob` 的 run 从 tags 回填最小上下文。
5. 前端新增 workflow 视图，展示 job 名称、描述、asset selection。

## 验收标准

- `get_definitions()` 能解析出 window-index / graphiti-ingest / writer-context 三类 workflow 相关 assets/jobs。
- `writer_context_job` 被注册，并能从 `/api/pipeline/jobs` 返回。
- writer-context 运行路径使用统一 IOManager 绑定函数，不再直接内联 `InMemoryIOManager(store={})`。
- `/pipeline` 页面能展示 workflow 列表。
- 相关 Python / 前端测试通过。
