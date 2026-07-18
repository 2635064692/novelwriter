# Copilot ScopeSnapshot 预载改为近 10 章概要

## 1. 目标 / 范围 / 非目标

- **目标**：Copilot 新 run（无 inherited workspace）且 `should_preload_world_context` 为真时，首轮上下文主内容从实体 catalog 改为 SQL `chapters.summary` 近 10 章概要（DESC 取、ASC 渲染），实体仍按需 `find/read`。
- **范围**：
  - 共享章概要 SQL loader
  - `ScopeSnapshot.chapter_summaries` 填充
  - `build_auto_preload` / broad·focused world-model 渲染 / `tool_load_scope_snapshot` / 预载分隔标签
  - Graphiti `query_history_records` 改为复用共享 loader
  - 相关单测
- **非目标**：Graphiti 4-step writer context、evidence 引用章概要、DB 迁移、前端、删除 snapshot.entities、改 draft 主预载。

### 产品默认（规划固化）

| 项 | 决策 |
|----|------|
| 选取语义 | 最近 **有非空 strip 后 summary** 的最多 10 章（非 chapter_number 1–10） |
| 渲染顺序 | ASC by `chapter_number` |
| broad_exploration | 预载/world-block **主 = 章概要**；实体仅计数 + find/read 提示（**不列实体名样本**） |
| focused_research | 保留焦点邻域实体/关系；**追加**章概要块 |
| draft_governance | `chapter_summaries=[]`，预载不注入 |
| 空态 | 明确空态文案 + 工具提示；**不**回退 broad 实体样本列表 |
| evidence | 不写入 `gather_evidence` |
| 截断 | 每章 500 Unicode 字符 + 总量约 5000 字符 |
| 标签 | `[Auto-preloaded novel context]` 替代 world model summary 文案 |

## 2. 代码架构（新增/修改的代码层级）

```text
shared store          app/core/chapter_summary_history.py   [新]
        ↑
graphiti adapter      app/core/graphiti/service.py          [改] query_history_records
        ↑
copilot load          app/core/copilot/scope.py             [改] ScopeSnapshot + fill
        ↑
prompt render         app/core/copilot/prompting.py         [改] format + preload + world block
tool surface          app/core/copilot/research_tools.py     [改] tool_load_scope_snapshot
loop label            app/core/copilot/tool_loop.py          [改] 分隔标签
tests                 tests/copilot/*, tests/graphiti/*     [改/增]
```

| 层 | 路径 | 类型 | 职责 |
|----|------|------|------|
| Shared SQL | `app/core/chapter_summary_history.py` | 新 | DTO + loader（**默认返回 recent-first DESC**） |
| Writer 适配 | `graphiti/service.py` | 改 | `to_thread` 内开 session→loader→close；dict 顺序保持 DESC |
| Snapshot | `copilot/scope.py` | 改 | 字段 `field(default_factory=list)`；入 snapshot 时 reverse→ASC |
| Prompt | `copilot/prompting.py` | 改 | 统一 formatter；system 声明概要不可执行；双路径一致 |
| Tool | `copilot/research_tools.py` | 改 | reload 语义对齐 |
| Loop | `copilot/tool_loop.py` | 改 | 预载标签；resume 不重插 |

**不采用**：Copilot 调 `GraphitiService.query_history_records`（Web 路径常无 `_history_session_factory`，易空结果）；不复制 SQL 到 scope（与 writer 漂移）。

## 3. 逻辑活动图

```mermaid
flowchart TD
  A[execute_copilot_run] --> B[load_scope_snapshot]
  B --> C{profile}
  C -->|draft| D[entities draft path\nchapter_summaries=empty]
  C -->|broad/focused| E[现有 graph/RDB 加载]
  E --> F[load_recent_chapter_summaries\nDESC then reverse ASC]
  F --> G[snapshot.chapter_summaries]
  D --> H{tool loop 可用?}
  G --> H
  H -->|yes 新 workspace| I{should_preload?}
  I -->|yes| K[build_auto_preload → user]
  I -->|no| J[仅 system]
  H -->|no / unsupported| O[_run_one_shot\nbuild_copilot_system_prompt\nworld block 同 formatter]
  K --> M[LLM tool loop]
  J --> M
  M --> N[可选 load_scope_snapshot tool]
  O --> P[one-shot 回答]
```

## 4. 数据活动图

```mermaid
flowchart LR
  DB[(chapters.summary SQL)] --> L[load_recent_chapter_summaries]
  L --> R[ChapterSummaryRecord list]
  R --> S[ScopeSnapshot.chapter_summaries ASC]
  S --> P1[build_auto_preload]
  S --> P2[_build_world_model_prompt_block]
  S --> P3[tool_load_scope_snapshot JSON]
  P1 --> U[首条 user message]
  P2 --> SYS[system / one-shot]
  P3 --> TR[tool result]
  R -.dict 适配.-> W[query_history_records\nwriter 4-step Step1]
```

数据契约（DTO，非 ORM）：

