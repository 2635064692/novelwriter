# Graphiti 集成

> **M7 终态（2026-07）**：自动入图/删图入口为
> `章节事务写 outbox → graphiti_change_sensor → Dagster daemon submit_run
> → coordinator/launcher → graphiti_ingest_job | graphiti_delete_job`。旧
> `DerivedAssetJob` / BackgroundTasks / `_GraphitiJobAdapter` 路径已删除。

> 状态：核心服务 + M7 编排 + 官方 `graphiti-core` + 章节触发收窄（2026-07）
> 摘要：官方 `graphiti-core` 依赖、Settings、节点/边模型、R7 先删后写、plot
> `add_episode_custom` 项目内 port、outbox sensor 双 job（ingest/delete）、
> **仅最新章正文 update 写 outbox**、删章清 episode。

## 1. 集成边界

迁入范围：**核心服务 + 节点边模型 + plot custom 入图 + M7 编排**。

| 迁入 | 暂缓 |
|------|------|
| `GraphitiService`（initialize / add_episode / add_episode_with_plot / search / 先删后写 R7 / close） | DTW 五段检索（GraphSearcher / DTWMatcher / main_controller / scoring） |
| `graph_model`（通用图 7 实体+8 关系 / Plot 图 5 实体+NEXT） | hotplot MySQL 同步（HotPlotSyncService） |
| Settings；M7 outbox sensor + `graphiti_ingest_job` / `graphiti_delete_job` | 关系库自动投影 / 向量记忆支路 |
| `episode_custom.add_episode_custom`（plot 无历史 / 弱消歧 / vector_representation embed） | 删章精删「仅该章独有 Entity」 |

暂缓部分待「实际剧情检索需求触发」再评估；早期“暂不引入 Dagster”的判断已被
M7 生产入口取代，参见 `graphiti-dagster-evaluation.md` 的更新记录。

## 2. 依赖集成（官方包）

- **包**：`graphiti-core>=0.29.2,<0.30`（PyPI，Apache-2.0）。
- **包发现**：`[tool.setuptools.packages.find]` 仅 `app*` / `dagster_pipeline*`；**不再** vendoring `third_party/graphiti_core`。
- **项目适配层**（官方不覆盖的能力）：
  - `app/core/graphiti/openai_generic_client.py`：`extra_body` + 默认 `json_object`
  - `app/core/graphiti/neo4j_attr_sanitize.py`：嵌套 attribute 写 Neo4j 前扁平化
  - `app/core/graphiti/episode_custom.py`：plot 专用入图管线
- **未引入 sentence-transformers**：service 用 `OpenAIRerankerClient` / HTTP reranker，不拉 torch。

## 3. 配置（Settings）

`app/config.py` `Settings` 增补 `graphiti_` 前缀字段（独立于 deepseek/openai BYOK 配置）：

```python
graphiti_neo4j_url: str = "neo4j://127.0.0.1:7687"
graphiti_neo4j_user: str = "neo4j"
graphiti_neo4j_password: str = "neo4j"
graphiti_api_key: str = ""
graphiti_api_base_url: str = ""
graphiti_llm_model: str = "deepseek-v4-flash"
graphiti_llm_small_model: str = "deepseek-v4-flash"
graphiti_embedder_model: str = "BAAI/bge-m3"
```

采用扁平字段（非 llm_novel 的 `API_CONFIG` JSON 字符串），符合 novelwriter Settings 风格。`GraphitiService.initialize()` 通过 `get_settings()` 读取，并通过 `app/core/ai_client.py` 的统一工厂构造 OpenAI-compatible SDK client，供 Graphiti 的 LLM / Embedder / Reranker 适配器使用。项目自有的 Graphiti writer-context 直接 LLM 调用也统一经 `AIClient.create_chat_completion()` 发起，其中 `_generate_batch_queries()` 固定以无思考模式调用，`_refine_results()` 仍跟随 `graphiti_llm_disable_thinking` 配置。

## 4. 节点 / 边模型契约

定义在 `app/core/graphiti/graph_model.py`，全部为 Pydantic BaseModel，通过 `entity_types`/`edge_types` dict 传入 `add_episode`/`add_episode_custom`（不继承 `EntityNode`/`EntityEdge`，由 Graphiti 内部映射为 Neo4j 节点 attributes）。

