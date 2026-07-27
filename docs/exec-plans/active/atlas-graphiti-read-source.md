# Atlas 读路径切换 graphiti 主源（图谱视图）

## 目标

世界观「图谱/关系视图」改以 Graphiti（Neo4j）为主数据源：以 `/graph/*` 只读端点为主列表与星图数据源，按中心节点一跳返回节点/边（上限 50/50）。

### 协议裁决（现行 · Path U · uuid string · 2026-07-14 用户确认）

> **覆盖说明**：此前落地的 **Path A（伪 int id + Wire1 `{items,uuid_by_id}` + 保留 GET `/entities|/relationships`）已废止**。下文为现行唯一方向；历史 Path A 决策仅作归档，实现须按 Path U 迁移。

**现行已落地实现（以代码为准 · 2026-07-14）：**

1. **图读专用 DTO**：`GraphEntityOut` / `GraphRelationshipOut`（`id: str`），与 SQL `WorldEntityResponse`（`id: int`）分离。  
   - **禁止** Wire1（`Graph*Payload` / `uuid_by_id` / `_pseudo_id`）。  
   - 字段名对齐前端消费；status/origin 固定占位 `confirmed` / `worldgen`。
2. **id = Neo4j uuid string**：`id` / `source_id` / `target_id` 一律 string；前端无 `id→uuid` 旁路。
3. **图读无 draft 状态机**；Atlas 上 entity/relationship **draft 列表不再打 SQL GET**（systems draft 仍可）。
4. **手动建关闭**：§0.6 写门闩维持。
5. **Atlas 读路径**：主列表/侧栏/星图 **只**消费 `/graph/*`，**禁止**再以 `GET /entities`、`GET /relationships` 作 Atlas 主数据源。  
   - **本轮未**对全站 SQL GET 做物理 410/删路由：Studio / 非 Atlas Copilot 等仍可调用 SQL 列表；`GET /entities/{id}` 仍服务 Studio 数值 id 详情。
6. **Catalog 分页（2026-07-23）**：`GET /graph/catalog` 返回 `GraphCatalogPage` envelope（`items`/`next_cursor`/`has_more`），固定 page_size=50，keyset 按 Episodic 章节倒序；**不再**裸数组、`limit=500`。点读 `GET /graph/entities/{uuid}`。星图仍用 center 一跳 `nodes`/`edges`。

| 已废止 | 原因（现行） |
|--------|----------------|
| Path A：伪 int + Wire1 + buildGraph(number) | 与 Path U 冲突 |
| Atlas 内继续 SQL GET 作主列表 | 用户确认 Atlas 主路径只走 `/graph/*` |

**已落地响应形：**

```
GET .../world/graph/catalog?cursor&q&entity_type
  → GraphCatalogPage { items: GraphEntityOut[], next_cursor, has_more }  # 固定 50；无 limit
GET .../world/graph/entities/{uuid}      → GraphEntityOut                 # 点读
GET .../world/graph/nodes?center_uuid=   → List[GraphEntityOut]
GET .../world/graph/edges?center_uuid=   → List[GraphRelationshipOut]
GET .../world/graph/seed                 → GraphEntityOut | null
```

- `center_uuid` ≡ 节点 `id`（uuid）；前端 `centerId: string`。  
- `StarGraph` / `buildGraph`：string centerId / 边端点。  
- 映射：labels→`entity_type`（去掉 `Entity`），summary/fact→description/label。

### 临时产品约束（图谱源切换期）

节点（entity）与关系（relationship）**仅允许查看**（无手动建、无 draft 采纳写库）：后端关闭其增/改/删及 status 变更写；Copilot apply **不得**将实体/关系类建议写入关系库。以**后端硬拦**为准（§0.6）。

## 范围

- 已包含（落地）：
  - `GET .../graph/catalog`：`GraphCatalogPage` 分页 envelope；`entities/{uuid}` 点读；`nodes|edges|seed` 仍裸数组/单对象
  - `GraphitiService.list_graph_catalog`（keyset）/ `list_graph_nodes` / `list_graph_edges` / `get_graph_seed` / `get_node_by_uuid`
  - 映射：raw → `GraphEntityOut` / `GraphRelationshipOut`（无 `_pseudo_id`；`entity_type` 优先投影/`KNOWN_ENTITY_TYPES`）
  - Atlas 前端：`useWorldGraphCatalog`（infinite）/ `useWorldGraph` / `useWorldGraphSeed` / `useWorldGraphEntity`（点读）；`EntityNavigator` 滚动续页
  - `buildGraph` / types：string id；删 Wire1 旁路
  - Atlas 上 entity/rel **不再**调用 SQL 列表 GET；entity/rel draft 摘要/导航不拉 SQL
  - `EntityDetail`：uuid 选中 → graph 点读详情；SQL 数值 id 仍走 `GET /entities/{id}`（Studio）
  - §0.6 写门闩保持
