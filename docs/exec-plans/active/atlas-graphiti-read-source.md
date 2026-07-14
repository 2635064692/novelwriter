# Atlas 读路径切换 graphiti 主源（图谱视图）

## 目标

世界观「图谱/关系视图」改以 Graphiti（Neo4j）为主数据源：以 `/graph/*` 只读端点为主列表与星图数据源，按中心节点一跳返回节点/边（上限 50/50）。

### 协议裁决（现行 · Path U · uuid string · 2026-07-14 用户确认）

> **覆盖说明**：此前落地的 **Path A（伪 int id + Wire1 `{items,uuid_by_id}` + 保留 GET `/entities|/relationships`）已废止**。下文为现行唯一方向；历史 Path A 决策仅作归档，实现须按 Path U 迁移。

**现行唯一实现路径：**

1. **协议一致（外壳 + 语义）**：`GET /graph/nodes` 与原 `GET /entities` 同为 **裸数组** 列表形；`GET /graph/edges` 与原 `GET /relationships` 同为 **裸数组** 列表形。  
   - **禁止** Wire1 包装（`GraphEntitiesPayload` / `uuid_by_id` 等）。  
   - 元素字段对齐 World* 形状，但 **主键与端点 id 改为 string（Neo4j uuid）**。
2. **id = uuid，string 协议**：`id` / `source_id` / `target_id`（或等价 `source_uuid`/`target_uuid` 命名，以实现时与前端统一为准）均为 **`string`**；**禁止**伪 int 投影、**删除** `_pseudo_id` 与 hook 内 `id→uuid` 旁路表。
3. **无需 draft 相关逻辑**：图读路径不依赖 draft/confirm/reject 状态机；不维护 draft 审查对 `/entities|/relationships` 的依赖。
4. **去除伪 id**：响应与前端状态一律使用真实 uuid 字符串。
5. **当前不允许手动建实体/关系**：产品上不提供手动入库；后端 **§0.6 写门闩** 继续关闭 entity/relationship 写与 Copilot entity/rel apply（与「仅查看」一致）。
6. **读路径替换**：Atlas 节点/关系 **主列表与星图** 不再使用 `GET /entities`、`GET /relationships`；统一使用 `/graph/*`。原两 GET **下线或停用**（实现阶段删除路由或固定 410/404 + 文档标注废弃；**禁止**继续作为主数据源）。

| 已废止 | 原因（现行） |
|--------|----------------|
| Path A：伪 int + Wire1 + buildGraph(number) | 与「协议一致 / 去伪 id / 替换读接口」冲突 |
| 保留 GET `/entities`/`/relationships` 作旁路读 | 用户明确：去除并由 `/graph/*` 替换 |

**目标响应形（草案，实现时锁 schema 名）：**

```
GET .../world/graph/nodes?center_uuid=   → List[GraphEntity]     # id: string (uuid)
GET .../world/graph/edges?center_uuid=   → List[GraphRelationship]  # id/source_id/target_id: string
GET .../world/graph/seed                 → GraphEntity | null
```

- `center_uuid`：query 与节点 `id` 同源（uuid 字符串），前端 `centerId: string`，**无需**旁路表。  
- `StarGraph` / `buildGraph`：**必须**改为 `centerId: string` 及 string 边端点（本轮接受前端协议变更）。  
- 映射：labels→`entity_type`，fact→`description`/`label`；status/origin 等可用固定占位（如 `confirmed` / `worldgen`），**不**做 draft 分支。

### 临时产品约束（图谱源切换期）

节点（entity）与关系（relationship）**仅允许查看**（无手动建、无 draft 采纳写库）：后端关闭其增/改/删及 status 变更写；Copilot apply **不得**将实体/关系类建议写入关系库。以**后端硬拦**为准（§0.6）。

## 范围

- 包含：
  - `GET .../graph/nodes|edges|seed`：**裸数组 / 单对象**（Path U）；元素 id 为 uuid string
  - `GraphitiService.list_graph_nodes` / `list_graph_edges` / `get_graph_seed`（保留；修孤立中心 Cypher 等）
  - 映射：raw → 图读 schema（**无** `_pseudo_id`；uuid 进 `id`）
  - 前端：`useWorldGraph*` + `worldApi.listGraph*`；`RelationshipsTab` 等主列表/星图只消费 `/graph/*`
  - **`buildGraph` / `StarGraph` / types：id 改为 string**
  - **去除** Path A 的 Wire1 Payload、`uuid_by_id`、伪 id 旁路
  - **停用/删除** `GET /entities`、`GET /relationships`（及主路径对其依赖）；无需 draft 读链路
  - **§0.6 只读门闩**（写关闭清单不变，不扩展 systems/bootstrap/generate/worldpack）
