# Atlas 图谱视图切换 Graphiti 只读主源（Path A + Wire1）— Implementation Tasks

> Change ID: atlas-graphiti-read-source
> currentPhase: 1
> 方案: docs/exec-plans/active/atlas-graphiti-read-source.md（用户已裁决 Path A · 门闩严格 §0.6.2+§0.6.3 不扩展）
> 执行模式: Agent Teams 并行（跳过 UX/Figma）；文件所有权锁定，三轨零交叉

---

### Phase 1: 三轨并行实现（p1：后端图谱读源 / 后端门闩 / 前端换源）

文件所有权锁定（⛔ 每个 agent 只改自己轨道的文件，禁止跨界）：

| 轨道 | agent | 独占文件 |
|------|-------|---------|
| A 后端图谱读源 | backend-graph | `app/schemas.py`, `app/core/graphiti/service.py`, `app/api/world.py` |
| B 后端门闩 | backend-gate | `app/config.py`, `app/core/copilot/apply.py` |
| C 前端换源 | frontend-graph | `web/src/types/api.ts`, `web/src/services/api.ts`, `web/src/hooks/world/useWorldGraph.ts`, `web/src/components/world-model/relationships/RelationshipsTab.tsx` |

- **current_phase**: `1`
- **task_phase**: `1`
- **Parallel ID**: `p1`
- **depends-on**: 无

#### 轨道 A：后端图谱只读端点（backend-graph）

- [ ] **1.1** Schema：`app/schemas.py` 新增 `GraphEntitiesPayload` / `GraphRelationshipsPayload` / `GraphSeedPayload`（Wire1：`items: World*Response[]` + `uuid_by_id: dict[str,str]`；seed `{item: WorldEntityResponse|None, uuid: str|None}`）。**禁止** `GraphNodeResponse`/`GraphEdgeResponse` 作列表元素。 — depends-on: 无
- [ ] **1.2** GraphitiService：`app/core/graphiti/service.py` 新增 `list_graph_nodes(group_id, center_uuid, limit=50)` / `list_graph_edges(...)` / `get_graph_seed(group_id)`，返回 raw dict（含 uuid）。Cypher 锚点 `Entity` + `RELATES_TO`，`group_id=novel_{id}`，一跳+LIMIT 50，复用 `self.graphiti.driver`+`DEFAULT_DATABASE`（对齐 `service.py:208-212`）。 — depends-on: 无
- [ ] **1.3** 映射+端点：`app/api/world.py` 新增 `_pseudo_id(uuid)->int`（zlib.crc32 确定性正 int）+ `_map_graph_node/edge(raw, novel_id)->World*Response`（补 `origin="generated"`/`status="confirmed"`/`aliases=[]`/`created_at=updated_at=utcnow`；edge `label=name`/`description=fact`/`source_id=target_id=_pseudo_id`；**body 不暴露 uuid**）+ `GET /graph/nodes|edges|seed`（`response_model=Graph*Payload`，center_uuid 必填→422，`_get_novel`→404，空图 seed→`{item:null,uuid:null}`，limit 恒 50，注入 `get_graphiti_service()`）。 — depends-on: 1.1, 1.2

#### 轨道 B：后端只读门闩（backend-gate）

- [ ] **1.4** Settings：`app/config.py` 的 `Settings` 新增 `world_entity_rel_writes_enabled: bool = False`（默认关）。 — depends-on: 无
- [ ] **1.5** copilot apply 短路：`app/core/copilot/apply.py` 的 `_execute_apply_action` 在 `create_entity/update_entity/create_relationship/update_relationship` 分支入口 + 嵌套 `_execute_attribute_action` 的 create/update_attribute，开关关时 raise `_ApplyDomainError(code="world_entity_rel_writes_disabled", status_code=403, ...)`（该 suggestion `success=false` 不调 `world_crud.stage_*`）。**不拦** `create_system/update_system`。 — depends-on: 1.4

#### 轨道 C：前端换源（frontend-graph）

