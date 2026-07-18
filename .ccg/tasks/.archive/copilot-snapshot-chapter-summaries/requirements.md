# Requirements: copilot-snapshot-chapter-summaries

## 目标

在 copilot `run_tool_loop` 首次初始化 novel 上下文时，将 **Auto-preloaded world model summary** 的主内容从「实体 catalog」切换为 **`query_history_records` / chapters.summary 拉取的近 10 章概要**。

## 约束

- 不删除 `ScopeSnapshot.entities` / graph 读路径；find/read/suggestions 仍依赖实体字段。
- 不在 tool loop 启动时跑 Graphiti 4-step（batch query / search / refine）。
- 复用现有 SQL 章概要加载逻辑，避免重复实现。
- 变更最小作用域：copilot scope + prompting + research tool 渲染 + history loader 抽取。
- 无 summary 时需 graceful fallback，不阻断 run。

## 默认产品决策（规划固化，可在确认 plan 时改）

| 项 | 默认 |
|----|------|
| 「前 10 章」语义 | 最近有 summary 的最多 10 章（`chapter_number DESC` 取，**渲染 ASC**） |
| 替换范围 | `build_auto_preload` **+** broad_exploration 的 world-model system 块（实体改为计数+find 提示） |
| focused_research | 保留焦点实体邻域；**追加**最近 N≤10 章概要短列表 |
| draft_governance | 不改 draft 主预载；可选不注入章概要 |
| evidence | 本阶段 **不** 把章概要写入 `gather_evidence`（仅 prompt 上下文） |
| 截断 | 每章 summary 预载截断（建议 500 字符）+ 总条数 10 |

## 范围（文件）

- `app/core/graphiti/*` 或抽出的 history loader
- `app/core/copilot/scope.py`
- `app/core/copilot/prompting.py`
- `app/core/copilot/research_tools.py`
- tests under `tests/copilot/`、必要时 graphiti history 单测

## 非目标

- 改写 `assemble_writer_context_async` 4-step 流水线
- DB schema / alembic
- 前端 UI
- 将 entities 从 snapshot 移除

## 验收标准

1. 新 run（非 resume workspace）且 `should_preload_world_context` 为真时，首条 user 预载以章概要为主。
2. `ScopeSnapshot` 可访问 `chapter_summaries`（或等价字段），`load_scope_snapshot` / `tool_load_scope_snapshot` 一致。
3. 实体工具链仍可用（entities 仍加载）。
4. summary 为空时 run 成功，预载有明确空态文案或回退实体样例（plan 定一种）。
5. 单测覆盖 loader 填充与 preload 渲染。
6. **Live DB 读**：用 `.env` 的 `DATABASE_URL` 对真实 `chapters.summary` 做只读校验（loader 与 `query_history_records` 对齐）；无数据/连不上则 skip，禁止写库。
