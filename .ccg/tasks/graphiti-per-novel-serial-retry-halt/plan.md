# Graphiti per-novel 串行 / 跨 novel 真并行 / 重试熔断 / 续写门禁 — Plan

> Change ID: `graphiti-per-novel-serial-retry-halt`  
> 边界：`requirement-boundary.md`（已闭合）  
> 基线：HEAD 已 revert 全局串行；`caa5bf4` 并发=1 需上调以兑现真并行

---

## 1. 目标 / 范围 / 非目标

- **目标**
  1. 同 novel × 同 job 类型串行槽；跨 novel **真并行执行**。
  2. 全 job 统一：`RetryPolicy` 再试 3 次；硬失败 → **per-novel** 熔断；手动 retry 清闸并再入队。
  3. 最新章 **ingest** 硬失败：API+前端 **禁续写** + 标识需手动重试。
- **范围**
  - `dagster_pipeline/graphiti_run_gate.py`（重建，schema v2 multi-novel）
  - `graphiti_sensors.py`（分槽提交 + 公平 cursor + failure sensor）
  - `graphiti_jobs.py`（ingest+delete RetryPolicy）
  - `all_defs.py` / `definitions.py` 注册 failure sensor
  - `change_events.record_manual_retry` + `pipeline.trigger_run` 清 novel gate
  - `dagster.yaml` / `selfhost_entrypoint.sh`：`max_concurrent_runs` 可配置上调
  - 续写门禁：`novels.continue` / `continue/stream` + 聚合状态字段
  - 前端：Studio 续写入口禁用 + 文案/跳转 pipeline 重试（**布局以 §10 中选为准**）
  - UX 选型规划（§10）：3 布局 × forms；sketch=`assets/小说主页.png`；chat 生图（**确认后再跑**）
  - 单测 + runbook/README/history
- **非目标**
  - chapter 级熔断闸门；熔断大屏；第二套调度；outbox schema 迁移
  - 本规划回合：**不生图、不写产品代码**

---

## 2. 代码架构（新增/修改的代码层级）

| 层 | 路径 | 新/改 | 职责 |
|----|------|-------|------|
| Gate | `dagster_pipeline/graphiti_run_gate.py` | 新 | per-novel durable block/clear/read |
| Sensor | `graphiti_sensors.py` | 改 | 分槽 serial、公平 cursor、failure→block |
| Job | `graphiti_jobs.py` | 改 | ingest+delete `RetryPolicy(max_retries=3)` |
| Registry | `all_defs.py` / `definitions.py` | 改 | 注册 failure sensor |
| App outbox | `app/core/graphiti/change_events.py` | 改 | manual retry 清 novel gate |
| API pipeline | `app/api/pipeline.py` | 改 | 重试成功路径保证清闸 |
| API continue | `app/api/novels.py` | 改 | 最新章 ingest 熔断 409 |
| Gate query | 小模块或 novels helper | 新/改 | `assert_continue_allowed` / halt DTO |
| Instance | `dagster.yaml` / entrypoint | 改 | `max_concurrent_runs`≥2（默认 3） |
| Web studio | `NovelStudioPage` / continue 入口组件 | 改 | 禁用续写 + 标识 |
| Web api types | `types/api.ts` / `api.ts` | 改 | halt 字段与 409 处理 |
| Tests | `tests/dagster_pipeline/*` + continue 测 | 新/改 | 串行/并行/熔断/门禁 |
| Docs | runbook / README / history | 改 | 运维语义 |

```text
outbox → change_sensor ──► RunRequest×N (distinct free novels)
              │                    │
         per-novel gate      QueuedRunCoordinator max=N
              ▲                    ▼
         FAILURE sensor      ingest|delete + RetryPolicy×3
              ▲
     clear on manual retry / POST pipeline/runs
continue API ──read gate──► 409 if latest ingest halted
```

---

## 3. 逻辑活动图

