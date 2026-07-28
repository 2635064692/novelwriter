# Plan: add-triplet-ingest

> Change ID: `add-triplet-ingest`  
> Phase: `3-planning`  
> Status: `proposed`  
> Target branch: `develop-dagster-native`

## 1. 目标 / 范围 / 非目标

### 目标

1. 将章节预抽 `entity` / `relation` JSON 从 `graphiti.add_episode(source=json)` 切换为并发 `graphiti.add_triplet`，跳过 Graphiti 原文实体与关系抽取。
2. 保留轻量 `EpisodicNode` provenance shell，并维护 `MENTIONS`、`EpisodicNode.entity_edges`、`EntityEdge.episodes`，维持章节 R7 删除、Catalog 排序和时间窗查询契约。
3. 写入前完成确定性 payload 校验、Neo4j 属性清洗及 `group_id + name` 精确节点对齐；同名歧义时不绑定 UUID，交由 Graphiti 内部 resolve。
4. relation 级写入使用 `semaphore_gather(..., max_coroutines=graphiti.max_coroutines)`，与 Graphiti 并发语义一致。
5. 定义可重试的部分失败行为和共享边安全删除规则。
6. 保持 Dagster ingest 摘要、Atlas/Copilot 读接口及 Plot 图路径兼容。

### 成功标准

- 预抽章节主路径不再调用 `GraphitiService.add_episode` 或 `graphiti.add_episode`。
- sample payload 可写入带章节 provenance 的 triplet。
- N 条 relation 的 `add_triplet` active peak 不超过 Graphiti 并发配置。
- 章节重跑不残留上一版本独占边；共享边在删除单章后仍存在。
- `list_graph_catalog` 仍可通过 `Episodic-[:MENTIONS]->Entity` 计算 `episode_sort_key`。

### 非目标

- 不修改 `LiveGraphitiExtractor` prompt、响应 schema 或 LLM provider。
- 不修改 `add_episode_with_plot`、`PLOT_ENTITY_MODELS`、`PLOT_EDGE_TYPES`。
- 不修改 Atlas、Copilot、World Graph HTTP API 或前端类型。
- 不引入依赖或升级 `graphiti-core>=0.29.2,<0.30`。
- 不复制 Graphiti 私有 bulk、node resolve 或 edge resolve 流程。
- 不承诺 `add_triplet` 完全无 LLM。
- 不为孤立 entity 新增独立写入 API。
- 不使用 `settings.max_concurrent_llm_calls` 限制 Dagster Graphiti 写入。


### 架构决策（锁定）

### 3.1 决策

采用**独立模块**结构，**不扩大**现有 `GraphitiService`（`service.py` 已 ~1200 行，读/写/catalog/writer-context 混杂）：

- `app/core/graphiti/triplet_ingest.py`：无 IO — payload 校验、领域规格、`EntityNode`/`EntityEdge` 构造。
- `app/core/graphiti/triplet_write.py`：**新** IO 编排 — exact lookup、episode shell、`semaphore_gather(add_triplet)`、provenance attach、共享边安全删除（对标 `episode_custom.py`：接收 `Graphiti`/driver，不塞进 `GraphitiService`）。
- `dagster_pipeline/graphiti_resources.py` / `graphiti_assets.py`：同步资源适配；`ingest_graph_payload` 直接调 `triplet_write`，**不**经 `GraphitiService.add_episode` / 不在 Service 上新增厚方法。
- `app/core/graphiti/service.py`：**默认零改动**（或仅极薄 re-export，非首选）。既有 `add_episode` / catalog / writer-context 保持原状。

### 3.2 Rationale

- 将映射与 IO 编排**全部**移出 `GraphitiService`，避免 service 继续膨胀；纯单测映射 + 可测 IO 模块。
- provenance shell 保留现有读路径语义，同时避免 `add_episode` 二次抽取。
- exact lookup 只处理确定性身份；模糊判断继续交给 Graphiti。
- 使用 Graphiti 官方 `semaphore_gather`，避免第二套并发配置。
- safe delete 按剩余 episode 引用判断边生命周期，避免共享事实误删。

### 3.3 Rejected Alternatives

- **纯 `add_triplet`**：破坏 R7 删除、Catalog 排序和章节时间窗。
- **fulltext/hybrid pre-lookup**：相关性结果不能作为实体身份主键。
- **与应用 LLM semaphore 取最小值**：FastAPI 与 Dagster 可能处于不同进程，无法形成共享 gate。
- **自定义 Graphiti bulk pipeline**：与 0.29.x 私有实现耦合过深。

