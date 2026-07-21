# REQUIREMENT BOUNDARY — graphiti-per-novel-serial-retry-halt

> creative-explore Stage 4 · 2026-07-21（S4 已闭合）  
> 领域：**fullstack**（编排 + 最新章续写门禁）

## 1. Problem Statement

自动 Graphiti 入图在多本小说并存时，需要「同本按 job 类型串行 + 跨本真并行」；瞬时失败统一再试 3 次，硬失败后按 **同一套流程** 停该 novel 后续自动推进并等人手，不按 job 另立熔断规则。最新章 **ingest** 硬失败时禁止续写并标识需手动重试。

## 2. In-Scope Requirements

| # | Requirement | Priority | Source | Notes |
|---|-------------|----------|--------|-------|
| R1 | 同一 novel、**同一 job 类型** 任意时刻最多 1 条 active 自动 Graphiti 工作流 | P0 | User + S3 + Q1=B | **分槽**：ingest 与 delete **各一条串行槽**；同 novel 可同时存在 1 ingest + 1 delete |
| R2 | 不同 novel 真并行执行 | P0 | User | 与 R13 并存 |
| R3 | step 失败后再自动重试 3 次（最多 4 次 attempt） | P0 | User | **所有 job 同一套**（见 R4a） |
| R4 | 重试耗尽硬失败 → 停止该 novel 后续自动推进，等人手；成功不熔断 | P0 | User + S1/S2 | |
| R4a | **熔断/重试/手动恢复不区分单独 job**：ingest、delete 等 **同一套流程**（任一类硬失败均按相同规则熔断该 novel 自动队列） | P0 | User Q2 | 非「仅 ingest 熔断」 |
| R5 | 熔断粒度 = 失败所属 **novel**；不拖死其他 novel | P0 | S1 + S11 | |
| R6 | 手动重试为约定恢复入口；之后可再被自动链路拾取 | P0 | S5 + S7 | |
| R7 | 同 novel **同 job 类型** 后续事件不得越过未完成槽成为第二 active | P0 | S10 + Q1=B | |
| R8 | 熔断状态跨进程重启仍有效 | P0 | S9 | |
| R9 | 可区分又一次尝试（retry generation） | P1 | S12 | |
| R10 | 可观测：硬失败 / 停队列 / 需人手 | P1 | S15 | |
| R11 | outbox → sensor → Graphiti job 主路径 | P0 | S16 | |
| R12 | **前端**：仅当该 novel **最新章的 ingest** 硬失败时：**禁止续写** + **标识需手动重试** | P0 | S6/S8 + Q3=是 | 非最新章 / 非 ingest 失败：不因此禁续写（可仍有观测标识，非 P0） |
| R13 | 真并行下保持可接受 API/UI 可用性（并行度有保护边界） | P0 | S13 | |
| R14 | 重试等语义可文档化 | P2 | S14 | |
| R15 | 次数/并行上限未来可配置；本期常量可接受 | P2 | S18 | |

## 3. Out-of-Scope

| # | Exclusion | Reason |
|---|-----------|--------|
| X1 | 本期 chapter 级更细熔断闸门 | S19 R |
| X2 | 独立熔断运维大屏为必交付 | S8 |
| X3 | 第二套调度产品 | S16 |
| X4 | 为不同 job 设计 **不同的** 重试次数/熔断策略 | Q2：同一套流程 |

## 4. Deferred

| # | Item | Notes |
|---|------|-------|
| — | （S4 已闭合） | 实现期若出现 prepare/writer 等 job，默认归入「同一套熔断流程」；串行槽按 job 类型分槽（与 ingest/delete 一致原则） |

## 5. Open Questions

| # | Question | Blocking? | Status |
|---|----------|-----------|--------|
| Q1 | delete/ingest 串行槽 | — | **闭合：分槽（1B）** |
| Q2 | delete 是否熔断 | — | **闭合：所有 job 同一套流程，均熔断** |
| Q3 | 禁续写是否仅最新章 ingest | — | **闭合：是** |
| Q4 | 手动重试 UI 是否新增显式按钮 | No | 默认沿用现有 + R12 标识；规划可微调 |

## 6. Assumptions & Constraints

- 「停止后续」= 该失败工作流链路在所属 novel 上的后续自动推进；跨 novel 独立。
- 串行：**per (novel_id, job_kind)** 一槽；熔断：**per novel_id** 一把闸（任一 job 硬失败拉闸）。
- 真并行执行 + 资源保护必须同时满足。
- fullstack：编排 + 最新章续写门禁/标识。

## 7. Completeness Check

- [x] 核心场景
- [x] 失败流（统一流程）
- [x] 状态与跨 novel 独立
- [x] Job 分型：串行分槽 + 熔断统一
- [x] 前端：最新章 ingest 硬失败禁续写
- [x] 非功能与集成主路径
- [x] 演进：chapter 闸门本期不做

## TRIAGE（终稿）

- Accept：S1–S3,S5–S18（S6/S8 按前端细化）；S4 → Q1=B + Q2=统一流程
- Reject：S19