```mermaid
flowchart TD
  A[Outbox fetch after cursor] --> B[Collapse latest per partition]
  B --> C{For each event in order}
  C --> D{novel blocked?}
  D -->|yes| E[Hold watermark - no submit]
  D -->|no| F{slot novel+job_kind free?}
  F -->|no| E
  F -->|yes| G[Emit RunRequest]
  G --> H[Mark slot taken this tick]
  E --> C
  H --> C
  C --> I[Advance cursor to last safe event]
  G --> J[Coordinator run max N]
  J --> K{step fail?}
  K -->|yes| L[Retry up to 3]
  L --> K
  K -->|ok| M[SUCCESS]
  K -->|exhausted| N[FAILURE sensor]
  N --> O[block novel]
  O --> P[Continue blocked if latest ingest]
  Q[Manual pipeline retry] --> R[clear novel gate + outbox]
  R --> A
```

---

## 4. 数据活动图

```mermaid
flowchart LR
  O[(graphiti_change_events)] --> SN[sensor]
  SN --> CUR[(sensor cursor)]
  SN --> RR[RunRequest tags novel_id job]
  RR --> RUN[Dagster run]
  RUN -->|FAILURE| G[(gate.json blocked_novels)]
  G --> SN
  G --> API[continue / dashboard]
  MR[record_manual_retry] --> G
  MR --> O
```

---

## 5. 接口协议

| 方法/路径 | 请求 | 响应 | 错误码/语义 | 兼容性 | 修改上下文 |
|-----------|------|------|-------------|--------|------------|
| `POST /api/novels/{id}/continue` | 既有 | 既有成功体 | **409** `GRAPHITI_LATEST_INGEST_HALTED` | 兼容扩展 | 最新章入图硬失败禁续写 |
| `POST /api/novels/{id}/continue/stream` | 既有 | NDJSON | 同上（流开始前） | 兼容扩展 | 同上 |
| `POST /api/pipeline/runs` | 既有 graphiti | 既有 queued | 既有 409 门禁 | 兼容 | 成功路径 **clear_novel_gate** |
| `GET` novel 详情或 dashboard | — | +`graphiti_halt?` | — | 兼容加字段 | 前端标识与禁用态 |

（无 §5b schema 变更。）

---

## 6. 逻辑细节矩阵（详版：为何改 / 怎么改）

> 读法：每条先看 **修改上下文（为何）**，再看 **方法级注释 + 怎么改（如何）**。  
> 现状对照：全局串行+单闸已在 `ef75129` 回退；当前 sensor **批量** emit、**无** RetryPolicy、**无** gate。

### 总览表

| # | 函数/方法 | 文件 | 新/改 | 一句话动机 |
|---|-----------|------|-------|------------|
| 6.1 | gate 全家桶 | `graphiti_run_gate.py` | **新** | 按 novel 持久熔断，替代「全站一把锁」 |
| 6.2 | `job_kind_for_operation` | `graphiti_sensors.py` | **新** | 把 outbox operation 映射到串行槽类型 |
| 6.3 | `_active_slots` | `graphiti_sensors.py` | **新** | 查「谁正在跑」时按 (novel, job) 而不是全局 |
| 6.4 | `evaluate_graphiti_changes` | `graphiti_sensors.py` | **大改** | 多 novel 可同时提交 + 公平 cursor + 读闸 |
| 6.5 | `graphiti_change_sensor` | `graphiti_sensors.py` | **改** | 生产入口接上 6.3/6.4，不再裸批量 |
| 6.6 | failure gate sensor(s) | `graphiti_sensors.py` | **新** | run 硬失败后写 novel 闸 |
| 6.7 | `RetryPolicy` on jobs | `graphiti_jobs.py` | **改** | 瞬时失败自动再试 3 次 |
| 6.8 | `record_manual_retry` | `change_events.py` | **改** | 人手恢复时必须先清该 novel 闸 |
| 6.9 | `assert_continue_allowed` | helper 或 `novels.py` | **新** | 最新章 ingest 熔断时禁止续写 |
| 6.10 | continue / continue/stream | `novels.py` | **改** | 入口调用 6.9 |
| 6.11 | `trigger_run` | `pipeline.py` | **改** | Pipeline 重跑成功路径清闸（双保险） |
| 6.12 | `max_concurrent_runs` | `dagster.yaml` 等 | **改** | 没有它，sensor 放再多也只串行执行 1 条 |