### 3.4 Assumptions

- `group_id` 使用现有 `novel_{id}` 格式，per-novel ingest 由 Dagster 串行化。
- Neo4j 中 `EntityEdge.episodes` 和 `EpisodicNode.entity_edges` 均为字符串列表。
- `AddTripletResults.edges[0]` 是 primary resolved edge；其余为 invalidated edges。
- provenance 必须基于返回结果的端点和 edge UUID，而非输入 UUID。
- 当前 extractor 已要求只输出被 relation 引用的 entity，实现仍显式过滤孤立项。

### 3.5 Potential Side Effects

- 每条 relation 增加一次 provenance Neo4j transaction。
- 同名歧义仍可能触发 Graphiti semantic/LLM resolve。
- 多 relation 共用实体时需要预生成唯一节点 embedding，避免重复调用。
- 整章不是单一事务；失败时可能留下带 shell 的 partial 状态。

## 2. 代码架构（仅本次 touch 层级）

### 2.1 New: `app/core/graphiti/triplet_ingest.py`

职责：输入领域建模、完整前置校验和 Graphiti object mapping；禁止数据库、Dagster、配置读取。

建议类型：

- `TripletPayloadError(ValueError)`
- `ExtractedEntitySpec`
  - `local_id`
  - `entity_type`
  - `name`
  - `summary`
  - `attributes`
- `ExtractedRelationSpec`
  - `index`
  - `relation_type`
  - `source_id`
  - `target_id`
  - `fact`
  - `attributes`
- `TripletIngestPlan`
  - `entities_by_id`
  - `relations`
  - `referenced_entity_ids`
- `TripletInput`
  - `relation_index`
  - `source_node`
  - `edge`
  - `target_node`

公开函数：

- `parse_triplet_payload(payload) -> TripletIngestPlan`
- `build_entity_nodes(plan, group_id, uuid_by_local_id, created_at) -> dict[int, EntityNode]`
- `build_triplet_inputs(plan, nodes_by_id, group_id, episode_uuid, reference_time) -> list[TripletInput]`

映射规则：

- entity id 必须为非 `bool` 整数；重复相同定义折叠，冲突定义失败。
- entity type 必须属于 `ENTITY_MODELS`；relation type 必须属于 `EDGE_TYPES`。
- `content.name.strip()` 必须非空。
- entity attributes 为 `sanitize_neo4j_props(content without name)`。
- summary 仅取非空 `content.description`，缺失时使用空字符串。
- fact 优先级：`content.fact`、`content.description`、`"{source} {type} {target}"`。
- relation 端点必须存在；仅构造被 relation 引用的 entity。
- 不实例化 ontology Pydantic model，避免必填字段拒绝 extractor 允许的稀疏属性。

### 2.2 New: `app/core/graphiti/triplet_write.py`

职责：章节预抽图的**全部 IO 编排**（lookup / shell / concurrent `add_triplet` / provenance / safe delete）。
依赖注入：`Graphiti` 实例 + driver session（由 `LiveGraphitiEpisodeWriter` 的已初始化 `GraphitiService.graphiti` 传入，或接受 service 仅作 client 持有者而不把方法写进 service 类）。

公开 API（建议）：

- `add_extracted_triplets(graphiti, *, name, group, payload, source_description=...) -> TripletIngestResult`
- `remove_exist_triplet_episode(graphiti, group, name) -> datetime`
- `lookup_existing_entity_uuids(graphiti, group_id, entity_specs) -> dict[int, str]`（也可模块内私有）

内部：

- `_create_triplet_episode_shell`
- `_prewarm_entity_embeddings`
- `_write_and_attach_triplet`
- `_attach_triplet_provenance`
- `_remove_triplet_episode`

**禁止**把上述逻辑再写回 `GraphitiService` 方法体。


### 2.3 Changed: `dagster_pipeline/graphiti_resources.py`

- `GraphitiEpisodeWriter` 新增 `ingest_graph_payload(name, group, payload, source_description=None) -> str`。
- `LiveGraphitiEpisodeWriter` 复用现有私有 event loop 调用 `triplet_write.add_extracted_triplets`。
- `InMemoryGraphitiEpisodeWriter` 记录结构化 payload。
- 章节 `delete_episode` 委托 `remove_exist_triplet_episode`。
- 首轮不重命名 resource class 或 `graphiti_episode_writer` key，避免 Definitions 和 job 配置扩散。

### 2.4 Changed: `dagster_pipeline/graphiti_assets.py`

