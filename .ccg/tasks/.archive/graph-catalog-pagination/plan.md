# graph catalog 按需分页 + 前端滚动检索 — Plan

> Change ID: `graph-catalog-pagination`  
> 边界：`requirements.md`（已闭合）  
> 设计细节：`backend-design.md`（待 HARD STOP 确认）

---

## 1. 目标 / 范围 / 非目标

- **目标**
  1. `GET .../world/graph/catalog` 改为 keyset 分页 envelope，固定每页 50，防全量带宽爆炸。
  2. 排序：Episodic 章节倒序（`max(chapter_number)`）+ 同键 `uuid ASC`；无有效章节垫底 `-1`。
  3. 服务端 `q` / `entity_type` 过滤；前端 EntityNavigator 滚动续页 + 过滤重置。
  4. 单实体点读 HTTP，选中/深链不依赖已加载 catalog。
  5. Copilot `list_entities(limit)` 对外签名不变，内部走分页且序对齐。
- **范围**
  - 后端：`schemas` / `graphiti.service` / `world` API / `copilot.graph_read` + 测试
  - 前端：`types` / `api` / `useWorldGraph` / `EntityNavigator` 及相关消费与 e2e mock
  - 同制品破坏性发版（裸数组 → envelope）
- **非目标**
  - `/graph/nodes`、`/graph/edges` 改造；图布局算法；写路径/入图；物化 `latest_episode_number`；客户端可调 page size；Copilot 业务改版

---

## 2. 代码架构（仅本次 touch 层级）

| 层 | 路径 | 新/改 | 职责 |
|----|------|-------|------|
| Schema | `app/schemas.py` | 改 | `GraphCatalogPage` envelope |
| Graph service | `app/core/graphiti/service.py` | 改 | keyset 查询、cursor 编解码、page_size 硬顶 |
| HTTP world | `app/api/world.py` | 改 | catalog 分页 ep + entity 点读 ep；错误映射 |
| Copilot read | `app/core/copilot/graph_read.py` | 改 | `list_entities` 循环分页累积 |
| FE types | `web/src/types/api.ts` | 改 | `GraphCatalogPage` |
| FE client | `web/src/services/api.ts` | 改 | catalog 参数 + 点读 |
| FE hooks | `web/src/hooks/world/useWorldGraph.ts` | 改 | infinite query + entity 点读 |
| FE UI | `web/src/components/atlas/entities/EntityNavigator.tsx`（及 Atlas/Copilot 适配） | 改 | 滚动加载、服务端过滤、失败保留 |
| Tests | `tests/**` + web e2e mock | 新/改 | cursor/API/copilot/前端契约 |

```text
Browser EntityNavigator
  → useInfiniteQuery(q, entity_type, cursor)
  → GET /graph/catalog
  → list_graph_catalog (Cypher MENTIONS + keyset)
  → GraphCatalogPage

Selected entity
  → GET /graph/entities/{uuid}
  → get_node_by_uuid

Copilot list_entities(limit)
  → loop list_graph_catalog(page_size≤50)
  → list[GraphEntityView]
```

---

## 3. 逻辑活动图

```mermaid
flowchart TD
  A["catalog ep: cursor/q/entity_type"] --> B{"cursor 合法?"}
  B -->|否| C["422 invalid_graph_catalog_cursor"]
  B -->|是/null| D["Cypher: filter q/type → max(Episodic 章号) → keyset LIMIT n+1"]
  D --> E{"rows > page_size?"}
  E -->|是| F["encode next_cursor, has_more=true"]
  E -->|否| G["next_cursor=null, has_more=false"]
  F --> H["200 GraphCatalogPage"]
  G --> H
  I["Copilot list_entities(limit)"] --> J["loop catalog pages, UUID 去重累积"]
  J --> K{"累满 limit 或无 next_cursor?"}
  K -->|否| J
  K -->|是| L["返回 list[GraphEntityView]"]
```

> 点读 `GET /graph/entities/{uuid}` 逻辑简单（`get_node_by_uuid` → 200/404），见 §5 与 6.A。

---

## 4. 数据活动图

