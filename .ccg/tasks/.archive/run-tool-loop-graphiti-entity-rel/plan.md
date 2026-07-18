# run_tool_loop entity/relationship 读路径切换 Graphiti

> Change ID: `run-tool-loop-graphiti-entity-rel`  
> Strategy: `refactor-safely`  
> 需求：`requirements.md` · Codex 审查：`codex-review.md`（Verdict REJECT → 本版闭合）  
> 产品裁决 P1–P5：uuid · legacy 拒解析 · 失败不降级 · whole-book A · suggestion 非可执行

## 1. 目标 / 范围 / 非目标

- **目标**：Copilot 对 **entity / relationship** 的读与检索主源改为 Graphiti（与 Atlas 同真相）；**id 使用 Graphiti uuid 字符串**；`run_tool_loop` **状态机语义**（reverse 附录 B）不变。
- **范围**：
  - 新：`CopilotGraphReadGateway` + 投影 DTO（entity/rel）
  - 改：`research_tools.py`、`scope.py`、`tool_loop.py`（**仅 await 缝**）、`__init__.py`（预载/刷新/错误分类）、`suggestions.py`（P5）、必要 Graphiti service 读 API
  - 测：`tests/copilot/*` 形状/失败/legacy/Appendix B；前端 evidence id 类型若有硬 int 断言则跟改
  - 日志/trace：标记 `source=graphiti` vs RDB 路径
- **非目标**：整核重写 loop 产品语义；前端 StarGraph；RDB↔Neo4j 同步；删表；恢复 entity/rel 写；改 systems/outline/chapter 主逻辑

### 用户想法 → 落点

| 想法 | 落点 |
|------|------|
| 前端已 Graphiti，world 两类型不主用 | §1；禁 RDB 脏读 |
| run_tool_loop 相关替换 | research_tools/scope/gateway；loop 只改 IO await |
| reverse plan 契约 | 附录 B |
| 协议：结构兼容，**id→uuid** | §5 |
| drafts entity/rel 空 | §6 profile |
| 不同步；中长期只在 Graphiti 流 | 非目标 |
| window_index 名来自图谱 | §4/§6 |
| P1–P5 | §5 表 |

### 现码事实（Codex：history 不得当权威）

| 事实 | 证据 |
|------|------|
| Graph HTTP id 已是 **uuid 字符串** | `GraphEntityOut.id: str`；`_map_graph_node` 用 raw uuid |
| 2026-07-14 history 的 Wire1 伪 int **与 HEAD 不一致** | 实现以 HEAD schemas/API 为准 |
| tool schema `read.id` 现为 integer | `research_tools._TOOL_SCHEMAS` → **本变更改为 string** |
| `dispatch_tool` / `load_scope_snapshot` 现为 **sync**；`execute_copilot_run` 为 **async** | `tool_loop.py` / `__init__.py` |
| catalog 有实体；edges 需 **center_uuid** | `GraphitiService.list_graph_*` |
| 写门闩已关 | `apply.py` + `world_entity_rel_writes_enabled` |

## 2. 代码架构（新增/修改层级）

```text
execute_copilot_run [async]
  ├─ await load_scope_for_run (systems RDB + entity/rel via Gateway)
  ├─ await run_tool_loop          [状态机同；IO 可 await]
  │     └─ await dispatch / load_scope_snapshot
  │           ├─ find/read entity|rel → CopilotGraphReadGateway
  │           │     └─ GraphitiService (async, group novel_{id})
  │           ├─ find story/outline/system → 原路径
  │           └─ drafts entity|rel → 空
  ├─ compile_suggestions → entity|rel actionable=false (P5)
  └─ GraphitiError → 显式失败，不 one_shot_fallback (P3)
```

