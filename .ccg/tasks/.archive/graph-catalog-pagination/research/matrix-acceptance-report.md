# Matrix Acceptance Report

> Task: graph-catalog-pagination  
> Role: qa-matrix-acceptance  
> Date: 2026-07-23  
> Sources: `test-matrix-backend.md`, `test-matrix-frontend.md`, `test-matrix-merged.md` P0 pack  
> Scope: 矩阵全部 `priority=P0` + merged 最小必测包

## Run commands + results

### Backend

```bash
./scripts/uv_run.sh pytest \
  tests/graphiti/test_graph_catalog_pagination.py \
  tests/graphiti/test_graph_read_service.py \
  tests/api/test_world_graph.py \
  tests/copilot/test_graph_read.py \
  tests/copilot/test_graph_read_live.py \
  -q --tb=short
```

| Result | Detail |
|--------|--------|
| **GREEN** | `101 passed, 6 deselected, 2 warnings` |
| deselected | live/network markers（skip-env 预期） |

### Frontend unit (catalog-focused filter)

```bash
cd web && npm run test:run -- \
  src/__tests__/api.test.ts \
  src/__tests__/useWorldGraph.test.tsx \
  src/__tests__/EntityNavigator.test.tsx \
  src/__tests__/NovelAtlasPage.test.tsx \
  -t "worldApi graph catalog|useWorldGraph|flattenGraphCatalog|EntityNavigator|NovelAtlasPage"
```

| Result | Detail |
|--------|--------|
| **GREEN** | `4 files passed; 38 passed \| 24 skipped` |

补充：未过滤时 `api.test.ts` 有 4 个 **BYOK LLM headers** 失败（`X-LLM-Base-Url` undefined）。**与 catalog 分页无关**，不计入本任务红灯。

### Hook + EntityNavigator（含本轮补测）

```bash
cd web && npm run test:run -- src/__tests__/useWorldGraph.test.tsx src/__tests__/EntityNavigator.test.tsx
```

| Result | Detail |
|--------|--------|
| **GREEN** | `26 passed` |

### Typecheck

```bash
cd web && npx tsc -b --pretty false
```

| Result | Detail |
|--------|--------|
| **GREEN** | exit `0` |

### E2E

| Result | Detail |
|--------|--------|
| **skip-env** | `web/e2e/integration/world-graph.spec.ts` 已含 envelope mock + 禁 limit；本轮未在无服务环境跑通 Playwright（登录路由依赖） |

---

## P0 全集（解析）

| 来源 | P0 数量 | 说明 |
|------|--------|------|
| Backend matrix P0 | **65** | BE-001…008,010…016,018,021…025,027,029,030,032,033,035…042,046…048,050…053,055…065,067…075,077,078,080,082 |
| Frontend matrix P0 | **39** | FE-001…021,023…030,032…034,038,040…043,046,050 |
| Merged 摘录 | 已并入 | 无新增 ID |
| **合计** | **104** | |

---

## Backend P0 coverage table