- [ ] **1.6** types/api：`web/src/types/api.ts` 新增**仅 graph 客户端** `GraphEntitiesPayload`/`GraphRelationshipsPayload`/`GraphSeedPayload`（items + uuid_by_id）。**不改** `WorldEntity`/`WorldRelationship`。 — depends-on: 无
- [ ] **1.7** worldApi：`web/src/services/api.ts` 的 `worldApi` 新增 `listGraphNodes(novelId, centerUuid)` / `listGraphEdges(...)` / `getGraphSeed(novelId)`，返回 Payload。 — depends-on: 1.6
- [ ] **1.8** hook：`web/src/hooks/world/useWorldGraph.ts` 新增 `useWorldGraph(novelId, centerUuid)`（并行拉 nodes/edges 解包 items）+ `useWorldGraphSeed(novelId)`，内部维护 `id→uuid` 旁路（来自 `uuid_by_id`），暴露 `uuidOf(pseudoId)`；queryKey 含 center_uuid。 — depends-on: 1.7
- [ ] **1.9** RelationshipsTab：`web/src/components/world-model/relationships/RelationshipsTab.tsx` 数据源切 `useWorldGraphSeed`+`useWorldGraph`。`centerId` 仍 number（伪 id）；`onSelectEntity(pseudoId)`→`setCenterUuid(uuidOf(pseudoId))`；传 StarGraph 的 entities/relationships 仍为 `WorldEntity[]`/`WorldRelationship[]`。**不改 StarGraph/buildGraph 签名**。写操作按后端 403 表现。 — depends-on: 1.8

> ⚠️ 门闩的 world.py 写 handler 注入由 backend-graph 在 1.3 后补做（同一文件所有权）。backend-gate 不碰 world.py。故补一串联任务：

- [ ] **1.10** world.py 写门闩注入：backend-graph 在 `app/api/world.py` 新增 `_reject_if_entity_rel_writes_disabled()`（读 settings.world_entity_rel_writes_enabled，关时 `HTTPException(403, _error_detail("world_entity_rel_writes_disabled", ...))`），注入 §0.6.2 全部 14 个写 handler 入口。**不拦** systems/GET/bootstrap/generate/worldpack。 — depends-on: 1.3, 1.4

---

### Phase 2: 联调与验证（p2，三轨完成后）

- **current_phase**: `2`
- **task_phase**: `2`
- **Parallel ID**: `p2`
- **depends-on**: p1

- [ ] **2.1** Service 单测 `tests/graphiti/test_graph_read_service.py`（mock driver）：去重/孤立中心/LIMIT 50/labels→entity_type/seed 最近 created_at/空图。 — depends-on: p1
- [ ] **2.2** API 单测 `tests/api/test_world_graph.py`：center_uuid 缺失→422/novel 不存在→404/schema 完整/limit 恒 50/`_pseudo_id` 确定性。 — depends-on: p1
- [ ] **2.3** 门闩回归 `tests/api/test_world_entity_rel_write_gate.py`：W1 写路径→403+code DB 无变更；W2 GET→200；W3 apply 禁用 type 失败；W4 apply 仅 system 成功；W5 开关 True 恢复；W6 bootstrap/generate 仍可写。 — depends-on: p1
- [ ] **2.4** 前端单测 `web/src/__tests__/buildGraph.test.ts`：number id 回归（禁止 string 化）+ Wire1 解包连边。 — depends-on: p1
- [ ] **2.5** e2e `web/e2e/integration/world-graph.spec.ts`：seed→渲染/点卫星→uuid 旁路重拉/选边→Inspector 只读/写→4xx。 — depends-on: p1
- [ ] **2.6** 收尾：`uv run pytest tests/graphiti/ tests/api/test_world_graph.py tests/api/test_world_entity_rel_write_gate.py tests/test_context_assembly.py`；`cd web && pnpm test buildGraph`；ruff/typecheck；方案文档进度勾选；按 `docs/HISTORY_GUIDE.md` 记 history。 — depends-on: 2.1, 2.2, 2.3, 2.4, 2.5

---

## 总计

**Total Tasks**: 16（Phase1 轨道A:4 + B:2 + C:4 + 串联1.10 = 11 并行·p1；Phase2:6 联调·p2）

**并行结构**：
- **p1 并行**：轨道 A（backend-graph，1.1→1.2→1.3→1.10）、轨道 B（backend-gate，1.4→1.5）、轨道 C（frontend-graph，1.6→1.7→1.8→1.9）三轨同时启动。
- **1.10 串联**：依赖 A 的 1.3（world.py 文件）+ B 的 1.4（settings），由 backend-graph 在自身轨道内完成（避免双写 world.py）。
- **p2 串行联调**：p1 全部完成后进入 Phase 2 验证。