- 不包含 / 未做：
  - 恢复 Path A
  - 关系库→graphiti 同步
  - writer_context / 续写
  - 扩展写门闩到 systems/bootstrap/generate/worldpack
  - **全站** SQL GET 物理 410/删路由（Studio·非 Atlas Copilot 仍可用 SQL 列表）

### 相对 Path A 的迁移结果

| 区域 | Path A（历史） | Path U（已落地） |
|------|----------------|------------------|
| Schema | Wire1 Payload + 伪 int World* | `Graph*Out`；catalog=`GraphCatalogPage`；SQL World* 仍 int |
| map | `_pseudo_id` | `id = raw["uuid"]` |
| Atlas HTTP 读 | SQL GET + graph Wire1 | **仅** `/graph/catalog|entities|nodes|edges|seed` |
| 全站 SQL GET | 保留 | **仍保留路由**；Atlas 前端禁用调用 |
| 前端 | number + 旁路 | string uuid；catalog infinite + 点读 |
| 测试 | Path A 契约 | Path U + catalog 分页契约 |

---

## 0. 受影响接口清单（Path U · 图读 Neo4j）

### 0.0 裁决摘要

| 议题 | 裁决（现行 · 已落地） |
|------|----------------|
| 响应协议 | Path U：图读 id = uuid string；DTO=`Graph*Out`；catalog 为分页 envelope |
| 前端协议 | `StarGraph`/`buildGraph`/Atlas 选中态 string uuid；catalog infinite scroll |
| center 查询 | `center_uuid` ≡ 节点 `id` |
| 原 GET entities/relationships | **Atlas 禁用调用**；路由仍保留给 Studio 等；全站 410 未做 |
| 主列表 | **`GET /graph/catalog`** 分页（非一跳 nodes） |
| draft | Atlas 不依赖 entity/rel SQL draft 列表；systems draft 可 |
| 手动建 | 不允许；§0.6 维持 |
| 只读门闩 | §0.6.2 + §0.6.3；不扩 systems/bootstrap/generate/worldpack |

### 0.1 图节点/边检索（Graphiti Neo4j · 主读）

| 方法 | 路径 | 读源 | response_model | 影响 |
|------|------|------|----------------|------|
| `GET` | `.../world/graph/catalog` | Neo4j Entity keyset 分页（固定 50；章节倒序） | `GraphCatalogPage` | Atlas 侧栏/主列表 |
| `GET` | `.../world/graph/entities/{uuid}` | 单 Entity 点读 | `GraphEntityOut` | 选中/深链详情 |
| `GET` | `.../world/graph/nodes?center_uuid=` | 一跳 Entity | 裸 `List[GraphEntityOut]` | 星图节点 |
| `GET` | `.../world/graph/edges?center_uuid=` | 一跳 RELATES_TO | 裸 `List[GraphRelationshipOut]` | 星图边 |
| `GET` | `.../world/graph/seed` | 最近 Entity | `GraphEntityOut \| null` | 默认中心 |

配套：

| 符号 | 位置 | 影响 |
|------|------|------|
| `list_graph_catalog` / `get_node_by_uuid` / `list_graph_nodes` / `list_graph_edges` / `get_graph_seed` | `service.py` | catalog keyset 已落地 |
| `_map_graph_node` / `_map_graph_edge` | `world.py` | uuid→id string；KNOWN_ENTITY_TYPES |
| `worldApi.listGraphCatalog` / `getGraphEntity` | `api.ts` | envelope + 点读；无 limit |
| `useWorldGraphCatalog` / `useWorldGraphEntity` 等 | hooks | infinite + 点读 |
| `buildGraph` | `starGraphLayout.ts` | string centerId |

### 0.2 现有 World HTTP：Atlas 读替换 / 写 §0.6.2 关闭

- **Atlas 节点/关系主列表与图谱**：只读 Neo4j `/graph/*`。
- **`GET /entities` · `GET /relationships`**：**Atlas 前端停用**；**后端路由仍存在**（Studio / 非 Atlas）。全站 410 为 follow-up。
- **写**：§0.6.2 关闭；systems 不拦。

#### Entities

| 方法 | 路径 | 本轮（落地） |
|------|------|------|
| `GET` | `.../world/entities` | 路由保留；**Atlas 不调用** → catalog |
| `GET` | `.../entities/{id}` | 路由保留；Studio 数值 id；Atlas uuid 用 graph 只读详情 |
| `POST/PUT/DELETE` · `confirm` · `reject` · `attributes*` | §0.6.2 | **写关闭** |

#### Relationships