---

### 6.1 Gate 全家桶 — `block_novel` / `clear_novel_gate` / `get_novel_gate` / `is_novel_blocked`

| 列 | 内容 |
|----|------|
| **文件** | `dagster_pipeline/graphiti_run_gate.py`（**新建**；旧全局单文件闸已随 revert 删除） |
| **入参** | `novel_id: int`；`block_novel` 另需 `run_id`, 可选 `job_kind`, `chapter_number`, `partition_key`, `message`；均可选 `dagster_home` |
| **响应/副作用** | 在 `$DAGSTER_HOME/graphiti_ingest_queue_gate.json`（或同名约定文件）读写 JSON；无文件 = 全 novel 开放 |

**修改上下文（为何改）**  
- 需求：失败三次后 **只停失败那条工作流所属 novel 的后续自动推进**，其它 novel 继续（R5）。  
- 旧实现（已回退）是 **全局** `blocked: true` 一把锁 → 一本失败全站停，与「跨 novel 并行」矛盾。  
- 续写门禁、sensor Skip、手动恢复都要 **同一份** durable 状态，且 daemon 重启不能丢。

**方法级注释（职责·约束·不变量）**  
- 职责：维护 `blocked_novels: { str(novel_id): meta }`。  
- 不变量：`is_novel_blocked(n)` ⇔ `get_novel_gate(n)` 非空且 `blocked`。  
- `clear_novel_gate(n)` 只删该 key，不动其它 novel。  
- 文件损坏/JSON 坏 → 视为无闸（fail-open 或 fail-closed 需在实现时定一种并测；**推荐写不进坏状态时 fail-open + 打日志**，避免永久卡死）。

**怎么改（实现要点）**  
1. 新建模块，API：`block_novel` / `clear_novel_gate` / `get_novel_gate` / `is_novel_blocked` / `skip_reason_for_novel`。  
2. schema：`{"schema_version": 2, "blocked_novels": {...}}`。  
3. path 解析复用旧思路：`DAGSTER_HOME` → 否则测试用 `.dagster_home`。  
4. 单测：两 novel 分别 block/clear 互不影响。

---

### 6.2 `job_kind_for_operation`

| 列 | 内容 |
|----|------|
| **文件** | `dagster_pipeline/graphiti_sensors.py` |
| **入参** | `operation: str`（outbox：`upsert`/`delete`/`retry`/`invalidate` 等） |
| **响应** | `"delete"` \| `"ingest"` |

**修改上下文（为何改）**  
- 用户裁定：**串行按 job 分槽**（同 novel 可同时 1 入图 + 1 删章）。  
- 不映射 job_kind 就无法定义「槽」；若全当一种 job，会退化成同 novel 全局一槽，违背 1B。

**方法级注释**  
- `operation == "delete"` → `delete` 槽。  
- 其余（含 `retry`/`invalidate`/正文变更）→ `ingest` 槽。  
- 纯函数，无 IO。

**怎么改**  
- 小函数；`evaluate` 与 `_active_slots` 共用。  
- 若未来新 operation，默认归 `ingest`，避免静默无槽。

---

### 6.3 `_active_slots`（替代旧 `_has_active_graphiti_runs`）

| 列 | 内容 |
|----|------|
| **文件** | `graphiti_sensors.py` |
| **入参** | `instance`（Dagster instance） |
| **响应** | `set[tuple[int, str]]`，元素为 `(novel_id, job_kind)` |

**修改上下文（为何改）**  
- 旧逻辑（已回退）：**任意** Graphiti run active → 全队列 Skip → 全局串行。  
- 新需求：仅当 **同一 (novel, job_kind)** 已有 active 时，该槽不能再 submit；其它 novel / 另一 job 类型仍可。  
- 若不查 active，仅靠「每 tick 一个 request」仍会在上一 run 未结束时塞进第二个同槽 run。