- 不包含：
  - 恢复伪 int Path A
  - 关系库→graphiti 同步（手动建已禁止，同步优先级更低）
  - writer_context / 续写检索
  - **扩展**门闩到 systems / bootstrap / generate / worldpack
  - 仅前端藏按钮

### 相对 Path A 已实现代码的迁移点（更改清单）

| 区域 | Path A（已实现，待改） | Path U（目标） |
|------|------------------------|----------------|
| Schema | `Graph*Payload` + int `World*Response` | 裸 `List[...]`；id/source/target 为 **string** |
| `world.py` map | `_pseudo_id` + 伪 int | 删除伪 id；`id = raw["uuid"]` |
| HTTP 读 | 保留 GET entities/relationships | **替换为** 仅 `/graph/*` |
| 前端 types | number id；Wire1 类型 | string uuid；去掉 Payload 包装类型 |
| hook | `uuidOf` / `uuid_by_id` 旁路 | **删除旁路**；center 即 uuid |
| buildGraph | `centerId: number` | `centerId: string` |
| 测试 | Path A 契约用例 | 按 Path U 重写 |

---

## 0. 受影响接口清单（Path U · 图读 Neo4j）

### 0.0 裁决摘要

| 议题 | 裁决（现行） |
|------|----------------|
| 响应协议 | **Path U**：裸数组/单对象；**id = uuid string**；与原 entities/relationships **列表形一致**（非 Wire1） |
| 前端协议 | **改** `StarGraph`/`buildGraph`/`types` 为 string id |
| center 查询 | query `center_uuid: str` ≡ 节点 `id` |
| 原 GET entities/relationships | **去除/停用**，主路径改 `/graph/*` |
| draft | **不需要** draft 读/审链路 |
| 手动建 | **不允许**；写门闩 §0.6 维持 |
| 只读门闩范围 | **严格 = §0.6.2 + §0.6.3**；不扩 bootstrap/generate/worldpack/systems |

### 0.1 图节点/边检索（Graphiti Neo4j · 主读）

| 方法 | 路径 | 读源 | response_model | 影响 |
|------|------|------|----------------|------|
| `GET` | `/api/novels/{novel_id}/world/graph/nodes?center_uuid=` | Neo4j 一跳 Entity | **裸** `List`（id: string） | 主读；替换原 entities 列表消费 |
| `GET` | `/api/novels/{novel_id}/world/graph/edges?center_uuid=` | Neo4j 一跳 RELATES_TO | **裸** `List`（id/source/target: string） | 主读；替换原 relationships 列表消费 |
| `GET` | `/api/novels/{novel_id}/world/graph/seed` | Neo4j 默认中心 | 单节点或 `null` | 首次中心 |

配套：

| 符号 | 位置 | 影响 |
|------|------|------|
| `list_graph_nodes` / `list_graph_edges` / `get_graph_seed` | `app/core/graphiti/service.py` | 已有；按需修 Cypher（孤立中心等） |
| map 函数 | `app/api/world.py` | uuid→`id` string；**删除** `_pseudo_id` |
| 删除/停用 | Wire1 `Graph*Payload`、`uuid_by_id` | 与 Path A 脱钩 |
| `worldApi.listGraph*` | `web/src/services/api.ts` | 返回 **数组/单对象**，非 Payload |
| `useWorldGraph*` | `web/src/hooks/world/` | 无伪 id 旁路；centerUuid 即节点 id |
| `buildGraph` | `starGraphLayout.ts` | **string** centerId / 边端点 |

### 0.2 现有 World HTTP：读替换 / 写 §0.6.2 关闭

- **节点/关系主列表与图谱**：只读 **Neo4j**（`/graph/*`）。
- **`GET /entities` · `GET /relationships`**：**去除或停用**（不再保留为 Draft/旁路主读）。实现阶段二选一：删路由，或返回稳定 410 + `error_code` 并文档废弃。
- **写**：§0.6.2 entity/relationship 路径关闭；**systems 不拦**。

#### Entities

