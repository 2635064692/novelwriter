# World Graph Catalog 分页 — 后端设计

> Change ID: `graph-catalog-pagination`  
> 依据：`requirements.md`（用户已确认）+ Codex architect 分析 + 前端消费视角

## 1. 现状

| 层 | 现状 |
|---|---|
| HTTP | `GET .../graph/catalog` → `List[GraphEntityOut]`，固定 `limit=500` |
| Service | `list_graph_catalog(group_id, limit)`，`ORDER BY n.created_at DESC` |
| 前端 | `useWorldGraphCatalog` 全量拉取；`EntityNavigator` 本地 filter/sort |
| Copilot | `list_entities(limit)` 调同一 service，返回 list |
| 点读 | `get_node_by_uuid` 已存在，**未**暴露 HTTP |
| 章节键 | 入图 `Episodic.name = str(chapter_number)`；关联类型 `MENTIONS` |

## 2. 架构决策

### 2.1 分页

**Keyset / opaque cursor**，全序：

```text
episode_sort_key DESC, entity_uuid ASC
episode_sort_key = max(关联有效 Episodic 的 chapter_number)
无有效 Episodic → episode_sort_key = -1（排在所有正常章节之后）
```

- 多章关联实体：取 **最大** 章节号（最近出场优先）。
- 有效章节：`Episodic.name` 纯数字；非数字/空/无关联 → `-1`。
- 关联查询：`(episode:Episodic {group_id})-[:MENTIONS]->(n:Entity)`（Graphiti 标准边；实现时以只读探测为准，可回退任意边 `-[*1]-` 若历史数据不一致）。

### 2.2 拒绝方案

| 方案 | 原因 |
|---|---|
| offset/page | 并发入图易漏/重，深页成本高 |
| `Entity.created_at` | 非章节语义 |
| `Entity.chapter` | 多数类型无可靠字段 |
| 裸数组兼容 | 无法表达 `has_more`；需求接受破坏性变更 |
| 快照隔离 | 需求允许近似一致 |

### 2.3 前端消费视角（契约约束）

| 需求 | API 要求 |
|---|---|
| Infinite scroll | `next_cursor` + `has_more`；末页 `null/false` |
| 搜索/类型芯片 | 服务端 `q` / `entity_type`；改过滤必须 **重置 cursor** |
| 选中态 / 深链 | 独立点读 `GET .../graph/entities/{uuid}`，不依赖 catalog 已加载页 |
| 失败保留列表 | 客户端责任；API 保持幂等 keyset |
| 默认 50、不可调 | **不暴露** `limit` Query；忽略客户端自带 limit |
| 累积去重 | 响应可含并发导致的边界重复；前端按 `id` 去重 |
| React Query | `useInfiniteQuery`；queryKey 含 `novelId,q,entity_type` |

---

## 3. API 契约

### 3.1 Catalog 分页

```http
GET /api/novels/{novel_id}/world/graph/catalog
```

**Query**

| 参数 | 类型 | 默认 | 约束 |
|---|---|---|---|
| `cursor` | string \| omit | null | opaque，max 512 |
| `q` | string \| omit | null | strip 后 name 子串匹配，max 100 |
| `entity_type` | string \| omit | null | 业务类型精确匹配，max 64 |

**不暴露 `limit`。** 固定 page_size=50。

**`q` 语义**：`toLower(name) CONTAINS toLower(q)`，**不**匹配 summary。

**`entity_type`**：与投影业务类型精确匹配；无已知标签 → `Other`。

**200 响应** `GraphCatalogPage`：

```json
{
  "items": [ /* GraphEntityOut × ≤50 */ ],
  "next_cursor": "eyJ2Ijox..." | null,
  "has_more": true | false
}
```

空/末页：`items=[]` 或不足 50，`next_cursor=null`，`has_more=false`。

**错误**

| HTTP | code | 场景 |
|---|---|---|
| 401/403 | 现有 | 鉴权 |
| 404 | 现有 | novel 不存在 |
| 422 | `invalid_graph_catalog_cursor` | 游标损坏 / 版本 / group / 过滤指纹不匹配 |
| 422 | validation | 参数超长 |
| 503 | `graph_unavailable` | Graphiti/Neo4j 失败（不泄露驱动细节） |

### 3.2 Entity 点读（R8）

```http
GET /api/novels/{novel_id}/world/graph/entities/{entity_uuid}
→ GraphEntityOut | 404 graph_entity_not_found
```

复用 `get_node_by_uuid`；**不用** `/graph/nodes?center_uuid=`（一跳邻居语义）。

---

## 4. 数据模型

```python
# app/schemas.py
class GraphCatalogPage(BaseModel):
    items: list[GraphEntityOut]
    next_cursor: str | None = None
    has_more: bool

# service 层（不依赖 HTTP schema）
@dataclass(frozen=True)
class GraphCatalogPageResult:
    items: list[dict[str, Any]]  # uuid/name/labels/entity_type/summary/episode_sort_key
    next_cursor: str | None
    has_more: bool

@dataclass(frozen=True)
class GraphCatalogCursor:
    episode_sort_key: int
    entity_uuid: str
```

