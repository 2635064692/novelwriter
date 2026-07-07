# Atlas 读路径切换 graphiti 主源（图谱视图）

## 目标

世界观「图谱/关系视图」改以 Graphiti 时序图谱为主数据源：新增 graphiti 只读端点，按中心节点一跳返回节点/边（上限 50/50），**响应结构复用原 `WorldEntityResponse`/`WorldRelationshipResponse`，前端零协议改动**。手动 CRUD 仍走关系库表（双轨），本轮不做关系库→graphiti 同步。

## 范围

- 包含：
  - 新增 `GET /api/novels/{novel_id}/world/graph/nodes`（一跳，center_uuid 必填，≤50，返回 `List[WorldEntityResponse]`）
  - 新增 `GET /api/novels/{novel_id}/world/graph/edges`（一跳，center_uuid 必填，≤50，返回 `List[WorldRelationshipResponse]`）
  - 新增 `GET /api/novels/{novel_id}/world/graph/seed`（返回默认中心，`WorldEntityResponse | null`）
  - `GraphitiService` 增加 `list_graph_nodes` / `list_graph_edges` / `get_graph_seed`
  - 新增 `_map_graph_node` / `_map_graph_edge` 映射函数（graphiti 原生字段 → 原 schema，含 uuid→int 伪 id 投影 + 固定占位值）
  - 前端 StarGraph 数据源切到 `useWorldGraph`（id 仍为 number，**协议不变**）
- 不包含：
  - 改造现有 `/entities`、`/relationships` 端点（读仍查关系库，契约不变）
  - 新增任何前端响应类型（复用 `WorldEntity`/`WorldRelationship`，零前端协议对接）
  - 关系库→graphiti 同步链路（手动数据暂不显示于 graphiti 视图，已知缺口，后续任务）
  - graphiti 节点触发 CRUD（图谱视图仅展示，伪 id 不用于详情/编辑/删除）
  - writer_context_asset / 续写检索逻辑
  - 写路径（手动 CRUD 写关系库，不变）

---

## 1. 代码架构

```
┌─ 后端 (app/) ──────────────────────────────────────────────────────┐
│                                                                    │
│  app/api/world.py                                                  │
│    ├─ (现有) /entities, /relationships      ← 关系库 CRUD, 不动    │
│    └─ (新增) /graph/nodes  /graph/edges  /graph/seed  ← graphiti 只读 │
│         │   响应: WorldEntityResponse / WorldRelationshipResponse    │
│         ▼                                                          │
│  app/core/graphiti/service.py                                      │
│    ├─ (现有) search / search_chapter_in_graph / add_episode*       │
│    └─ (新增) list_graph_nodes / list_graph_edges / get_graph_seed  │
│         │                                                          │
│         ▼  driver.session (Cypher)                                 │
│  Neo4j  (group_id = "novel_{novel_id}")                            │
│                                                                    │
│  app/schemas.py  ← 复用现有 WorldEntity/WorldRelationshipResponse  │
│  app/api/world.py ← 新增 _map_graph_node / _map_graph_edge 映射     │
│                                                                    │
│  app/core/graphiti/lifecycle.py  ← GraphitiService 单例 (已存在)    │
└────────────────────────────────────────────────────────────────────┘

┌─ 前端 (web/src/) ──────────────────────────────────────────────────┐
│                                                                    │
│  components/world-model/relationships/                             │
│    ├─ RelationshipsTab.tsx   ← 视图入口, 数据源切 graphiti          │
│    ├─ StarGraph.tsx          ← 不改 (id 仍 number, 协议不变)        │
│    └─ starGraphLayout.ts     ← 不改 (buildGraph 签名不变)           │
│                                                                    │
│  hooks/world/                                                      │
│    ├─ (现有) useRelationships.ts   ← 关系库, CRUD 列表不变          │
│    └─ (新增) useWorldGraph.ts      ← graphiti /graph/* 拉取         │
│                                                                    │
│  services/api.ts   ← worldApi 增 listGraphNodes/Edges/Seed         │
│  types/api.ts      ← 不改 (复用 WorldEntity / WorldRelationship)   │
└────────────────────────────────────────────────────────────────────┘
```