**方法级注释**  
- 扫描 status ∈ {QUEUED, NOT_STARTED, STARTING, STARTED, CANCELING} 的 run。  
- 用 `job_name`（`graphiti_ingest_job` / `graphiti_delete_job`）或 tags `novwr/asset_kind=graphiti` + `novwr/novel_id` 判定。  
- `job_kind`：delete job → `delete`，否则 `ingest`。  
- 缺 `novel_id` tag 的 run：保守记入特殊策略（跳过或当作未知）；**实现时优先保证生产 RunRequest 必带 tag**。

**怎么改**  
1. 不要写 `return True if any graphiti`。  
2. 返回集合，供 `evaluate` 判断 `slot in active`。  
3. limit 扫描可保留 50 并加注释；后续可改为按 job filter 查询。

---

### 6.4 `evaluate_graphiti_changes`（核心，大改）

| 列 | 内容 |
|----|------|
| **文件** | `graphiti_sensors.py` |
| **入参** | `source`, `cursor`, `shadow`, `batch_size`；生产再加 `instance`（读 active）、`respect_failure_gate=True` |
| **响应** | `SensorResult(run_requests, partitions, cursor)` 或 `SkipReason` |

**修改上下文（为何改）**  
- **现状**：batch 内每个 partition 各发一个 RunRequest，cursor 一次推到 batch 末尾 →  
  - 同 novel 多章会 **并行入队**（破坏串行）；  
  - 无 gate 时失败本仍继续自动跑。  
- **目标**：  
  1. 被熔断的 novel：本 tick **不 emit**；  
  2. 槽被占：不 emit 同槽；  
  3. **不同** free novel 可同一 tick 多个 RunRequest（逻辑并行入队）；  
  4. cursor **不能**跳过「卡住」的最早 event（否则丢事件），也 **不能**永远卡在队头饿死后 novel → 需要公平水位算法。

**方法级注释（算法契约）**  
1. 可选：无任何可 emit 且全 blocked → SkipReason 说明。  
2. `fetch_after(cursor)` → 按 event 序；同 partition 保留 latest。  
3. 对每个候选（保持 outbox 序）：  
   - `is_novel_blocked` → 记入 stuck，不 emit；  
   - `slot in active or slot in emitted_this_tick` → stuck，不 emit；  
   - 否则 emit 一个 RunRequest，`emitted_this_tick.add(slot)`。  
4. cursor：不得推进到 **仍 stuck 的最小 event_id 之后**；已成功处理/可安全丢弃的 event 可推进。  
5. shadow 模式：仍可推进 cursor、不 emit（单测兼容）。

**怎么改**  
1. 保留 InMemory source 单测路径；生产 sensor 传入 `context.instance`。  
2. RunRequest tags 必须含 `novwr/novel_id`, `novwr/chapter_number`, `novwr/asset_kind`, 建议加 `novwr/job_kind`。  
3. 用单测锁死：  
   - 同 novel 两章 → 最多 1 个 request；  
   - 两 novel 各一章 → 2 个 request；  
   - novel A blocked → 只 B；  
   - cursor 不越过 A 的未处理 event。

**公平 cursor 伪码**  
```
records = fetch_after(cursor)
# ordered unique partitions by first-seen event order
active = _active_slots(instance)
emitted_slots = set()
run_requests = []
stuck_min = None  # smallest event_id we dared not pass

for ev in events_in_order:  # 或 per-partition latest 按 first-seen 序
  if is_novel_blocked(ev.novel_id):
    stuck_min = min_id(stuck_min, ev.event_id); continue
  slot = (ev.novel_id, job_kind_for_operation(ev.operation))
  if slot in active or slot in emitted_slots:
    stuck_min = min_id(stuck_min, ev.event_id); continue
  run_requests.append(build_request(ev))
  emitted_slots.add(slot)
  # 可记录该 partition 已消费的 max event_id

# cursor:
# - 若 stuck_min is None: 推到 records[-1].event_id
# - 若有 stuck: 只能推到 < stuck_min 的已完全处理前缀
#   （禁止 cursor >= stuck_min，否则该 event 永不再 fetch）
```

