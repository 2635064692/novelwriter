# nifty-cooking-goose 方案交叉分析归档

来源：`/root/.claude/plans/nifty-cooking-goose.md`
归档日期：2026-07-09

## 吸收项

- 保留单章粒度，不重构 5-asset Graphiti pipeline。
- 保留 `DerivedAssetJob` 作为工作流级队列/lease，不改 claim loop。
- `run_pipeline()` 通过 checkpoint 计算 resume selection。
- `mark_chapter_graph_stale()` 需要使该章 checkpoint 失效。
- 测试优先覆盖 DBIOManager round-trip、partial checkpoint resume、全部完成跳过、章节变更失效。

## 修正项

- `materialize()` 必须传入完整 assets，并通过 `selection=` 选择后缀链路；不能只把剩余 assets 当作 assets 参数传入。
- checkpoint key 不能只用 `(novel_id, chapter_number, asset_key)`，还需要 `asset_kind/input_fingerprint/schema_version`，避免章节内容、prompt、模型或输出 schema 变化后误复用。
- 生产默认不使用 pickle；Graphiti P0 使用 JSON serializer，pickle/msgpack 只作为未来受控后备。
- 正式存储走 app DB + Alembic，避免独立 SQLite 降低 API/UI 可观测性；独立 SQLite 仅可作为本地 PoC 思路参考。
- DBIOManager 只做 IO，跳过策略放在 `CheckpointPlanner`。

## 合并后的执行原则

以 `docs/exec-plans/active/2026-07-09-graphiti-asset-checkpoint-resume.md` 为权威计划，执行时按“小闭环先行”：serializer/planner/IOManager 单测 → `run_pipeline(selection=...)` 集成测试 → stale/adapter 状态测试。