| 层 | 路径 | 变更 | 职责 |
|----|------|------|------|
| 编排 | `__init__.py` | 改 | 预载/终态 snapshot await；**分类 Graphiti 错误，禁止 one-shot 吞掉** |
| 内核 | `tool_loop.py` | 改 IO 缝 | `load_scope_snapshot`/`dispatch_tool`/`_execute_pending_tool_calls` 可 await；**batch/lease/budget/resume 语义不动** |
| 网关 | `app/core/copilot/graph_read.py`（新） | 新 | async 只读；有界；错误类型；无 RDB entity/rel |
| 投影 | 同模块或 `graph_projections.py` | 新 | `GraphEntityView` / `GraphRelationshipView`（uuid + 展示字段） |
| 工具 | `research_tools.py` | 改 | world_rows/read/drafts/window 名；schema id string |
| 范围 | `scope.py` | 改 | ScopeSnapshot 持 **View 列表**（非 ORM 伪装）；systems 仍 ORM |
| 建议 | `suggestions.py` | 改 | entity/rel → non-actionable（写门闩期） |
| 图谱 | `graphiti/service.py` | 改/增 | 缺则补：`get_node`/`get_edge` by uuid；search 结果规范化 |
| 测试 | `tests/copilot/*` | 改/增 | 见 §7 |

## 3. 逻辑活动图

```mermaid
flowchart TD
  A[await dispatch_tool] --> B{tool}
  B -->|find| C{scope}
  C -->|world_rows| D[Gateway: catalog/search 有界实体]
  C -->|world_rows + query| E[可选: 命中实体后一跳 edges]
  C -->|drafts| F[entity/rel packs 空; system draft 可 RDB]
  C -->|story/outline/...| G[原 RDB/正文路径]
  D --> H[EvidencePack source_refs.id=uuid]
  E --> H
  B -->|read| I{type}
  I -->|entity/rel| J{id 形态}
  J -->|uuid 字符串| K[Gateway get_node/get_edge]
  J -->|旧 int 或非法| L[legacy_ref_unsupported]
  I -->|system| M[RDB]
  B -->|open| N[展开 pack; refs 保持原样]
  K -.Graphiti 故障.-> O[tool/run 显式失败 不降级]
  D -.Graphiti 故障.-> O
```

## 4. 数据活动图

```mermaid
flowchart LR
  Neo[(Neo4j group novel_id)] --> GW[CopilotGraphReadGateway]
  GW --> V[GraphEntityView / GraphRelationshipView]
  V --> Pack[EvidencePack source_refs id=uuid]
  V --> Read[read results id=uuid]
  V --> Scope[ScopeSnapshot.entities/relationships as Views]
  Names[catalog names] --> WI[window_index 正文]
  WI --> Pack
  RDB[(RDB systems/chapters/outline)] --> Other[非 entity-rel 路径]
  Other --> Pack
```

**关键结构**：`GraphEntityView`、`GraphRelationshipView`、`EvidencePack`、`ScopeSnapshot`、`CopilotGraphError`（或等价）、`source_refs[{type,id:str}]`。

## 5. 接口协议

### 5.1 对外 HTTP

本任务 **不要求** 改 Atlas `/graph/*`（已 uuid）。若 Copilot HTTP 响应中 evidence 的 `source_refs.id` 从 int→string，属 **兼容性破坏点**：须改 schema/TS 解析（`web/src/services/copilotApi.ts` 等）并测。

### 5.2 Tool / Evidence（对内协议表）

| 面 | 字段 | 旧 | 新 | 备注 |
|----|------|----|----|------|
| `read` schema | `target_refs[].id` | integer | **string (uuid)** | enum type 不变 |
| `read` 结果 | `results[].id` entity/rel | int | **uuid** | system 仍 int |
| evidence | `source_refs[].id` entity/rel | int | **uuid** | P2 |
| `related_targets` | id | int | **uuid** | 与 entity 一致 |
| `load_scope_snapshot` | 名列表等字段名 | 保持 | 保持 | 内容来自 View |
| 旧 RDB int | 任意 tool/open 解析 | — | **错误** `legacy_ref_unsupported` | 不映射 |

### 5.3 产品裁决矩阵

