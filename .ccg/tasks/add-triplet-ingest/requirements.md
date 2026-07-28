# Requirements: add-triplet-ingest

## 目标

将章节 Graphiti 入图路径从「LLM 预抽 JSON → `add_episode(source=json)` 二次 LLM 抽取」改为「LLM 预抽 JSON → 按 name 对齐节点 → 并发 `add_triplet` 落库」，跳过 Graphiti 原文抽取，复用与 `add_episode` 相同的并发上限参数。

## 背景与现状

1. `LiveGraphitiExtractor` 已产出标准 JSON：
   - `entity: [{id, type, content: {name, ...attrs}}]`
   - `relation: [{type, from, to, content: {...}}]`
2. `graphiti_ingest_result` 经 `_extraction_to_episode_content` + `normalize_extraction_graph_payload` 后，仍调用 `GraphitiEpisodeWriter.ingest_episode` → `GraphitiService.add_episode` → `graphiti.add_episode(source=json)`。
3. 据 graphiti 文档：`entity_types`/`edge_types` 只是 ontology，**不能**跳过抽取；预抽实例应走 `add_triplet`。
4. 并发相关参数：
   - Graphiti：`max_coroutines` / 环境变量 `SEMAPHORE_LIMIT`（默认 20）/`semaphore_gather`
   - 应用：`settings.max_concurrent_llm_calls`（默认 50）
5. 节点按 name 检索：图侧有 fulltext `node_name_and_summary`；服务层现有 Cypher 多为 uuid/group 查询；`add_triplet` 内部也会 `resolve_extracted_nodes`，但需求要求**入图前显式 name 检索**并尽量带上已有 uuid。

## 范围（In）

1. 解析预抽 `entity`/`relation` JSON（含 sample 形态与现有 extractor 输出）。
2. 将每条 relation 映射为 `(source EntityNode, EntityEdge, target EntityNode)`。
3. 入图前对每个实体按 **group_id + name**（必要时 type/label）检索已有 Entity 节点；命中则写入其 uuid。
4. 使用 `graphiti.add_triplet` 写入；多 triplet **并发**，并发上限与现有 `add_episode` 路径共用参数（`graphiti.max_coroutines` 或 `SEMAPHORE_LIMIT`/`semaphore_gather`，与官方 Graphiti 一致；若服务层另有统一 semaphore 则共用之）。
5. 接入现有 ingest 资产/服务入口（至少 `GraphitiService` + Dagster writer/ingest 路径），替换或分流当前 JSON→`add_episode`。
6. 继续使用 `normalize_extraction_graph_payload` / Neo4j 属性清洗等已有 sanitize。
7. 单测覆盖：JSON→triplet 映射、name 命中/未命中、并发限流、错误包装。

## 非范围（Out）

1. 不改 LLM 抽取 prompt / extractor 输出 schema（除非发现硬阻塞）。
2. 不改前端 Atlas/Copilot 读图 API。
3. 不改 Plot 图 `add_episode_with_plot` 路径（除非共享工具函数可复用）。
4. 不引入新的外部依赖版本（仍用 `graphiti-core>=0.29.2,<0.30`）。
5. 不要求 `add_triplet` 完全无 LLM（官方 resolve 仍可能 dedupe/timestamps）。

## 输入契约（示例）

```json
{
  "entity": [
    {"id": 1, "type": "Character", "content": {"name": "唐三藏", "role": "师父", "...": "..."}},
    {"id": 6, "type": "Event", "content": {"name": "尸魔三戏唐三藏", "chapter": "27", "status": "结束"}}
  ],
  "relation": [
    {"type": "PARTICIPATED_IN", "from": 1, "to": 6, "content": {"chapter": "27"}}
  ]
}
```

- `entity.id`：payload 内局部整数 id，仅用于 relation.from/to 引用。
- `entity.type`：对齐 `ENTITY_MODELS` keys。
- `entity.content.name`：必填，图 name。
- `relation.type`：对齐 `EDGE_TYPES` keys。
- `relation.content`：边 attributes / fact 素材。

## 行为要求

### B1. 节点构造