| 方法 | 路径 | 本轮（落地） |
|------|------|------|
| `GET` | `.../world/relationships` | 路由保留；**Atlas 不调用** → graph edges/catalog 语境 |
| `POST/PUT/DELETE` · `confirm` · `reject` | §0.6.2 | **写关闭** |
101	
102	#### 明确不在门闩内（本轮）
103	
104	| 路径 | 本轮 | 说明 |
105	|------|------|------|
106	| `.../world/systems*` | **不拦** | 非节点/关系 |
107	| `.../world/worldpack/import` | **不拦** | 可间接写实体；**已知缺口，本轮接受** |
108	| `.../world/generate` | **不拦** | 同上 |
109	| `.../world/bootstrap` · `/bootstrap/status` | **不拦** | 可写 draft；**已知缺口，本轮接受** |
110	| copilot sessions/runs/stream/dismiss | **不拦** | apply 单独见 §0.6.3 |
111	| 章节入图 / pipeline / Neo4j 写 | **不拦** | 图谱数据供给方 |
112	
### 0.3 前端消费面（已落地）

| 组件 / Hook | 本轮 | 说明 |
|-------------|------|------|
| `EntityNavigator` | **catalog** | `useWorldGraphCatalog`；选中 uuid string |
| `RelationshipsTab` → `StarGraph` | **seed + ego** | `centerId: string`；与侧栏选中联动 |
| `StarGraph` / `buildGraph` | string id | 无伪 id |
| `EntityDetail` | **双路径** | uuid → graph 只读表格式详情；number → SQL 详情 |
| `RelationshipInspector` | 可展示 graph 边 | 写 no-op / 门闩 |
| Draft entity/rel 列表（Atlas） | **不打 SQL** | systems draft 可 |
| `NovelCopilotCard`（Atlas） | catalog 摘要 | SQL 列表 `enabled: !isAtlas` |
| Studio / 非 Atlas | 仍可 SQL 列表 | 本轮不改全站 |
| e2e / 单测 | Path U | 裸数组 + string uuid |

### 0.4 数据源对照（已落地）

| 场景 | 切换前 | 切换后（Path U 落地） |
|------|--------|------------------|
| 侧栏/主列表节点 | `GET /entities` | `GET /graph/catalog` |
| 星图节点 | SQL 全量 | `GET /graph/nodes?center_uuid=` |
| 星图边 | `GET /relationships?entity_id=` | `GET /graph/edges?center_uuid=` |
| 默认中心 | 列表首项 int | `GET /graph/seed` 裸实体 |
| 实体详情（Atlas） | SQL detail + attributes 表 | graph 只读同布局表（字段派生行） |
| 实体详情（Studio） | SQL | 仍 SQL int |
| 写 / 手动建 | REST | §0.6.2 403 |
| Copilot apply entity/rel | 入库 | §0.6.3 拒绝 |
| SQL GET 路由 | 存在 | **仍存在**；Atlas 不调用 |

### 0.5 影响汇总