| ID | 裁决 |
|----|------|
| P1/P2 | 全链路 uuid；legacy int → 明确错误 |
| P3 | Graphiti/Neo4j 不可用 → **显式失败**；**禁止** `one_shot_fallback` 吞掉 |
| P4 | whole-book：**有界实体 catalog**；关系 = **一跳或 find**，无全库边表 |
| P5 | entity/rel suggestion：`actionable=false` + reason（写门闩期） |

### 5.4 失败矩阵（确定性）

| 情况 | 行为 |
|------|------|
| 图空（服务正常） | find/read 返回 **空结果**（非错误）；scope entity/rel 空列表 |
| Graphiti 未初始化 / Neo4j 不可达 / 超时 | **错误**（tool JSON error 或 run failed）；**不** one-shot；**不** RDB entity/rel |
| 畸形 uuid / 旧 int | `legacy_ref_unsupported` 或 `invalid_ref` |
| scope=all 中 story 成功但 graph 失败 | **整体按 graph 失败处理**（避免半套真相）或：story packs 可保留但必须带 graph_error 标志——**默认采用前者（硬失败）** 与 P3 一致 |
| system 路径 RDB 失败 | 保持原 system 错误语义（与 graph 独立） |

## 6. 逻辑细节矩阵

| 函数/方法 | 入参 | 响应/副作用 | 方法级注释 | 文件 |
|-----------|------|-------------|------------|------|
| `GraphEntityView` / `GraphRelationshipView` | uuid, name, … | frozen/dataclass | **职责**：Copilot 侧图投影。**约束**：非 SQLAlchemy；无 RDB id。**不变量**：对外 id 恒为 uuid str。 | 新 |
| `CopilotGraphReadGateway.list_entities` | novel_id, limit | list[View] | **职责**：有界 catalog。`group_id=novel_{id}`。 | 新 |
| `Gateway.search` | novel_id, query, limit | entities(+可选 edges) | **职责**：find world_rows。失败抛 `CopilotGraphError`。 | 新 |
| `Gateway.get_entity` / `get_relationship` | novel_id, uuid | View\|None | **职责**：read by uuid。缺则补 service Cypher。 | 新 |
| `Gateway.list_edges_around` | novel_id, center_uuid, limit | list[View] | **职责**：P4 一跳。 | 新 |
| `_is_legacy_rdb_id` | raw id | bool | **职责**：int 或纯数字字符串视为 legacy（可配置）。 | research_tools |
| `_find_from_world_rows` | … | packs | **职责**：只走 Gateway。**禁止** `WorldEntity` query。 | research_tools |
| `_tool_read` | target_refs | JSON | entity/rel→Gateway；system→RDB；legacy→错误。 | research_tools |
| `_find_from_draft_auditors` | … | packs | entity/rel **恒空**；system draft 可保留。 | research_tools |
| `_find_from_window_index` | … | packs | 名表 = Gateway catalog names（无则空名表，不回 RDB 实体）。 | research_tools |
| `tool_load_scope_snapshot` | snapshot | JSON | 字段名保持；entity/rel 来自 Views。 | research_tools |
| `load_scope_snapshot`（async 变体） | … | ScopeSnapshot | systems RDB；entity/rel Gateway；draft entity/rel 空。 | scope.py |
| `dispatch_tool` | … | str | 可 async；工具名集合不变。 | research_tools |
| `_execute_pending_tool_calls` | … | snapshot | **await** dispatch；FIFO/persist 不变量不变。 | tool_loop.py |
| `run_tool_loop` | … | … | 状态机同；调用 awaitable deps。 | tool_loop.py |
| `execute_copilot_run` | … | … | 捕获 `CopilotGraphError`→失败终态；**不**落入 one_shot_fallback。 | __init__.py |
| `compile_suggestions` | … | cards | create/update entity\|rel → actionable=false。 | suggestions.py |

**伪码（world_rows）**

