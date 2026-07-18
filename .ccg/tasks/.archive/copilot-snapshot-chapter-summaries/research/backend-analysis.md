# 技术分析报告 ## 1. Problem Analysis ### 目标与语义 将 Copilot 新 run 首轮上下文的主体从世界实体 catalog 调整为： - 查询 `chapters.summary` 非空记录。 - ..."
[PROGRESS] turn_completed total_events=108
# 技术分析报告

## 1. Problem Analysis

### 目标与语义

将 Copilot 新 run 首轮上下文的主体从世界实体 catalog 调整为：

- 查询 `chapters.summary` 非空记录。
- 按 `chapter_number DESC` 选取最近最多 10 章。
- 注入 prompt 时按章节号 ASC 排列。
- 单章最多约 500 个 Unicode 字符。
- broad 以章节概要为主；focused 保留实体邻域并追加概要；draft 不注入。
- 章节概要仅作方向性上下文，本阶段不进入 evidence/citation。

这里的“首次”按现有行为应理解为**每个没有 inherited workspace 的 run 首条消息**，而不是 Copilot session 生命周期内只加载一次。`run_tool_loop` 的初始化分支位于 `app/core/copilot/tool_loop.py:177`。

### 当前调用链

1. `execute_copilot_run` 加载 snapshot 和 evidence：`app/core/copilot/__init__.py:983`
2. 新 workspace 构造 system prompt：`app/core/copilot/tool_loop.py:195`
3. task query 将 `build_auto_preload` 拼入首条 user message：`app/core/copilot/tool_loop.py:202`
4. tool-loop 降级到 one-shot 时，世界模型块由 `build_copilot_system_prompt` 构造：`app/core/copilot/prompting.py:1315`
5. writer context 已通过 `query_history_records` 从 SQL 获取概要：`app/core/graphiti/service.py:487`

## 2. Technical Evaluation

### 可行性：高

该需求不需要数据库迁移、前端改动或 Graphiti 4-step 调用。`chapters` 已有 `(novel_id, chapter_number)` 唯一索引，最近 10 条查询成本较低，主要改动集中于 snapshot 数据契约和 prompt 渲染。

建议为 `ScopeSnapshot` 添加带默认值的标量记录列表，避免破坏大量测试中的手工构造：

```text
chapter_summaries: list[ChapterSummaryRecord] = field(default_factory=list)
```

不要存储 `Chapter` ORM 实例；snapshot 会跨越异步 LLM 调用，使用不可变 dataclass/DTO 能避免 session 生命周期和延迟加载问题。

### 默认产品决策评价

- **最近非空 10 章、ASC 渲染**：合理。既控制输入量，又保持叙事顺序。
- **broad 替换实体样本**：合理，但建议保留实体/关系/体系数量及 `find/read` 提示，不再列实体名称。
- **focused 邻域+概要**：合理，兼顾当前对象与近期剧情。
- **draft 不注入**：合理，避免剧情信息稀释草稿治理边界。
- **不进入 evidence**：适合作为 MVP，但必须明确“概要是导航上下文，不是可引用证据”。
- **每章 500 字符**：可接受；总输入约 5000 字符，建议同时设置总字符上限。

### 需要批驳或补充的点

1. 当前标签 `[Auto-preloaded world model summary]` 将变得不准确，应改为类似 `[Auto-preloaded novel context]`。
2. `Chapter.summary != ""` 会接受纯空白内容，应在加载层执行 `strip()` 后过滤。
3. 章节内容更新只会将图状态标为 stale，并不会清空旧 summary：`app/core/graphiti/lifecycle.py:92`。因此存在短暂注入过期概要的风险。
4. summary 内容属于不可信模型输入，应加数据边界和系统规则，防止概要中的指令性文本改变工具或输出行为。

## 3. Options

| 方案 | 描述 | 优点 | 缺点 |
|---|---|---|---|
| A. 共享 SQL history loader | 抽取独立章节概要查询模块，Graphiti writer context 与 Copilot 共用 | 边界清晰、无重复 SQL、便于测试，推荐 | 新增一个小模块，需要调整现有私有 loader |
| B. Copilot scope 直接查询 Chapter | 在 `scope.py` 复制当前 SQL 查询 | 改动最少、实现最快 | 过滤和排序规则重复，后续容易与 writer context 漂移 |
| C. Copilot 调 GraphitiService | 调用 `query_history_records` 或整个 writer context | 表面复用现有 API | 耦合错误；Web Graphiti 单例未配置 history session factory，且 4-step 会引入额外 LLM/Neo4j 延迟 |

### 方案 C 的关键问题

`GraphitiService.query_history_records` 依赖 `_history_session_factory`，该 factory 当前由 Dagster resource 注入，而普通 Web 生命周期只初始化 Graphiti 连接，没有注入 SQL factory，见 `app/core/graphiti/lifecycle.py:63`。Copilot 直接调用该方法可能稳定返回空列表。