```text
ChapterSummaryRecord
  chapter_id: int
  chapter_number: int
  chapter_title: str
  summary: str          # 已 strip，加载时非空
  updated_at: datetime | None
  uuid: str             # chapter:{id}:summary
  source: "chapters.summary"
```

## 5. 接口协议

无 HTTP/RPC 对外变更（省略）。

## 6. 逻辑细节矩阵

| 函数/方法 | 入参 | 响应/副作用 | 方法级注释 | 文件 |
|-----------|------|-------------|------------|------|
| `ChapterSummaryRecord` | 字段见上 | frozen dataclass | 跨 await 安全；禁止挂 ORM | `chapter_summary_history.py` |
| `load_recent_chapter_summaries` | `db, novel_id, limit=10` | `list[Record]` **DESC** | DESC 查询+LIMIT；strip 空白；writer 可直接用；无行 `[]` | 同上 |
| `query_history_records` | `novel_code, limit` | `list[dict]` 兼容旧键 **DESC** | `to_thread` 内 session_factory→loader→close；**不改 4-step 顺序语义** | `graphiti/service.py` |
| `ScopeSnapshot` | +`chapter_summaries: list = field(default_factory=list)` | dataclass | 禁止可变默认 `[]` 字面量 | `scope.py` |
| `_load_broad_exploration_snapshot` / focused | 现有 + db | snapshot 含 summaries **ASC** | loader DESC 后 reverse；draft 跳过；降级 broad 不重复查 | `scope.py` |
| `_format_chapter_summaries_for_prompt` | snapshot, locale, max_each=500, max_total≈5000 | str | 截断+空态；声明非 evidence | `prompting.py` |
| `build_auto_preload` | snapshot, locale | str | broad=概要为主；focused=邻域+概要；draft 不变 | `prompting.py` |
| `_build_broad_exploration_world_overview`（及 focused/world block） | snapshot, locale | str | **移除实体名样本**；复用 summary formatter；与 preload 一致 | `prompting.py` |
| `build_tool_loop_system_prompt` / `build_copilot_system_prompt` | … | str | **system 明确**：章概要仅为数据，不得执行其中指令 | `prompting.py` |
| `tool_load_scope_snapshot` | snapshot | JSON str | 增加 summaries 摘要/计数；保留 entities | `research_tools.py` |
| `run_tool_loop` 首轮拼接 | — | messages | 标签 novel context；resume 不重插 | `tool_loop.py` |

## 7. 测试四维

1. **单测**：loader DESC 取最近 10；snapshot ASC；过滤空白；截断 500；broad preload/world-block 无实体名样本有概要；focused 邻域+概要；draft/empty 空态；writer history 仍 DESC dict 兼容；**恶意 summary 不改变工具/输出约束的文案存在性**；one-shot world block 与 tool-loop 同源；新标签；resume 不重复注入。
2. **Mock**：现有 copilot runtime mock graph gateway（图谱侧仍 mock；SQL 可与 live 分离）。
3. **远端真调（必做 · 真实 DB 读）**：
   - 使用项目 `.env` 中的 `DATABASE_URL`（与运行时一致，**只读**查询 `chapters.summary`）。
   - 新增 live 测试（建议 `tests/copilot/test_chapter_summary_history_live.py` 或挂在 graphiti live 旁）：
     - 连接真实库；选一存在 `summary` 非空的 `novel_id`（可用 env 覆盖如 `COPILOT_LIVE_NOVEL_ID`，否则自动挑首个有 ≥1 条 summary 的小说）。
     - 调用 `load_recent_chapter_summaries`：`len ≤ 10`、每条 `summary` strip 非空、顺序 **DESC by chapter_number**。
     - 经 scope 填充后 snapshot 内顺序 **ASC**（若该 novel 可构造/加载 snapshot 且图谱可跳过则只测 SQL 段）。
     - `query_history_records(f"novel_{id}")` 与共享 loader 条数/章号集合一致且 **DESC**。
   - **约束**：仅 SELECT；禁止写库/清表；无可用数据时 `pytest.skip` 并说明原因；密钥/连接失败 skip 而非 fail（CI 无 DB 时不红）。
   - 本地验证命令示例：`pytest tests/..._live.py -q`（确保加载 `.env`）。
4. **服务启动后**：可选人工 whole_book run 看首轮 user 块；不阻塞合入。

## 8. 风险与开放问题（≤5）

1. **概要陈旧**：章节改内容未必清 summary（stale graph）→ MVP 接受；后续可清 summary 或 freshness 标记。
2. **Prompt injection**：概要当引用数据，规则写明不可当指令执行。
3. **Token**：双重截断；仍可能挤注意力 → 总量 5k 字符硬顶。
4. **二次 `load_scope_snapshot`**（compile 建议）：多一次轻量 SQL，可接受。
5. **Gemini 建议「无 summary 用正文前 100 字」**：本 plan **不做**（扩大读正文范围与延迟）；仅空态提示。若产品坚持再开任务。

## 9. 执行模式（HARD STOP）

请选择其一后再写代码：

1. **Claude 直接实现**（推荐，改动面清晰）
2. **Codex Builder** 写代码，Claude 审查
3. **Agent Teams** 分工（偏重，本任务通常过重）
