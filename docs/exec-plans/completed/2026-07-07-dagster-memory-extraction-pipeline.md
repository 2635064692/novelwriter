# Dagster 版章节记忆提取工作流执行计划

> **归档说明（2026-07-18）**：本文是 2026-07-07 的早期方案，已被
> `docs/exec-plans/completed/2026-07-13-dagster-native-orchestration-migration.md`
> 的 M7 终态取代。当前 Graphiti 自动入图不再使用 `DerivedAssetJob` /
> `BackgroundTasks` / 进程内 `materialize` 触发，而是
> `outbox → graphiti_change_sensor → dagster-daemon → graphiti_ingest_job`。
> 当前启动与排障见 `docs/runbooks/dagster-native-orchestration.md`。

## 目标

基于 `docs/references/dify/memory-content-extraction-workflow.md` 与配套源码提取文档，给 `novelwriter` 设计一套**面向当前仓库能力**的 Dagster 工作流，用于把“章节正文 → 图谱提取 / 图谱入库”主链路编排为可测试、可重跑、可扩展的资产流程。外部 Dify workflow 中依赖的 HTTP 接口不直接照搬，而是优先映射到当前项目已有的模型、API、Graphiti 服务与 `DerivedAssetJob` / `dagster_pipeline` 现有脚手架；本轮已明确移除 `update_novel_chapter` 与 `vector/add` 对应能力，不纳入工作流范围。

本阶段只输出计划，不修改业务实现。

## 范围

- 包含：
  - 基于 Dify 文档梳理目标工作流的资产拆分、资源设计、依赖关系与触发方式。
  - 将仍保留在范围内的 Dify HTTP 接口映射为当前项目内能力。
  - 明确 Dagster 与当前 `DerivedAssetJob`、`GraphitiService`、`world` 模块的边界。
  - 明确图谱主链路所需的最小 schema / API / service 缺口。
  - 规划测试、验证与文档同步范围。
- 不包含：
  - 本轮直接实现 Dagster 业务资产、API、迁移或前端入口。
  - 直接保留 Dify 的外部 HTTP 调用方式。
  - `POST /api/update_novel_chapter` 对应的章节概要卡回写能力。
  - `POST /api/vector/add` 对应的记忆摘要/向量库存储能力。
  - 章节回顾卡、章节摘要、向量记忆等非图谱支路。
  - 引入常驻 Dagster daemon、队列系统或新的外部编排基础设施。
  - 在本轮处理与该工作流无关的 Graphiti/CI/前端历史债务。

## 背景

- 相关文档：
  - `docs/references/dify/memory-content-extraction-workflow.md`
  - `docs/references/dify/memory-content-extraction-workflow-source-extracts.md`
  - `docs/design-docs/graphiti-integration.md`
  - `docs/design-docs/continuation-context-and-derived-assets.md`
  - `docs/design-docs/graphiti-dagster-evaluation.md`
  - `docs/exec-plans/active/graphiti-knowledge-integration.md`
- 相关代码路径：
  - `dagster_pipeline/`（现有 PoC：assets/resources/jobs/definitions）
  - `app/api/novels.py`（章节读取、写入、继续写作主链路）
  - `app/api/world.py` + `app/core/world/*`（世界模型写侧能力）
  - `app/core/graphiti/service.py`（章节 episode 入图能力）
  - `app/core/derived_assets/jobs.py`（asset_kind 多态后台任务框架）
  - `app/models.py` / `app/schemas.py`（Chapter、WorldEntity、WorldRelationship、DerivedAssetJob 等）
- 已知约束：
  - 当前 `dagster_pipeline/` 还是 window-index PoC，不承载真实业务工作流。
  - 当前项目没有 Dify 风格的 `/api/get_chapter_detail`、`/api/graph/add` 兼容接口，但内部能力已可替代。
  - 当前项目**已有** Graphiti 核心服务，可替代 Dify 的“图谱 HTTP 服务”路径。
  - 当前项目世界模型写侧是关系库 CRUD，Graphiti 是新增的图谱轨；两者边界必须在方案中写清。

## Dify 工作流到 novelwriter 能力映射

### 1. Dify 原始节点职责

Dify 工作流的输入/支路可以抽象为：

1. 读取章节正文。
2. 提取实体关系。
3. 落盘到图谱。
4. 结束。