```mermaid
flowchart LR
  N[(Entity nodes)] --> Q["filter q / entity_type"]
  EP[(Episodic MENTIONS)] --> M["max numeric name → episode_sort_key"]
  Q --> R["row: uuid name type summary sort_key"]
  M --> R
  R --> S["ORDER sort_key DESC, uuid ASC LIMIT n+1"]
  S --> ENV["GraphCatalogPage: items+next_cursor+has_more"]
  ENV --> FE["infinite list + id 去重"]
  UUID["entity uuid"] --> POINT["get_node_by_uuid"] --> OUT["GraphEntityOut / 404"]
```

---

## 5. 接口协议

| 方法/路径 | 请求 | 响应 | 错误/兼容 | 修改上下文 |
|-----------|------|------|-----------|------------|
| `GET /api/novels/{id}/world/graph/catalog` | Query `cursor?` `q?` `entity_type?`（无 limit） | `GraphCatalogPage` | 422 cursor；503 图不可用；**破坏** 裸数组→envelope | 全量 500 带宽爆炸，需滚动续页 |
| `GET /api/novels/{id}/world/graph/entities/{uuid}` | path uuid | `GraphEntityOut` | 404 not found；422 非法 uuid；**新增** | 分页后选中/深链不能依赖整表 |

---

## 6. 逻辑细节

### 6.A 总览（薄 · 全量 touch）

| # | 函数 | 文件 | 新/改 | 动机一句 | 核心? |
|---|------|------|------|----------|------|
| 6.1 | `GraphCatalogPage` | `app/schemas.py` | 新 | catalog 分页 envelope 契约 | 否 |
| 6.2 | `_encode_catalog_cursor` / `_decode_catalog_cursor` | `service.py` | 新 | 稳定 keyset 游标 + 过滤指纹 | 是 |
| 6.3 | `list_graph_catalog` | `service.py` | 大改 | 章节序 keyset 分页替代 created_at 全量 | 是 |
| 6.4 | `list_graph_catalog_ep` | `world.py` | 大改 | HTTP 固定 50 + 参数/错误映射 | 否 |
| 6.5 | `get_graph_entity_ep` | `world.py` | 新 | 点读暴露，选中/深链不依赖整表 | 否 |
| 6.6 | `_map_graph_node` | `world.py` | 改 | 优先 `entity_type` 字段，避免标签序抖动 | 否 |
| 6.7 | `CopilotGraphReadGateway.list_entities` | `graph_read.py` | 改 | 签名不变、内部分页累积 | 是 |
| 6.8 | `listGraphCatalog` / `getGraphEntity` | `web/src/services/api.ts` | 改/新 | 客户端契约（无 limit 参数） | 否 |
| 6.9 | `useWorldGraphCatalog` | `useWorldGraph.ts` | 改 | infinite query 续页 | 否 |
| 6.10 | `useWorldGraphEntity` | `useWorldGraph.ts` | 改 | 点读不依赖 catalog 页 | 否 |
| 6.11 | `EntityNavigator` | `EntityNavigator.tsx` | 改 | 滚动 + 服务端过滤 + 失败保留 | 是 |

**非核心要点**（thin 映射契约，详情见 §5）：
- `GraphCatalogPage`：`items: list[GraphEntityOut]` + `next_cursor: str|None` + `has_more: bool`；`has_more=false ⇔ next_cursor is None`。
- `list_graph_catalog_ep`：鉴权 + `_get_novel` 后调 service；`GraphCatalogCursorError→422`、`GraphitiServiceError→503`；**不**接受/转发客户端 limit。
- `get_graph_entity_ep`：`get_node_by_uuid`；跨 group 当 not found → 404；uuid 非法 → 422。
- `_map_graph_node`：优先 `raw["entity_type"]`，否则按已知标签清单从 `labels(n)` 推导，无匹配 → `Other`。
- `listGraphCatalog/getGraphEntity`：拼 query（无 limit）；`useWorldGraphCatalog` queryKey 含 `novelId,q,entity_type`；`useWorldGraphEntity` 点读 `enabled=!!uuid`。

---

### 6.B 核心深描

#### 6.2 `_encode_catalog_cursor` / `_decode_catalog_cursor` — 核心

