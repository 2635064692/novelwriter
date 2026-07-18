# M7 生产入口真实 Live — Task List

- [x] 盘点并删除 `run_pipeline` 定义、调用和过期文档
- [x] 确认 production sensor / named partitioned job / launcher 真实入口
- [x] 构建 outbox → sensor submit → named job → durable output → state 的真实 Live 测试
- [x] 使用真实 SQLite、Dagster instance、LLM/embedder/Neo4j，确保唯一图数据与 finally 清理
- [x] 改写或删除依赖兼容 helper 的旧测试
- [x] 执行 network Live、默认回归、definitions、Ruff 和 diff 检查
- [x] 更新 runbook/history 并完成交叉审查
