# Backend Design — graphiti-per-novel-serial-retry-halt

> 综合：requirement-boundary + 现状代码 + Claude 前端消费视角  
> 外部 codex：本轮由 Lead 直接出设计（边界已闭合、检索充分）；若用户要求可再补 codex 复核

## 1. 接口契约

| 方法/路径 | 变更 | 请求 | 响应/错误 | 前端消费 |
|-----------|------|------|-----------|----------|
| `POST /api/novels/{id}/continue` | 改 | 不变 | 硬失败且为**最新章 ingest** 熔断时 **409** `reason_code=GRAPHITI_LATEST_INGEST_HALTED` | 禁续写 + 文案/入口 |
| `POST /api/novels/{id}/continue/stream` | 改 | 不变 | 同上，prepare 前拦截 | 同左 |
| `POST /api/pipeline/runs` | 改 | 既有 graphiti retry | 成功时 **clear novel gate** + outbox retry | Pipeline 重跑按钮仍可用 |
| `GET` novel/dashboard 聚合（择一挂载） | 改 | — | 增 `graphiti_halt?: {blocked, chapter_number?, job_kind?, message, requires_manual_retry}` | Studio 顶栏/续写按钮态 |
| Sensor 内部 | 改 | — | 非 HTTP | — |

**错误体约定**（与 pipeline rerun 一致风格）：
```json
{
  "allowed": false,
  "reason_code": "GRAPHITI_LATEST_INGEST_HALTED",
  "reason_message": "最新章入图失败且队列已熔断，请手动重试入图后再续写",
  "novel_id": 1,
  "chapter_number": 12,
  "requires_manual_retry": true
}
```

## 2. 数据模型

- **无 DB schema 迁移**。
- Durable gate 文件（`DAGSTER_HOME`）：
```json
{
  "schema_version": 2,
  "blocked_novels": {
    "12": {
      "blocked": true,
      "run_id": "...",
      "job_kind": "ingest|delete",
      "chapter_number": 3,
      "partition_key": "12:3",
      "message": "...",
      "blocked_at": 0.0
    }
  }
}
```
- 读 API：`is_novel_blocked(novel_id)` / `get_novel_gate(novel_id)` / `block_novel(...)` / `clear_novel_gate(novel_id)`。

## 3. 核心流程

### 3.1 Sensor tick（多 novel 公平）
1. 若 event 所属 novel **blocked** → 本 tick 不 submit 该 novel 任意 job；**不推进 cursor 越过该 novel 最早未完成 event**（公平：其它 novel 仍可 submit）。
2. 对可处理 event：折叠 partition latest；按 outbox 序扫描。
3. 槽：`(novel_id, job_kind)` — `job_kind=ingest|delete` 由 operation 映射（retry/invalidate→ingest）。
4. 若该槽已有 active run → 跳过该 event（卡住水位）。
5. 同一 tick 同一 `(novel, job_kind)` 最多 1 个 RunRequest；**不同 novel 可多个**。
6. Cursor = 最后一个「已安全越过」的 event_id：已 submit 的 partition 相关 event，以及可证明永不需再读的 superseded 同 partition 旧 event；**不得**越过 blocked/active 卡住的最早 event。

### 3.2 Retry + 熔断
- `graphiti_ingest_job` 与 `graphiti_delete_job` 均挂 `RetryPolicy(max_retries=3, delay=30)`（再试 3）。
- `run_status_sensor` on FAILURE（两 job）：`block_novel`（统一流程）。
- `record_manual_retry` / `POST /pipeline/runs`：`clear_novel_gate(novel_id)` 后写 outbox。

### 3.3 真并行执行
- `max_concurrent_runs`：由 **1** 调整为配置项默认 **3**（或 `GRAPHITI_MAX_CONCURRENT_RUNS`/`dagster` 配置），文档写明单容器风险；与 sensor 放出的多 novel 请求匹配。
- 保护：coordinator 上限 = 真并行天花板（R13）。

### 3.4 续写门禁
- `assert_continue_allowed(novel_id)`：gate 存在 **且** `chapter_number == max(chapter)` **且** 失败 `job_kind==ingest`（或 gate 标记 latest_ingest）→ 409。
- delete 熔断同 novel 停自动队列，但 **不** 禁续写（Q3）。

## 4. 风险
- Cursor 公平算法测不准会饿死或丢事件 → 单测矩阵必须覆盖。
- 提高 max_concurrent_runs 影响 uvicorn → 默认 3 可配置，runbook 写降回 1 的运维开关。