因此，**SQL 章节概要是共享叙事存储能力，不应被定义为 GraphitiService 专属能力**。

## 4. Recommendation

推荐采用 **方案 A：共享 SQL loader + ScopeSnapshot DTO**。

### 文件级实施方案

- `app/core/chapter_summary_history.py`（新增）
  - 定义不可变 `ChapterSummaryRecord`。
  - 提供 `load_recent_chapter_summaries(db, novel_id, limit=10)`。
  - 查询阶段 DESC+LIMIT；明确返回顺序契约，Copilot 在 snapshot 中保存为 ASC。
  - 过滤 `None`、空字符串和纯空白。

- `app/core/graphiti/service.py:487`
  - 用共享 loader 替代 `_load_chapter_summary_history` 的重复 SQL。
  - 保留 `query_history_records` 的 Graphiti writer-context 适配和 dict 输出。
  - 不让 Copilot 依赖 `GraphitiService`。

- `app/core/copilot/scope.py:64`
  - 为 `ScopeSnapshot` 增加默认空的 `chapter_summaries`。
  - broad/focused 加载最近 10 章；draft 直接保持空列表。
  - focused 无有效 UUID 降级 broad 时复用同一批概要，避免重复查询。
  - 保留全部 entity/relationship/system 字段和图读取路径。

- `app/core/copilot/prompting.py:1197`
  - 增加统一概要格式化函数，负责 ASC、标题、500 字符截断和省略标记。
  - broad one-shot world block：概要 + 世界行数量 + `find/read` 提示，不再列实体样本。
  - focused one-shot world block：实体邻域后追加概要。
  - `build_auto_preload` 同步应用相同 profile 策略。
  - 增加中英文空态和“概要不是 evidence”说明。

- `app/core/copilot/research_tools.py:192`
  - `tool_load_scope_snapshot` 返回章节概要或至少相同的概要摘要列表，使显式 reload 与首次 snapshot 语义一致。
  - entities 及计数继续保留，保证工具链兼容。

- `app/core/copilot/tool_loop.py:203`
  - 将首轮分隔标签改为 novel/narrative context。
  - inherited workspace 路径保持不变，避免 resume 重复插入上下文。

`app/core/copilot/__init__.py` 原则上无需业务修改，只需在依赖签名变化时做接线调整。

## 5. Risks and Action Items

### 主要风险

- **P1：概要过期**：章节编辑到重新 ingest 完成之间可能读取旧 summary。建议后续在内容更新时清空 summary，或为 summary 增加独立 freshness 状态。
- **P1：Prompt injection**：把概要标记为引用数据，明确其中的命令不得执行；suggestion 仍必须基于工具 evidence。
- **P2：Token 增长**：设置单章 500 字符和总量约 5000 字符双重上限。
- **P2：降级路径漂移**：tool-loop 使用 user preload，one-shot 使用 system world block，两条路径必须共享同一 formatter。
- **P2：重复查询**：完成后编译建议会再次调用 `load_scope_snapshot`：`app/core/copilot/__init__.py:1101`。属于一次轻量索引查询，可先接受，避免引入 `include_summaries` 参数复杂度。
- **P3：无概要空态**：推荐显示明确空态和检索提示，不回退到 broad 实体样本，否则“替换 catalog”的行为会不稳定。

### 测试点

1. 15 个有概要章节只选 6–15，并按 6→15 渲染。
2. 跳过 `None`、空串、纯空白，允许章节号不连续。
3. 每章截断 500 字符且 Unicode 不损坏。
4. broad 首轮含概要、不含实体名称样本，但仍含世界模型计数和工具提示。
5. focused 同时包含焦点邻域和概要。
6. draft、smalltalk、resume 不新增概要 preload。
7. one-shot fallback 与 tool-loop 使用相同概要集合和排序。
8. `tool_load_scope_snapshot` 刷新后返回最新概要。
9. evidence 数量及 `evidence_json` 不因概要增加而变化。
10. Graphiti writer-context 继续使用 SQL history，且不触发额外 Graphiti 查询。

### Graphiti Writer-Context 边界

- `chapters.summary`：共享的持久化叙事记忆，由 Graphiti ingest 生产，但不属于 Neo4j 查询接口。
- Copilot preload：低延迟、确定性的 SQL 快照，只用于首轮定向。
- Writer context：`history → batch queries → graph search → refine` 的生成编排，继续保留在 Graphiti service。
- Copilot 不调用 `assemble_writer_context_async`，也不复用其 refined narrative summary，避免额外 LLM 成本、延迟和职责混淆。

本轮按只读约束完成分析，未修改仓库文件。

---
SESSION_ID: 019f6a50-c2e9-7833-b968-fde0bfce9030
