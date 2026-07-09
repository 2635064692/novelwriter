# dagster_pipeline — verification notes

`window-index` 的 Dagster PoC assets/jobs 已于 2026-07-09 从当前代码中移除。

当前 `dagster_pipeline/` 目录仅保留 Graphiti 相关工作流：

- `graphiti-ingest`
- `writer-context`

如果需要验证当前 Dagster 资产链路，请运行：

```bash
uv run pytest tests/dagster_pipeline/test_definitions.py tests/dagster_pipeline/test_graphiti_pipeline.py -q
```

历史上的 `window-index` PoC 验证报告仅作为变更留痕存在于：

- `docs/histories/2026-07/20260706-2230-dagster-poc-pipeline.md`