---

### 6.5 `graphiti_change_sensor`

| 列 | 内容 |
|----|------|
| **文件** | `graphiti_sensors.py` |
| **入参** | Dagster `context` + `GraphitiChangeEventSource` |
| **响应** | Skip / SensorResult |

**修改上下文（为何改）**  
- 现状：只调「批量 evaluate」，无 active、无 gate → 不满足串行/熔断。  
- 它是 **唯一自动提交入口**（M7），所有生产行为必须从这里接上 6.3/6.4。

**方法级注释**  
- `graphiti_enabled` 关 → Skip。  
- 调用 `evaluate_graphiti_changes(..., instance=context.instance, respect_failure_gate=True)`。  
- 不再使用「全局有 run 就整 sensor Skip」——改为 evaluate 内部按槽跳过。

**怎么改**  
- 改函数体传参；`minimum_interval_seconds` 可不变。  
- 确保 `all_defs`/`definitions` 仍只注册这一支 change sensor（failure 另册）。

---

### 6.6 `graphiti_ingest_failure_gate_sensor`（及 delete 同源或合并）

| 列 | 内容 |
|----|------|
| **文件** | `graphiti_sensors.py` + 注册到 definitions |
| **入参** | `RunStatusSensorContext`（`DagsterRunStatus.FAILURE`） |
| **副作用** | `block_novel(novel_id, run_id=..., job_kind=..., chapter=...)` |

**修改上下文（为何改）**  
- 用户：再试 3 次仍失败 → **停后续**，等人手。  
- RetryPolicy 耗尽后 run 变 FAILURE；必须有人写闸，否则 sensor 下 tick 继续 submit。  
- 用户：所有 job **同一套流程** → ingest 与 delete 硬失败都 `block_novel`，不是两套策略。

**方法级注释**  
- 仅监听 `graphiti_ingest_job` 与 `graphiti_delete_job` 的 FAILURE（可一个 sensor 多 job 或两个薄包装）。  
- 从 tags 解析 `novwr/novel_id` / chapter；写 gate。  
- 返回 SkipReason 仅作日志语义（run_status_sensor 惯例）。  
- **不**取消已在途的其它 novel run。

**怎么改**  
1. 新增 `@run_status_sensor(run_status=FAILURE, monitored_jobs=[...])`。  
2. `all_defs` / `definitions` 的 `sensors=[change, failure, ...]`。  
3. 单测：mock context.dagster_run.tags → 断言 gate 文件含该 novel。

---

### 6.7 `RetryPolicy` — `graphiti_ingest_job` / `graphiti_delete_job`

| 列 | 内容 |
|----|------|
| **文件** | `graphiti_jobs.py` |
| **入参** | `RetryPolicy(max_retries=3, delay=30)` 挂到 `define_asset_job(..., op_retry_policy=...)` |
| **副作用** | step 失败自动再跑，间隔 30s，最多再试 3 次 |

**修改上下文（为何改）**  
- 需求原文：「失败自动重试 3 次」= **再试 3**（共最多 4 次 attempt）。  
- 现状 job **无** RetryPolicy → 一次 LLM/网络抖就整 run 失败，过早熔断。  
- 用户要求全 job 同一套 → delete 也挂相同 policy。

**方法级注释**  
- `max_retries=3`：失败后再试 3 次（Dagster 语义）。  
- 耗尽后 run FAILURE → 交给 6.6，**不要**在 RetryPolicy 里写闸。

**怎么改**  
```python
_GRAPHITI_RETRY = RetryPolicy(max_retries=3, delay=30)
graphiti_ingest_job = define_asset_job(..., op_retry_policy=_GRAPHITI_RETRY)
graphiti_delete_job = define_asset_job(..., op_retry_policy=_GRAPHITI_RETRY)
```
- prepare/writer job **默认不改**（非 outbox 自动主路径）。

---

### 6.8 `record_manual_retry`

