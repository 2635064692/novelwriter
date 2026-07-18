# Requirement Boundary Document

> Change ID: `run-tool-loop-graphiti-entity-rel`  
> Source: creative-explore (2026-07-15) + user triage  
> Status: **confirmed for planning**

## 用户想法与产品意图（原文收敛）

1. **前端已切 Graphiti**：世界观展示的 entity、relationship 以 Graphiti 图谱检索为主源；**不再把 world（RDB）里这两类当作展示/agent 主用数据**。
2. **Copilot 必须对齐**：`run_tool_loop` 相关逻辑里对 entity/relationship 的读与检索，要换成 Graphiti 语义，避免 UI 与 Agent **双真相**。
3. **协议优先**：改造须 **保持与原协议一致**（tool / evidence / workspace / `source_refs`·`target_refs` 形状与 id 用法）；内部可映射 uuid，不得以换源为由破坏消费者契约。
4. **参照 reverse plan**：`.ccg/tasks/.archive/reverse-run-tool-loop-plan/plan.md` 作为 **行为/不变量契约**，不是整核重写授权。
5. **中长期方向**：WorldEntity/Rel **后续仅存在于 Graphiti 流程图/图谱语义**；本需求 **不做** RDB↔Graphiti 同步，也 **不删表**。
6. **drafts**：entity/relationship 相关 **默认返回空**（不再用 RDB draft 撑 agent 面）。
7. **故障/空图**：**禁止静默回落** RDB entity/rel 主源；空图→空结果；图谱不可用→明确错误或空，非脏读。
8. **window_index**：正文窗口索引可保留；**实体名键**不得再以 RDB WorldEntity 为主目录，应来自图谱侧名称。

## 1. Problem Statement

前端图谱只读主源已是 Graphiti，写门闩已关；Copilot research tools 仍经 `ScopeSnapshot` / `find(world_rows)` / `read(entity|relationship)` 读 RDB WorldEntity/Rel，造成双真相。需在 **不破坏原协议与 tool-loop 不变量** 下切换 agent 读源。

## 2. In-Scope (P0/P1)

| # | Requirement | P | Notes |
|---|-------------|---|-------|
| R1 | entity/relationship 读与检索切 Graphiti | P0 | find world_rows、read、scope 中 entity/rel 摘要 |
| R2 | 原协议一致 | P0 | tools/evidence/workspace/id 用法 |
| R3 | run_tool_loop 状态机不变量不变 | P0 | reverse plan 附录 B |
| R4 | systems/outline/story_text/chapter 等非 entity-rel 路径保持 | P0 | |
| R5 | entity/rel 写继续禁用 | P0 | API + apply 门闩 |
| R6 | 禁止静默回落 RDB entity/rel 主源 | P0 | |
| R7 | drafts 中 entity/rel 默认空 | P0 | systems draft 未关闭则保留 |
| R8 | evidence/open 协议不变 | P0 | |
| R9 | 工具失败不擅自改 loop 终态规则 | P1 | |
| R10 | workspace 可往返 resume | P0 | |
| R11 | scope 摘要字段名尽量保持 | P1 | 内容=图谱投影 |
| R12 | 本需求不同步 RDB↔Graphiti | P0 | |
| R13 | 检索有界 | P1 | 对齐 catalog/一跳 limit 文化 |
| R14 | 可观测：图谱路径 vs 仍 RDB 路径可区分 | P1 | |
| R15 | 与 Atlas graph 同真相源（不必经 HTTP） | P0 | |
| R16 | window_index 名表切图谱 | P0 | 索引本体可留 |
| R17 | runtime 不变量 + 对外 JSON 形状回归 | P0 | |
| R18 | 不删表、不实现写回 Graphiti | P0 | |

## 3. Out-of-Scope

| # | Exclusion |
|---|-----------|
| X1 | 重写 run_tool_loop 状态机 |
| X2 | 重做前端 StarGraph / Atlas HTTP |
| X3 | RDB↔Neo4j 同步管道 |
| X4 | 删除/迁移 WorldEntity/Rel 表 |
| X5 | 重新启用 entity/rel 写入 |
| X6 | 改造 systems/outline/chapter 主逻辑 |

## 4. 产品裁决（Codex Residual + 用户回复）

| # | 问题 | 裁决 | 状态 |
|---|------|------|------|
| P1 | tool/evidence 的 entity·rel id | **string（Graphiti uuid）**；不做伪 int | **已确认** |
| P2 | evidence `source_refs.id` / tool `target_refs.id` / 旧 RDB int 现场 | **一律 uuid**；新产出的 evidence/read 只写 uuid；**旧 RDB int 不可解析** → 明确错误（`legacy_ref_unsupported` 或等价），不瞎映射、不降级 | **已确认**（用户：source_refs id 需换为 uuid） |
| P3 | Graphiti 不可用 | **显式失败/不可用；不 one-shot 降级** | **已确认** |
| P4 | whole-book relationship 范围 | **A**：整书有界实体 catalog；关系靠 **一跳/find**，不建全库关系表假象 | **已确认** |
| P5 | 写门闩期间 suggestion | **A 非可执行**：entity/rel 类 suggestion `actionable=false` + 原因；不假装可 apply | **已确认** |

### 对原 R2「协议一致」的修订说明

- **字段名 / tool 名 / evidence 结构 / workspace 检查点形状**：仍尽量兼容。  
- **entity / relationship 的 id**：升级为 **Graphiti uuid 字符串**（含 `source_refs`、`target_refs`、read 结果、scope 摘要中的 id）。  
- **旧 int**：仅可能出现在迁移前 workspace；策略 = **拒绝解析 + 明确错误**，用户重开研究即可。

## 5. window_index 用户向说明（已确认理解）

- **是什么**：章节正文的本地窗口索引（名 → 正文片段），**不是** Graphiti。
- **在 find 中作用**：用候选实体名查正文证据 pack。
- **耦合点**：候选名曾来自 RDB `snapshot.entities`。
- **本需求**：索引可留；**名字键改图谱 catalog**，避免半切源。

## 6. 远端真调 Graphiti group 约定（用户 2026-07-15）

| 操作 | group_id | 说明 |
|------|----------|------|
| **读** | `novel_{id}` | 可直连生产图，与 Atlas 同真相 |
| **写** | `test_novel_{id}` | 必须带 `test_` 前缀，禁止写生产图 |