- `_extraction_to_episode_content` 重命名为 `_extraction_to_graph_payload`。
- 继续使用 `normalize_extraction_graph_payload`。
- `graphiti_ingest_result` 改调用 `ingest_graph_payload`。
- 保持 `ingested_count`、`skipped_count`、`groups`、`episode_names`、`chapter_numbers` 输出契约。
- parse failure 仍进入 `skipped`；映射或写入异常继续令 Dagster step 失败。

### 2.5 Tests and Docs

- 新增 `tests/graphiti/test_triplet_ingest.py`。
- 修改 `tests/graphiti/test_graphiti_service.py`。
- 修改 `tests/graphiti/test_graphiti_resources_live.py`。
- 修改 `tests/dagster_pipeline/test_graphiti_pipeline.py`。
- 更新 `dagster_pipeline/README.md`。
- 更新 `docs/ARCHITECTURE.md`。
- 完成后新增 `docs/histories/2026-07/<timestamp>-add-triplet-ingest.md`。

## 3–4. 活动图

## 3. 逻辑活动图

```mermaid
flowchart TD
    A[GraphitiExtractionResult] --> B[normalize_extraction_graph_payload]
    B --> C[parse_triplet_payload]
    C -->|invalid| X[TripletPayloadError before write]
    C --> D[remove_exist_triplet_episode]
    D --> E{relations empty?}
    E -->|yes| Z[Return zero-triplet success]
    E -->|no| F[Create provenance EpisodicNode]
    F --> G[Batch exact name lookup]
    G --> H[Type-aware candidate selection]
    H -->|unique| I[Bind existing UUID]
    H -->|miss or ambiguous| J[Keep generated UUID]
    I --> K[Build canonical EntityNode cache]
    J --> K
    K --> L[Prewarm unique node embeddings]
    L --> M[Build independent TripletInput copies]
    M --> N[Bounded semaphore_gather]
    N --> O[graphiti.add_triplet]
    O --> P[Read resolved nodes and primary edge]
    P --> Q[Attach episodes/entity_edges/MENTIONS]
    Q --> R{Any task failed?}
    R -->|no| S[Return TripletIngestResult]
    R -->|yes| T[Raise aggregate GraphitiServiceError]
    T --> U[Retry removes partial shell first]
```

## 4. 数据活动图

```mermaid
flowchart LR
    E[entity JSON] --> ES[ExtractedEntitySpec]
    R[relation JSON] --> RS[ExtractedRelationSpec]
    ES --> L[Exact lookup cache]
    L --> N[EntityNode cache]
    RS --> T[TripletInput]
    N --> T
    T --> A[add_triplet]
    A --> AR[AddTripletResults]
    AR --> SN[Resolved source Entity]
    AR --> TN[Resolved target Entity]
    AR --> RE[Primary RELATES_TO edge]
    EP[Episodic shell] --> M1[MENTIONS source]
    EP --> M2[MENTIONS target]
    M1 --> SN
    M2 --> TN
    EP -.entity_edges.-> RE
    RE -.episodes.-> EP
```

### 安全删除子流程

```text
(group_id, episode_name)
  → load matching Episodic shells
  → preserve stable valid_at
  → for edge UUID in shell.entity_edges:
      remove shell UUID from edge.episodes
      delete edge only when remaining episodes is empty
  → DETACH DELETE shell and MENTIONS
  → delete Entity only when:
      no MENTIONS AND no incident RELATES_TO
  → return preserved valid_at or UTC now
```

## 6. 逻辑细节（总览 + 核心深描）

### 6.A 总览

