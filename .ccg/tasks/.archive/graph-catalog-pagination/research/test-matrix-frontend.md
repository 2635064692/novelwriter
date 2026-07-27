# Frontend Test Matrix (Claude fallback)

> Gemini 双模型侧两次失败（参数错误 / API 500），由 Claude 按 `plan.md` §6.8–6.11 与 `backend-design.md` 补齐。  
> 技术栈：Vitest + RTL（`web/src/__tests__`）、Playwright e2e（`web/e2e`）。

### A. 测试分层与文件建议

| 层 | 建议文件 | 覆盖重点 |
|---|---|---|
| Unit | `web/src/__tests__/worldGraphApi.test.ts` | `listGraphCatalog` query 拼装、无 limit、envelope 解析 |
| Unit/Hook | `web/src/__tests__/useWorldGraph.test.tsx` | infinite query、过滤重置、点读、去重 |
| Component | `web/src/__tests__/EntityNavigator.test.tsx` | 滚动续页、搜索/类型、四态、失败保留 |
| Page | `web/src/__tests__/NovelAtlasPage.test.tsx`（增量） | catalog 适配不回归 |
| E2E | `web/e2e/integration/world-graph.spec.ts` | mock envelope；滚动/点读/过滤 |
| Types | `tsc --noEmit` / 现有 typecheck | `GraphCatalogPage` 契约 |

### B. 用例表

