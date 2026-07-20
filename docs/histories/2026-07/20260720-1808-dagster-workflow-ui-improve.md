## [2026-07-20 18:08] | Task: 改进 Dagster 工作流运行详情（重跑门禁/产物/事件/节点图）

### 🤖 Execution Context

- **Agent ID**: `team-lead@dagster-workflow-ui-improve-team`（fullstack-pipeline Agent Teams）
- **Base Model**: `sonnet[1m]`
- **Runtime**: Claude Code / CCG fullstack-pipeline

### 📥 User Query

> 改进 Dagster 工作流前端页：重跑策略、产物查看、类 Dify 节点可视化、Event 过滤；批准 plan 后用 Agent Team 并行；中途改为 UX 先行，外部生成 PNG 后再继续前端。

### 🛠 Changes Overview

**Scope:** `app/api` + `app/core/graphiti` + `web` pipeline 运行详情 + 任务/UX 文档

**Key Actions:**

- **后端**: `evaluate_graphiti_rerun` 门禁；`GET /outputs`；events `verbose`；additive `run_graph`；单测
- **前端**: canvas-primary 运行详情（重跑 reason、只读 xyflow、Events debug、OutputDrawer）
- **UX**: 布局选型批次（单布局 + 多功能形态）；sketch `assets/copilot工作区.png` 白色样式；主变体 canvas-primary（并入 debug 开关与 split 抽屉交互）
- **联调**: 契约对齐 + pytest/vitest 回归

### 🧠 Design Intent (Why)

- 成功且全 completed 不可误触重跑；服务端权威门禁
- 运行详情对齐 Dify **run 详情**而非编辑器
- 默认精简事件，debug 开 verbose
- 产物只读抽屉，截断防 OOM

### 📁 Files Modified

- `app/core/graphiti/rerun_policy.py`（新）
- `app/api/pipeline.py`
- `tests/graphiti/test_rerun_policy.py`（新）
- `tests/test_api_pipeline_viewer.py`（新）
- `web/src/pages/PipelinePage.tsx`
- `web/src/components/pipeline/{PipelineRunGraph,PipelineAssetNode,OutputDrawer,EventsPanel}.tsx`（新）
- `web/src/lib/pipeline/*`（新）
- `web/src/hooks/pipeline/{useRunEvents,usePipelineOutput}.ts`
- `web/src/services/pipelineApi.ts`, `web/src/types/pipeline.ts`
- `web/src/__tests__/{PipelinePage,pipelineUtils}.test.ts`
- `ux/pipeline-run-detail/`（浅色：`20260720_173539_split-detail-drawer` / `174249_canvas-primary` / `174351_events-debug-toggle`）
- `.ccg/tasks/dagster-workflow-ui-improve/*`（task/tasks/ux README·variants·recommendation）
- skill 侧：`ux-prototype-generator` 已对齐「批量布局选型」语义（本机 skill 目录，非本仓）

### ✅ Verification

- pytest: `test_rerun_policy` + `test_api_pipeline_viewer` → passed
- vitest: PipelinePage + pipelineUtils → 15 passed
- UX：三变体带 sketch 串行生成成功；用户确认 split 形态为正确范式后补 canvas/events 浅色图
- 真机/live Dagster e2e：本轮以自动化契约测试为主；queued 无 run_id、线性边 vs parents 为已知边界

### 遗留

- `run_graph` 边默认线性链（非完整 asset parents）
- UX PNG 若未纳入 git，可用 task `ux/prompts` + sketch 重生成
- 合并前可再扫一遍 diff