| # | 函数 | 文件 | 新/改 | 动机一句 | 核心? |
|---|------|------|------|----------|------|
| 6.1 | `parse_triplet_payload` | app/core/graphiti/triplet_ingest.py | 新 | 校验并解析预抽 JSON | 是 |
| 6.2 | `build_entity_nodes` | app/core/graphiti/triplet_ingest.py | 新 | EntitySpec→EntityNode | 否 |
| 6.3 | `build_triplet_inputs` | app/core/graphiti/triplet_ingest.py | 新 | Relation→triplet 输入 | 否 |
| 6.4 | `lookup_existing_entity_uuids` | app/core/graphiti/triplet_write.py | 新 | batch exact name 对齐 | 是 |
| 6.5 | `_create_triplet_episode_shell` | app/core/graphiti/triplet_write.py | 新 | 创建章节 Episodic 壳 | 否 |
| 6.6 | `_prewarm_entity_embeddings` | app/core/graphiti/triplet_write.py | 新 | 唯一节点预 embed | 否 |
| 6.7 | `_write_and_attach_triplet` | app/core/graphiti/triplet_write.py | 新 | 单条 add_triplet+provenance | 是 |
| 6.8 | `_attach_triplet_provenance` | app/core/graphiti/triplet_write.py | 新 | MENTIONS/entity_edges/episodes | 否 |
| 6.9 | `remove_exist_triplet_episode` | app/core/graphiti/triplet_write.py | 新 | 章节安全删入口 | 是 |
| 6.10 | `_remove_triplet_episode` | app/core/graphiti/triplet_write.py | 新 | 共享边安全删除实现 | 否 |
| 6.11 | `add_extracted_triplets` | app/core/graphiti/triplet_write.py | 新 | 章节 triplet 编排主入口 | 是 |
| 6.12 | `GraphitiEpisodeWriter.ingest_graph_payload` | dagster_pipeline/graphiti_resources.py | 改 | Writer 结构化 payload | 否 |
| 6.13 | `graphiti_ingest_result` | dagster_pipeline/graphiti_assets.py | 改 | 资产改走 payload 入图 | 否 |

### 6.B 核心深描

下列核心函数详设见本节原 6.x 小节（保留 Codex 深描）。核心集合：`parse_triplet_payload`、`lookup_existing_entity_uuids`、`_write_and_attach_triplet`、`remove_exist_triplet_episode`、`add_extracted_triplets`（均在 `triplet_ingest` / `triplet_write`，**不在** `GraphitiService`）。



### 6.1 `parse_triplet_payload`

**Path:** `app/core/graphiti/triplet_ingest.py`

**白话 / Purpose:** 将 normalize 后的 dict 转为完全验证的 `TripletIngestPlan`，保证任何删除或图写入前发现输入错误。

**契约 / Contract:** 输入 `dict[str, Any]`；返回 `TripletIngestPlan`；失败抛 `TripletPayloadError`；无副作用。

**伪代码 / Pseudocode:**

```text
require payload is dict
read entity/relation lists; missing list defaults empty
validate each entity id/type/content/name
sanitize attributes and derive description summary
collapse identical duplicate id; reject conflicting duplicate id
validate each relation type/from/to/content
require endpoint ids exist
sanitize attributes and derive fact
collect referenced ids and filter isolated entities
return immutable plan
```

**旧→新 / Old → New:** 旧 helper 只 normalize 后整体交给 `add_episode`；新逻辑在 IO 前形成明确 triplet plan。

### 6.2 `build_entity_nodes`

**Path:** `app/core/graphiti/triplet_ingest.py`

**Purpose:** 根据 exact lookup 结果构造每个局部实体唯一的 canonical `EntityNode`。

**Contract:** 输入 plan、group、UUID map 和时间；返回 `dict[local_id, EntityNode]`；无副作用。

**Pseudocode:**

```text
for referenced entity spec:
    prepare name/group/labels/summary/attributes/created_at
    include existing UUID when lookup selected one
    create EntityNode
return local-id cache
```

**Old → New:** Graphiti 不再从 episode JSON 二次抽取节点；应用直接构造实例。

### 6.3 `build_triplet_inputs`

**Path:** `app/core/graphiti/triplet_ingest.py`

**Purpose:** 为每条 relation 构造互不共享可变对象的 source、edge、target。

**Contract:** 返回顺序与 relation 输入顺序一致的 `list[TripletInput]`。

**Pseudocode:**

```text
for relation:
    deep-copy canonical source and target, preserving UUID/embedding
    create EntityEdge:
        name/fact/group/endpoints
        created_at/valid_at/reference_time
        sanitized attributes
        episodes=[episode_uuid]
    append TripletInput
```

**Old → New:** 从单 episode 调用改为 relation 级独立任务，避免并发修改共享 model。

### 6.4 `lookup_existing_entity_uuids`

**Path:** `app/core/graphiti/triplet_write.py`

**白话 / Purpose:** 用一次 exact Cypher 对齐 payload 内所有唯一 `(name, type)`。

**契约 / Contract:** 返回 `dict[local_id, uuid]`；miss/ambiguous 不含 key；数据库错误包装为 `GraphitiServiceError`。

**伪代码 / Pseudocode:**

```text
deduplicate lookup rows by exact name/type
UNWIND rows
MATCH Entity by exact group_id and exact name
return lookup key, UUID, labels, created_at
if one candidate: select
elif exactly one candidate contains requested type label: select
else: log ambiguous and select none
expand selections back to local ids
```

**旧→新 / Old → New:** 新增确定性 batch name lookup；不调用 fulltext 或 hybrid search。