### 2. 当前项目映射原则

- **读取章节正文**：优先走 DB / ORM / 领域 service，不再经 HTTP 回环。
- **图谱落盘**：优先复用 `GraphitiService.add_episode()`，不再新增一个外置 `/api/graph/add` 服务再回调自己。
- **世界模型写侧**：若需要把提取结果同步到 `WorldEntity/WorldRelationship`，应作为**明确的下游投影步骤**，而非混进 Graphiti 入图步骤。
- **章节回顾卡回写**：已移出本轮工作流范围，不设计对应存储/API。
- **向量记忆存储**：已移出本轮工作流范围，不设计对应存储/API。
- **触发方式**：优先与 `DerivedAssetJob` 一致，使用“章节变更后入队 + in-process 执行”模型；Dagster 负责资产表达与测试，不强依赖 daemon。

## HTTP 接口替换与缺口清单

| Dify 接口 | Dify 作用 | 当前项目对应能力 | 结论 |
|---|---|---|---|
| `GET /api/get_chapter_detail` | 按书名/章节号取正文 | `app/api/novels.py` 已有 `GET /api/novels/{novel_id}/chapters/{chapter_number}`；内部也可直接 ORM 读取 `Chapter` | **已有可替代能力**，Dagster 内部直接读 DB，不再保留该 HTTP 依赖 |
| `POST /api/graph/add` | 存实体关系 JSON 到图谱库 | `app/core/graphiti/service.py` 已有 `add_episode()` / `add_episode_with_plot()` | **已有部分能力**；缺“工作流级 adapter / resource / structured payload 契约” |
| `POST /api/update_novel_chapter` | 回写章节概要卡 | 用户已明确移除该能力 | **移出范围，不在工作流体现** |
| `POST /api/vector/add` | 存章节记忆摘要到向量库 | 用户已明确移除该能力 | **移出范围，不在工作流体现** |

## 建议的 Dagster 资产模型

以“章节”为最小分区单元，新增一组业务资产，建议先放在 `dagster_pipeline/` 下的业务子模块中，与现有 PoC 并存。

### A. 上游输入资产

1. `chapter_source_payload`
   - 输入：`novel_id + chapter_number` 或 `chapter_id`
   - 职责：读取章节标题、正文、章节元数据。
   - 来源：DB / SQLAlchemy resource。

2. `chapter_extraction_context`
   - 输入：章节正文。
   - 职责：标准化出供三条支路复用的上下文对象，如 `chapter_title/content/group_id/episode_name`。

### B. 核心业务资产

3. `chapter_graph_payload`
   - 职责：执行“实体关系提取”，输出 Graphiti/世界模型可消费的结构化 JSON。
   - 建议输出：`{entities: [...], relationships: [...], raw_markdown/json: ...}`

### C. 持久化资产

4. `chapter_graph_store_result`
   - 职责：把 `chapter_graph_payload` 入 Graphiti。
   - 可选下游：将确认后的结构同步投影到 `WorldEntity/WorldRelationship`。

### D. 汇总资产

5. `chapter_memory_extraction_status`
   - 职责：汇总图谱提取与图谱入库结果，形成工作流级状态对象，供 API/前端/重试使用。

## 需要补充的项目能力

### 1. 图谱工作流状态存储/查询能力（P0）

当前项目已有 `DerivedAssetJob`，但缺少面向“章节图谱提取工作流”的业务查询面。需要补充：

- 触发某章执行 graph extraction。
- 查询某章 extraction 状态。
- 手动重试失败章节。
- 视需要保留 graph raw payload / parse error 以便诊断。

### 2. 工作流触发/状态查询接口（P0）

需要补充项目内接口，而不是兼容 Dify 老接口：

- 手动触发某章执行 graph extraction。
- 查询某章 extraction 状态。
- 手动重试失败章节。

建议位置：`app/api/novels.py` 下新增 chapter-derived-assets 子路由，或新增 `app/api/chapter_assets.py`。

### 3. Graphiti 工作流 adapter（P0）

已有 `GraphitiService`，但缺少与 `DerivedAssetJob` / Dagster 工作流对接的统一 adapter / resource：