**架构约束**：
- 读源双轨：`/entities`,`/relationships` = 关系库；`/graph/*` = graphiti。两套不交叉。
- **响应协议统一**：`/graph/*` 返回 `WorldEntityResponse`/`WorldRelationshipResponse`，前端零对接。
- graphiti 服务复用 `lifecycle.py` 单例（不新建客户端）。
- group_id 统一 `f"novel_{novel_id}"`（对齐 exec-plan R11 实际格式）。
- Neo4j 查询锚点：实体统一挂 `Entity` 标签（`nodes.py:335`），关系统一 `RELATES_TO`（`edges.py:231`）。

---

## 2. 逻辑流程图

```mermaid
flowchart TD
    A[用户进入图谱视图] --> B{center_uuid 已选?}
    B -- 否 --> C[GET /graph/seed]
    C --> D[返回 seed 节点 uuid<br/>最近 created_at 的 Entity]
    D --> E[设为 center_uuid]
    B -- 是 --> E
    E --> F[GET /graph/nodes?center_uuid=...]
    E --> G[GET /graph/edges?center_uuid=...]
    F --> H[≤50 节点: 中心+一跳邻居]
    G --> I[≤50 边: 中心的一跳 RELATES_TO]
    H --> J[buildGraph centerId=string]
    I --> J
    J --> K[StarGraph 渲染星型图]
    K --> L{用户点卫星节点?}
    L -- 是 --> M[新 uuid 设为 center_uuid]
    M --> F
    L -- 否 --> N[选中边 → Inspector]
```

**分支说明**：
- 首次进入无 center → 调 `/graph/seed` 取默认中心（该 group 最近创建的 Entity）。
- 切换中心 → 重拉 nodes/edges（ReactQuery key 含 center_uuid，自动失效旧缓存）。
- 截断（=50）→ 前端提示「邻居过多已截断」，不阻断交互。

---

## 3. 数据流程图

```mermaid
flowchart LR
    subgraph DB[关系库 SQLite/PG]
        WE[WorldEntity]
        WR[WorldRelationship]
    end
    subgraph Neo[Neo4j]
        EN[Entity nodes<br/>uuid/name/summary/labels]
        EE[RELATES_TO edges<br/>uuid/name/fact/source_uuid/target_uuid]
    end

    WE -- 手动 CRUD 写, 不变 --> WR
    EN -. 已知缺口: 手动数据未同步 .-> WE

    UI_CRUD[CRUD 列表/表单] -->|GET /entities /relationships| WE
    UI_GRAPH[图谱视图 StarGraph] -->|GET /graph/* center_uuid| EN
    EN --> EE
```

**数据流约束**：
- graphiti 视图**只读 Neo4j**，不读关系库；CRUD 视图**只读关系库**，不读 Neo4j。
- 写路径单向流入关系库，graphiti 仅由「正文入图」(独立任务) 填充。
- 「手动实体不在图谱视图」= 本轮已知缺口，不修。

---

## 4. 函数 + 入参 + 响应 协议伪代码 与方法级注释

### 4.1 后端

#### `GraphitiService.list_graph_nodes`

```python
async def list_graph_nodes(
    self,
    group_id: str,           # "novel_{novel_id}"
    center_uuid: str,        # 中心节点 uuid, 必填
    limit: int = 50,         # 硬上限 50
) -> list[dict]:
    """一跳邻居节点查询：返回中心节点 + 其直接邻居，去重，截断至 limit。

    锚点: Entity 标签 + group_id + uuid 精确匹配中心。
    OPTIONAL MATCH 保证孤立中心也能返回自身。
    UNWIND + DISTINCT 去重(中心可能在邻居集合内重复)。
    """
    query = """
    MATCH (c:Entity {group_id: $gid, uuid: $cuid})
    OPTIONAL MATCH (c)-[:RELATES_TO]-(n:Entity)
    WITH collect(DISTINCT c) + collect(DISTINCT n) AS ns
    UNWIND ns AS x
    WITH DISTINCT x AS n WHERE n IS NOT NULL
    RETURN n.uuid AS uuid, n.name AS name, labels(n) AS labels, n.summary AS summary
    LIMIT $limit
    """
    # session 模式对齐 service.py:177 search_chapter_in_graph
    async with self.graphiti.driver.session(database=DEFAULT_DATABASE) as s:
        r = await s.run(query, gid=group_id, cuid=center_uuid, limit=limit)
        return await r.data()
```
- **入参**: `group_id:str`, `center_uuid:str`, `limit:int=50`
- **响应**: `list[dict]`，元素 `{uuid, name, labels, summary}`

#### `GraphitiService.list_graph_edges`