### 6.5 `_create_triplet_episode_shell`

**Path:** `app/core/graphiti/triplet_write.py`

**Purpose:** relation 写入前创建章节 provenance 根节点。

**Contract:** 返回已保存的 `EpisodicNode`。

**Pseudocode:**

```text
create EpisodicNode:
    name=chapter name
    group_id=novel group
    source=EpisodeType.json
    source_description=pre-extracted chapter graph
    content=""
    valid_at=reference_time
    entity_edges=[]
save and return shell
```

**Old → New:** episode 只承载 provenance，不触发 LLM extraction。

### 6.6 `_prewarm_entity_embeddings`

**Path:** `app/core/graphiti/triplet_write.py`

**Purpose:** 每个唯一实体名称只生成一次 embedding。

**Contract:** 原地填充 canonical nodes 的 `name_embedding`；并发使用 Graphiti `semaphore_gather`。

**Pseudocode:**

```text
select nodes with missing name_embedding
await semaphore_gather(
    node.generate_name_embedding(graphiti.embedder),
    max_coroutines=graphiti.max_coroutines
)
```

**Old → New:** embedding 成本从 relation 端点次数收敛到唯一 entity 数量。

### 6.7 `_write_and_attach_triplet`

**Path:** `app/core/graphiti/triplet_write.py`

**白话 / Purpose:** 写入单条 triplet，并立即登记真实 resolved provenance。

**契约 / Contract:** 返回 `TripletWriteResult`；Graphiti 或 attach 异常交给 batch wrapper 收集。

**伪代码 / Pseudocode:**

```text
result = await graphiti.add_triplet(source, edge, target)
require result.edges has primary edge
primary = result.edges[0]
use primary endpoint UUIDs
await _attach_triplet_provenance(shell, primary)
return relation index and resolved UUIDs
```

**旧→新 / Old → New:** relation resolve 与 provenance attach 组成同一个受限流任务。

### 6.8 `_attach_triplet_provenance`

**Path:** `app/core/graphiti/triplet_write.py`

**Purpose:** 幂等维护章节到 resolved 节点和 primary edge 的双向 provenance。

**Contract:** 单 Neo4j transaction；重复调用不产生重复列表项或 MENTIONS。

**Pseudocode:**

```text
MATCH shell by UUID/group
MATCH primary edge and its source/target Entity
append shell UUID to edge.episodes if absent
append edge UUID to shell.entity_edges if absent
MERGE shell-[:MENTIONS]->source
MERGE shell-[:MENTIONS]->target
set required MENTIONS uuid/group/created_at on create
commit
```

**Old → New:** 显式补齐原 `add_episode` bulk pipeline 自动维护的 provenance。

### 6.9 `remove_exist_triplet_episode`

**Path:** `app/core/graphiti/triplet_write.py`

**白话 / Purpose:** 删除同 group/name 的 legacy 或新章节 episode，并返回稳定 reference time。

**契约 / Contract:** 幂等；返回 timezone-aware `datetime`。

**伪代码 / Pseudocode:**

```text
find all matching Episodic nodes
reference_time = stable valid_at or UTC now
for episode:
    await _remove_triplet_episode(episode UUID)
return reference_time
```

**旧→新 / Old → New:** 章节路径不再使用可能误删共享边的上游 `remove_episode`。

### 6.10 `_remove_triplet_episode`

**Path:** `app/core/graphiti/triplet_write.py`

**Purpose:** 安全移除 shell、edge provenance、MENTIONS 和真正孤立的 Entity。

**Contract:** episode 不存在时 no-op；共享 edge 必须保留。

**Pseudocode:**

```text
load episode entity_edges and mentioned entity UUIDs
for referenced edge:
    remaining = edge.episodes excluding episode UUID
    if remaining empty: delete edge
    else: update edge.episodes
DETACH DELETE episode
for previously mentioned Entity:
    delete only if no MENTIONS and no RELATES_TO
commit
```

**Old → New:** 从 creator-first 删除改为剩余引用判断。

### 6.11 `add_extracted_triplets`

**Path:** `app/core/graphiti/triplet_write.py`

**白话 / Purpose:** 章节预抽图写入的唯一应用服务入口。

**契约 / Contract:** 返回 `TripletIngestResult`；payload、lookup、Graphiti 和 provenance 错误统一包装为带章节上下文的 `GraphitiServiceError`。

**伪代码 / Pseudocode:**