| 列 | 内容 |
|----|------|
| **文件** | `app/core/graphiti/change_events.py` |
| **入参** | 既有：`db`, `chapter`, 版本字段… |
| **副作用** | **先** `clear_novel_gate(chapter.novel_id)`，再 `retry_generation++` 写 outbox |

**修改上下文（为何改）**  
- 熔断后 sensor 永不 emit 该 novel；人手「重试」若只写 outbox **不清闸**，事件会被 6.4 永久 stuck。  
- 旧全局实现曾在此处 `clear_gate()`，revert 后已去掉，必须按 **novel** 清闸加回。

**方法级注释**  
- 顺序：清闸 → 算 generation → `record_graphiti_change_event(operation=retry)`。  
- 清闸失败（import/IO）：打日志，仍写 outbox（避免人完全无法操作）；最好可测。  
- 不在这里启 Dagster run，只入 outbox，等 sensor。

**怎么改**  
```python
try:
    from dagster_pipeline.graphiti_run_gate import clear_novel_gate
    clear_novel_gate(int(chapter.novel_id))
except Exception:
    log.warning(...)
# 然后既有 generation + record
```

---

### 6.9 `assert_continue_allowed`

| 列 | 内容 |
|----|------|
| **文件** | 新建小 helper（如 `app/core/graphiti/continue_gate.py`）或写在 `novels.py` 私有函数 |
| **入参** | `db`, `novel_id` |
| **响应** | 通过则 `None`；否则 `HTTPException 409` 结构化 detail |

**修改上下文（为何改）**  
- R12：最新章 **ingest** 工作流硬失败并熔断时，**禁止续写**，避免在错误图谱上下文上往下写。  
- delete 熔断 **不**禁续写（Q3）。  
- 仅靠前端藏按钮不够，必须 API 强制。

**方法级注释**  
- 读 `get_novel_gate(novel_id)`；无闸 → 允许。  
- 有闸时：查该 novel `max(chapter_number)`；  
  - 当且仅当 `gate.chapter_number == max` **且** `gate.job_kind == "ingest"`（或 gate 标明 latest_ingest）→ 拒绝。  
- detail 含 `reason_code=GRAPHITI_LATEST_INGEST_HALTED`, `requires_manual_retry=true`。

**怎么改**  
1. 实现断言函数。  
2. 单测：闸在旧章 / delete 闸 / 最新 ingest 闸 三种。

---

### 6.10 `continue_novel_endpoint` / `continue_novel_stream_endpoint`

| 列 | 内容 |
|----|------|
| **文件** | `app/api/novels.py` |
| **改点** | 在 `_prepare_continuation_context` 之前或之内调用 `assert_continue_allowed` |

**修改上下文（为何改）**  
- 续写唯一 HTTP 入口；不挂门禁则前端可被绕过。  
- stream 与非 stream 必须一致。

**方法级注释**  
- 门禁失败不占用 LLM 配额、不 acquire_llm_slot（放在配额/LLM 之前更佳）。

**怎么改**  
- 两 endpoint 开头（鉴权后）调用 6.9；其余逻辑不动。

---

### 6.11 `trigger_run`（`POST /api/pipeline/runs`）

| 列 | 内容 |
|----|------|
| **文件** | `app/api/pipeline.py` |
| **改点** | 在 `record_manual_retry` 前后确保 novel 闸被清（retry 内已清则此处可依赖 6.8；**仍建议显式 clear 或断言**） |

**修改上下文（为何改）**  
- Studio 将引导用户走 Pipeline 重跑；该路径是 **主手人恢复入口**。  
- 若只改 `record_manual_retry` 而未来有其它调用方忘记清闸，双保险可降低「清不掉闸」事故。  
- 现有 `evaluate_graphiti_rerun` 门禁保留。

**方法级注释**  
- 仅 `asset_kind=graphiti` 且 retry 允许时写 outbox。  
- 成功响应可增加 `gate_cleared: true`（可选，便于前端）。