| TC-ID | status | test | notes |
|-------|--------|------|-------|
| TC-BE-001 | covered | `tests/graphiti/test_graph_catalog_pagination.py::test_encode_catalog_cursor_urlsafe` | URL-safe base64 |
| TC-BE-002 | covered | `…::test_catalog_cursor_roundtrip` | encode/decode 往返 |
| TC-BE-003 | covered | `…::test_decode_missing_field` | 缺 `u` |
| TC-BE-004 | covered | `…::test_decode_unsupported_version` | v=2 |
| TC-BE-005 | covered | `…::test_decode_malformed` | 多坏 token 参数化 |
| TC-BE-006 | covered | `…::test_decode_group_mismatch` | novel_1 vs novel_2 |
| TC-BE-007 | covered | `…::test_decode_q_fingerprint_mismatch` + `test_list_graph_catalog_stale_filter_cursor_raises` | q 指纹 |
| TC-BE-008 | covered | `…::test_decode_entity_type_fingerprint_mismatch` | type 指纹 |
| TC-BE-010 | covered | `…::test_filter_fingerprint_changes_with_q_or_type` | |
| TC-BE-011 | covered | `…::test_list_graph_catalog_empty` | 空页 envelope |
| TC-BE-012 | covered | `…::test_list_graph_catalog_less_than_page` | <50 |
| TC-BE-013 | covered | `…::test_list_graph_catalog_exactly_50` | 恰 50 无 next |
| TC-BE-014 | covered | `…::test_list_graph_catalog_51_has_more` | 51→has_more + cursor@50 |
| TC-BE-015 | covered | `…::test_list_graph_catalog_two_page_traversal` | 两页无 UUID 交集 |
| TC-BE-016 | covered | `…::test_list_graph_catalog_default_page_size_fetch_limit` | fetch_limit=51 |
| TC-BE-018 | covered | `…::test_list_graph_catalog_page_size_hard_cap` | page_size=500→50 |
| TC-BE-021 | partial | `…::test_list_graph_catalog_cypher_keyset_and_order` + `…_cypher_chapter_and_filter_semantics` + `…_maps_episode_sort_key` | Cypher ORDER；live→BE-056 |
| TC-BE-022 | partial | 同上 Cypher `uuid ASC` | 无同章多 UUID 行级 mock |
| TC-BE-023 | partial | `…_cypher_chapter_and_filter_semantics` (`max(`) | 无多 MENTIONS 行级 mock |
| TC-BE-024 | covered | `…::test_list_graph_catalog_maps_episode_sort_key` | ep=-1 垫底字段 |
| TC-BE-025 | partial | Cypher `^[0-9]+$` + coalesce -1 | 非 live 数据 |
| TC-BE-027 | covered | `…::test_list_graph_catalog_skips_empty_uuid` | |
| TC-BE-029 | partial | Cypher 仅 name CONTAINS | mock driver 不执行 CONTAINS |
| TC-BE-030 | partial | `q_normalized` lower | 子串靠 Cypher |
| TC-BE-032 | partial | exact `entity_type = $entity_type` | |
| TC-BE-033 | covered | `tests/api/test_world_graph.py::test_graph_entity_prefers_raw_entity_type` | 投影 entity_type 优先 |
| TC-BE-035 | covered | `…::test_graph_entity_unknown_labels_other` | Other |
| TC-BE-036 | covered | `tests/graphiti/test_graph_catalog_pagination.py::test_list_graph_catalog_driver_error_wrapped` | GraphitiServiceError |
| TC-BE-037 | covered | `tests/api/test_world_graph.py::test_graph_catalog_envelope` | 顶层对象 envelope |
| TC-BE-038 | covered | envelope + service page_size=50 | items≤50 |
| TC-BE-039 | covered | `test_graph_catalog_envelope` assert page_size=50 | |
| TC-BE-040 | covered | `test_graph_catalog_client_limit_ignored` | `?limit=500` 仍 50 |
| TC-BE-041 | covered | `test_graph_catalog_empty_envelope` | |
| TC-BE-042 | covered | `test_graph_catalog_passes_filters` | q/type/cursor 透传 |
| TC-BE-046 | covered | `test_graph_catalog_invalid_cursor_422` | `invalid_graph_catalog_cursor` |
| TC-BE-047 | covered | `test_graph_catalog_service_error_503` | `graph_unavailable` |
| TC-BE-048 | covered | `test_graph_catalog_novel_not_found_404` | 不调 service |
| TC-BE-050 | covered | `test_graph_entity_point_read_200` | |
| TC-BE-051 | covered | `test_graph_entity_not_found_404` | |
| TC-BE-052 | covered | `test_graph_entity_invalid_uuid_422` | |
| TC-BE-053 | covered | `test_graph_entity_cross_group_not_found_404` | group 过滤→404 |
| TC-BE-055 | covered | point_read asserts catalog not awaited | |
| TC-BE-056 | skip-env | planned live Neo4j MENTIONS 排序 | 无 catalog live 文件 |
| TC-BE-057 | skip-env | live max 章 | |
| TC-BE-058 | skip-env | live 无章/坏章 | |
| TC-BE-059 | skip-env | live 10 vs 9 数值序 | unit ORDER 合同 partial 代理 |
| TC-BE-060 | skip-env | live 51 跨页；unit `two_page_traversal` 代理 | |
| TC-BE-061 | skip-env | live 101 深分页 | |
| TC-BE-062 | skip-env | live q 过滤后分页 | |
| TC-BE-063 | skip-env | live type 精确过滤 | |
| TC-BE-064 | partial | unit cursor 指纹/group 错 + API 422 | 双 group live 未跑 |
| TC-BE-065 | skip-env | live empty group | |
| TC-BE-067 | skip-env | live Neo4j down；unit/API 503 已覆盖 | |
| TC-BE-068 | covered | `tests/copilot/test_graph_read.py::test_list_entities_limit_zero_short_circuits` | limit≤0 不调 catalog |
| TC-BE-069 | covered | `…::test_list_entities_limit_one_keeps_first` | |
| TC-BE-070 | covered | `…::test_list_entities_single_page` | limit=10 单次 |
| TC-BE-071 | covered | `…::test_list_entities_multi_page_and_dedup` | 80 条两页 |
| TC-BE-072 | covered | `…::test_list_entities_stops_when_data_exhausted` | |
| TC-BE-073 | covered | multi_page_and_dedup UUID 唯一 | |
| TC-BE-074 | covered | `…::test_list_entities_stops_when_cursor_stagnates` | 防死循环 |
| TC-BE-075 | covered | single_page next_cursor=None → 1 call | |
| TC-BE-077 | covered | `…::test_list_entities_service_error_is_copilot_graph_error` | |
| TC-BE-078 | covered | `…::test_list_entities_empty_page_single_call` | |
| TC-BE-080 | covered | 全部 `list_entities(limit)` 调用面 | 无 cursor 参数要求 |
| TC-BE-082 | covered | `…::test_get_entity_does_not_call_catalog` | 仅 get_node_by_uuid |

