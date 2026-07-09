# 移除 unified Dagster registry 中的 window-index，并让 writer-context 非持久化

## 目标

1. 将 `window-index` 从当前活跃 Dagster workflow 注册面（`all_defs` / pipeline viewer）移除。
2. 保留其代码与默认 PoC `defs`，但不再视为当前项目“在用”的 workflow。
3. `writer-context` 改为非持久化执行：不写入 persistent `DagsterInstance` run/event storage。
4. 给出 writer-context 多次执行是否会造成内存泄漏的明确结论。

## 最小改动策略

- 只改 `dagster_pipeline/all_defs.py`，不删除 `window-index` 的源码与 PoC 默认 `defs`。
- `assemble_writer_context_via_dagster()` 不再传入 `get_dagster_instance()`，改回 Dagster 默认 ephemeral instance。
- 补 Definitions / writer-context 调用契约测试。
- 同步 README / history。

## 验收

- `/api/pipeline/assets` / `/api/pipeline/jobs` 不再包含 `window-index` 资产与 jobs。
- `writer_context_job` 仍存在于 workflow registry。
- `writer-context` 调用不再持久化 run/event 到 `.dagster_home`。
- 重复执行不会导致 `InMemoryIOManager.store` 无界增长；resource lifecycle 仍可正常 teardown。
