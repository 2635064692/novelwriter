# 改进 Dagster 工作流前端页 — Implementation Tasks

> Change ID: dagster-workflow-ui-improve  
> status: **completed**  
> currentPhase: `8-done`  
> strategy: fullstack-pipeline  
> plan: plan.md  
> requirement: research/requirement-boundary.md  
> ux: canvas-primary（浅色 sketch `assets/copilot工作区.png`）  
> history: docs/histories/2026-07/20260720-1808-dagster-workflow-ui-improve.md 

**plan 引用约定**：`§N` 或 `§N:符号`（接口用路径片段；函数用矩阵名；多引用 `;` 分隔）。

---

### Phase 1: 需求收敛与 UX 任务定义

- **current_phase**: `1-explore`
- **task_phase**: `1`
- **Parallel ID**: ``
- **depends-on**: 无

- [x] **1.1** Phase1 上下文检索（运行详情/重跑/checkpoint/event） — plan: §1;§2 — depends-on: 无
- [x] **1.2** 可复用组件检索（@xyflow / 无 Dify 套件） — plan: §2b.2;§2b.4 — depends-on: 1.1
- [x] **1.3** 四项问题根因与契约缺口 — plan: §1;§8 — depends-on: 1.2
- [x] **1.4** creative-explore 边界文档（S1–S16 Accept + R6） — plan: §1 — depends-on: 1.3
- [x] **1.5** 定义 UX 三变体说明与 prompt 归档（不生成 PNG） — plan: §2b.8;§1 — depends-on: 1.4
- [x] **1.6** 标记需求边界已确认，explore 可进入后端设计 — plan: §1;§9 — depends-on: 1.5

---

### Phase 2: 后端设计（契约）

- **current_phase**: `2-backend-design`
- **task_phase**: `2`
- **Parallel ID**: ``
- **depends-on**: 无

- [x] **2.1** 设计重跑门禁契约（允许状态集、排队中拒绝、错误码/文案） — plan: §5:POST /api/pipeline/runs;§6:evaluate_graphiti_rerun — depends-on: 无
- [x] **2.2** 设计产物读取 API（output_id 或 asset+partition；截断与权限） — plan: §5:GET /api/pipeline/outputs;§6:get_pipeline_output — depends-on: 2.1
- [x] **2.3** 设计事件过滤契约（essential vs verbose） — plan: §5:GET /api/pipeline/runs/{run_id}/events;§6:get_run_events — depends-on: 2.1
- [x] **2.4** 设计运行详情节点图 DTO（order、edges、status、output ref） — plan: §5:GET /api/pipeline/runs;§6:build_run_graph_nodes;§2b.3 — depends-on: 2.2
- [x] **2.5** 输出 plan.md / backend-design 指针并 HARD STOP 等用户确认 — plan: §5;§6;§9 — depends-on: 2.4

---

### Phase 3: 设计确认 Gate

- **current_phase**: `3-design-confirm`
- **task_phase**: `3`
- **Parallel ID**: ``
- **depends-on**: 无

- [x] **3.1** 用户确认 plan.md（含 §2b 前端）与执行模式 — plan: §9;§2b;§5;§6 — depends-on: 无

---

### Phase 4: UX 原型生成（可选，不阻塞编码启动约定）

- **current_phase**: `4-parallel`
- **task_phase**: `4`
- **Parallel ID**: `p0`
- **depends-on**: 无

- [x] **4.1** 生成 canvas-primary UX PNG（主题 token + pipeline 样式） — plan: §2b.8:canvas-primary;§2b.6 — depends-on: 无
- [x] **4.2** 生成 split-detail-drawer UX PNG — plan: §2b.8:split-detail-drawer;§2b.3 — depends-on: 4.1
- [x] **4.3** 生成 events-debug-toggle UX PNG — plan: §2b.8:events-debug-toggle;§2b.7 — depends-on: 4.2
- [x] **4.4** 用户选定主变体（默认 canvas-primary） — plan: §2b.8 — depends-on: 4.3

---

### Phase 5: 后端实现

- **current_phase**: `4-parallel`
- **task_phase**: `5`
- **Parallel ID**: `p1`
- **depends-on**: 无

- [x] **5.1** 实现 POST /runs 重跑门禁与防重复 — plan: §5:POST /api/pipeline/runs;§6:evaluate_graphiti_rerun;§6:trigger_run — depends-on: 无
- [x] **5.2** 实现 GET 产物 payload API + 鉴权 — plan: §5:GET /api/pipeline/outputs;§6:get_pipeline_output;§6:load_output_payload — depends-on: 5.1
- [x] **5.3** 实现 events 过滤（verbose）与 type/level — plan: §5:GET /api/pipeline/runs/{run_id}/events;§6:get_run_events;§6:_serialize_event_record — depends-on: 5.1
- [x] **5.4** 补充 runs/节点图聚合字段（若需要） — plan: §5:GET /api/pipeline/runs;§6:build_run_graph_nodes — depends-on: 5.2
- [x] **5.5** 后端单测（门禁、产物、过滤） — plan: §7:1;§7:2 — depends-on: 5.4

---

### Phase 6: 前端实现

- **current_phase**: `4-parallel`
- **task_phase**: `6`
- **Parallel ID**: `p1`
- **depends-on**: 无
- **STATUS**: UX 外部 PNG 已确认；主变体 canvas-primary；gate 已解除，#22–#26 恢复

- [x] **6.1** 重跑按钮门禁 UI + 禁用原因 + 排队反馈 — plan: §2b.7;§6:canRerunSelected;§5:POST /api/pipeline/runs — depends-on: 无
- [x] **6.2** Event 默认精简 + debug 开关 — plan: §2b.7;§6:filterEvents;§6:useRunEvents;§5:GET /api/pipeline/runs/{run_id}/events — depends-on: 6.1
- [x] **6.3** 产物只读抽屉对接 API — plan: §2b.4:OutputDrawer;§6:OutputDrawer;§5:GET /api/pipeline/outputs — depends-on: 6.1
- [x] **6.4** 只读 xyflow 节点图画布（状态/结果入口） — plan: §2b.3;§2b.4:PipelineRunGraph;§6:PipelineRunGraph;§6:build_run_graph_nodes — depends-on: 6.3
- [x] **6.5** 前端单测 / PipelinePage 测试更新 — plan: §7:2;§6:canRerunSelected;§6:filterEvents — depends-on: 6.4

---

### Phase 7: 联调

- **current_phase**: `5-integration`
- **task_phase**: `7`
- **Parallel ID**: ``
- **depends-on**: p1

- [x] **7.1** 真实接口联调：重跑/产物/事件/节点状态 — plan: §3;§5;§7:4 — depends-on: 无
- [x] **7.2** 修复联调问题并回归 — plan: §7:2;§7:4;§8 — depends-on: 7.1

---

### Phase 8: 验证与归档

- **current_phase**: `8-done`
- **task_phase**: `8`
- **Parallel ID**: ``
- **depends-on**: 无

- [x] **8.1** UX-Lab / e2e 关键路径验收 — plan: §2b.5;§2b.7;§7:4 — depends-on: 无
- [x] **8.2** history 文档 + task 归档 + UX 文档同步（浅色 sketch 三变体） — plan: §1;§9 — depends-on: 8.1

---

## 总计

**Total Tasks**: 28（全部完成）  
**Note**: 主 UX 变体 `canvas-primary`；sketch `assets/copilot工作区.png` 白色样式；实现并入 debug 事件开关与产物抽屉。
