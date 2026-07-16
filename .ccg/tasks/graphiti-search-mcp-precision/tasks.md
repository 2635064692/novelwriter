# 按 Graphiti MCP 方式优化图谱检索精度 — Implementation Tasks

> Change ID: graphiti-search-mcp-precision  
> currentPhase: 2-plan  
> plan: plan.md

---

### Phase 1: 上下文检索与改点清单

- **current_phase**: `1`
- **task_phase**: `1`
- **Parallel ID**: ``
- **depends-on**: 无

- [x] **1.1** 全量定位 Graphiti/Copilot 检索链路改点 — depends-on: 无
- [x] **1.2** 对照 MCP 能力做差距矩阵与修改优先级 — depends-on: 1.1

---

### Phase 2: 实现规划

- **current_phase**: `2`
- **task_phase**: `2`
- **Parallel ID**: ``
- **depends-on**: 无

- [x] **2.1** 撰写 plan.md（目标/recipe/分层/伪码/测试/风险） — depends-on: 无
- [x] **2.2** 按 Codex 审查闭合 plan（hydrate/recall guard/limit/测试矩阵） — depends-on: 2.1
- [ ] **2.3** 用户确认计划 + 选择执行模式 — depends-on: 2.2

---

### Phase 3: 编码实现

- **current_phase**: `3`
- **task_phase**: `3`
- **Parallel ID**: ``
- **depends-on**: 无

- [ ] **3.1** Service.search：mode + recipe 选择 + limit 策略；默认 combined 兼容 — depends-on: 无
- [ ] **3.2** Gateway：search_nodes / search_facts / dual search 透传 filter/center — depends-on: 3.1
- [ ] **3.3** _find_from_world_rows：top-k、drop 无 term、name exact boost — depends-on: 3.2
- [ ] **3.4** prompting 工作流与 find 文案对齐 MCP 序列 — depends-on: 3.3
- [ ] **3.5** 单测：service recipe + graph_read 打包契约 — depends-on: 3.3
- [ ] **3.6** （可选）live 噪声对比 + 更新 search live 脚本参数 — depends-on: 3.5

---

### Phase 4: 度量与收口

- **current_phase**: `4`
- **task_phase**: `4`
- **Parallel ID**: ``
- **depends-on**: 无

- [ ] **4.1** 与基线对比 M1–M4；记录 history — depends-on: 无
- [ ] **4.2** 更新 task.json 状态 — depends-on: 4.1

---

## 总计

**Total Tasks**: 12（Phase1 完成 2；Phase2 完成 1；待执行 9）