| 方法 | 路径 | 本轮 |
|------|------|------|
| `GET` | `.../world/entities` · `.../entities/{id}` | **去除/停用**；改 `/graph/nodes` · seed |
| `POST/PUT/DELETE` · `confirm` · `reject` · `attributes*` | 见 §0.6.2 | **写关闭**（手动建不允许） |

#### Relationships

| 方法 | 路径 | 本轮 |
|------|------|------|
| `GET` | `.../world/relationships` | **去除/停用**；改 `/graph/edges` |
| `POST/PUT/DELETE` · `confirm` · `reject` | 见 §0.6.2 | **写关闭** |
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
### 0.3 前端消费面

| 组件 / Hook | 本轮 | 说明 |
|-------------|------|------|
| `RelationshipsTab` → `StarGraph` | **换源 + string id** | 只消费 `/graph/*` 裸数组；`centerId: string` |
| `StarGraph` / `buildGraph` | **改签名** | `centerId` / 边端点 / map key → **string (uuid)** |
| `RelationshipInspector` | **只读展示** | 写 API 已关；id 为 uuid，勿发 mutation |
| 侧栏 / EntityNavigator 等**节点列表** | **换源只读** | 走 `/graph/*`；无 draft 列表依赖 |
| Draft 列表 / confirm·reject 读链路 | **不需要** | 产品不要求 draft 审查路径 |
| Copilot apply | entity/rel 禁入库 | §0.6.3 |
| e2e / 单测 | **按 Path U 重写** | 去 Wire1/伪 id；断言 string uuid + 裸数组 |

### 0.4 数据源对照

| 场景 | 切换前 | 切换后（Path U） |
|------|--------|------------------|
| 星图节点 | `GET /entities` 全量 | `GET /graph/nodes?center_uuid=` → **裸** `List`（id: uuid string） |
| 星图边 | `GET /relationships?entity_id=` | `GET /graph/edges?center_uuid=` → **裸** `List` |
| 默认中心 | 列表首项 int id | `GET /graph/seed` → 单节点 uuid；无旁路表 |
| **列表查看（节点）** | `GET /world/entities` | **仅** `/graph/nodes`（或 seed+nodes）；原 GET **去除/停用** |
| 列表查看（关系/边） | `GET /world/relationships` | **仅** `/graph/edges`；原 GET **去除/停用** |
| 实体/关系写 / 手动建 | REST 写关系库 | §0.6.2 拒绝；产品不允许手动建 |
| Copilot 实体/关系采纳 | apply 入库 | §0.6.3 拒绝 |
| 入图写 Neo4j | pipeline | 不改 |

### 0.5 影响汇总

| 类别 | 影响级别 |
|------|----------|
| `/graph/*` 改裸数组 + uuid string schema | **P0 迁移** |
| 删除伪 id / Wire1 / `uuid_by_id` | **P0 迁移** |
| 停用 GET `/entities` `/relationships` | **P0** |
| `buildGraph` / types / hooks string 化 | **P0** |
| §0.6 写门闩（已实现） | **保持** |
| Path A 伪 int 协议 | **废止** |
| bootstrap/generate/worldpack/systems 写 | **本轮不拦** |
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
- [ ] Path U 迁移实现（去伪 id/Wire1、string 协议、停用旧 GET、前端 buildGraph string）
- [ ] Path U 测试与收尾

## 决策记录

- 2026-07-14：**协议改裁 Path U（覆盖 Path A）**：  
  1）与原 entities/relationships **列表形一致**（裸数组，非 Wire1）；  
  2）**id = uuid string**，改前端 string 协议；  
  3）**无需 draft** 相关读/审逻辑；  
  4）**去除伪 id**；  
  5）**不允许手动建** entity/relationship；  
  6）**去除/停用** `GET /entities`、`GET /relationships`，主路径统一 `/graph/*`。
- 2026-07-14：（归档）**原 Path A**：伪 int + Wire1 + 保留关系库 GET 旁路 — **废止**，仅作历史实现对照。
- 2026-07-14：**门闩范围冻结**严格 §0.6.2 + Copilot entity/rel apply；明确不扩 bootstrap/generate/worldpack/systems。
- 2026-07-14：图谱源切换期临时只读——后端关闭 entity/relationship 增改删与 confirm/reject；Copilot apply 禁止 create/update entity|relationship（及 attribute）入库；settings 默认关，见 §0.6。
- 2026-07-14：systems / bootstrap / generate / worldpack 默认不入本轮门闩。
- 2026-07-07：图谱展示以 graphiti 为主；一跳 + 上限 50；`/graph/seed` 默认中心。
