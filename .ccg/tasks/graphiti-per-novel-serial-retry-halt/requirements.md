# Requirements — graphiti-per-novel-serial-retry-halt

## 用户原话

当前工作流：需串行；失败自动重试 3 次；三次仍失败则停止后续工作流，等待用户手动重试。

**关键修正（相对已回退 7fed95a）**：
- **同 novel 串行**
- **非同 novel 可并行**

## 结构化需求

### 目标
1. 同一 `novel_id` 下 Graphiti 自动入图/删章相关 run：**任意时刻最多 1 条 active**（queued/starting/started…）。
2. 不同 `novel_id` 之间：**允许同时存在多个 active run**（逻辑并行）。
3. ingest（至少）step 失败：Dagster `RetryPolicy` **再试最多 3 次**（需文档写清「再试 3」vs「共 3 次」语义）。
4. 重试耗尽 → **RUN_FAILURE** → 对该 novel（或该队列维度）写 durable **熔断 gate**，停止该 novel **后续自动提交**，直至 **手动 retry** 清闸并重新入 outbox。

### 约束
- 触发主路径仍是 outbox + `graphiti_change_sensor`（M7 架构不改）。
- 与单容器 `QueuedRunCoordinator.max_concurrent_runs: 1`（`caa5bf4`，保护 uvicorn）存在 **执行层冲突**，必须在规划中二选一或分层解决。
- Gate 状态应落 durable 路径（`DAGSTER_HOME`），跨 daemon 重启保留。
- 手动恢复路径：现有 `record_manual_retry`（`retry_generation++`）+ 清 gate。

### 范围（初定）
- 改：`graphiti_sensors.py`、`graphiti_jobs.py`、新建/重做 per-novel gate 模块、`record_manual_retry`、`all_defs`/`definitions`、测试与 runbook。
- 可能改：`dagster.yaml` / `selfhost_entrypoint.sh` 并发配置（若真要跨 novel 并行执行）。

### 非目标（待确认）
- 前端 UI 改版。
- outbox schema 大改。
- delete job 是否写同一 gate、是否纳入 per-novel 串行槽位。
- 多容器/拆分 compose 下的资源隔离方案（除非选择提高 max_concurrent_runs）。

## 验收标准（草案）
1. 同 novel 两章 outbox 先后到达：在前一 run 结束前，后一章 **不会** 被提交为第二个 active run。
2. 不同 novel 各有一章待处理：逻辑上可同时有两个 RunRequest 被 sensor 放出（若 coordinator 允许，则真并行执行）。
3. ingest step 失败触发自动重试；耗尽后 run FAILURE，该 novel 后续自动提交 Skip；他 novel 不受影响（若 gate 按 novel）。
4. `record_manual_retry` 后该 novel 恢复自动提交。

## 完整性评分

| 维度 | 分 | 说明 |
|------|----|------|
| 目标明确性 | 3/3 | per-novel 串行 + 重试 + 熔断已明确 |
| 预期结果 | 2/3 | Retry 次数语义、delete 是否纳入待钉死 |
| 边界范围 | 1.5/2 | 与 max_concurrent_runs=1 的关系未决 |
| 约束条件 | 1/2 | 单容器资源 vs 真并行冲突未决 |
| **合计** | **7.5/10** | ≥7 可进入构思，但 **开放问题必须先对齐** |

## 开放问题（进入 Phase 2 前建议用户回答）
1. **执行并发**：是否接受把 `max_concurrent_runs` 从 1 提高到 N（如 novel 并行度上限），并接受单容器 API 延迟风险？或仅 **逻辑并行入队**、执行仍全局串行？
2. **熔断粒度**：gate 是否 **仅 block 失败的 novel_id**（推荐）？手动 retry 是否只清该 novel？
3. **delete job**：失败是否写 gate？是否占用该 novel 的串行槽？
4. **RetryPolicy**：`max_retries=3` = 失败后再试 3 次（共 4 次 attempt）是否 OK？
5. **cursor 策略**：per-novel 串行时，全局 outbox cursor 如何避免跳过被堵 novel 的后续事件、又不饿死其他 novel？（多 cursor / 水位 / 跳过阻塞 novel 的后续事件但推进可提交 novel）

## creative-explore 确认（2026-07-21）

1. 「停止后续工作流」= **仅停止失败那条工作流所代表的后续自动推进**（失败三次的那个工作流链路；结合 per-novel 语义 → 不拖死其他 novel）。
2. 「可并行」= 不同 novel **真并行执行**（不仅逻辑入队）。
3. 重试「3 次」= **失败后再试 3 次**（首轮 + 3 次 = 最多 4 次 attempt）。