| 类别 | 状态 |
|------|------|
| `/graph/*` 裸数组 + uuid + catalog | **已落地** |
| 去伪 id / Wire1 | **已落地** |
| Atlas 停用 SQL 列表 GET | **已落地** |
| 全站 SQL GET 410 | **未做（follow-up）** |
| `buildGraph` / hooks string 化 | **已落地** |
| §0.6 写门闩 | **保持** |
| Path A | **废止** |
148	
149	### 0.6 临时只读门闩（范围冻结）
150	
151	#### 0.6.0 范围裁决
152	
153	**严格按 §0.6.2 路径清单 + §0.6.3 Copilot 实体/关系 apply。不扩展。**
154	
155	不扩展的理由（写进文档以免反复争论）：
156	
157	1. 用户诉求是「节点、关系的增加/修改」+「Copilot 采纳不入库」——对应 REST entity/rel 与 apply 的 entity/rel type。
158	2. bootstrap/generate/worldpack 是批量/管线入口，纳入会牵动 onboarding 与生成主路径，超出「图谱源切换期」最小止血。
159	3. systems 明确非节点/关系。
160	4. 若日后要求「全世界模型只读」，另开任务扩清单，不在本文默默扩大。
161	
162	#### 0.6.1 策略
163	
164	| 项 | 约定 |
165	|----|------|
166	| 开关 | `settings.world_entity_rel_writes_enabled: bool = False`（名可微调，语义不变） |
167	| 作用域 | **仅** entity + relationship（§0.6.2 路径 + §0.6.3 中 entity/rel apply type）；**systems 完全不影响** |
168	| 失败语义 | `HTTP 403` + `error_code=world_entity_rel_writes_disabled`（全文统一该 code；apply 单条失败亦用此 code） |
169	| 拦截层 | `app/api/world.py` 中 **仅** entities/relationships（含 attributes/confirm/reject）写 handler 入口必拦；`app/core/copilot/apply.py` 对 **禁用的 entity/rel type** 短路。**不**拦截 `systems*` 任何 handler，**不**拦截 apply 的 `create_system`/`update_system` |
170	| 可选加固 | crud `stage_create/update_*` **仅** entity/rel 再 assert；systems 的 stage_* 不挂门闩 |
171	| 禁止 | 静默 no-op、只改前端、把门闩扩到 systems/bootstrap/generate/worldpack 而不改本文 |
172	
173	#### 0.6.2 World 写接口关闭清单（完整且唯一）
174	
175	```
176	POST   /api/novels/{novel_id}/world/entities
177	PUT    /api/novels/{novel_id}/world/entities/{entity_id}
178	DELETE /api/novels/{novel_id}/world/entities/{entity_id}
179	POST   /api/novels/{novel_id}/world/entities/confirm
180	POST   /api/novels/{novel_id}/world/entities/reject
181	POST   /api/novels/{novel_id}/world/entities/{entity_id}/attributes
182	PUT    /api/novels/{novel_id}/world/entities/{entity_id}/attributes/{attribute_id}
183	DELETE /api/novels/{novel_id}/world/entities/{entity_id}/attributes/{attribute_id}
184	PATCH  /api/novels/{novel_id}/world/entities/{entity_id}/attributes/reorder
185	
186	POST   /api/novels/{novel_id}/world/relationships
187	PUT    /api/novels/{novel_id}/world/relationships/{relationship_id}
188	DELETE /api/novels/{novel_id}/world/relationships/{relationship_id}
189	POST   /api/novels/{novel_id}/world/relationships/confirm
190	POST   /api/novels/{novel_id}/world/relationships/reject
191	```
192	
193	不在上表 = **本轮不拦**（含 GET、systems、bootstrap、generate、worldpack、pipeline）。
194	
195	#### 0.6.3 Copilot apply（实体/关系禁入库）
196	
197	| 项 | 约定 |
198	|----|------|
199	| 入口 | `POST .../world/copilot/sessions/{session_id}/runs/{run_id}/apply` |
200	| 禁止 `apply.type` | `create_entity` · `update_entity` · `create_relationship` · `update_relationship`；嵌套 `create_attribute` · `update_attribute` |
201	| 允许 | dismiss；`create_system` / `update_system`（及非上表 type） |
202	| 行为 | 禁用 type：`success=false`，`error_code=world_entity_rel_writes_disabled`，**不** mark applied，**不**调 world_crud stage_* |
203	| 混合批 | per-suggestion 独立：system 可成功，entity/rel 失败 |
204	
205	#### 0.6.4 门闩测试
206	
207	| # | 用例 |
208	|---|------|
209	| W1 | §0.6.2 各路径 → 403 + code，DB 无变更 |
210	| W2 | GET entities/relationships/graph → 200 |
211	| W3 | apply 禁用 type → 失败未 applied |
212	| W4 | apply 仅 system → 成功 |
213	| W5 | 开关 True 后写与 apply 恢复 |
214	| W6 | bootstrap/generate **仍 2xx 可写**（证明未误扩门闩；若环境无数据可 mock） |
215	
216	#### 0.6.5 与 Path A 伪 id
217	
218	- 写关闭后伪 id 误调写接口一律 403。
219	- 恢复写之前必须先有同步策略或产品确认继续双轨。
220	
221	---
222	
223	## 1. 代码架构
224	
225	```
226	┌─ 后端 (app/) ──────────────────────────────────────────────────────┐
227	│                                                                    │
228	│  app/api/world.py                                                  │
229	│    ├─ (现有) /entities,/relationships GET 开放; 写临时门闩(§0.6) │
230	│    └─ (新增) /graph/nodes  /graph/edges  /graph/seed  ← graphiti 只读 │
231	│         │   Wire1: items=World*Response + uuid_by_id               │
232	│         ▼                                                          │
233	│  app/core/graphiti/service.py                                      │
234	│    ├─ (现有) search / search_chapter_in_graph / add_episode*       │
235	│    └─ (新增) list_graph_nodes / list_graph_edges / get_graph_seed  │
236	│         │                                                          │
237	│         ▼  driver.session (Cypher)                                 │
238	│  Neo4j  (group_id = "novel_{novel_id}")                            │
239	│                                                                    │
240	│  app/schemas.py  ← World*Response + Graph*Payload(Wire1)           │
241	│  app/api/world.py ← 新增 _map_graph_node / _map_graph_edge 映射     │
242	│                                                                    │
243	│  app/core/graphiti/lifecycle.py  ← GraphitiService 单例 (已存在)    │
244	└────────────────────────────────────────────────────────────────────┘
245	
246	┌─ 前端 (web/src/) ──────────────────────────────────────────────────┐
247	│                                                                    │
248	│  components/world-model/relationships/                             │
249	│    ├─ RelationshipsTab.tsx   ← 视图入口, 数据源切 graphiti          │
250	│    ├─ StarGraph.tsx          ← 不改 (Path A: id number)            │
251	│    └─ starGraphLayout.ts     ← 不改 (buildGraph 签名不变)           │
252	│                                                                    │
253	│  hooks/world/                                                      │
254	│    ├─ (现有) useEntities/Relationships ← Draft 等旁路仍可 GET 关系库 │
255	│    └─ (新增) useWorldGraph.ts      ← 主列表+星图 /graph/* (Neo4j)   │
256	│                                                                    │
257	│  services/api.ts   ← worldApi 增 listGraphNodes/Edges/Seed         │
258	│  types/api.ts      ← 不改 (复用 WorldEntity / WorldRelationship)   │
259	└────────────────────────────────────────────────────────────────────┘
260	```
261	
262	**架构约束**：
263	- 读源双轨：`/entities`,`/relationships` = 关系库；`/graph/*` = graphiti。两套不交叉。
264	- **响应协议 Path A + Wire1**：元素=World*Response；包装带 `uuid_by_id`；StarGraph 只吃 items（number id）。
265	- graphiti 服务复用 `lifecycle.py` 单例（不新建客户端）。
266	- group_id 统一 `f"novel_{novel_id}"`（对齐 exec-plan R11 实际格式）。
267	- Neo4j 查询锚点：实体统一挂 `Entity` 标签（`nodes.py:335`），关系统一 `RELATES_TO`（`edges.py:231`）。
268	
269	---
270	
271	## 2. 逻辑流程图
272	
273	```mermaid
274	flowchart TD
275	    A[用户进入图谱视图] --> B{center_uuid 已选?}
276	    B -- 否 --> C[GET /graph/seed]
277	    C --> D[返回 seed 节点 uuid<br/>最近 created_at 的 Entity]
278	    D --> E[设为 center_uuid]
279	    B -- 是 --> E
280	    E --> F[GET /graph/nodes?center_uuid=...]
281	    E --> G[GET /graph/edges?center_uuid=...]
282	    F --> H[≤50 节点: 中心+一跳邻居]
283	    G --> I[≤50 边: 中心的一跳 RELATES_TO]
284	    H --> J[buildGraph centerId=number 伪id]
285	    I --> J
286	    J --> K[StarGraph 渲染星型图]
287	    K --> L{用户点卫星节点?}
288	    L -- 是 --> M[伪 id → hook 旁路查 uuid<br/>更新 center_uuid 重拉]
289	    M --> F
290	    L -- 否 --> N[选中边 → Inspector 只读]
291	```
292	
293	**分支说明**：
294	- 首次进入无 center → `GET /graph/seed` → 映射为 `WorldEntityResponse`；hook 记录 `id↔uuid` 旁路，UI 用伪 `id`。
295	- 切换中心 → 用旁路 uuid 调 nodes/edges（ReactQuery key 含 center_uuid）。
296	- 截断（=50）→ 前端提示；不阻断。
297	- **禁止**把 uuid 塞进 `WorldEntity.id` 或改 buildGraph 为 string。
298	
299	---
300	
301	## 3. 数据流程图
302	
303	```mermaid
304	flowchart LR
305	    subgraph DB[关系库 SQLite/PG]
306	        WE[WorldEntity]
307	        WR[WorldRelationship]
308	    end
309	    subgraph Neo[Neo4j]
310	        EN[Entity nodes<br/>uuid/name/summary/labels]
311	        EE[RELATES_TO edges<br/>uuid/name/fact/source_uuid/target_uuid]
312	    end
313	
314	    WE -- 手动 CRUD 写: §0.6 临时关闭 --> WR
315	    EN -. 已知缺口: 手动数据未同步 .-> WE
316	
317	    UI_LIST[节点/关系主列表与星图] -->|GET /graph/*| EN
318	    UI_DRAFT[Draft 审查等旁路] -->|GET /entities /relationships| WE
319	    EN --> EE
320	```
321	
322	**数据流约束**：
323	- **主列表 + 图谱**：只读 Neo4j（`/graph/*`）；**不再**用 `GET /entities`/`GET /relationships` 填充节点主列表。
324	- 关系库 GET 仅保留给 Draft 等旁路；entity/rel 写本轮关闭（§0.6，**不含 systems**）。
325	- graphiti 由「正文入图」填充；手动关系库数据未同步 = 已知缺口。
326	
327	---
328	
329	## 4. 函数 + 入参 + 响应协议（Path A · Wire1）
330	
331	### 4.0 契约锁定（消除歧义）
332	
333	| 层级 | 类型 | 是否本轮 |
334	|------|------|----------|
335	| 节点/边**元素** | `WorldEntityResponse` / `WorldRelationshipResponse`（`id: int` 伪投影） | **是 · 唯一** |
336	| `/graph/*` **包装** | `GraphEntitiesPayload` / `GraphRelationshipsPayload` / `GraphSeedPayload`（含 `uuid_by_id` 或 seed.`uuid`） | **是 · 仅 graph 端点** |
337	| 列表元素用 `GraphNodeResponse(uuid,…)` | — | **否 · 废弃** |
338	| `buildGraph(centerId: string)` | — | **否 · 废弃** |
339	| `types/api` 改 `WorldEntity.id` 为 string | — | **否** |
340	
341	`uuid_by_id` 只给 hook 做 `center_uuid` 旁路，**不**传入 `StarGraph`。
342	
343	### 4.1 Service（raw，可含 uuid）
344	
345	`list_graph_nodes(group_id, center_uuid, limit=50) -> list[dict]`  
346	`list_graph_edges(...)` · `get_graph_seed(group_id) -> dict | None`  
347	
348	Cypher 锚点：`Entity` + `RELATES_TO`，`group_id=novel_{id}`，一跳 + LIMIT 50（查询文本同前版设计，不重复粘贴）。
349	
350	raw 形状：
351	
352	- node: `{uuid, name, labels, summary}`
353	- edge: `{uuid, name, fact, source_uuid, target_uuid}`
354	
355	### 4.2 映射 → World*Response
356	
357	```python
358	def _pseudo_id(uuid: str) -> int:
359	    """Deterministic positive int; same uuid => same id."""
360	    ...
361	
362	def _map_graph_node(raw: dict, novel_id: int) -> WorldEntityResponse:
363	    return WorldEntityResponse(
364	        id=_pseudo_id(raw["uuid"]),
365	        novel_id=novel_id,
366	        name=raw.get("name") or "",
367	        entity_type=next((l for l in (raw.get("labels") or []) if l != "Entity"), "Other"),
368	        description=raw.get("summary") or "",
369	        aliases=[],
370	        origin="generated",       # 以 schemas 合法枚举为准
371	        worldpack_pack_id=None,
372	        worldpack_key=None,
373	        status="confirmed",
374	        created_at=...,
375	        updated_at=...,
376	    )
377	
378	def _map_graph_edge(raw: dict, novel_id: int) -> WorldRelationshipResponse:
379	    return WorldRelationshipResponse(
380	        id=_pseudo_id(raw["uuid"]),
381	        novel_id=novel_id,
382	        source_id=_pseudo_id(raw["source_uuid"]),
383	        target_id=_pseudo_id(raw["target_uuid"]),
384	        label=raw.get("name") or "",
385	        description=raw.get("fact") or "",
386	        visibility="active",
387	        origin="generated",
388	        worldpack_pack_id=None,
389	        status="confirmed",
390	        created_at=...,
391	        updated_at=...,
392	    )
393	```
394	
395	### 4.3 HTTP schema（Wire1 包装）
396	
397	```python
398	class GraphEntitiesPayload(BaseModel):
399	    items: list[WorldEntityResponse]
400	    uuid_by_id: dict[str, str]   # str(pseudo_id) -> neo4j uuid
401	
402	class GraphRelationshipsPayload(BaseModel):
403	    items: list[WorldRelationshipResponse]
404	    uuid_by_id: dict[str, str]   # 边 uuid 旁路（可选但建议有）
405	
406	class GraphSeedPayload(BaseModel):
407	    item: WorldEntityResponse | None
408	    uuid: str | None             # item 非 null 时必填
409	```
410	
411	```python
412	@router.get("/graph/nodes", response_model=GraphEntitiesPayload)
413	async def list_graph_nodes_ep(novel_id: int, center_uuid: str, db=..., user=...):
414	    _get_novel(novel_id, db)
415	    raws = await graphiti_service.list_graph_nodes(f"novel_{novel_id}", center_uuid, 50)
416	    items, uuid_by_id = [], {}
417	    for n in raws:
418	        ent = _map_graph_node(n, novel_id)
419	        items.append(ent)
420	        uuid_by_id[str(ent.id)] = n["uuid"]
421	    return GraphEntitiesPayload(items=items, uuid_by_id=uuid_by_id)
422	
423	@router.get("/graph/edges", response_model=GraphRelationshipsPayload)
424	async def list_graph_edges_ep(novel_id: int, center_uuid: str, db=..., user=...):
425	    _get_novel(novel_id, db)
426	    raws = await graphiti_service.list_graph_edges(f"novel_{novel_id}", center_uuid, 50)
427	    items, uuid_by_id = [], {}
428	    for e in raws:
429	        rel = _map_graph_edge(e, novel_id)
430	        items.append(rel)
431	        uuid_by_id[str(rel.id)] = e["uuid"]
432	    return GraphRelationshipsPayload(items=items, uuid_by_id=uuid_by_id)
433	
434	@router.get("/graph/seed", response_model=GraphSeedPayload)
435	async def get_graph_seed_ep(novel_id: int, db=..., user=...):
436	    _get_novel(novel_id, db)
437	    raw = await graphiti_service.get_graph_seed(f"novel_{novel_id}")
438	    if not raw:
439	        return GraphSeedPayload(item=None, uuid=None)
440	    ent = _map_graph_node(raw, novel_id)
441	    return GraphSeedPayload(item=ent, uuid=raw["uuid"])
442	```
443	
444	- `center_uuid` 缺失 → **422**；novel 不存在 → **404**；空图 seed → `{item: null, uuid: null}`。
445	
446	### 4.4 前端
447	
448	```ts
449	// hook 内部
450	centerUuid: string | null
451	// worldApi.listGraphNodes → GraphEntitiesPayload
452	// 传给 StarGraph：
453	//   centerId: number          // 中心实体伪 id
454	//   entities: payload.items
455	//   relationships: edgesPayload.items
456	// onSelectEntity(pseudoId) => setCenterUuid(uuid_by_id[String(pseudoId)])
457	
458	// buildGraph / StarGraph 签名保持：
459	//   centerId: number
460	//   relationships: WorldRelationship[]
461	//   entities: WorldEntity[]
462	```
463	
464	- `types/api.ts`：可新增 **仅 graph 客户端** 的 `GraphEntitiesPayload` 等；**不**改 `WorldEntity` 字段。
465	- **禁止**把 `buildGraph` 的 id 泛化为 string。
466	
467	### 4.5 函数矩阵
468	
469	| 层 | 符号 | 响应/要点 |
470	|----|------|-----------|
471	| Service | `list_graph_*` / `get_graph_seed` | raw（含 uuid） |
472	| Map | `_map_graph_node/edge` + `_pseudo_id` | World*Response |
473	| API | `GET /graph/nodes\|edges\|seed` | Wire1 Payload |
474	| Hook | `useWorldGraph` / `useWorldGraphSeed` | 解包 items + uuid 旁路 |
475	| UI | `StarGraph` / `buildGraph` | **number id，签名不变** |
476	| Gate | world 写入口 | 403 + `world_entity_rel_writes_disabled` |
477	| Apply | entity/rel types | 失败不入库 |
478	
479	---
480	
481	## 5. 测试脚本维度
482	
483	| 维度 | 范围 | 工具 | 用例 |
484	|------|------|------|------|
485	| **Service 单测** | `list_graph_nodes/edges/seed` Cypher 正确性 | pytest + mock driver | (1) 中心+邻居去重；(2) 孤立中心返回自身；(3) LIMIT 50 截断；(4) labels→entity_type 去 "Entity"；(5) seed 取最近 created_at；(6) 空图返回 None/[] |
486	| **API 单测** | 3 端点契约 | pytest + TestClient + mock service | (7) center_uuid 缺失→422；(8) novel 不存在→404；(9) 响应 schema 字段完整；(10) limit 恒 50 不受 query 影响 |
487	| **回归/门闩** | 写关闭 + 读开放 | pytest | (11) GET entities/relationships 仍绿；(11b) §0.6 写路径 4xx；(11c) apply 实体/关系失败 |
488	| **Cypher 烟测** | 真实 Neo4j | pytest `-m network` | (12) 入图某章→一跳查询返回正确节点/边；(13) 多邻居截断=50 |
489	| **前端单测** | buildGraph **保持 number** | vitest | (14) 既有 number 布局回归；(15) Wire1 解包后 source_id/target_id 连边；(16) 截断提示 |
490	| **前端集成** | 视图入口 | playwright e2e | (17) seed→渲染；(18) 点卫星→uuid 旁路重拉；(19) Inspector 只读 |
491	| **性能** | 一跳延迟 | 手工 + 计时 | (20) Neo4j P95 < ~300ms (一跳+LIMIT 50) |
492	
493	**新增测试文件**：
494	- `tests/graphiti/test_graph_read_service.py` — Service 单测 (mock driver)
495	- `tests/api/test_world_graph.py` — API 单测
496	- `web/src/__tests__/buildGraph.test.ts` — number id 回归（禁止 string 化）
497	- `tests/api/test_world_entity_rel_write_gate.py` — §0.6 门闩
498	- `web/e2e/integration/world-graph.spec.ts` — e2e
499	
500	**命令**：
501	```bash
502	uv run pytest tests/graphiti/test_graph_read_service.py tests/api/test_world_graph.py tests/graphiti/ tests/test_context_assembly.py
503	uv run pytest -m network   # Neo4j 烟测, 手动
504	cd web && pnpm test buildGraph && pnpm e2e world-graph
505	```
506	
507	---
508	
## 6. 关键决策 / 约束集