```text
plan = parse_triplet_payload(payload)  # before delete/write
reference_time = await remove_exist_triplet_episode(group, name)
if no relations: return zero result
shell = await _create_triplet_episode_shell(...)
uuid_map = await lookup_existing_entity_uuids(group, plan entities)
nodes = build_entity_nodes(...)
await _prewarm_entity_embeddings(nodes)
triplets = build_triplet_inputs(...)
run safe task wrappers via semaphore_gather(
    max_coroutines=graphiti.max_coroutines
)
collect all successes and failures
if failures:
    keep partial shell and attached successes
    raise aggregate error with relation indexes/types/endpoints
return resolved counts
```

**旧→新 / Old → New:** 从 dict serialization + `add_episode` 改为 validate-before-delete + bounded triplet writes。

### 6.12 `GraphitiEpisodeWriter.ingest_graph_payload`

**Path:** `dagster_pipeline/graphiti_resources.py`

**Purpose:** 保持 Dagster 同步资源边界并委托 async service。

**Contract:** 输入 name/group/payload；输出稳定的人类可读 message。

**Pseudocode:**

```text
require initialized service and event loop
result = run_until_complete(
    triplet_write.add_extracted_triplets(service.graphiti, ...)
)
format result counts
```

**Old → New:** `ingest_episode(content=dict)` 改为结构化 `ingest_graph_payload`。

### 6.13 `graphiti_ingest_result`

**Path:** `dagster_pipeline/graphiti_assets.py`

**Purpose:** 将 extraction asset 输出接到 triplet writer，保持资产输入输出 schema。

**Pseudocode:**

```text
for extraction result:
    if parse_error: append skipped
    else:
        payload = _extraction_to_graph_payload(result)
        message = writer.ingest_graph_payload(name, group, payload)
        append ingested
return existing summary keys
```

**Old → New:** 不再调用 `writer.ingest_episode(..., content=payload)`。

## 7. 测试四维

### 7.1 Dimension A: Mapping and Contract

**Primary:** `tests/graphiti/test_triplet_ingest.py`

- sample payload 映射字段、labels、fact、端点和 episode UUID。
- chapter 数字 coercion 和 nested 属性 sanitize。
- fact 三层优先级。
- 重复一致 id 折叠、冲突 id 失败。
- 非整数 id、未知 type、空 name、悬空端点在 IO 前失败。
- isolated entity 跳过；零 relation 返回空 plan。
- summary 缺失时为空。
- triplet input 使用独立 node copy 并保留 UUID/embedding。

### 7.2 Dimension B: Service and Concurrency

**Primary:** `tests/graphiti/test_graphiti_service.py`

- exact name 单命中绑定 UUID。
- 多候选时唯一 type label 命中；同类型多候选 fail-open。
- 不调用 fulltext/search。
- 相同 `(name, type)` 仅 lookup 一次。
- invalid payload 不调用 delete、shell save 或 `add_triplet`。
- 零 relation 删除旧 shell但不创建新 shell。
- instrumented `add_triplet` 验证 active peak。
- `graphiti.max_coroutines=None` 原样传给 `semaphore_gather`。
- provenance 使用 resolved UUID。
- 仅 primary edge 挂 provenance。
- 部分失败时成功任务已 attach，最终错误包含 relation index。

### 7.3 Dimension C: Neo4j Integration and Idempotency

- 首次 ingest 创建 shell、MENTIONS、节点和 primary edge。
- 相同章节重跑不重复 shell、MENTIONS 或 edge。
- relation 变更后旧独占边消失。
- 有 relation 变为零 relation 后旧事实清理。
- 两章共享 edge，删除第一章后 edge 保留。
- 删除最后引用后 edge 删除。
- 仅无 MENTIONS 且无 RELATES_TO 的 Entity 被删除。
- Catalog 仍得到 numeric `episode_sort_key`。
- partial shell retry 可清理已 attach 子集。

### 7.4 Dimension D: Dagster and Regression

**Primary:** `tests/graphiti/test_graphiti_resources_live.py`、`tests/dagster_pipeline/test_graphiti_pipeline.py`

- live writer event loop 生命周期不变。
- in-memory writer 保留 dict payload。
- `graphiti_ingest_result` 不再调用 `ingest_episode`。
- parse failure 和 summary keys 不变。
- writer/service 异常仍传播为 step failure。
- delete asset 改走 safe delete，输出契约不变。
- catalog、graph read、Plot 和 Definitions 测试保持通过。

验证命令：