`GraphEntityOut` **不变**。`_map_graph_node` 优先 `raw["entity_type"]`，否则从 labels 推导。

### Cursor payload（URL-safe Base64 JSON）

```json
{ "v": 1, "g": "novel_123", "f": "<sha256 q+entity_type>", "e": 42, "u": "<uuid>" }
```

- `g` 绑定 group，防跨小说。
- `f` 过滤指纹：改 `q`/`entity_type` 后旧 cursor → 422。
- 严格校验；失败 → `GraphCatalogCursorError` → 422。
- 首版无 HMAC（不能突破授权；篡改最多乱序）。

---

## 5. 核心 Cypher（伪代码）

```cypher
MATCH (n:Entity {group_id: $group_id})
WHERE n.uuid IS NOT NULL AND n.uuid <> ''
  AND ($q IS NULL OR toLower(coalesce(n.name,'')) CONTAINS $q_normalized)

WITH n,
     coalesce(head([t IN $known_entity_types WHERE t IN labels(n)]), 'Other') AS entity_type
WHERE $entity_type IS NULL OR entity_type = $entity_type

OPTIONAL MATCH (episode:Episodic {group_id: $group_id})-[:MENTIONS]->(n)
WITH n, entity_type,
     max(CASE WHEN toString(episode.name) =~ '^[0-9]+$'
              THEN toInteger(toString(episode.name)) ELSE null END) AS latest_ep
WITH n, entity_type, coalesce(latest_ep, -1) AS episode_sort_key
WHERE $cursor_episode IS NULL
   OR episode_sort_key < $cursor_episode
   OR (episode_sort_key = $cursor_episode AND n.uuid > $cursor_uuid)

RETURN n.uuid AS uuid, coalesce(n.name,'') AS name, labels(n) AS labels,
       entity_type, coalesce(n.summary,'') AS summary, episode_sort_key
ORDER BY episode_sort_key DESC, uuid ASC
LIMIT $fetch_limit   // page_size + 1
```

```python
has_more = len(rows) > page_size
items = rows[:page_size]
next_cursor = encode(last item) if has_more else None
```

`known_entity_types` 固定顺序，例如：`Character, Event, Faction, Skill, Item, Location, Concept`（与 graph_model / 现有投影对齐，实现时以代码清单为准）。

---

## 6. Service / Copilot

```python
async def list_graph_catalog(
    self,
    group_id: str,
    *,
    cursor: str | None = None,
    q: str | None = None,
    entity_type: str | None = None,
    page_size: int = 50,  # 内部用；HTTP 永不转发客户端 limit
) -> GraphCatalogPageResult:
    effective = max(1, min(int(page_size), 50))
```

**Copilot**：保留 `list_entities(limit) -> list[GraphEntityView]` 签名；内部循环分页累积（`page_size=min(50, remaining)`），UUID 去重，顺序自然对齐章节倒序。**不**在 service 双轨维护旧 list 方法。

---

## 7. 性能与一致性

| 项 | 策略 |
|---|---|
| 索引 | 幂等确认 `Entity(group_id,uuid)`、`Episodic(group_id,name)`；不在请求路径 CREATE |
| 扫描成本 | 排序键运行时聚合；首版可接受；P95 恶化再物化 `latest_episode_number`（写路径，本版不做） |
| 并发 | 近似一致；前端 UUID 去重；过滤重置后全量重拉 |
| 观测 | 耗时、是否带 q/type/cursor、无章节实体计数 |

---

## 8. 发版

1. 同制品前后端一起发：envelope + infinite query + e2e mock。  
2. **不**做裸数组兼容分支。  
3. 回滚必须整体回滚。  
4. OpenAPI / history 注明破坏性变更。

---

## 9. 测试要点（摘要）

- Cursor 编解码 / 指纹 / group 校验  
- 章节数字序（10 > 9）、同章 uuid、多章 max、无 Episodic 垫底  
- 50/51 条 has_more、空图终止、page_size 硬顶  
- `q` 仅 name；`entity_type`/`Other`  
- API envelope、非法 cursor 422、图故障 503  
- 点读 200/404/422  
- Copilot `list_entities(10|80|0)` 无死循环、顺序、去重  

---

## 10. 文件归属（实施）

| 文件 | 变更 |
|---|---|
| `app/schemas.py` | `GraphCatalogPage` |
| `app/core/graphiti/service.py` | 分页查询 + cursor 编解码 |
| `app/api/world.py` | catalog ep + entity 点读 ep |
| `app/core/copilot/graph_read.py` | list_entities 循环分页 |
| `tests/...` | API / service / copilot |
| `web/src/types/api.ts` | `GraphCatalogPage` |
| `web/src/services/api.ts` | `listGraphCatalog` params + 点读 |
| `web/src/hooks/world/useWorldGraph.ts` | infinite query + entity 点读 |
| `web/src/components/atlas/entities/EntityNavigator.tsx` | 滚动加载 + 服务端过滤 |
| e2e mock | envelope |