**通用图**（7 实体 + 8 关系）：
- 实体：`Character / Event / Faction / Skill / Item / Location / Concept`
- 关系：`PARTICIPATED_IN / CAUSED / OWNS / MEMBER_OF / IS_RELATED_TO / AFFECTED_BY / LOCATED_AT / PART_OF`

**Plot 图**（5 实体 + NEXT）：
- 实体：`Cycle / Drive / Process / Climax / Harvest`
- 关系：`NEXT`（带 `from_sequence / to_sequence`，表示事件时序推进）

硬约束（不可改）：标签名、关系类型名、入图方式。改动会破坏图谱一致性与既有检索语义。

## 5. 入图幂等契约（R7）

`add_episode` / `add_episode_with_plot` 均遵循**先删后写**：

1. `remove_exist_episode(group, name)`：按 `name + group_id` 回查 Episodic 节点（手写 Cypher）。
2. 命中则删除并返回其 `valid_at`（保持时间连续）；未命中返回 `datetime.now()`。
3. 以该 `reference_time` 写入新 episode。

效果：同 group+name 重复入图幂等，不产生漂移副本。`content` 为 dict 时自动转 `EpisodeType.json` + JSON 序列化，str 时保持 `EpisodeType.text`。

## 6. 检索

### 6.1 `GraphitiService.search`

`search(query, novel_code, num_results=10, *, mode="combined", center_node_uuid=None, node_labels=None, edge_types=None)`：

| mode | center 空 | center 非空 | limit |
|------|-----------|-------------|--------|
| `node` | `NODE_HYBRID_SEARCH_RRF` | `NODE_HYBRID_SEARCH_NODE_DISTANCE` | clamp 1–50，**无** floor 10 |
| `edge` | `EDGE_HYBRID_SEARCH_RRF` | `EDGE_HYBRID_SEARCH_NODE_DISTANCE` | 同上 |
| `combined`（默认） | `COMBINED_HYBRID_SEARCH_RRF` | 仍用 combined RRF（center 可传入底层） | floor 10，上限 50 |

- `config = recipe.model_copy(deep=True)` 后再设 `limit`，避免污染全局 recipe 单例。
- `SearchFilters` 转发 `node_labels` / `edge_types`；`group_ids=[novel_code]`。
- 非法 `mode` 显式 `ValueError`（不静默回退 combined）。
- 检索期不调用 LLM。
- **writer-context** `_batch_search` **显式** `mode="combined"` + `num_results=max(top_k, 10)`，保持 batch 端点存活软下限。

能力对齐 Graphiti MCP 的 `search_nodes` / `search_memory_facts`（分 NODE/EDGE recipe、center→distance、小 limit）；**不**要求 Copilot find tool schema 暴露 mode/center。

### 6.2 Copilot 读路径（`CopilotGraphReadGateway` + find）

- `search_nodes` / `search_facts`：分别 `mode=node|edge`。
- `search(query, limit)`：**空 query** → catalog 实体 + `relationships=[]`；**非空** → `asyncio.gather` dual，channel cap 5、overfetch×2，任一路失败 → `CopilotGraphError`。
- find `world_rows`：hydrate 缺失边端点（有界）→ rank → recall_guard（lexical 优先 + fallback≤2）→ 实体/关系各最多 5 pack；去掉无 term 强制保活。
- 精确一跳仍用 `list_neighborhood`；distance recipe 是邻近重排，不是 neighborhood 遍历。

## 7. 测试双轨

| 轨 | 文件 | marker | 默认行为 |
|----|------|--------|----------|
| 离线主轨 | `tests/graphiti/test_graphiti_service.py` | 无 | 跑（21 用例，全 mock） |
| 真实烟测 | `tests/graphiti/test_neo4j_smoke.py` | `network` | 默认排除（`addopts` 含 `not network`） |
| Dagster 本地 live | `tests/dagster_pipeline/test_native_orchestration_live.py` | 无 | 跑（SQLite/outbox/instance/sensor/named job 真路径，LLM/Neo4j fake） |
| M7 real live | `tests/dagster_pipeline/test_native_orchestration_real_live.py` | `network` | 默认排除；真实 daemon iteration + submit_run + LLM/Neo4j |