```python
async def list_graph_edges(
    self,
    group_id: str,
    center_uuid: str,
    limit: int = 50,
) -> list[dict]:
    """一跳边查询：中心节点参与的所有 RELATES_TO 边。

    无向匹配 (c)-[e]-(n) 覆盖出边+入边。
    startNode/endNode 取方向, source_uuid 始终为 startNode。
    """
    query = """
    MATCH (c:Entity {group_id: $gid, uuid: $cuid})-[e:RELATES_TO]-(n:Entity)
    RETURN DISTINCT e.uuid AS uuid, e.name AS name, e.fact AS fact,
           startNode(e).uuid AS source_uuid, endNode(e).uuid AS target_uuid
    LIMIT $limit
    """
    async with self.graphiti.driver.session(database=DEFAULT_DATABASE) as s:
        r = await s.run(query, gid=group_id, cuid=center_uuid, limit=limit)
        return await r.data()
```
- **入参**: `group_id:str`, `center_uuid:str`, `limit:int=50`
- **响应**: `list[dict]`，元素 `{uuid, name, fact, source_uuid, target_uuid}`

#### `GraphitiService.get_graph_seed`

```python
async def get_graph_seed(self, group_id: str) -> dict | None:
    """默认中心：该 group 最近 created_at 的 Entity, 供视图首次进入。

    无节点时返回 None (端点转 404 或空)。
    """
    query = """
    MATCH (n:Entity {group_id: $gid})
    RETURN n.uuid AS uuid, n.name AS name, labels(n) AS labels, n.summary AS summary
    ORDER BY n.created_at DESC LIMIT 1
    """
    async with self.graphiti.driver.session(database=DEFAULT_DATABASE) as s:
        r = await s.run(query, gid=group_id)
        data = await r.data()
        return data[0] if data else None
```
- **入参**: `group_id:str`
- **响应**: `dict | None`，`{uuid, name, labels, summary}`

#### 端点 `GET /graph/nodes`

```python
@router.get("/graph/nodes", response_model=List[GraphNodeResponse])
async def list_graph_nodes_ep(
    novel_id: int,
    center_uuid: str,                                   # query, 必填
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user_or_default),
):
    """图谱节点只读端点。center_uuid 缺失 → 422。"""
    _get_novel(novel_id, db)                            # 鉴权 + novel 存在性
    raw = await graphiti_service.list_graph_nodes(      # 单例, lifecycle.py
        f"novel_{novel_id}", center_uuid, limit=50)
    return [_map_node(n) for n in raw]                  # labels → entity_type
```
- **入参**: path `novel_id:int`; query `center_uuid:str`
- **响应**: `200 List[GraphNodeResponse]`; `404` novel 不存在; `422` center_uuid 缺失
- **`_map_node`**: `entity_type = next((l for l in labels if l != "Entity"), "")`

#### 端点 `GET /graph/edges`

```python
@router.get("/graph/edges", response_model=List[GraphEdgeResponse])
async def list_graph_edges_ep(
    novel_id: int,
    center_uuid: str,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user_or_default),
):
    """图谱边只读端点, 与 nodes 同 center_uuid 配套拉取。"""
    _get_novel(novel_id, db)
    raw = await graphiti_service.list_graph_edges(
        f"novel_{novel_id}", center_uuid, limit=50)
    return [GraphEdgeResponse(**e) for e in raw]
```
- **入参/响应**: 同 nodes, schema 换 `GraphEdgeResponse`

#### 端点 `GET /graph/seed`

```python
@router.get("/graph/seed", response_model=GraphSeedResponse | None)
async def get_graph_seed_ep(
    novel_id: int,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user_or_default),
):
    """默认中心节点, 视图首次进入用。无节点返回 null。"""
    _get_novel(novel_id, db)
    raw = await graphiti_service.get_graph_seed(f"novel_{novel_id}")
    return _map_node(raw) if raw else None
```

#### Schema (`app/schemas.py`)

```python
class GraphNodeResponse(BaseModel):
    uuid: str
    name: str
    entity_type: str          # labels 去除 "Entity" 后首项
    summary: str = ""

class GraphEdgeResponse(BaseModel):
    uuid: str
    name: str                 # 关系类型名, e.g. "IS_RELATED_TO"
    fact: str                 # 边展示文本
    source_uuid: str
    target_uuid: str

class GraphSeedResponse(GraphNodeResponse):
    pass
```

### 4.2 前端

#### `useWorldGraph(novelId, centerUuid)` — `hooks/world/useWorldGraph.ts`

