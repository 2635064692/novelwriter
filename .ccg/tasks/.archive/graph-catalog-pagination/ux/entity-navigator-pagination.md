# EntityNavigator 分页滚动 — UX 说明

> 布局沿用现有 280px 侧栏；本版只改数据流与四态，不改整体信息架构。
> 无原型图（用户要求直接写文档）。

## 1. 结构（自上而下）

```
┌─ EntityNavigator 280px ─────────────────┐
│ [搜索框 q]                                │
│ [类型芯片 entity_type …]                  │  ← 服务端过滤；debounce 后重置首页
├──────────────────────────────────────────┤
│ 列表区 (overflow-y-auto)                  │
│  · EntityRow × N（章节倒序）              │
│  · 底部队列：loading more / retry / end   │
├──────────────────────────────────────────┤
│ bottomSlot（既有）                        │
└──────────────────────────────────────────┘
```

- page size **固定 50**，UI **不**暴露调大入口。
- 选中实体：`onSelectEntity(id)` → 详情走点读 `GET .../entities/{uuid}`，不依赖已加载 catalog 页。

## 2. 数据流

```
search / typeFilter 变更
  → debounce(q) + entity_type
  → queryKey 变 → useInfiniteQuery 回首页（cursor=null）

列表触底
  → hasNextPage && !isFetchingNextPage
  → fetchNextPage(cursor=next_cursor)

选中
  → useWorldGraphEntity(uuid) 点读
```

## 3. 四态

### 3.1 loading（首屏）

- 条件：`isLoading && !data`
- UI：现有 5 条 skeleton pulse 行
- 搜索/芯片可用；列表区不渲染行

### 3.2 empty

| 子态 | 条件 | 文案方向 |
|------|------|----------|
| 空库 | 首屏成功且 items=[] 且无 q/type | 「暂无实体」 |
| 过滤无结果 | items=[] 且有 q 或 type | 「无匹配实体」+ 可清空过滤 |

- `has_more=false`，不发续页

### 3.3 populated

- 多页 `pages.flatMap(items)` 后按 `id` 去重
- 触底：距底部阈值内触发 `fetchNextPage`
- 加载更多中：列表底部一行 spinner「加载中…」
- 全部加载完：`!hasNextPage` → 底部弱提示「已全部加载」；**不再请求**
- 排序展示信任服务端（章节倒序），本地不做 name sort

### 3.4 error

| 子态 | 行为 |
|------|------|
| 首屏失败 | 列表区错误态 + 重试（refetch 首页）；无历史行 |
| 续页失败 | **保留已加载 rows**；底部「加载失败 · 重试」按钮 → `fetchNextPage`；**不清空 pages** |

## 4. 交互细节

1. **搜索**：Input debounce ~300ms → 服务端 `q`（name 子串）；改 q 重置 cursor。
2. **类型芯片**：单选/多选以现有 UI 为准，但过滤值走服务端 `entity_type`（若多选需产品确认；默认与现网芯片交互一致，映射为服务端精确 type 或多次查询策略在实施时对齐 API 单 type 约束——**API 仅单 `entity_type`**：芯片改为单选，或「全部」清空参数）。
3. **滚动**：`onScroll` / IntersectionObserver 触底续页。
4. **选中高亮**：仍用 `selectedEntityId`；深链实体不在当前页时仍可高亮（详情点读成功即可）。
5. **失败重试**：仅重试失败那一页，不整表清空。

## 5. 状态矩阵（验收）

| # | 场景 | 期望 |
|---|------|------|
| U1 | 首进有数据 | skeleton → ≥1 行 |
| U2 | 滚到底还有页 | 底部 loading → 追加行 |
| U3 | 末页 | 停请求 + 「已全部加载」 |
| U4 | 改搜索 | 回顶、新结果、旧 cursor 丢弃 |
| U5 | 续页失败 | 旧列表仍在 + 重试 |
| U6 | 空库 | empty 文案，无死循环请求 |
| U7 | 点未加载实体 | 详情点读成功 |

## 6. 实施映射

| UX | 代码落点 |
|----|----------|
| infinite + filter key | `useWorldGraphCatalog` |
| 点读 | `useWorldGraphEntity` |
| 四态 UI | `EntityNavigator.tsx` |
| 契约 | `listGraphCatalog` / `getGraphEntity` |
