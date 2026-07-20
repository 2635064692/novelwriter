# 移除 dagster_pipeline 中的 window_index 相关 assets/jobs

## 目标

将 `dagster_pipeline/` 中遗留的 `window_index` Dagster PoC 资产定义彻底移除，避免当前项目里继续保留无活跃使用的 Dagster asset/job/schedule 代码。

## 范围

- 删除 `dagster_pipeline/assets.py` 中的 `raw_chapters / window_index / index_summary`
- 删除 `dagster_pipeline/jobs.py` 中的 `full_index_job / index_only_job / nightly_index_schedule`
- 让 `dagster_pipeline/definitions.py` 默认暴露 active Graphiti workflows，而不再依赖 window-index defs
- 删除对应的 PoC 测试与文档引用
- 保留应用层真实 `window_index` 业务能力（`app/core/indexing/*`）不动

## 验收

- `dagster_pipeline` 包内不再有 window-index Dagster asset/job 定义
- `tests/dagster_pipeline/` 不再引用这些定义
- `README.md` / `VERIFICATION.md` 不再把 window-index 作为当前 Dagster 资产工作流描述
- Graphiti ingest / writer-context 相关测试仍通过