- **白话**：catalog 续页游标由 service 层编解码。encode 把当前页最后一项的 `(episode_sort_key, uuid)` 连同 group_id 与过滤指纹压成 URL-safe Base64 JSON。decode 还原后必须校验版本、group、过滤指纹——任一不符即视为游标失效。目的是 `q`/`entity_type` 变更后旧游标必须作废，避免在新结果集上读到错位的页。
- **契约**：encode 入 `(group_id, filter_fingerprint, episode_sort_key, entity_uuid)` → `str`；decode 入 `(token, expected_group, expected_fingerprint)` → `GraphCatalogCursor`。错误不变量：decode 任何结构/版本/group/指纹不符 → `raise GraphCatalogCursorError`，**绝不**返回脏数据进 Cypher。
- **伪代码**：
```python
def _encode_catalog_cursor(group_id, fp, e, u):
    payload = {"v": 1, "g": group_id, "f": fp, "e": e, "u": u}
    raw = json.dumps(payload, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

def _decode_catalog_cursor(token, expect_g, expect_f):
    try:
        raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
        d = json.loads(raw)
    except Exception:
        raise GraphCatalogCursorError("malformed")
    if d.get("v") != 1 or d.get("g") != expect_g or d.get("f") != expect_f:
        raise GraphCatalogCursorError("stale")   # 边界：group/过滤变更即失效
    return GraphCatalogCursor(int(d["e"]), str(d["u"]))
```
- **旧→新**：无（新增）。

#### 6.3 `list_graph_catalog` — 核心

- **白话**：service 主查询。先归一化 `q`/`entity_type` 并算过滤指纹；有 cursor 则解码校验。跑一条 Cypher：Entity 上按 `q` 子串与 `entity_type` 过滤，OPTIONAL MATCH 关联 Episodic，取其数字 `name` 的最大值作 `episode_sort_key`（无则 `-1` 垫底），按 `(episode_sort_key DESC, uuid ASC)` 做 keyset 续页，`LIMIT page_size+1`。多取一行判 `has_more`；返回前把下一页游标编码进 envelope。HTTP 永不透传客户端 limit。
- **契约**：入 `(group_id, *, cursor=None, q=None, entity_type=None, page_size=50)`；`page_size` clamp `1..50`。返 `GraphCatalogPageResult(items, next_cursor, has_more)`。错误不变量：cursor 非法→`GraphCatalogCursorError`（上层 422）；Neo4j 异常→`GraphitiServiceError`（503）；`has_more ⇔ next_cursor` 严格一致。
- **伪代码**：
```python
def list_graph_catalog(self, group_id, *, cursor=None, q=None,
                       entity_type=None, page_size=50):
    n = max(1, min(int(page_size), 50))
    q = q.strip() or None
    fp = sha256(f"{q or ''}|{entity_type or ''}".encode()).hexdigest()
    cur = _decode_catalog_cursor(cursor, group_id, fp) if cursor else None  # 非法即抛
    rows = self._run_cypher(group_id, q=q, entity_type=entity_type,
                            cur=cur, fetch_limit=n + 1)
    has_more = len(rows) > n
    items = rows[:n]
    nxt = None
    if has_more:
        last = items[-1]
        nxt = _encode_catalog_cursor(group_id, fp,
                                     last["episode_sort_key"], last["uuid"])
    return GraphCatalogPageResult(items, nxt, has_more)
```
- **旧→新**：旧按 `created_at DESC` + `limit` 全量返回裸 list；新按章节序 keyset 分页返回 envelope，page_size 固定硬顶 50，cursor 续页。

#### 6.7 `CopilotGraphReadGateway.list_entities` — 核心

- **白话**：Copilot 实体列举网关，对外签名 `(limit)->list` 不变，内部改为循环消费分页 service。每轮 `page_size=min(50, remaining)` 拉一页 catalog，按 uuid 去重累积，直到累计达 limit 或某轮无 `next_cursor`（末页）。游标不推进即 break，防空页死循环。
- **契约**：入 `limit:int`（签名不变）。返 `list[GraphEntityView]`，序自然对齐章节倒序。错误不变量：`GraphitiServiceError` 透传给上层（不静默吞）；`limit<=0` 直接返 `[]`；不构造超大单次请求。
- **伪代码**：
```python
def list_entities(self, limit):
    if limit <= 0:
        return []                                  # 边界：0 短路
    out, seen, cursor, group = [], set(), None, self._group_id
    while len(out) < limit:
        page = self._svc.list_graph_catalog(
            group, cursor=cursor, page_size=min(50, limit - len(out)))
        for row in page.items:
            if row["uuid"] not in seen:            # 并发去重
                seen.add(row["uuid"])
                out.append(_to_view(row))
        if not page.next_cursor:                   # 边界：末页/空 → 终止
            break
        cursor = page.next_cursor
    return out[:limit]
```
- **旧→新**：旧直接调 service 全量 `list(limit)`；新改为固定 page_size 循环累积，签名与序语义不变，避免单次大请求。