- `EntityNode.name = content.name`
- `labels` 含 `Entity` + `type`（如 `Character`）
- `group_id` = 小说 group（`novel_{id}`）
- `attributes` = content 去掉 name 后的字段（经 sanitize/coerce）
- `summary`：可用 description 或 name 派生

### B2. 入图前 name 检索

- 对每个唯一实体（按 id 去重）在写 triplet 前检索：`group_id` + `name` 精确匹配优先；可选 fulltext 兜底。
- 命中 → 使用已有 `uuid` 构造/覆盖节点。
- 未命中 → 新 uuid（默认 uuid4），交由 `add_triplet` 内部 resolve 再对齐。
- 同一 payload 内同 id 只检索一次，缓存 uuid 映射。

### B3. 边构造

- `EntityEdge.name = relation.type`
- `source_node_uuid` / `target_node_uuid` 指向本次（可能已 resolve）节点 uuid
- `fact`：可读事实句（如 `"{src} PARTICIPATED_IN {dst}"` 或 content.description）
- `created_at` / 建议 `valid_at` 设置，减少 timestamp LLM
- `attributes` = relation.content（sanitize）
- `group_id` 同节点

### B4. 并发

- 对 relation 列表（或由 relation 生成的 triplets）使用 `semaphore_gather(..., max_coroutines=graphiti.max_coroutines)` 或等价共用限流。
- **不得**无上限 `asyncio.gather` 打满 Neo4j/LLM。
- 与 `add_episode` 内部/社区更新等使用同一 `max_coroutines` 语义。

### B5. 幂等与章节语义（待方案确认，默认建议）

- 现网 R7：`remove_exist_episode(group, name)` 再写 episode。
- `add_triplet` **不**创建 EpisodicNode；纯 triplet 会削弱「按章节删 episode 级联」能力。
- **默认方案**：仍可保留 episode 壳或章节级删除策略在 plan 中二选一：
  - A：仅 triplet；章节重跑时按本章 relation 涉及节点/边策略更新（需明确）
  - B：triplet 写入 + 轻量 Episodic/MENTIONS 记录章节出处（更接近现状读路径）
- 实施前在 plan 中锁定 A/B；需求验收不强制 MENTIONS，但必须说明重跑行为。

## 验收标准

1. 给定 sample JSON + group_id，可构造并调用 `add_triplet` 完成写入（mock Graphiti 亦可）。
2. 节点入图前执行 name 检索；单测可断言检索调用次数与 uuid 复用。
3. N 条 relation 并发入图时，同时进行中的 `add_triplet` ≤ 配置的 max_coroutines/共用上限。
4. 主路径不再对预抽 JSON 调用 `graphiti.add_episode` 做二次抽取（通用章节 ingest）。
5. 属性 `chapter` 等继续字符串化，不因 Neo4j 类型炸掉。
6. 相关单测通过；不破坏 catalog 读路径既有测试。

## 约束

- 语言/风格：最小改动、无冗余注释。
- 分支：`develop-dagster-native`（工作区已有 graph-catalog 未提交改动，本任务避免无相关文件冲突）。
- 证据：对照 `/home/opensource/python/graphiti/docs/add-episode-vs-add-triplet.md`。

## 需求完整性评分

| 维度 | 分 | 说明 |
|------|----|------|
| 目标明确性 | 3/3 | 预抽 JSON → add_triplet |
| 预期结果 | 3/3 | 跳过二次抽取、name 对齐、并发 |
| 边界范围 | 2/2 | In/Out 已列；episode 幂等为方案点 |
| 约束条件 | 2/2 | 共用并发参数、sanitize、测试 |
| **总分** | **10/10** | ≥7，可进入构思 |

## 待 plan 锁定的决策点

1. 章节重跑幂等：纯 triplet (A) vs episode 壳 + MENTIONS (B)
2. name 检索：精确 Cypher only vs + fulltext/hybrid
3. 并发参数绑定：仅 `graphiti.max_coroutines` vs 同时尊重 `max_concurrent_llm_calls`
4. 孤立 entity（无 relation）：跳过 / 单独建节点 API
