# graph catalog 按需分页加载 — Requirement Boundary

## 1. Problem Statement

世界图 `GET /api/novels/{id}/world/graph/catalog` 当前固定 `limit=500` 返回裸数组，前端 `useWorldGraphCatalog` 一次全量拉取后在本地过滤。节点规模增大后会造成带宽与内存压力。需要改为按需分页 + 滚动加载，并以 **Episodic 章节倒序** 作为稳定排序主轴。

## 2. In-Scope Requirements

| # | Requirement | Priority | Source | Notes |
|---|---|---|---|---|
| R1 | catalog 接口支持按需分页加载 | P0 | User | 替换固定 500 全量 |
| R2 | 前端滚动检索（infinite scroll） | P0 | User | EntityNavigator 主场景 |
| R3 | 分页响应 envelope（items + 续页元数据） | P0 | S8 accepted | 破坏性变更本版完成（S13） |
| R4 | 默认每页 **50** 节点；客户端 **不可调大** page size | P0 | S6/S10 | 服务端硬上限 50 |
| R5 | 排序：按关联 **Episodic 章节倒序**；同 Episodic 内按 **uuid** 排序 | P0 | S7 refined | 见 §6 排序语义 |
| R6 | 搜索/类型过滤改为 **服务端检索** | P0 | S2 | 预留并实现 `q` / `entity_type` |
| R7 | 空列表 / 末页有明确终止信号 | P0 | S1 | `has_more=false` 或 `next_cursor=null` |
| R8 | 单实体按 id 可解析，不依赖整表已加载 | P1 | S3 | 选中态 / 深链 / useWorldGraphEntity |
| R9 | UI 四态：首屏 loading、加载更多、全部加载完、失败可重试 | P0 | S4 | |
| R10 | 滚动加载失败保留已加载列表 | P0 | S5 | 不整表清空 |
| R11 | 并发入图允许近似一致 | P1 | S9 | 不要求快照隔离 |
| R12 | Copilot 业务逻辑不受 catalog 分页改造影响 | P0 | S12 | 其内部若走 catalog 读路径，排序仍对齐 R5 |
| R13 | 前后端同步改造；旧裸数组契约本版废弃 | P0 | S13 | |

## 3. Out-of-Scope (Explicit)

| # | Exclusion | Reason |
|---|---|---|
| X1 | `/graph/nodes`、`/graph/edges` 一跳接口改造 | 用户未要求；已有 limit |
| X2 | 图可视化布局算法 | 非带宽问题 |
| X3 | 写路径 / 入图流程 | 只读 catalog |
| X4 | 客户端可配置 page size 入口 | S10 明确不给入口 |
| X5 | Copilot 会话/工具行为改版 | S12：逻辑不受影响 |

## 4. Deferred Items

无。

## 5. Open Questions（设计阶段可决，不阻塞需求）

| # | Question | Blocking? | Suggested Resolution Path |
|---|---|---|---|
| Q1 | 游标编码：keyset `(episode_sort_key, uuid)` 还是 opaque cursor | No | 后端设计选型；推荐 opaque cursor |
| Q2 | 无 Episodic 关联的 Entity 如何排序/是否收录 | No | 设计阶段定：末尾兜底或按 `created_at` |
| Q3 | 服务端 `q` 匹配字段范围（name only vs name+summary） | No | 默认 name；aliases 若图中无则本版不做 |
| Q4 | 单实体解析：复用 seed/get-by-uuid 还是 catalog `id=` 参数 | No | 优先已有 uuid 点读若存在 |

## 6. 排序语义（用户确认）

```
主序: 节点关联的 Episodic 章节倒序（最新章节优先）
同序: 同一 Episodic 下的 Entity 按 uuid 升序（稳定 tie-break）
分页: 在该全序上做 keyset/cursor 续页，每页默认且上限 50
检索: q / entity_type 在服务端过滤后再按上述全序分页
```

章节键来源：通过 Entity ↔ Episodic 关联推导，而非依赖 Entity 自身 `chapter` 属性（多数实体类型无该字段）。

## 7. 前端消费面

| 消费者 | 改造要求 |
|---|---|
| `EntityNavigator` | infinite scroll + 服务端搜索/类型过滤 |
| `useWorldGraphCatalog` / `worldApi.listGraphCatalog` | 分页 API + 累积/续页 |
| `useWorldGraphEntity` | 不依赖全量 catalog find |
| `NovelAtlasPage` / `NovelCopilotCard` | 适配新契约；Copilot 业务语义不变 |

## 8. 验收标准

1. catalog 单次响应 ≤ 50 条；无客户端调大入口。
2. 滚动可连续加载直至 `has_more=false`；末页不再发请求。
3. 结果顺序符合 §6（章节倒序 + 同章 uuid）。
4. `q` / 类型过滤走服务端，过滤结果仍分页正确。
5. 加载失败时已展示列表保留；可重试下一页。
6. 空库返回空 items + 终止信号，不 500。
7. 选中/按 id 查看实体在未加载页时仍可用。
8. Copilot 主流程无回归；相关只读排序若触达 catalog 对齐 R5。
9. 前端类型与 e2e mock 同步新 envelope，旧裸数组不再被依赖。

## 9. Assumptions & Constraints

- 技术栈：FastAPI + Neo4j/Graphiti + React Query 前端。
- 仓库分页先例：pipeline `cursor/next_cursor`；copilot `page/page_size`。
- Entity 与 Episodic 存在可查询关联（现有 `execute_graph_query` 路径可参考）。
- 本版接受 API 破坏性变更（响应由数组 → envelope）。

## 10. Completeness Check

- [x] 核心场景覆盖（滚动按需加载）
- [x] 失败流（保留列表 + 重试）
- [x] 数据序与分页生命周期
- [x] 非功能（limit 硬顶、带宽）
- [x] 集成点（Copilot 隔离、前后端契约）
- [x] 演进（服务端检索参数）