```text
./scripts/uv_run.sh pytest tests/graphiti/test_triplet_ingest.py -q
./scripts/uv_run.sh pytest tests/graphiti/test_graphiti_service.py tests/graphiti/test_graphiti_resources_live.py -q
./scripts/uv_run.sh pytest tests/dagster_pipeline/test_graphiti_pipeline.py -q
./scripts/uv_run.sh dagster definitions validate -m dagster_pipeline.definitions -d "$PWD"
```

## 8. 风险

1. **Provenance attach gap**：`add_triplet` 成功但 attach 失败时可能产生 shell 未登记的 edge。缓解：attach 紧随写入、错误记录输入 edge UUID、retry 集成测试。
2. **共享边误删**：旧 creator-first 删除不适用。缓解：章节路径只使用按剩余 `episodes` 判断的 safe delete。
3. **并发 dedupe race**：同章相同事实可能同时未看到对方。缓解：稳定 fact、重复输入测试；出现真实重复后再引入 exact relation 去重或确定性 edge UUID。
4. **同名身份误绑**：exact name 仍可能对应多个实体。缓解：type-aware 唯一选择，歧义不绑定。
5. **Embedding/LLM 压力**：`add_triplet` 仍会 resolve。缓解：唯一节点预热、relation 有界并发、显式 `valid_at/reference_time`。

## 9. 实施顺序

1. 新增 `triplet_ingest.py` 的 dataclass、异常和 parse/build 函数，完成 Dimension A。
2. 在 `triplet_write.py` 实现 batch exact lookup 和 type-aware selector。
3. 在 `triplet_write.py` 实现 shell create、provenance attach 和 safe delete。
4. 在 `triplet_write.py` 实现 `add_extracted_triplets`、embedding prewarm、并发写入和聚合错误。
5. 扩展 base/live/in-memory Writer，并将章节 delete 切到 safe delete。
6. 切换 `graphiti_ingest_result` 到 `ingest_graph_payload`。
7. 完成 Neo4j 首写、重跑、共享边、零 relation、partial retry 和 Catalog 集成验证。
8. 更新 Dagster README、架构文档和 history，运行验证并归档 task。

## 10. 完成门禁与回滚

### Completion Gate

- 四维测试通过，且未修改 Plot 或前端 API。
- live/mock 证据均显示章节预抽路径只调用 `add_triplet`。
- shared edge delete 集成用例通过。
- Dagster summary、delete asset 和 Catalog 排序无回归。

### Rollback

- 将 `graphiti_ingest_result` 恢复调用 `ingest_episode` 即可切回旧路径。
- 新 shell 复用既有 `Episodic`、`MENTIONS`、`RELATES_TO` schema，无数据库迁移。
- 新 shell 可由 `remove_exist_triplet_episode` 清理。
- 回滚前停止相关 novel ingest，避免新旧写路径交错。

## 附录：读路径兼容性保障计划 (Read-path compatibility plan)

基于采用 **Hybrid B (并发 `add_triplet` + 轻量级 `Episodic` 外壳与 `MENTIONS` 边)** 的架构决策，本计划旨在确保所有下流读取路径（Atlas 图谱目录、Copilot 侧边栏、Writer 上下文组装）的 UX 体验无缝且零退化。

### 1. 必须保留的出处溯源字段 (Provenance Fields)

为了使图谱节点不沦为孤立的静态数据，写入 `add_triplet` 后，必须通过后置 Cypher 补充以下壳结构：
*   **`Episodic` 节点属性**：
    *   `name`：必须严格等于 `chapter_number` 的字符串形式（用于强制转 `toInteger()` 排序）。
    *   `group_id`：绑定 `novel_{id}`，维持多小说图谱隔离。
    *   `valid_at`：必须设置合理的时间戳，保障时间线过滤（Time-travel context）不击穿。
*   **`[:MENTIONS]` 边拓扑**：
    *   必须从上述 `Episodic` 节点单向指向本次 **`add_triplet` 返回的 resolved Entity UUID**（`AddTripletResults.nodes` / primary edge 端点），**禁止**仅用 pre-lookup 或 payload 临时 UUID。这是目录活跃度排序的唯一关联依据。

### 2. `list_graph_catalog` 与排序键验收检查 (Acceptance Checks)

前端 Atlas 依赖 `episode_sort_key` 进行 Keysest 游标分页。需在集成测试中断言以下行为：
*   **活跃度降序断言**：确认一个早期章节出现的角色，在最新章节被再次提取 (`add_triplet` + `MENTIONS`) 后，其 `episode_sort_key` 在 `list_graph_catalog` 返回值中能正确更新为最新章节号，并在目录页自动置顶。
*   **游标稳定性断言**：在存在相同 `episode_sort_key` 的角色时（同一章出场的多个角色），翻页系统基于 `n.uuid` 升序的次级排序依然稳定，不产生数据丢失或重复加载。