1. **读路径唯一主源 = `/graph/*`（Path U）**：`GET /entities` / `GET /relationships` **去除或停用**，主列表与星图不得再消费关系库 GET。
2. **协议一致 + uuid string**：`/graph/nodes`、`/graph/edges` 与原两接口同为 **裸数组**；元素 `id` / 边端点为 **string (Neo4j uuid)**；**禁止** Wire1、`uuid_by_id`、伪 int。
3. **StarGraph / buildGraph 改 string id**：接受前端协议变更；删除伪 id 旁路 hook。
4. **无需 draft 读/审链路**；**不允许手动建** entity/relationship。
5. **只读门闩范围冻结 = §0.6.2 + §0.6.3**：不扩 bootstrap/generate/worldpack/systems。
6. **一跳 + LIMIT 50**；**group_id = novel_{id}**；锚点 Entity + RELATES_TO。
7. **seed** 提供默认中心 uuid；`center_uuid` 与节点 `id` 同源。
8. **恢复 entity/rel 写之前**须同步策略或产品确认（当前产品明确禁止手动建）。

## 风险

- 风险：bootstrap/generate/worldpack 仍可能写入实体/关系 → 缓解：§0.6 标明已知未拦；严格只读时扩门闩。
- 风险：仅藏前端按钮被绕过 → 缓解：API + apply 服务层硬拦。
- 风险：中心节点 uuid 来源（视图首次进入）→ 缓解：`/graph/seed`。
- 风险：50 截断致高中心度视图不全 → 缓解：前端截断提示；后续可分页/折叠。
- 风险：Path A→U 迁移面大（schema/前端/测试）→ 缓解：本文「迁移点」表 + 分阶段改契约测试。
- 风险：`OPTIONAL MATCH` + `WHERE neighbor.group_id` 可能丢掉孤立中心 → 缓解：修 Cypher（属性过滤或 `neighbor IS NULL OR …`）。
- 风险：Neo4j 查询延迟挂图谱视图同步路径 → 缓解：一跳+LIMIT 50；ReactQuery 缓存。

