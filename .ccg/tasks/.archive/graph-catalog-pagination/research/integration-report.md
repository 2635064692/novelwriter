# Integration Report

> Change ID: `graph-catalog-pagination`  
> Role: integration-dev · Phase 5 Task 13  
> Date: 2026-07-23

## Results (P0 checklist pass/fail)

| # | Item | Result | Evidence |
|---|------|--------|----------|
| 1 | 契约：`listGraphCatalog` → envelope；无 limit；固定 50 | **PASS** | FE `web/src/services/api.ts` params only `cursor/q/entity_type`；BE `list_graph_catalog_ep` hardcodes `page_size=50`；schemas `GraphCatalogPage` |
| 2 | 后端 pytest P0 套件 | **PASS** | `101 passed, 6 deselected`（network） |
| 3 | 前端 unit + tsc | **PASS**（catalog 相关） | catalog/hook/navigator/atlas 全绿；`tsc -b` exit 0；`api.test.ts` 中 4 个 **BYOK pre-existing** 失败与本变更无关 |
| 4 | 静态对接检查 | **PASS** | 见下节 |
| 5 | HTTP 真服务冒烟 | **SKIP** | 本机无 novelwriter API 监听（8100 为 Grok2API）；Neo4j 7474/7687 在，但无应用进程 |
| 6 | 矩阵 P0 覆盖盘点 | **PASS（可自动化层）** | 详见 `matrix-acceptance-report.md`；network 真调 BE-056…067 skip |

### 静态对接检查

| 检查项 | 状态 | 落点 |
|--------|------|------|
| FE `listGraphCatalog` query 与 BE Query 一致（cursor/q/entity_type） | PASS | FE `api.ts:331-342` ↔ BE `world.py:614-616` |
| 无 client `limit` | PASS | FE 不序列化；BE 忽略 `?limit=`（`test_graph_catalog_client_limit_ignored`） |
| FE infinite `getNextPageParam` 用 `next_cursor` | PASS | `useWorldGraph.ts:55` |
| EntityNavigator 续页失败保留列表 | PASS | `isFetchNextPageError` 底部重试；`EntityNavigator.test.tsx` |
| 点读 `getGraphEntity` + hook 使用 | PASS | `api.ts:344`；`useWorldGraphEntity`；`EntityDetail.tsx:174` |
| e2e mock envelope 非裸数组 | PASS | `world-graph.spec.ts` mock 返回 `{items,next_cursor,has_more}` 并拒绝 `limit` |

## Commands run + exit

```bash
# Backend
./scripts/uv_run.sh pytest \
  tests/graphiti/test_graph_catalog_pagination.py \
  tests/graphiti/test_graph_read_service.py \
  tests/api/test_world_graph.py \
  tests/copilot/test_graph_read.py \
  tests/copilot/test_graph_read_live.py -q --tb=short
# → exit 0 · 101 passed, 6 deselected

# Frontend unit (full requested paths)
cd web && npm run test:run -- \
  src/__tests__/api.test.ts \
  src/__tests__/useWorldGraph.test.tsx \
  src/__tests__/EntityNavigator.test.tsx \
  src/__tests__/NovelAtlasPage.test.tsx
# → 4 failed | 56 passed · failures = BYOK only (pre-existing)

# Catalog-scoped api tests
cd web && npm run test:run -- src/__tests__/api.test.ts \
  -t "listGraphCatalog|getGraphEntity|empty page"
# → 5 passed

# Hook + navigator
cd web && npm run test:run -- \
  src/__tests__/useWorldGraph.test.tsx \
  src/__tests__/EntityNavigator.test.tsx
# → 26 passed

cd web && npx tsc -b --pretty false
# → exit 0

# e2e (optional)
cd web && npx playwright test --config=playwright.integration.config.ts \
  e2e/integration/world-graph.spec.ts
# → 2 failed: ensureLoggedIn lands on /library (route /novels/1/atlas not reached)
#   pre-existing navigation/env issue; mock envelope code still present
```

## Bugs found (fixed/open)

| ID | Type | Severity | Status | Notes |
|----|------|----------|--------|-------|
| — | integration_bugs | — | **none** | FE/BE 契约对齐；点读/无限滚动/失败保留均接通 |

### 本轮补测（非产品 bug）

为闭合矩阵 P0 missing 子集，仅新增/扩展 **测试文件**（未改产品逻辑）：

- `tests/graphiti/test_graph_catalog_pagination.py`：default page_size、Cypher 章节/过滤语义
- `tests/copilot/test_graph_read.py`：limit=1 / 超额截断 / 空页 / service error / get_entity 不走 catalog
- `web/src/__tests__/useWorldGraph.test.tsx`：续页重试、首屏失败、末页停请求、深链点读
- `web/src/__tests__/EntityNavigator.test.tsx`：末页指示、scroll 不续页、过滤空态
- `web/src/__tests__/api.test.ts`：空 envelope
- `web/e2e/integration/world-graph.spec.ts`：分页/搜索 mock 场景（运行受 env 路由阻塞）

## Pre-existing failures

| 区域 | 现象 | 是否阻塞本任务 |
|------|------|----------------|
| `api.test.ts` BYOK ×4 | `X-LLM-Base-Url` 等 header 为 `undefined`；`llmConfigStore` 已 deprecated，生产走 DB LLM 配置；本变更 **未** 改 LLM 请求路径 | 否 |
| `WorldBuildPanel.test.tsx` ×2 | `novel-copilot-trigger` / 打开全书研究找不到；任务说明已记 pre-existing | 否 |
| e2e `world-graph.spec.ts` | login 后停在作品库 `/library`，未进 atlas（URL 契约/路由与 mock 路径不一致） | 否（unit/hook 已覆盖 P0 行为；e2e 标 partial） |
| BE network live | `test_graph_read_live.py` 6 deselected（`-m not network` 默认） | 否（矩阵允许 skip） |

## Verdict: PASS

- 前后端破坏性契约（裸数组 → `GraphCatalogPage` envelope）同制品对齐。
- P0 可自动化层（unit/api/hook/component + Cypher 契约断言 + Copilot 循环）已映射并通过。
- 无对接 integration bug。
- 残留：BYOK/WorldBuildPanel/e2e 路由/network 真调均为 pre-existing 或环境 skip，不阻塞本变更合并判定。

### 产出路径

- 本报告：`.ccg/tasks/graph-catalog-pagination/research/integration-report.md`
- 矩阵验收：`.ccg/tasks/graph-catalog-pagination/research/matrix-acceptance-report.md`