### 3. 删除与重跑的 UX 幂等性保障 (Delete/Re-ingest Guarantees)

当用户在前端修改文章并触发重跑时，**章节预抽路径必须调用** `remove_exist_triplet_episode`（不是上游 `remove_exist_episode` / `graphiti.remove_episode`）：
*   **外壳查询匹配**：按 `name`（章节号）+ `group_id` 命中本任务创建的 `Episodic` 壳，提取 `episode_uuid` 与稳定 `valid_at`。
*   **级联清理验证**：从 shell.`entity_edges` 取出边 UUID；从每条边的 `episodes` 去掉本 episode；**仅当** `episodes` 为空才删边；再 DETACH DELETE shell/MENTIONS；仅删无 MENTIONS 且无 RELATES_TO 的孤立 Entity。
*   **legacy/Plot**：`add_episode` / plot 路径可继续旧 `remove_exist_episode`；章节 pre-extract 路径禁止混用。

### 4. 残留的前端与架构风险 (Residual Frontend Risks)

若轻量级外壳的构建不完整，将导致以下显性 UX 故障：
*   **Copilot 上下文剧透 (Context Leakage)**：`get_pre_chapter_time` 若因找不到 `Episodic` 或丢失 `valid_at` 字段而 fallback 到 `datetime.now()`，会导致 Writer Context 组装时错误读取“未来章节”的事件，直接破坏小说的叙事盲盒体验。
*   **幽灵关系边 (Orphaned Edges)**：如第3点所述，原生 Graphiti 的 `remove_episode` 可能无法追踪纯粹通过 `add_triplet` 写入但未与 Episode 进行底层溯源绑定的边。这将导致旧版本剧情中的关系（如旧版写某人死亡）无法随重新 ingest 消失。

### 5. 面向用户侧的测试场景 (User-Visible Test Scenarios)

*   **场景 1：Atlas 目录置顶测试**
    *   *操作*：在第 5 章输入已有角色 A 和新角色 B，触发 Ingest。
    *   *预期 UX*：Atlas 角色页中，角色 A 和 B 排在最前（假设没有更新的章节）；角色 A 的关联章节列表中增加“第 5 章”。
*   **场景 2：重写历史回溯测试**
    *   *操作*：在前端修改第 2 章（删除角色 C 的出场并新增角色 D），触发重跑管道。
    *   *预期 UX*：图谱刷新后，角色 C 在目录中依据最新出场章节回退（或若仅在此章出现则从目录消失）；角色 D 正常出现并高亮其出处为第 2 章。
*   **场景 3：Copilot 时空边界测试**
    *   *操作*：将写作光标定位于第 3 章末尾，打开 Copilot 请求“总结当前角色关系”。
    *   *预期 UX*：返回的上下文**绝对不能**包含在第 4 章及以后通过 `add_triplet` 摄入的图谱节点或边事实。

---

## 11. 执行模式（HARD STOP）

计划审批后由用户选择：

1. **Agent Teams** — Claude Builders 并行写
2. **Codex / Antigravity** — 外部模型写代码，Claude 监控审查

## Plan Check 修订记录

| severity | item | 处理 |
|---|---|---|
| HIGH | 附录删除入口与主计划冲突 | 附录统一为 `remove_exist_triplet_episode` |
| HIGH | MENTIONS 使用预检索 UUID | 附录改为 resolved UUID from `AddTripletResults` |
| MEDIUM | 章节编号乱序 | Architecture Decision 归入 §1 下；原 4.x 子节改为 2.x |
| LOW | tasks 3.3 `plan: §10` 过宽 | tasks 改为 `§2.5;§9;§10` |
| CRITICAL/HIGH (Gemini) | 幽灵边 / UUID mismatch | 主计划 §6.8–6.10 已覆盖；附录已对齐 |
| MEDIUM | valid_at 一致 | 主计划 shell 与 edge 共用 `reference_time` |

### 架构修订（用户确认前）

- **原 plan**：IO 落在 `GraphitiService` 新方法。
- **修订**：`GraphitiService` 保持不变；IO 全部进入 `app/core/graphiti/triplet_write.py`；纯映射仍在 `triplet_ingest.py`。
- **理由**：`service.py` 已 ~1211 行，继续叠加 lookup/shell/provenance/并发写会恶化 SRP；`episode_custom.py` 已证明「旁路模块 + 注入 Graphiti」模式可行。
