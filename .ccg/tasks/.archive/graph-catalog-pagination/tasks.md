# graph catalog 接口按需分页加载 + 前端滚动检索优化 — Implementation Tasks

> Change ID: graph-catalog-pagination
> currentPhase: 4-parallel

---

### Phase 1: 需求与设计（已完成）

- **current_phase**: `1`
- **task_phase**: `1`
- **Parallel ID**: ``
- **depends-on**: 无

- [x] **1.1** 检索 catalog 接口与前端图目录消费链路 — plan: §1;§2 — depends-on: 无
- [x] **1.2** 分析分页方案（含章节倒序兜底）并确认需求边界 — plan: §1 — depends-on: 1.1
- [x] **1.3** 撰写 backend-design / plan.md — plan: §2;§5;§6 — depends-on: 1.2

---

### Phase 2: 后端实现

- **current_phase**: `4`
- **task_phase**: `2`
- **Parallel ID**: `p1`
- **depends-on**: 无

- [x] **2.1** 新增 `GraphCatalogPage` 与 cursor 编解码 — plan: §6:GraphCatalogPage;§6:_encode_catalog_cursor — depends-on: 无
- [x] **2.2** 改造 `list_graph_catalog` keyset Cypher — plan: §6:list_graph_catalog;§3;§4 — depends-on: 2.1
- [x] **2.3** 改造 `list_graph_catalog_ep` + 新增点读 ep — plan: §5:GET /api/novels/{id}/world/graph/catalog;§5:GET /api/novels/{id}/world/graph/entities/{uuid};§6:list_graph_catalog_ep;§6:get_graph_entity_ep — depends-on: 2.2
- [x] **2.4** Copilot `list_entities` 循环分页 — plan: §6:list_entities — depends-on: 2.2
- [x] **2.5** 后端单测/API 测（按 research/test-matrix-backend P0） — plan: §7:1;§7:2 — depends-on: 2.3;2.4

---

### Phase 3: 前端实现

- **current_phase**: `4`
- **task_phase**: `3`
- **Parallel ID**: `p1`
- **depends-on**: 无

- [x] **3.1** 类型与 `worldApi` 契约 — plan: §6:listGraphCatalog;§5:GET /api/novels/{id}/world/graph/catalog — depends-on: 无
- [x] **3.2** `useWorldGraphCatalog` infinite + `useWorldGraphEntity` 点读 — plan: §6:useWorldGraphCatalog;§6:useWorldGraphEntity — depends-on: 3.1
- [x] **3.3** `EntityNavigator` 滚动/服务端过滤/失败保留 — plan: §6:EntityNavigator;§3 — depends-on: 3.2
- [x] **3.4** Atlas/Copilot 消费适配 + e2e mock envelope（test-matrix-frontend P0） — plan: §5;§7:2 — depends-on: 3.3

---

### Phase 4: 联调与验证

- **current_phase**: `5`
- **task_phase**: `4`
- **Parallel ID**: ``
- **depends-on**: `p1`

- [x] **4.1** 前后端联调：滚动、过滤、点读、末页终止（test-matrix-merged P0） — plan: §7:4;§5 — depends-on: 2.5;3.4 · verdict PASS · reports in research/
- [x] **4.2** Copilot 回归与 history/文档同步 — plan: §7:1;§8 — depends-on: 4.1

---

## 总计

**Total Tasks**: 12（Phase1 完成 3；待实施 9）