| ID | 层 | 组件/hook | 场景 | 前置/mock | 步骤 | 期望断言 | 优先级 | 自动化 |
|---|---|---|---|---|---|---|---|---|
| TC-FE-001 | unit | `listGraphCatalog` | 无参请求 | mock `authFetch` | 调用 `listGraphCatalog(1)` | URL 无 `limit`；可有空 query | P0 | 是 |
| TC-FE-002 | unit | `listGraphCatalog` | 带 cursor/q/type | 同上 | 传 `{cursor,q,entity_type}` | query 含三参数；**不含 limit** | P0 | 是 |
| TC-FE-003 | unit | `listGraphCatalog` | 忽略客户端 limit | 调用方误传 limit 字段 | 若类型禁止则编译失败；运行时不序列化 limit | 请求无 limit | P0 | 是 |
| TC-FE-004 | unit | `listGraphCatalog` | envelope 解析 | 响应 `{items,next_cursor,has_more}` | await api | 返回类型为 page 对象非数组 | P0 | 是 |
| TC-FE-005 | unit | `listGraphCatalog` | 空页 | items=[] has_more=false | await | 不抛；next_cursor null | P0 | 是 |
| TC-FE-006 | unit | `getGraphEntity` | 点读 URL | mock fetch | `getGraphEntity(1,uuid)` | 路径 `/graph/entities/{uuid}` | P0 | 是 |
| TC-FE-007 | unit | `getGraphEntity` | 404 透传 | mock 404 body | await | 抛错/返回约定错误，可被 hook 捕获 | P0 | 是 |
| TC-FE-008 | hook | `useWorldGraphCatalog` | 首屏加载 | MSW page1 20 条 has_more=true | renderHook | isLoading→data.pages[0].items 长度 20 | P0 | 是 |
| TC-FE-009 | hook | `useWorldGraphCatalog` | 触底续页 | page1 next_cursor=c1；page2 | `fetchNextPage` | 第二次请求带 cursor=c1；flat 合并 | P0 | 是 |
| TC-FE-010 | hook | `useWorldGraphCatalog` | has_more=false 停 | 末页 has_more=false | 再 fetchNext | 不发新请求；`hasNextPage=false` | P0 | 是 |
| TC-FE-011 | hook | `useWorldGraphCatalog` | next_cursor=null 停 | has_more 与 cursor 一致 null | fetchNext | 不请求 | P0 | 是 |
| TC-FE-012 | hook | `useWorldGraphCatalog` | q 变更重置 | 已加载 2 页后改 q | setSearch 触发 queryKey 变 | 丢弃旧 pages；新请求无旧 cursor | P0 | 是 |
| TC-FE-013 | hook | `useWorldGraphCatalog` | entity_type 变更重置 | 已选类型芯片后切换 | toggle type | 同上重置 | P0 | 是 |
| TC-FE-014 | hook | `useWorldGraphCatalog` | queryKey 隔离 | novelId/q/type 不同 | 并行 hooks | 缓存不串 | P0 | 是 |
| TC-FE-015 | hook | `useWorldGraphCatalog` | 跨页 UUID 去重 | page2 含 page1 末 UUID | flatMap 后 | 列表 id 唯一 | P0 | 是 |
| TC-FE-016 | hook | `useWorldGraphCatalog` | 续页失败保留 | page1 ok；page2 500 | fetchNext 失败 | pages 仍含 page1；error 标记 | P0 | 是 |
| TC-FE-017 | hook | `useWorldGraphCatalog` | 失败后重试 | 同上后 mock 恢复 | retry/fetchNext | 成功追加 page2 | P0 | 是 |
| TC-FE-018 | hook | `useWorldGraphCatalog` | 首屏失败 | catalog 503 | renderHook | isError；items 空 | P0 | 是 |
| TC-FE-019 | hook | `useWorldGraphEntity` | 点读成功 | getGraphEntity 200 | entityId 有值 | data 为实体；**未**请求全量 catalog find | P0 | 是 |
| TC-FE-020 | hook | `useWorldGraphEntity` | id=null 不请求 | entityId null | render | enabled=false；0 次点读 | P0 | 是 |
| TC-FE-021 | hook | `useWorldGraphEntity` | 未加载页实体 | catalog 仅 page1；目标在 page2 | 直接点读 uuid | 仍可拿到实体 | P0 | 是 |
| TC-FE-022 | hook | `useWorldGraphEntity` | 404 | 点读 404 | set id | isError/data null 按约定 | P1 | 是 |
| TC-FE-023 | component | `EntityNavigator` | 首屏 skeleton | delay catalog | render | 可见 pulse loading rows | P0 | 是 |
| TC-FE-024 | component | `EntityNavigator` | 数据态列表 | items 有 name | render | 每行 name + type 标签 | P0 | 是 |
| TC-FE-025 | component | `EntityNavigator` | 空态 | items=[] has_more=false | render | 无 row；无无限 loading | P0 | 是 |
| TC-FE-026 | component | `EntityNavigator` | 滚动加载更多 | has_more=true；scroll bottom | 模拟 intersection/scroll | 触发 fetchNextPage 1 次 | P0 | 是 |
| TC-FE-027 | component | `EntityNavigator` | 加载更多 indicator | isFetchingNextPage | render | 底部 loading 指示，不整表 skeleton | P0 | 是 |
| TC-FE-028 | component | `EntityNavigator` | 全部加载完 | has_more=false 多页后 | scroll | 不再请求；无更多指示 | P0 | 是 |
| TC-FE-029 | component | `EntityNavigator` | 搜索走服务端 | 输入 q debounce | type "Alice" | 请求带 q=Alice；**非**仅本地滤全量假数据 | P0 | 是 |
| TC-FE-030 | component | `EntityNavigator` | 类型芯片服务端 | 点 Character | click chip | 请求 entity_type=Character | P0 | 是 |
| TC-FE-031 | component | `EntityNavigator` | 搜索中重置滚动态 | 已滚到第 2 页后改 q | change search | 列表回到新结果首屏 | P1 | 是 |
| TC-FE-032 | component | `EntityNavigator` | 续页失败保留列表 | page1 已显；page2 fail | scroll | 已渲染 row 仍在；错误可重试 | P0 | 是 |
| TC-FE-033 | component | `EntityNavigator` | 点击选中 | rows | click row | onSelectEntity(id) | P0 | 是 |
| TC-FE-034 | component | `EntityNavigator` | 选中高亮 | selectedEntityId | render | 对应 row selected 样式 | P0 | 是 |
| TC-FE-035 | component | `EntityNavigator` | 选中 scrollIntoView | 选中 id 在已加载列表 | 设 selected | 目标 row nearest 滚动 | P1 | 是 |
| TC-FE-036 | component | `EntityNavigator` | 选中不在已加载页 | selected 在未加载页 | 设 selected | 不崩溃；可选触发点读/不强制拉全表 | P1 | 是 |
| TC-FE-037 | component | `EntityNavigator` | debounce 搜索 | 快速输入 | type 5 键 | 请求次数 ≤ 合理上限（非每键一次） | P1 | 是 |
| TC-FE-038 | page | `NovelAtlasPage` | 适配 envelope | mock catalog page | 打开 Atlas | 图/导航不因数组假设崩溃 | P0 | 是 |
| TC-FE-039 | page | `NovelCopilotCard` | 适配不回归 | mock page | 打开 copilot card | 不依赖 `data.find` 全表；可工作 | P1 | 是 |
| TC-FE-040 | e2e | world-graph | mock envelope | Playwright route | 打开 /world/1 | catalog mock 返回对象非数组；列表可见 | P0 | 是 |
| TC-FE-041 | e2e | world-graph | 滚动续页 | mock 两页 | 滚到底 | 第二次 catalog 请求含 cursor | P0 | 是 |
| TC-FE-042 | e2e | world-graph | 末页停 | 第二页 has_more=false | 再滚 | 无第三次 catalog | P0 | 是 |
| TC-FE-043 | e2e | world-graph | 搜索过滤 | mock 按 q 返回 | 输入搜索 | URL/query 含 q；列表变化 | P0 | 是 |
| TC-FE-044 | e2e | world-graph | 点读选中 | mock `/graph/entities/*` | 选中未在首屏的实体（深链/状态） | 详情可用；不 500 | P1 | 是 |
| TC-FE-045 | e2e | world-graph | 旧数组 mock 失败可见 | 故意 mock 数组 | 打开页 | 应失败或显式错误（防静默兼容） | P2 | 是 |
| TC-FE-046 | unit | types | GraphCatalogPage | tsc | 编译 | items/next_cursor/has_more 类型存在 | P0 | 是 |
| TC-FE-047 | hook | infinite | 并发双 fetchNext | 快速两次 fetchNext | 调用 | 不重复同 cursor 风暴（或 React Query 去重） | P1 | 是 |
| TC-FE-048 | component | `EntityNavigator` | 错误态文案 | 首屏 error | render | 用户可读错误 + 重试入口 | P1 | 是 |
| TC-FE-049 | component | `EntityNavigator` | 类型多选语义 | 若产品单选/多选 | toggle | 与 API 单 `entity_type` 契约一致（多选则逗号或只保留最后） | P1 | 是 |
| TC-FE-050 | e2e | world-graph | 附带 limit 无效 | 拦截请求 | 任何 catalog 请求 | query **无** limit= | P0 | 是 |

