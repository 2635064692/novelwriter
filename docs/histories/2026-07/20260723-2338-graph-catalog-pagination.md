## [2026-07-23 23:38] | Task: graph catalog 按需分页 + 前端滚动检索

### 🤖 Execution Context

- **Agent ID**: `graph-catalog-pagination-team` / main lead
- **Base Model**: Claude (lead) + backend/frontend/QA subagents + Codex review
- **Runtime**: fullstack-pipeline Phase 1–5

### 📥 User Query

> graph catalog 接口按需分页加载 + 前端滚动检索优化；plan 审核通过后实施；需按三份单测矩阵做验收回归；team 协作。

### 🛠 Changes Overview

**Scope:** backend Graphiti catalog read path + world HTTP + Copilot list_entities；frontend Atlas EntityNavigator infinite scroll；tests/docs

**Key Actions:**

- **[Backend]** `GET /graph/catalog` 改为 keyset 分页 envelope（固定 50，章节倒序）；新增点读 `GET /graph/entities/{uuid}`；Copilot `list_entities` 内部分页累积
- **[Frontend]** `useInfiniteQuery` + 服务端 q/entity_type；EntityNavigator 四态/续页失败保留；e2e mock envelope
- **[QA]** 三矩阵 P0 对账 + 补测；integration PASS；backend 101 passed

### 🧠 Design Intent (Why)

全量 `limit=500` 裸数组在节点规模增大后带宽/内存爆炸；用 Episodic 章节倒序 keyset 分页保证稳定续页与业务排序语义；点读避免选中/深链依赖已加载页。破坏性 envelope 变更要求前后端同制品。

### 📁 Files Modified

- `app/schemas.py` — `GraphCatalogPage`
- `app/core/graphiti/service.py` — cursor + keyset Cypher
- `app/api/world.py` — catalog/entity ep + 503/映射
- `app/core/copilot/graph_read.py` — list_entities 循环分页
- `tests/graphiti/**` / `tests/api/test_world_graph.py` / `tests/copilot/**`
- `web/src/types/api.ts` / `services/api.ts` / `hooks/world/useWorldGraph.ts`
- `web/src/components/atlas/entities/EntityNavigator.tsx` + Atlas/Copilot 消费
- `web/e2e/integration/world-graph.spec.ts` + FE unit tests
- `docs/exec-plans/active/atlas-graphiti-read-source.md` — catalog 契约同步
- `.ccg/tasks/graph-catalog-pagination/**` — plan/requirements/matrix/reports

### ✅ Verification

- Backend: `101 passed, 6 deselected` (network)
- FE catalog/hook/navigator/atlas unit green; `tsc -b` exit 0
- Matrix acceptance: covered 81 / partial 11 / missing 0 / skip 12 (network+e2e env)
- Copilot graph_read: `38 passed, 6 deselected`
- Pre-existing red (out of scope): BYOK api tests, WorldBuildPanel, e2e login route

### ⚠ Residual / Known

- Network live BE-056…067 未跑
- Copilot atlasSummary 仅统计已加载 catalog 页
- 类型芯片固定 known list + Other

### 📦 Close-out (2026-07-27)

- 用户手动验收通过
- 任务归档：`.ccg/tasks/.archive/graph-catalog-pagination/`
- 提交：graph catalog 分页 + 前端滚动检索全栈改动
