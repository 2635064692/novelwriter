# Atlas 图谱视图切换 Graphiti 只读主源

## 诉求

世界观「图谱/关系视图」改以 Graphiti（Neo4j）为主数据源：新增 graph 只读端点，按中心节点一跳返回节点/边（上限 50/50）。

图谱源切换期临时产品约束：节点（entity）与关系（relationship）**仅允许查看**——后端硬拦其增/改/删及 status 变更；Copilot 采纳（apply）不得将实体/关系类建议写入关系库。

## 协议裁决

采用 **Path A + Wire1**（用户裁决，唯一路径）：
- HTTP 响应元素复用 `WorldEntityResponse` / `WorldRelationshipResponse`（伪 `id: int` 投影）
- Wire1 包装 `Graph*Payload`：`items` + `uuid_by_id`（仅 graph 读路径）
- 前端 `StarGraph` / `buildGraph` 签名与字段语义**零改动**（id 始终 number）
- 废弃 Path B（`GraphNodeResponse` uuid 字符串 + `buildGraph(centerId: string)`）
- Neo4j uuid 不进 World* 字段，仅在 query `center_uuid` 与 Wire1 旁路出现

## 主要改动

### 后端

- `app/schemas.py`：新增 `GraphEntitiesPayload` / `GraphRelationshipsPayload` / `GraphSeedPayload`（Wire1）。
- `app/core/graphiti/service.py`：`GraphitiService` 新增 `list_graph_nodes` / `list_graph_edges` / `get_graph_seed`，Cypher 锚点 `Entity` + `RELATES_TO`，`group_id=novel_{id}`，一跳 + LIMIT 50，复用单例 driver + `DEFAULT_DATABASE`。
- `app/api/world.py`：
  - `_pseudo_id`（zlib.crc32 确定性正 int）+ `_map_graph_node` / `_map_graph_edge`（raw → World*Response，伪 id + 占位）。
  - `GET /graph/nodes|edges|seed`（`response_model=Graph*Payload`，center_uuid 必填，空图 seed 返 null）。
  - `_reject_if_entity_rel_writes_disabled()` 注入 §0.6.2 全部 14 个写 handler（entity/relationship 增改删 + confirm/reject + attributes）。
- `app/config.py`：`world_entity_rel_writes_enabled: bool = False`（默认关）。
- `app/core/copilot/apply.py`：`_execute_apply_action` 对 `create/update_entity|relationship`（及嵌套 attribute）短路 → 403 + `world_entity_rel_writes_disabled`；不拦 system。

### 前端

- `web/src/types/api.ts`：新增 graph 客户端 Payload 类型（不改 World* 字段）。
- `web/src/services/api.ts`：`worldApi.listGraphNodes/Edges/Seed`。
- `web/src/hooks/world/useWorldGraph.ts`（新）：`useWorldGraph` / `useWorldGraphSeed`，内部维护 id→uuid 旁路（`uuidOf`）。
- `web/src/components/world-model/relationships/RelationshipsTab.tsx`：数据源切 graphiti；centerId 仍 number；卫星点击 → `uuidOf` → `setCenterUuid` 重拉。

### 测试

- `tests/graphiti/test_graph_read_service.py`（10）、`tests/api/test_world_graph.py`（9）、`tests/api/test_world_entity_rel_write_gate.py`（W1-W6，6）。
- `web/src/__tests__/buildGraph.test.ts`（8/8 number id 回归）、`web/e2e/integration/world-graph.spec.ts`（route-mocked e2e）。

## 设计动机

- **新增端点而非改造 `/entities`**：读源双轨，CRUD 契约不被 uuid 污染；伪 int id 让前端零协议对接。
- **门闩范围严格冻结 = §0.6.2 + Copilot entity/rel apply**：止血图谱源切换期关系库与 Neo4j 分叉；不扩 systems/bootstrap/generate/worldpack（已知缺口，另开任务）。
- **一跳 + LIMIT 50**：规避全量拉取性能压力。

## 已知缺口

- 关系库 → graphiti 同步未做（手动实体不在图谱视图）。
- bootstrap/generate/worldpack 仍可间接写实体/关系（门闩未覆盖）。

## 关键文件

- `app/api/world.py`、`app/core/graphiti/service.py`、`app/schemas.py`、`app/config.py`、`app/core/copilot/apply.py`
- `web/src/hooks/world/useWorldGraph.ts`、`web/src/components/world-model/relationships/RelationshipsTab.tsx`
- 方案文档：`docs/exec-plans/active/atlas-graphiti-read-source.md`
