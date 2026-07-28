# Analysis: add-triplet-ingest

> Phase 2 synthesis — backend codex analyzer + frontend/UX gemini analyzer  
> Sessions: backend `019fa33b-624e-7c73-89d4-c120cb470f3f` · frontend `4249df0e-5eea-4c53-8455-64ad3df01ffe`

## 1. 问题结论

**技术可行，建议做。**

现状：

```text
LiveGraphitiExtractor
→ normalize_extraction_graph_payload
→ GraphitiEpisodeWriter.ingest_episode
→ GraphitiService.add_episode
→ graphiti.add_episode(source=json)  ← 对已预抽 JSON 再次 LLM 抽取
```

目标：

```text
LiveGraphitiExtractor
→ parse/validate/map payload
→ exact name lookup (group_id + name [+ type])
→ semaphore_gather(add_triplet, max_coroutines=graphiti.max_coroutines)
→ episode provenance shell + MENTIONS (+ entity_edges / edge.episodes)
```

依据：`/home/opensource/python/graphiti/docs/add-episode-vs-add-triplet.md` — 预抽实例应走 `add_triplet`，`entity_types` 不能跳过抽取。

## 2. 读路径硬依赖（Gemini 重点 + 代码核实）

| 能力 | 依赖 | 纯 triplet 后果 |
|------|------|-----------------|
| Catalog 分页排序 | `Episodic-[:MENTIONS]->Entity` → `episode_sort_key` (`service.py` list_graph_catalog) | 全 `-1`，活跃排序失效 |
| R7 章节删 | `remove_exist_episode(group, name)` → `remove_episode` | 变 no-op，重跑脏边残留 |
| Writer 时间窗 | `get_pre_chapter_time` / `execute_graph_query` 用 Episodic.valid_at | 防剧透时间窗退化 |
| Dagster 删章资产 | `delete_episode` | 契约失效 |

**双模型一致结论：默认必须方案 B（triplet + 轻量 Episode 壳），禁止生产默认纯 triplet。**

## 3. 方案对比

| 方案 | 写路径 | 读/幂等 | 推荐 |
|------|--------|---------|------|
| A 纯 add_triplet | 最简 | catalog/删除/时间窗破损 | 否（仅外部无章节图导入） |
| **B add_triplet + provenance shell** | 映射+并发+轻量 Cypher 善后 | 兼容现读路径与 R7 | **是** |
| C 自定义 bulk Graphiti 分叉 | 吞吐更高 | 与 0.29.x 强耦合 | 性能证伪后再议 |

## 4. 推荐默认决策（锁定进 plan）

| 决策点 | 选择 |
|--------|------|
| 章节幂等 | **B：episode shell + MENTIONS**；维护 `Episodic.entity_edges` 与 `EntityEdge.episodes` 以便安全删除 |
| name 检索 | **精确 Cypher only**（`group_id + name`，可选 type/label 收窄）；miss → 新 uuid，再交 `add_triplet` 内部 resolve |
| 同名歧义 | 多命中时 **fail-open 不绑 uuid**（交 Graphiti resolve），避免硬绑错节点；匹配主键至少考虑 type |
| 并发 | **仅** `semaphore_gather(..., max_coroutines=graphiti.max_coroutines or SEMAPHORE_LIMIT)`；**不**混入 `max_concurrent_llm_calls` |
| 孤立 entity | 跳过 |
| 零 relation | 删旧 shell 后成功返回 |
| payload 非法 | 写入前整章失败 |
| triplet 部分失败 | 保留可追踪 partial + step 失败触发重试；重试依赖 shell 删除清理 |

## 5. 映射规则摘要

### Entity → EntityNode

- `name = content.name.strip()`（空则失败）
- `labels = ["Entity", type]`，`type ∈ ENTITY_MODELS`
- `group_id = novel group`
- `attributes = sanitize(content without name)`
- `summary`：仅非空 description；**禁止**用 name 填 summary（避免覆盖已有优质摘要）
- 命中 lookup → 显式 uuid

### Relation → EntityEdge

- `name = relation.type`（`∈ EDGE_TYPES`）
- 端点 uuid = 映射后 source/target
- `fact`：`content.fact` > `content.description` > `"{src} {type} {dst}"`
- `created_at` 同批 UTC；`valid_at = reference_time`（跳过 timestamp LLM）
- `attributes = sanitize(content)`
- `episodes` 挂 shell uuid（推荐）

不在映射阶段对 EDGE_TYPES 做严格 Pydantic 必填实例化（现有抽取常缺字段）。

## 6. 并发与 name lookup

1. 解析 payload → 唯一 entity specs + relations  
2. 批量 exact lookup（单 query `UNWIND` 优先，避免 N 次 round-trip）  
3. 构造节点缓存 `local_id → EntityNode`  
4. 每 relation 一份 triplet 任务：`add_triplet(source_copy, edge, target_copy)`  
5. `semaphore_gather(*tasks, max_coroutines=graphiti.max_coroutines)`  
6. 收集 resolved nodes/edges → 写/更新 shell + MENTIONS + provenance 字段  

并发上限与官方 `add_episode` 社区更新等路径语义一致。

## 7. 风险 Top 5

1. provenance 不完整 → 删除失效（封装单一 attach + 集成测）  
2. 部分写入非原子（先 shell / 失败可重试清理）  
3. 同名错误合并（exact + type-aware；歧义 fail-open）  
4. 并发 dedupe race（payload 内 relation 去重、稳定 fact）  
5. add_triplet 仍有 embedding/resolve LLM fan-out（预 embed 唯一节点、设 valid_at、监控 429）

## 8. 文件触达清单

- **新** `app/core/graphiti/triplet_ingest.py` — 纯映射/校验  
- **新** `app/core/graphiti/triplet_write.py` — lookup / shell / 并发 add_triplet / provenance / safe delete  
- `app/core/graphiti/service.py` — **默认零改动**  
- `dagster_pipeline/graphiti_resources.py` — `ingest_graph_payload` → 调 `triplet_write`  
- `dagster_pipeline/graphiti_assets.py` — ingest 改走 payload  
- 测试：`tests/graphiti/test_triplet_ingest.py` + `test_triplet_write.py` + resources/pipeline 回归  
- 文档：ARCHITECTURE / histories / 可选 exec-plan  

不强制改前端 API；方案 B 下 Atlas/Copilot 读契约保持。

## 9. 双模型共识

| 议题 | Codex (backend) | Gemini (UX/read) | 综合 |
|------|-----------------|------------------|------|
| 跳过二次抽取 | 必须 | 必须 | 必须 |
| Episode 壳 | 推荐 B | **强烈 B** | **B** |
| 纯 A | 非生产默认 | Destructive | 否 |
| 前端改动 | 0（B 下） | 0（B 下） | 0 |
| name 主键 | exact group+name | 至少 +type | exact + type 收窄 |

## 10. Phase 3 输入

Plan 必须以方案 B 为默认实现；任务拆分为：`triplet_ingest` 映射 → `triplet_write` 编排/并发/lookup → Dagster 接入 → 测试 → 文档。**不**向 `GraphitiService` 堆方法。

## 11. 架构修订：Service 不膨胀

用户反馈：`GraphitiService` 不宜再容纳 lookup/shell/triplet 编排。

**采纳**：
- `triplet_ingest.py` — 纯映射
- `triplet_write.py` — 全部 IO 编排（对标 `episode_custom.py`）
- `service.py` — **默认零改动**
- Dagster Writer 持有已 init 的 service，仅取 `.graphiti` 注入 `triplet_write`
