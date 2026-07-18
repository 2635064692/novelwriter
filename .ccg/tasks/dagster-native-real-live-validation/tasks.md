# Dagster native orchestration 真实 Live 验证 — Task List

- [x] 检查 `.env` 所需配置键（仅记录键，不输出值）
- [x] 验证真实 Neo4j / Graphiti LLM / summary LLM 连通性
- [x] 新增隔离 SQLite + 持久 Dagster instance + 真实 LLM/Neo4j 的 native job 用例
- [x] 验证 outbox → sensor request → named partition job → durable output → native state
- [x] 使用唯一 novel/group/episode 并在 finally 清理 Neo4j 测试数据
- [x] 运行 network live 套件与默认回归
- [x] 更新 runbook/history 并完成变更检查