**怎么改**  
- `record_manual_retry` 已 clear 时，本函数可只依赖它；在注释中写明「清闸责任在 change_events」。  
- 若希望 API 层可见：调用后 `get_novel_gate` 应为 None。

---

### 6.12 Coordinator `max_concurrent_runs`

| 列 | 内容 |
|----|------|
| **文件** | `dagster.yaml`, `scripts/selfhost_entrypoint.sh`（及 runbook） |
| **改点** | `1` → 默认 **`3`**（或 env 覆盖） |

**修改上下文（为何改）**  
- 用户要 **真跨 novel 并行执行**。  
- 现状 `max_concurrent_runs: 1`（caa5bf4 保 uvicorn）→ 即使 sensor 放出多个 RunRequest，也 **只能排队串行跑**，真并行度为 0。  
- R13：并行有上限，用 3 做默认天花板，文档说明可改回 1。

**方法级注释 / 运维约束**  
- 该值是 **全 instance** 并发，不单 Graphiti；调太高会挤占同容器 API。  
- 与 sensor「多 novel emit」配合：emit 数可 >3，多余 QUEUED 等槽。

**怎么改**  
```yaml
run_coordinator:
  class: QueuedRunCoordinator
  config:
    max_concurrent_runs: 3  # was 1; raise for cross-novel parallel Graphiti
```
- entrypoint 内嵌 yaml 同步改。  
- runbook 写：机器吃力时改回 1 = 放弃执行并行、保留逻辑串行槽语义。

---

### 6.x 前端实施挂钩（选型见 §10；中选布局后再改组件）

| 点 | 为何 | 怎么改 |
|----|------|--------|
| 读 `graphiti_halt` / 处理 409 | 用户要标识 + 禁续写 | 依 §10 中选布局：CTA disabled + 文案 + 链到 Pipeline `POST /pipeline/runs` |
| 不新做熔断大屏 | S8 | 仅 Studio 入口态 / banner / modal / chip，无独立运维页 |

---

## 7. 测试四维

1. **单测**：gate multi-novel；evaluate 同 novel 双章只放 1；两 novel 可放 2；blocked 不放；cursor 不饿死/不丢；continue 409 仅最新 ingest。
2. **Mock**：InMemory source + fake instance runs；TestClient continue/pipeline。
3. **远端真调**：可选容器内 FAILURE 写 gate、manual retry 恢复（需 durable DAGSTER_HOME）。
4. **服务启动后**：两 novel 同时有 outbox 时 coordinator 可并行至 max；熔断后 continue 禁用。

---

## 8. 风险与开放问题（≤5）

1. 公平 cursor 实现错误 → 丢事件或全堵（单测强约束）。
2. `max_concurrent_runs` 上调挤占 API（默认 3，可运维改回 1=放弃真并行执行）。
3. delete 熔断禁自动但不禁续写 — 产品需文案区分。
4. active run 扫描 limit=50 可能漏判极多 run（可按 job_name 过滤查询加强）。
5. Q4 显式「重试」按钮：默认复用 Pipeline 页既有重跑，Studio 链过去即可。

---

## 9. 执行模式（HARD STOP）

设计确认后选择：
1. **Agent Teams** — 后端/前端并行 Builder  
2. **Codex / 外部模型** — wrapper 并行写码，Claude 审查  
3. （可选）**Claude 顺序实施** — 若 Teams 不可用时的降级

**未确认设计前禁止写产品代码。**  
**UX 生图（§10 / tasks 0.2–0.4）须用户另确认变体后再跑 bridge；本阶段只落规划文档。**

---

## 10. UX 选型（原型规划 · 未生图 · 未实施）

> 工具：`ux-prototype-generator` · 生图默认 **chat**（`use_images_api: false`）  
> Sketch：`assets/小说主页.png`（仅 density/暗色 chrome；**禁止**抄 sketch 业务文案）  
> 输出目录（生图时）：`ux/graphiti-continue-halt/<ts>_<variant>.png`  
> 详稿副本：`ux/prototype-plan.md`（与本节同步意图）  
> 前端锚点：`NovelStudioPage` + `StudioNavigationRail` + Continuation setup/results  
> 后端：`GRAPHITI_LATEST_INGEST_HALTED` · `graphiti_halt` · `POST /pipeline/runs`