- 需要明确 `group_id = novel:{novel_id}` 等规则。
- 需要明确 `episode name` 是否用 `chapter_number`、`chapter:{id}` 或 `chapter title`。
- 需要明确去重/重跑语义与 R7 先删后写如何映射到章节资产。

### 4. 世界模型投影边界（P1）

需要在实现前定死：

- 是否仅入 Graphiti，不同步到 `WorldEntity/WorldRelationship`。
- 或者分成两个资产：`graphiti_ingest` 与 `world_projection`。

本计划建议：
- **P0 只入 Graphiti + 保存原始抽取结果**。
- 是否同步到 world CRUD 表，留到 P1，避免把自动抽取结果直接污染手工 Atlas 主数据。

## 建议的实现阶段

### 阶段 1：把 PoC Dagster 脚手架扩成业务章节工作流

- 在 `dagster_pipeline/` 新增业务资源与业务资产模块。
- 保留现有 `window_index` PoC，不直接覆盖。
- 用 in-process `materialize` 跑业务资产测试。

### 阶段 2：补齐最小持久化模型

- 新增图谱工作流需要的派生状态表/模型，或收敛到现有 `DerivedAssetJob.result` 能覆盖的最小结构。
- 支持 graph raw payload / workflow status / parse error 存储。

### 阶段 3：补 API 与后台触发

- 新增章节级触发/查询/重试接口。
- 接到手动触发后：入 `DerivedAssetJob` 队列并驱动对应 Dagster 执行。

### 阶段 4：接 Graphiti 持久化

- 将 `chapter_graph_store_result` 接入 `GraphitiService`。
- 对齐 episode naming、group id、幂等重跑语义。

### 阶段 5：文档与回归测试

- 更新 `docs/design-docs/graphiti-integration.md`。
- 新增/更新 `dagster_pipeline/README.md`。
- 为 workflow mapping、schema 契约、失败重试补测试。

## 风险

- 风险：Graphiti 与 world 关系库双轨语义混淆。
  - 缓解方式：P0 只做 Graphiti 入图 + 原始结果存档，不自动写 world 主表。
- 风险：Dagster 真实业务接入后与现有 `DerivedAssetJob` 角色重叠。
  - 缓解方式：Dagster 用于资产定义与测试，触发/租约/状态仍复用 `DerivedAssetJob`。
- 风险：LLM 输出格式漂移导致图谱分支空写入或错误入图。
  - 缓解方式：先落 raw payload，再做 parse；解析失败单独标 failed，不进入 Graphiti。

## 里程碑

1. 调研与方案收敛。
2. 设计业务资产、存储模型与接口映射。
3. 分阶段实现 Dagster 业务工作流与项目内接口。
4. 验证、交付与收尾。

## 验证方式

- 命令：
  - `uv run pytest tests/dagster_pipeline/ -q`
  - `uv run pytest tests/world/ tests/indexing/ -q`
  - 新增后：`uv run pytest tests/dagster_pipeline/test_memory_extraction_pipeline.py -q`
- 手工检查：
  - 触发某章节 graph extraction，确认工作流状态可见。
  - 确认 Graphiti 中出现对应 episode。
- 观测检查：
  - `DerivedAssetJob` 新 asset_kind 的状态流转。
  - 失败章节可重试且不会污染成功产物。

## 进度记录

- [x] 读取 Dify memory-content-extraction-workflow 相关文档并提取接口/支路职责。
- [x] 盘点当前 novelwriter 的章节、Graphiti、world、Dagster、DerivedAssetJob 现状。
- [x] 输出首版 execution plan。
- [x] 与用户确认移除 `update_novel_chapter` 与 `vector/add` 两条能力。
- [ ] 进入实现阶段。

## 决策记录

- 2026-07-07：Dify 的 4 个 HTTP 接口不按外置服务复刻，优先映射为 novelwriter 内部 DB/service 能力。
- 2026-07-07：`/api/graph/add` 对应能力优先映射到 `GraphitiService`，而不是新增一层仅供内部调用的 HTTP 包装。
- 2026-07-07：用户确认移除 `update_novel_chapter` 与 `vector/add` 两条能力，因此章节概要卡与向量记忆支路不进入本轮 Dagster 工作流。
- 2026-07-07：Dagster 在该方案中负责资产工作流表达；任务排队、租约、重试与状态仍优先复用 `DerivedAssetJob`。
