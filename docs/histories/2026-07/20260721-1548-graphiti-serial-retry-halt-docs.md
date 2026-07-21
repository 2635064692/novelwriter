# Graphiti 串行 / step 重试 / 失败熔断 — 流程文档

## 用户诉求

将已实现的「串行工作流、失败自动重试 3 次、三次仍失败则停止后续并等待手动重试」补齐 CCG 相关流程文档（runbook / package README / history），不改业务代码。

## 代码基线（此前已合入）

- `7fed95a` feat(graphiti)：串行提交、step 重试 3 次、失败熔断停队列
- `caa5bf4` fix(dagster)：单容器限制 max_concurrent_runs=1
- `e4ce027` docs(compose)：DAGSTER_HOME 必须落在 data 卷

## 文档改动

- `docs/runbooks/dagster-native-orchestration.md`
  - 运行链路图增加 serial / RetryPolicy / failure gate
  - 专节「串行执行、step 重试与失败熔断」：语义表、观测、边界
  - 故障表增加 serial slot、halt gate、cursor 丢失类现象
  - 积压恢复：gate 打开时必须手动 retry 清闸
- `dagster_pipeline/README.md`
  - Concept 表增加 Serial submit / Step retry / Hard-fail halt / Resume / Instance concurrency
  - 指向 runbook；补充 gate 相关 pytest 路径

## 设计说明

文档与代码对齐三层：

1. **Sensor 串行入队**（一 tick 一章 + active run 不塞）
2. **Coordinator 串行执行**（全局 max_concurrent_runs=1）
3. **Step 重试 + run 失败熔断**（RetryPolicy + durable gate + 手动 retry 清 gate）

## 关键文件

- `docs/runbooks/dagster-native-orchestration.md`
- `dagster_pipeline/README.md`
- `.ccg/tasks/graphiti-serial-retry-halt-docs/*`

## 验证

- 文档交叉引用路径存在；语义与 `graphiti_sensors.py` / `graphiti_run_gate.py` / `graphiti_jobs.py` 一致
- 既有单测（代码提交时）已覆盖 serial cursor 与 gate block