#### 6.11 `EntityNavigator` — 核心

- **白话**：前端滚动列表主 UI。接入 `useInfiniteQuery`（queryKey 含 `novelId/q/entity_type`），触底 `fetchNextPage`，多页扁平化后按实体 id 去重渲染。搜索框与类型芯片 debounce 后重置 query（换 queryKey → 自动回首页）。加载更多失败保留已加载列表并在底部给重试；全部加载完（`has_more=false`）不再发请求；首屏与加载更多各有 loading/失败四态。选中实体走 `useWorldGraphEntity` 点读，不 find 已加载页。
- **契约**：入—props `novelId` + 内部 `q`/`entityType` state。副作用—渲染列表 + 触发 query，不直接 mutate catalog。错误不变量：`fetchNextPage` 失败不清空 pages；末页禁用继续请求；选中走点读。
- **伪代码**：
```tsx
const { data, fetchNextPage, hasNextPage, isFetching, isError } =
  useInfiniteQuery({
    queryKey: ["worldGraphCatalog", novelId, q, entityType],
    queryFn: ({ pageParam }) => listGraphCatalog(novelId, pageParam),
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });
const rows = useMemo(
  () => uniqBy(data?.pages.flatMap((p) => p.items) ?? [], "id"), [data]);
// debounce q/entityType 变更 → queryKey 变 → 自动重置回首页
return (
  <List onReachEnd={() => hasNextPage && fetchNextPage()}>
    {rows.map((e) => <EntityRow key={e.id} entity={e} />)}
    {isFetching && <Loading />}
    {isError && <Retry onClick={() => fetchNextPage()} />}  {/* 边界：失败保留 rows */}
    {!hasNextPage && <End />}
  </List>
);
```
- **旧→新**：旧一次拉全量 catalog 后本地 filter/sort；新改服务端过滤 + 分页滚动，本地只做去重与 UI 四态，选中态走点读。

---

## 7. 测试四维

> 详细矩阵：`research/test-matrix-backend.md`（TC-BE×84）、`research/test-matrix-frontend.md`（TC-FE×50）、`research/test-matrix-merged.md`（P0 必测包）。

1. **单测**：cursor 编解码/指纹/group 校验；`list_graph_catalog` 章节数字序（10>9）、同章 uuid、多章 max、无 Episodic 垫底 `-1`、n+1 has_more、page_size 硬顶 1..50、`q` 仅 name / type；`list_entities` 循环/去重/0 短路；FE api/hook 无 limit 与 infinite 重置。
2. **Mock+testclient**：catalog envelope、非法 cursor 422、图故障 503、点读 200/404/422；EntityNavigator 四态 + 失败保留；e2e mock 由裸数组改 envelope。
3. **远端真调**（可选 · `network` marker）：有 Neo4j 时验证 MENTIONS + 数字 name 排序与整表分页遍历无静态重复。
4. **启动后多参+落盘**：固定 50、附 limit 被忽略、过滤重置后旧 cursor 422、滚到末页停请求、选中未加载页实体点读成功。

---

## 8. 风险（≤5）

1. 排序键运行时聚合，大 group 深页/模糊搜 CPU 偏高 → 首版观测；恶化再物化字段（非本版）。
2. MENTIONS 历史数据若有非标准边 → 实现时探测，必要时放宽关系匹配并记 history。
3. 并发入图近似一致：跨页可能重复/暂不可见 → 前端 UUID 去重 + 过滤重进页。
4. 破坏性发版：前后端必须同制品，禁止半边上线；回滚必须整体回滚。
5. `entity_type` 已知标签清单需与 `graph_model` 对齐，避免误标 `Other`。

---

## 9. 执行模式（HARD STOP）

后端设计确认（Y）后进入并行实施，可选：

| 模式 | 说明 |
|------|------|
| **A. Agent Teams** | fullstack-pipeline 默认：backend-dev + frontend-ux → frontend-dev + 联调 |
| **B. Codex Builder** | 后端由 Codex 写盘，Claude 监审；前端 Claude/Gemini |
| **C. Claude 串行** | 无 Team 时降级：先后端测通再前端 |

**确认后端设计后**再选模式；未确认前不写产品代码。