- 离线主轨：MagicMock/AsyncMock + patch `app.core.graphiti.service` 命名空间，覆盖标签契约 / initialize / 先删后写顺序 / json 路由 / 错误包裹 / search 过滤。
- 真实烟测：`@pytest_asyncio.fixture` + OS env 守卫（无 `GRAPHITI_NEO4J_*` 配置则 skip），手动 `-m network` 触发，验证 `build_indices_and_constraints` 连通性 + add/search/remove 端到端。

### 7.1 e2e 真实验证（2026-07-06）

烟测已在真实后端跑通（非 mock）。环境：本地 docker `neo4j:latest`（7687/7474）+ OpenAI 兼容端点（`deepseek-v4-flash` + `BAAI/bge-m3` embedder）。

| 用例 | 结果 | 耗时 | 说明 |
|------|------|------|------|
| `test_build_indices_and_constraints` | PASSED | 4.93s | driver + 凭据 + schema 管理，不耗 LLM |
| `test_add_search_remove_roundtrip` | PASSED | 58.63s | 真实 LLM 实体/边抽取入图 → hybrid search → 清理 |

数据落库核验（直接查 Neo4j）：入图中文文本"主角林动在青阳镇觉醒祖符，击败了雷冲"后，LLM 抽取出 **Episodic×1 + Character×2（林动、雷冲）+ Location×1（青阳镇）+ Item×1（祖符）**；`search("林动 祖符")` 返回 `SearchResults`（4 nodes / 3 edges，示例 fact `"林动在青阳镇"`）。印证通用图标签（Character/Location/Item）+ bi-temporal（`valid_at` 时间戳）+ 先删后写 R7 在真实环境按预期工作。58s 单次入图耗时印证"每个 episode 至少一次 LLM 调用"。

复跑命令（OS env 注入配置后）：

```bash
GRAPHITI_NEO4J_URL=neo4j://127.0.0.1:7687 \
GRAPHITI_NEO4J_USER=neo4j GRAPHITI_NEO4J_PASSWORD=*** \
GRAPHITI_API_KEY=*** GRAPHITI_API_BASE_URL=http://.../v1 \
uv run pytest tests/graphiti/test_neo4j_smoke.py -m network -v
```

## 8. 关键文件

| 文件 | 作用 |
|------|------|
| `pyproject.toml` | `graphiti-core>=0.29.2,<0.30` 官方依赖 |
| `app/core/graphiti/episode_custom.py` | plot 专用 `add_episode_custom`（官方原语 port） |
| `app/core/graphiti/openai_generic_client.py` | `extra_body` + `json_object` 适配 |
| `app/core/graphiti/neo4j_attr_sanitize.py` | Neo4j 嵌套 attribute 扁平化 |
| `app/config.py` | `graphiti_*` Settings 字段 |
| `app/core/graphiti/service.py` | `GraphitiService`（含 mode/recipe search） |
| `app/core/copilot/graph_read.py` | Copilot 只读网关 dual search_nodes/facts |
| `app/core/copilot/research_tools.py` | find world_rows 打包（hydrate + recall_guard） |
| `scripts/graphiti_search_live.py` | live hybrid 调试（`--mode` / `--center`） |
| `app/core/graphiti/lifecycle.py` | `get_graphiti_service` lazy 单例生命周期 |
| `app/core/graphiti/change_events.py` | durable outbox 与 canonical source version（v2） |
| `app/api/novels.py` | 章节 CRUD；update 仅最新章正文写 outbox |
| `dagster_pipeline/graphiti_sensors.py` | active sensor：ingest + delete RunRequest |
| `dagster_pipeline/graphiti_jobs.py` | `graphiti_ingest_job` / `graphiti_delete_job` / prepare / writer_context |
| `dagster_pipeline/graphiti_assets.py` | 入图链 + `graphiti_delete_result` + `writer_context_asset` |
| `dagster_pipeline/graphiti_resources.py` | Writer `ingest_episode` / `delete_episode`（R7 remove） |
| `dagster_pipeline/all_defs.py` | 生产 resources、sensor 与 named jobs 注册 |
| `app/core/graphiti/graph_model.py` | 节点/边 Pydantic 模型 |
| `tests/test_chapter_crud.py` | 触发边界（title / 非最新 / 最新正文） |
| `tests/dagster_pipeline/test_graphiti_sensors.py` | delete → `graphiti_delete_job` |
| `tests/graphiti/test_graphiti_service.py` | 离线单测 |
| `tests/graphiti/test_neo4j_smoke.py` | network 烟测（含真实入图+检索） |