```text
try:
  hits = await gateway.search_or_catalog(novel_id, query, limit=CATALOG_LIMIT)
except CopilotGraphError:
  return structured_error  # or raise to run layer per §5.4
packs = [to_pack(v) for v in hits]  # source_refs.id = v.uuid
return packs  # never query WorldEntity/WorldRelationship
```

**Scope 剖面（P4）**

| Profile | entities | relationships | systems | drafts entity/rel |
|---------|----------|---------------|---------|-------------------|
| whole_book | catalog ≤N | 空或仅 find 后续 | RDB | 空 |
| focus(center_uuid) | center+一跳节点 | 一跳 edges | RDB | 空 |
| draft_cleanup | 空 | 空 | RDB drafts ok | 空 |

`context.entity_id`：若前端仍传 int，本阶段 **focus 图中心** 需 uuid——实现时优先读 `context` 扩展字段（如 `entity_uuid`）或 tab=relationships 的已有 graph 上下文；**禁止**用 RDB id 反查图。若无 uuid，focus 降级为 whole_book catalog（文档化）。

## 7. 测试四维

1. **单测**  
   - schema：`read.id` string  
   - find world_rows：mock Gateway；**断言无 WorldEntity SQL**  
   - read entity/rel uuid 成功；int → legacy 错误  
   - drafts entity/rel 空  
   - window 名来自 catalog mock  
   - suggestion entity/rel `actionable is False`  
   - Gateway 抛错 → run **非** one_shot_fallback（mock 编排）  
   - Appendix B：`test_resumed_loop_*` / budget / lease / follow-up seed（具名回归）  
   - **running event loop** 下 await dispatch（无 nested asyncio.run）
2. **Mock**：Gateway/Service 替身；不启 Neo4j 可绿  
3. **远端真调（Neo4j / Graphiti group 约定 · 用户 2026-07-15）**  
   - **读操作**：可直接使用生产 group **`novel_{id}`**（与 Atlas 只读主源一致，验同真相）  
   - **写操作**（若真调路径会落图/落库）：**必须**使用前缀隔离 group **`test_novel_{id}`**，禁止写污染生产 `novel_{id}`  
   - 本需求主路径为 **读**；写门闩仍关。若 e2e 仅为 read/find/read-tool，用 `novel_{id}`；任何会 `add_episode`/改边的夹具一律 `test_novel_{id}`  
4. **服务启动后**：find/read 与图谱页同 uuid；apply entity 仍 403；图谱停机时 run 失败可见  

## 8. 风险与开放问题

1. 前端/模型对 evidence id 类型变更（int→string）  
2. await 缝改动面（tool_loop 测试替身签名）  
3. Graphiti 缺 get_edge 时的 Cypher 增量  
4. focus 无 uuid 时的降级体验  
5. catalog 无 aliases → window 命中率  
6. scope=all 硬失败是否过严（§5.4 已定默认硬失败，可产品再松）

## 9. 执行模式（HARD STOP）

1. Claude 本会话  
2. Codex 协作实现 + 本会话收口测试  
3. Agent Teams（graph_read / research_tools / tests 分文件锁）

---

## 附录 A — reverse 不变量（红线）

1. 同批 tool 全回填后再 LLM  
2. Resume 不重建 system/user  
3. Seed 不带 pending/rounds/draft  
4. lease 失权抛错并保留 interrupted workspace  
5. 预算耗尽仍 `tool_choice=none` 产出答复  

## 附录 B — Codex 闭合对照

| Codex 缺口 | 本 plan |
|------------|---------|
| 伪 int / 不可逆映射 | 废除；改 uuid（P1/P2） |
| sync 桥不安全 | Gateway async + await 缝 |
| catalog 无全局边 | P4-A 一跳/find |
| 无 read-by-uuid 边 | Gateway.get_relationship + service 补齐 |
| 失败 error/empty 不定 | §5.4 矩阵 |
| resume 旧 int | legacy 错误 |
| Scope 消费面 | suggestions/prompting/__init__ 列入范围 |
| 测试过薄 | §7 清单 |