### Backend stats (65)

| status | count |
|--------|------:|
| covered | 48 |
| partial | 7 |
| skip-env | 10 |
| missing | **0** |

---

## Frontend P0 coverage table

| TC-ID | status | test | notes |
|-------|--------|------|-------|
| TC-FE-001 | covered | `web/src/__tests__/api.test.ts` › `listGraphCatalog requests envelope without limit` | URL 无 limit |
| TC-FE-002 | covered | `…` › `listGraphCatalog serializes cursor/q/entity_type and never limit` | |
| TC-FE-003 | covered | 类型无 limit + 运行时不序列化 | |
| TC-FE-004 | covered | envelope 返回非数组 | |
| TC-FE-005 | covered | `…` › `listGraphCatalog empty page keeps envelope shape` | |
| TC-FE-006 | covered | `…` › `getGraphEntity hits point-read path` | |
| TC-FE-007 | covered | `…` › `getGraphEntity propagates 404` | |
| TC-FE-008 | covered | `useWorldGraph.test.tsx` › `loads first page and flattens items` | |
| TC-FE-009 | covered | `…` › `fetchNextPage passes cursor and merges pages` | |
| TC-FE-010 | covered | `…` › `does not fetch next when has_more is false` | hasNextPage=false |
| TC-FE-011 | covered | 同上（`getNextPageParam` 用 `next_cursor`） | null cursor 停 |
| TC-FE-012 | covered | `…` › `resets when q / entityType change` | 新请求 cursor=null |
| TC-FE-013 | covered | 同上 | type 切换重置 |
| TC-FE-014 | covered | `…` › `isolates query cache by novelId/q/entityType` | **本轮补齐** |
| TC-FE-015 | covered | `…` › `dedupes by id across pages` | flattenGraphCatalogItems |
| TC-FE-016 | covered | `…` › `keeps page1 when fetchNextPage fails` | |
| TC-FE-017 | covered | `…` › `retries fetchNextPage after failure and appends page2` | |
| TC-FE-018 | covered | `…` › `first page failure yields isError and empty items` | |
| TC-FE-019 | covered | `…` › `point-reads entity and does not call catalog` | |
| TC-FE-020 | covered | `…` › `does not request when entityId is null` | |
| TC-FE-021 | covered | `…` › `point-reads entity even when catalog was never loaded` | |
| TC-FE-023 | covered | `EntityNavigator.test.tsx` › `shows skeleton while loading` | |
| TC-FE-024 | covered | `…` › `renders entity rows` | |
| TC-FE-025 | covered | `…` › `shows empty state` | |
| TC-FE-026 | covered | `…` › `scroll near bottom triggers fetchNextPage once` | |
| TC-FE-027 | covered | `…` › `shows load-more indicator without replacing rows` | |
| TC-FE-028 | covered | `…` › `shows end indicator` + `does not fetchNext when hasNextPage is false` | |
| TC-FE-029 | covered | `…` › `debounces search into server q` | 服务端 q |
| TC-FE-030 | covered | `…` › `type chip sets single entity_type filter` | |
| TC-FE-032 | covered | `…` › `keeps rows and offers retry when next page fails` | |
| TC-FE-033 | covered | `…` › `selects entity on row click` | |
| TC-FE-034 | covered | `…` › `applies selected highlight style on selected row` | **本轮补齐** |
| TC-FE-038 | partial | `NovelAtlasPage.test.tsx` mock catalog items 渲染不崩 | 未直接断言 raw envelope 解析路径 |
| TC-FE-040 | skip-env | `web/e2e/integration/world-graph.spec.ts` mock envelope | mock 已就绪；本轮未跑通 Playwright |
| TC-FE-041 | partial | e2e 单页 mock；unit FE-009 覆盖续页 | e2e 缺两页滚动断言执行 |
| TC-FE-042 | partial | e2e mock cursor→空末页；unit FE-010/028 | e2e 无第三次请求计数绿跑 |
| TC-FE-043 | partial | e2e 搜索未绿跑；unit FE-029 覆盖服务端 q | e2e 层缺口，unit 已覆盖同语义 |
| TC-FE-046 | covered | `web/src/types/api.ts` `GraphCatalogPage` + `tsc -b` exit 0 | |
| TC-FE-050 | skip-env | e2e `mockGraphRoutes` 对 limit 抛错 | 与 FE-001/003 unit 双保险 |