## 9. 自动入图 / 删图触发

### 9.1 写 outbox 的条件（FastAPI）

| 操作 | 写 `graphiti_change_events`？ | 下游 job |
|------|------------------------------|----------|
| **create** 章节 | 是 | `graphiti_ingest_job` |
| **update** 且 **改正文** 且该章是 `max(chapter_number)`（最新章） | 是 | `graphiti_ingest_job` |
| **update** 仅改标题 | **否**（只改 SQL） | — |
| **update** 非最新章正文 | **否** | — |
| **delete** 章节 | 是（tombstone） | `graphiti_delete_job` |
| 手动 retry `POST /api/pipeline/runs` | 是（`retry_generation++`） | `graphiti_ingest_job` |

最新章判定：该 novel 下 `max(Chapter.chapter_number)`，不信任可能漂移的 `total_chapters`。

### 9.2 source version（v2）

- 常量 / 默认：`graphiti-source-v2`（`GRAPHITI_SOURCE_VERSION_SCHEMA` /
  `Settings.graphiti_source_schema_version`）。
- 指纹含：schema/prompt/model/parser + `novel_id` / `chapter_id` /
  `chapter_number` / **content** / `deleted`。
- **`title` 不参与版本身份**（兼容参数仍接受但忽略），避免改名触发重入图。

### 9.3 Sensor → Job

- 流程：章节与 outbox 同事务 → `graphiti_change_sensor`（jobs=`ingest`+`delete`）
  → 动态分区 `v1:{novel_id}:{chapter_number}` → daemon `submit_run`。
- `operation != delete` → `graphiti_ingest_job`（run_key
  `graphiti:{partition}:{version}:retry:{gen}`）。
- `operation == delete` → `graphiti_delete_job`（run_key
  `graphiti-delete:{partition}:{version}:retry:{gen}`）。
- 同 batch 同 partition 以 **latest event_id** 为准（update 后 delete 只派 delete）。

### 9.4 删章清图（R7 对齐）

- 资产：`graphiti_delete_result`；writer：`delete_episode` →
  `GraphitiService.remove_exist_episode(group, name)`。
- 约定与入图一致：`group_id=novel_{id}`，`episode_name=str(chapter_number)`。
- 与最新章更新入图前的 **先删后写** 使用同一删除原语；幂等（无 episode 则 no-op）。
- **不**做「仅该章独有 Entity」引用计数精删；跨章实体保留。

### 9.5 其它

- **手动重试**：只写 retry outbox 并立即返回 queued。
- **无进程内旁路**；HTTP 不直接跑 LLM/Neo4j。
- **本机 daemon**：`export DAGSTER_HOME="$PWD/.dagster_home"` 后
  `./scripts/uv_run.sh dagster-daemon run -m dagster_pipeline.definitions -d "$PWD"`；
  见 `docs/runbooks/dagster-native-orchestration.md`。

## 10. 续写检索（dagster 同步占位）

- `_prepare_continuation_context` 改调 `assemble_writer_context_via_dagster`
- 该函数同步调 `dagster.materialize([writer_context_asset])` 获取 entities/relationships，systems 直接从 DB 加载
- `writer_context_asset` 当前为 **占位实现**（返回空 entities/relationships），检索逻辑后续补充
- **无 graph_ready 门控**：续写不校验入图状态，用当前图谱内容

## 11. group_id 规范（R11）

Graphiti 图分区标识：`graph_group_id(novel_id) = f"novel_{int(novel_id)}"`

- 前缀 `novel_` 防与其他业务 group 冲突
- `dagster_pipeline/graphiti_assets.py` 的 `_graph_group_id` 已对齐此格式
