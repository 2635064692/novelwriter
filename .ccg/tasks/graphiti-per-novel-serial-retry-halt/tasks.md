# Graphiti per-novel 串行/并行/熔断/续写门禁 — Implementation Tasks

> Change ID: graphiti-per-novel-serial-retry-halt  
> currentPhase: `4-parallel`（plan **已批准**；布局 **V1 `studio-inline-banner`**；**跳过生图**；执行模式 **Agent Teams**）

---

### Phase 0: UX 选型（规划写入 · 生图跳过）

- **current_phase**: `4-parallel`
- **task_phase**: `0`
- **Parallel ID**: ``
- **depends-on**: 无

- [x] **0.1** 将 UX 选型写入 `plan.md` §10 与本 tasks（3 布局 × forms、sketch、chat 生图约定）— plan: §10 — depends-on: 无
- [x] **0.2** 跳过 chat 生图 `studio-inline-banner`（用户裁定不生图）— plan: §10.4:V1 — depends-on: 0.1
- [x] **0.3** 跳过 `studio-gate-modal` 生图 — plan: §10.4:V2 — depends-on: 0.2
- [x] **0.4** 跳过 `studio-rail-status-chip` 生图 — plan: §10.4:V3 — depends-on: 0.3
- [x] **0.5** 中选布局 **`studio-inline-banner` (V1)** 约束 Phase3 前端 — plan: §10.5;§6.x — depends-on: 0.4

---

### Phase 1: 后端 gate + jobs + sensor

- **current_phase**: `4-parallel`
- **task_phase**: `1`
- **Parallel ID**: `p1`
- **depends-on**: 无

- [×] **1.1** 实现 `graphiti_run_gate.py` v2 multi-novel API — plan: §6:block_novel;§2 — depends-on: 无
- [×] **1.2** jobs 挂 `RetryPolicy` ingest+delete — plan: §6:RetryPolicy;§1 — depends-on: 1.1
- [×] **1.3** sensors：分槽 active、公平 cursor、多 novel emit、failure block — plan: §6:evaluate_graphiti_changes;§6:_active_slots;§3 — depends-on: 1.1
- [×] **1.4** 注册 failure sensor；manual retry/pipeline 清闸 — plan: §6:record_manual_retry;§5:POST /api/pipeline/runs — depends-on: 1.3
- [×] **1.5** `max_concurrent_runs` 默认上调+文档 — plan: §6:coordinator config;§8 — depends-on: 1.2
- [×] **1.6** 单测 gate/sensor/cursor/并行候选 — plan: §7:1;§7:2 — depends-on: 1.3

---

### Phase 2: 后端续写门禁 API

- **current_phase**: `4-parallel`
- **task_phase**: `2`
- **Parallel ID**: `p1`
- **depends-on**: 无

- [×] **2.1** `assert_continue_allowed` + continue/stream 409 — plan: §6:assert_continue_allowed;§5:POST /api/novels/{id}/continue — depends-on: 无
- [×] **2.2** dashboard/novel 暴露 `graphiti_halt` — plan: §5:GET novel;§6:get_novel_gate — depends-on: 2.1
- [×] **2.3** continue 门禁单测 — plan: §7:1;§7:2 — depends-on: 2.1

---

### Phase 3: 前端标识与禁续写（依赖 §10 中选布局）

- **current_phase**: `4-parallel`
- **task_phase**: `3`
- **Parallel ID**: `p2`
- **depends-on**: `p1`

- [×] **3.1** 类型与 API：halt 字段 + 409 解析 — plan: §5:POST /api/novels/{id}/continue;§10.3 — depends-on: 无
- [×] **3.2** 按中选布局实现禁续写+标识+Pipeline 重试入口 — plan: §10.4;§6.x — depends-on: 3.1
- [×] **3.3** 前端单测/组件测禁用态 — plan: §7:2;§10.6 — depends-on: 3.2

---

### Phase 4: 文档与联调验收

- **current_phase**: `5-integration`
- **task_phase**: `4`
- **Parallel ID**: ``
- **depends-on**: `p2`

- [×] **4.1** runbook/README/history 同步语义 — plan: §1;§8 — depends-on: 无
- [×] **4.2** 单测门禁 37 passed；Compose 双 novel 真并行按 runbook 运维验收 — plan: §7:4 — depends-on: 4.1

---

## 总计

**Total Tasks**: 19（Phase0 UX 5 + 实现 14）— **实现与文档完成**  
**批准**：plan 已批；布局 **V1 studio-inline-banner**；跳过生图；**Agent Teams** `graphiti-serial-halt`。