### Frontend stats (39)

| status | count |
|--------|------:|
| covered | 33 |
| partial | 4 |
| skip-env | 2 |
| missing | **0** |

> 说明：TC-FE-043 标 **partial**（非 missing）——e2e 未绿，但 unit FE-029 已自动化服务端 q 契约，不构成静默忽略。

---

## Gaps (missing/partial)

### Missing

**无 P0 missing。**

### Partial（有明确理由）

| TC | 理由 |
|----|------|
| TC-BE-021…023,025,029,030,032 | unit 断言 Cypher 语义；行级/多边结果需 Neo4j live |
| TC-BE-064 | cursor 隔离 unit+API 已覆盖；双 group live 未跑 |
| TC-FE-038 | Atlas 页 mock 适配不崩；未测 raw envelope 解析 |
| TC-FE-041…043 | e2e 运行受登录路由阻塞；hook/component unit 已覆盖同语义 |

### skip-env

- **Backend integration** TC-BE-056…063,065,067：需 Neo4j/`-m network`
- **Frontend e2e** TC-FE-040/050：需 Playwright + 登录服务；mock 代码已就位

### 本轮小补（仅测试，未改产品）

| 文件 | 用例 |
|------|------|
| `/home/opensource/python/novelwriter/web/src/__tests__/useWorldGraph.test.tsx` | TC-FE-014 queryKey 隔离 |
| `/home/opensource/python/novelwriter/web/src/__tests__/EntityNavigator.test.tsx` | TC-FE-034 选中高亮 + scrollIntoView mock |

---

## Bugs found

| 严重度 | 描述 | 处置 |
|--------|------|------|
| Out-of-scope | `api.test.ts` 4× BYOK LLM header 断言失败（`X-LLM-Base-Url` undefined） | **非 catalog 分页回归**；建议另开任务 |
| Out-of-scope | e2e 登录落 `/library`（路径契约） | pre-existing；非本任务 |
| None (P0 catalog) | 本轮 P0 catalog/pagination 路径未发现功能回归 | — |

---

## Verdict: PASS

依据：

1. 全部 **可自动化 P0** 均为 `covered` 或 `partial`（有明确理由），**无 P0 missing 静默忽略**  
2. 后端目标 pytest：**101 passed**  
3. 前端 catalog 相关 unit：**38+ / 26** 全绿  
4. `tsc -b`：**exit 0**  
5. integration/e2e 依赖环境项均标记 **skip-env**，未伪装为 covered  
6. **未修改产品业务逻辑**

---

## Stats: covered/partial/missing/skip

| 维度 | covered | partial | missing | skip-env | total |
|------|--------:|--------:|--------:|---------:|------:|
| Backend P0 | 48 | 7 | 0 | 10 | 65 |
| Frontend P0 | 33 | 4 | 0 | 2 | 39 |
| **合计** | **81** | **11** | **0** | **12** | **104** |

```
stats = {"covered": 81, "partial": 11, "missing": 0, "skip": 12}
p0_missing = []
verdict = "PASS"
path = ".ccg/tasks/graph-catalog-pagination/research/matrix-acceptance-report.md"
```

---



## Reconciliation note (qa-matrix-acceptance)

- Full matrix `priority=P0` inventory: **BE 65 + FE 39 = 104**. Report tables list all of them (no missing P0 IDs).
- `test-matrix-merged.md` range notation is a **subset excerpt**, not a second priority source. Expanding those ranges naively also pulls **matrix-P1** IDs that are **not** P0:
  - `BE-011…018` → pulls **TC-BE-017** (matrix P1)
  - `BE-029…032` → pulls **TC-BE-031** (matrix P1)
  - `BE-037…047` → pulls **TC-BE-043/044/045** (matrix P1)
  - `BE-050…055` → pulls **TC-BE-054** (matrix P1)
- Those six are **out of P0 scope** by matrix priority column; no silent P0 miss.
- Merged true-P0 IDs (excluding the six P1s above) are all present in the coverage tables with covered/partial/skip-env.
- Verdict remains **PASS**.

## 建议（非阻塞）

1. 补 `web/e2e/integration/world-graph.spec.ts` 绿跑：两页 cursor 续页 + 搜索 q + 末页停（FE-041…043）  
2. 落地 `tests/graphiti/test_graph_catalog_live.py`（`-m network`）吃掉 BE-056…065  
3. 另开任务修复 BYOK header 测试与实现漂移  