```ts
/** 并行拉取一跳节点+边, center_uuid 变化自动重拉。enabled 受 centerUuid 控制。 */
export function useWorldGraph(novelId: number, centerUuid: string | null) {
  const nodes = useQuery({
    queryKey: ['graph', 'nodes', novelId, centerUuid],
    queryFn: () => worldApi.listGraphNodes(novelId, centerUuid!),
    enabled: !!centerUuid,
  })
  const edges = useQuery({
    queryKey: ['graph', 'edges', novelId, centerUuid],
    queryFn: () => worldApi.listGraphEdges(novelId, centerUuid!),
    enabled: !!centerUuid,
  })
  return { nodes: nodes.data ?? [], edges: edges.data ?? [], isLoading: nodes.isLoading || edges.isLoading }
}
```
- **入参**: `novelId:number`, `centerUuid:string|null`
- **响应**: `{nodes:GraphNode[], edges:GraphEdge[], isLoading:boolean}`

#### `buildGraph(centerId, edges, nodeMap, selectedEdgeUuid)` — `starGraphLayout.ts`

```ts
/** 星型布局: 中心 + 一跳卫星。id 由 number 改 string(uuid)。
 *  edges 用 source_uuid/target_uuid。其余几何逻辑不变(极坐标均分, 动态半径)。 */
export function buildGraph(
  centerId: string,                                   // ← number → string
  edges: GraphEdge[],
  nodeMap: Map<string, GraphNode>,
  selectedEdgeUuid: string | null = null,
): { nodes: Node<StarNodeData>[]; edges: Edge[] } { /* ... */ }
```
- **入参**: `centerId:string`, `edges:GraphEdge[]`, `nodeMap:Map<string,GraphNode>`, `selectedEdgeUuid:string|null`
- **响应**: `{nodes:Node[], edges:Edge[]}`
- **改动点**: `r.source_id/target_id` → `r.source_uuid/target_uuid`; `Number(node.id)` → `node.id`; `selectedRelId` → `selectedEdgeUuid`

#### `RelationshipsTab.tsx` 视图入口

```tsx
// centerId: number → centerUuid: string | null
// 首次 centerUuid=null → 调 useWorldGraphSeed 拉默认 → 设 state
// onSelectEntity(id:number) → onSelectNode(uuid:string)
const [centerUuid, setCenterUuid] = useState<string | null>(null)
const seed = useWorldGraphSeed(novelId)                // GET /graph/seed
useEffect(() => { if (!centerUuid && seed.data) setCenterUuid(seed.data.uuid) }, [seed.data, centerUuid])
const { nodes, edges, isLoading } = useWorldGraph(novelId, centerUuid)
// <StarGraph centerId={centerUuid} edges={edges} nodeMap={nodeMap} onSelectNode={setCenterUuid} ... />
```

### 4.3 函数矩阵列表

| 层 | 函数/方法 | 入参 | 响应 | 职责 |
|------|------|------|------|------|
| Service | `list_graph_nodes` | `group_id:str, center_uuid:str, limit=50` | `list[{uuid,name,labels,summary}]` | 一跳邻居节点 Cypher |
| Service | `list_graph_edges` | `group_id:str, center_uuid:str, limit=50` | `list[{uuid,name,fact,source_uuid,target_uuid}]` | 一跳边 Cypher |
| Service | `get_graph_seed` | `group_id:str` | `dict\|None` | 默认中心节点 |
| API | `list_graph_nodes_ep` | `novel_id, center_uuid` | `List[GraphNodeResponse]` | nodes 端点 |
| API | `list_graph_edges_ep` | `novel_id, center_uuid` | `List[GraphEdgeResponse]` | edges 端点 |
| API | `get_graph_seed_ep` | `novel_id` | `GraphSeedResponse\|None` | seed 端点 |
| Helper | `_map_node` | `raw:dict` | `GraphNodeResponse` | labels→entity_type |
| Schema | `GraphNodeResponse` | — | `{uuid,name,entity_type,summary}` | 节点响应契约 |
| Schema | `GraphEdgeResponse` | — | `{uuid,name,fact,source_uuid,target_uuid}` | 边响应契约 |
| Hook | `useWorldGraph` | `novelId, centerUuid` | `{nodes,edges,isLoading}` | 前端图谱数据 |
| Hook | `useWorldGraphSeed` | `novelId` | `{data:GraphNode\|null}` | 默认中心 |
| Layout | `buildGraph` | `centerId:str, edges, nodeMap, selectedEdgeUuid` | `{nodes,edges}` | 星型布局(id 泛化) |
| View | `RelationshipsTab` | `novelId` | JSX | 视图入口, center 切 uuid |