## 进度记录

- [x] 需求探索与边界收敛
- [x] 方案设计（本文档, 六维度）
- [x] 只读门闩与 Copilot apply 禁写约定写入 §0.6
- [x] 方案评审（曾确认 Path A + 门闩；**已由 Path U 覆盖**）
- [x] 分阶段实现（**Path A + Wire1 已落地**；门闩 §0.6 保持）
- [x] Path A 验证与收尾（单测 + 门闩 + e2e 曾全绿）
- [x] **2026-07-14：用户确认 Path U（uuid string + 裸数组 + 替换 entities/relationships 读）** — 本文已更新
- [x] Path U 迁移实现（去伪 id/Wire1、string 协议、catalog、buildGraph string）
- [x] Atlas 停用 SQL 列表 GET；EntityDetail uuid 只读表格式；entity/rel draft 不打 SQL
- [x] Path U 测试（API/service/buildGraph/e2e mock）
- [ ] 全站 SQL GET 物理 410（Studio 等仍用 SQL 列表为已知）

## 决策记录

- 2026-07-14：**Path U 落地并回写本文（以代码为准）**：  
  1）图读 `Graph*Out` 裸数组 + uuid string；  
  2）**catalog** 作 Atlas 主列表；seed/nodes/edges 服务星图；  
  3）Atlas **禁用** SQL entities/relationships 列表调用，**未**全站删路由/410；  
  4）EntityDetail：uuid → graph 只读同布局表；number → SQL 详情（Studio）；  
  5）不允许手动建；§0.6 维持；entity/rel draft 列表不打 SQL。
- 2026-07-14：（归档）Path A 伪 int + Wire1 — **废止**。
- 2026-07-14：**门闩范围冻结**严格 §0.6.2 + Copilot entity/rel apply；明确不扩 bootstrap/generate/worldpack/systems。
- 2026-07-14：图谱源切换期临时只读——后端关闭 entity/relationship 增改删与 confirm/reject；Copilot apply 禁止 create/update entity|relationship（及 attribute）入库；settings 默认关，见 §0.6。
- 2026-07-14：systems / bootstrap / generate / worldpack 默认不入本轮门闩。
- 2026-07-07：图谱展示以 graphiti 为主；一跳 + 上限 50；`/graph/seed` 默认中心。