### C. 交互与无障碍

| ID | 场景 | 步骤 | 期望 |
|---|---|---|---|
| TC-FE-A11Y-01 | 键盘选中 | Tab 到 row，Enter/Space | 触发 onSelectEntity（现状 EntityRow 已支持） |
| TC-FE-A11Y-02 | 搜索框可聚焦 | Tab 顺序 | search input 可聚焦，placeholder 可读 |
| TC-FE-A11Y-03 | loading 不吞焦点 | 续页 loading | 焦点不强制跳到顶部 |
| TC-FE-A11Y-04 | 错误可重试键盘 | 错误态 Tab 到重试 | 可键盘激活重试 |
| TC-FE-A11Y-05 | 选中 scrollIntoView 分页后 | 选中已加载远端 row | `scrollIntoView({block:'nearest'})` 不强制拉未加载页 |

### D. MSW / Playwright mock envelope 示例

```ts
// 替代旧：fulfillJson(route, [CENTER, PEER])
const PAGE1 = {
  items: [CENTER, PEER /* …最多 50 */],
  next_cursor: 'eyJ2IjoxLCJnIjoibm92ZWxfMSIsImYiOiIuLi4iLCJlIjoxMCwidSI6InV1aWQtNTAifQ',
  has_more: true,
}
const PAGE2 = {
  items: [/* next entities */],
  next_cursor: null,
  has_more: false,
}

await page.route('**/api/novels/1/world/graph/catalog**', async (route) => {
  if (route.request().method() !== 'GET') return route.abort('blockedbyclient')
  const url = new URL(route.request().url())
  const cursor = url.searchParams.get('cursor')
  // 断言：无 limit 参数
  if (url.searchParams.has('limit')) throw new Error('client must not send limit')
  return fulfillJson(route, cursor ? PAGE2 : PAGE1)
})

await page.route('**/api/novels/1/world/graph/entities/**', async (route) => {
  return fulfillJson(route, CENTER)
})
```

### E. 与后端 TC 联调对照

| FE 场景 | 对应 BE | 联调断言 |
|---|---|---|
| TC-FE-001/003/050 无 limit | TC-BE-039/040 | 抓包无 limit，items≤50 |
| TC-FE-009/041 续页 cursor | TC-BE-014/015/060 | 第二页无静态重复 |
| TC-FE-010/042 末页停 | TC-BE-011/041 | has_more=false 后无请求 |
| TC-FE-012/029 q 重置 | TC-BE-007/029/062 | 旧 cursor→422 或 FE 不复用 |
| TC-FE-013/030 type | TC-BE-008/032/063 | 仅精确类型 |
| TC-FE-016/032 失败保留 | TC-BE-047 | UI 保留 page1 |
| TC-FE-019/021/044 点读 | TC-BE-050/055/066 | 不依赖 catalog 页 |
| TC-FE-015 去重 | TC-BE-073 | 边界重复 UUID 只显示一次 |
| TC-FE-040 envelope | TC-BE-037 | 顶层对象非数组 |
| TC-FE-045 拒旧数组 | TC-BE 发版策略 | 半上线可探测失败 |

### F. 建议命令

```bash
cd web && npm run test:run -- src/__tests__/useWorldGraph.test.tsx src/__tests__/EntityNavigator.test.tsx
cd web && npm run test:e2e:integration -- e2e/integration/world-graph.spec.ts
```