---

## 5. 测试脚本维度

| 维度 | 范围 | 工具 | 用例 |
|------|------|------|------|
| **Service 单测** | `list_graph_nodes/edges/seed` Cypher 正确性 | pytest + mock driver | (1) 中心+邻居去重；(2) 孤立中心返回自身；(3) LIMIT 50 截断；(4) labels→entity_type 去 "Entity"；(5) seed 取最近 created_at；(6) 空图返回 None/[] |
| **API 单测** | 3 端点契约 | pytest + TestClient + mock service | (7) center_uuid 缺失→422；(8) novel 不存在→404；(9) 响应 schema 字段完整；(10) limit 恒 50 不受 query 影响 |
| **回归** | 现有 CRUD 零改动 | pytest | (11) `/entities`,`/relationships` 全套既有用例保持绿 |
| **Cypher 烟测** | 真实 Neo4j | pytest `-m network` | (12) 入图某章→一跳查询返回正确节点/边；(13) 多邻居截断=50 |
| **前端单测** | buildGraph id 泛化 | vitest | (14) `centerId:string` 布局正确；(15) `source_uuid/target_uuid` 连边正确；(16) 截断提示渲染 |
| **前端集成** | 视图入口 | playwright e2e | (17) 首次进入→seed→渲染；(18) 点卫星节点→切中心→重拉；(19) 选边→Inspector |
| **性能** | 一跳延迟 | 手工 + 计时 | (20) Neo4j P95 < ~300ms (一跳+LIMIT 50) |

**新增测试文件**：
- `tests/graphiti/test_graph_read_service.py` — Service 单测 (mock driver)
- `tests/api/test_world_graph.py` — API 单测
- `web/src/__tests__/buildGraph.test.ts` 扩展 — id 泛化用例
- `web/e2e/integration/world-graph.spec.ts` — e2e

**命令**：
```bash
uv run pytest tests/graphiti/test_graph_read_service.py tests/api/test_world_graph.py tests/graphiti/ tests/test_context_assembly.py
uv run pytest -m network   # Neo4j 烟测, 手动
cd web && pnpm test buildGraph && pnpm e2e world-graph
```

---

## 6. 关键决策 / 约束集

1. **新增端点而非原地改造**：规避 graphiti `uuid` ↔ 关系库 `int id` 映射破坏 CRUD 契约。
2. **一跳按需 + LIMIT 50**：从根规避全量拉取性能压力（比原关系库全量路径更优）。
3. **写仍走关系库**：手动 CRUD 不变；接受「手动数据暂不在 graphiti 视图」缺口，同步链路后续任务。
4. **不关注 visibility/status/attributes**：graphiti 视图字段从简。
5. **group_id = `novel_{novel_id}`**：对齐 exec-plan 实际格式。
6. **查询锚点**：`Entity` 标签 + `RELATES_TO` 关系（graphiti 内部统一）。
7. **seed 端点**：解决视图首次进入的默认 center 问题。

## 风险

- 风险：中心节点 uuid 来源（视图首次进入）→ 缓解：新增 `/graph/seed` 端点。
- 风险：50 截断致高中心度视图不全 → 缓解：前端截断提示；后续可分页/折叠。
- 风险：手动实体在 graphiti 视图不可见（已知缺口）→ 缓解：双轨期可接受；后续补同步任务。
- 风险：Neo4j 查询延迟挂图谱视图同步路径 → 缓解：一跳+LIMIT 50 控量；ReactQuery 缓存。

## 进度记录

- [x] 需求探索与边界收敛
- [x] 方案设计（本文档, 六维度）
- [ ] 方案评审（待用户确认）
- [ ] 分阶段实现
- [ ] 验证与收尾

## 决策记录

- 2026-07-07：图谱展示以 graphiti 为主，关系库退为手动补录双轨。推翻 `graphiti-knowledge-integration.md` 第 51/86 行读源边界（写路径不变，读新增 graphiti 端点）。
- 2026-07-07：新增端点而非原地改造，规避 uuid↔int id 映射破坏 CRUD 契约。
- 2026-07-07：一跳按需 + 上限 50，规避全量拉取性能压力。
- 2026-07-07：新增 `/graph/seed` 解决视图首次进入默认 center。