### 10.1 问题与范围

- **要解决**：最新章 **ingest** 硬失败并熔断时，用户仍可能点续写 → 须 **禁主 CTA + 可发现原因 + 引导手动重试入图**。  
- **不做**：熔断运维大屏；一张图拼三种页面架构 collage。  
- **对照态**：无闸可续写；delete 熔断 / 非最新章失败 **不** 禁续写。

### 10.2 设计 tokens（对齐 `web/src/index.css`）

| Token | 值（暗色默认） |
|-------|----------------|
| background | `hsl(230 15% 7%)` |
| foreground | 近白 `0 0% 98%` |
| accent | `hsl(217 91% 60%)` |
| danger | `hsl(0 84% 60%)` |
| warning | `hsl(38 92% 50%)` |
| glass | `--nw-glass-bg` / `--nw-glass-border` |
| radius | `~0.75rem` |

### 10.3 后端 → UI 映射

| 后端信号 | UI 必须 |
|----------|---------|
| `graphiti_halt` + 最新章 ingest | 续写主 CTA **disabled** |
| `requires_manual_retry` | 文案「需手动重试入图」 |
| `chapter_number` / `message` | 展示失败章与摘要 |
| Pipeline 重试 | 次要 CTA「去重试入图 / 打开 Pipeline」 |
| 409 `GRAPHITI_LATEST_INGEST_HALTED` | 与 UI 禁用态一致，防绕过 |
| 非最新 / delete 闸 | **不**禁续写（选型图内做对照 form） |

### 10.4 布局变体（3 选 1 · 各 1 张选型图）

#### V1 `studio-inline-banner`（改动最小）

- **架构**：现有 Studio shell（左 rail + 顶书名/阶段 + 主舞台）。熔断用 **主区顶栏横幅**；续写主按钮 **原位 disabled**。  
- **Forms（同布局 3–6）**：① 正常可续写 ② 最新章 ingest 熔断横幅+CTA 灰 ③ 横幅+「去 Pipeline 重试」 ④ 误点 409/toast ⑤ 非最新章对照（可续写）。  
- **实施挂钩**：优先改 Continuation 舞台顶 + 主 CTA；几乎不动 rail。

#### V2 `studio-gate-modal`（强阻断）

- **架构**：同 shell；进入续写或点主 CTA 时 **居中模态** 截断，背景 dimmed。  
- **Forms**：① 无模态可续写 ② 模态阻断（章号+需手动重试） ③ 主「去重试入图」/次「关闭」 ④ 重试已排队成功态 ⑤ delete 闸对照（无模态）。  
- **实施挂钩**：模态组件 + continue 入口拦截；与 API 409 双保险。

#### V3 `studio-rail-status-chip`（可发现、少打断）

- **架构**：同 shell；**rail/顶栏常驻 chip** + 主 CTA disabled；详情 **右侧轻抽屉**（halt + 重试）。  
- **Forms**：① chip 正常 ② chip 警告+CTA 灰 ③ 开抽屉全文 ④ 抽屉内提交重试 loading ⑤ 长 message 截断展开。  
- **实施挂钩**：rail/顶栏状态位 + drawer；舞台 CTA 绑定 halt。

### 10.5 生图与选型流程（仅规划，本回合不执行）

1. 用户确认变体列表（可改 forms / 砍变体）。  
2. **顺序** chat 生图：V1 → V2 → V3，均带 `--sketch assets/小说主页.png`。  
3. 用户选定 **一个** layout id。  
4. 写入 task 记录；**Phase3（3.1–3.3）** 按中选布局实现，不得另起熔断大屏。

### 10.6 验收（UX 层）

- [ ] 选型图各 1 布局 + 多 forms，非 collage  
- [ ] 中选布局能覆盖：禁续写、原因、手动重试入口、正常/对照态  
- [ ] 前端实现与 §5 409 / `graphiti_halt` 字段一致  
