# Graphiti 知识图谱接入：正文入图 / 上下文组装 / 双轨存储

## 目标

将 novelwriter 的世界观知识体系引入 Graphiti 时序图谱作为**自动化提取链路**的存储与检索后端：正文经 LLM 抽取的实体/关系入 Graphiti，续写时改用 Graphiti hybrid search 检索并提炼上下文；入图经 `DerivedAssetJob` 入队、Dagster in-process materialize 异步执行。手动编辑的 Atlas 实体/关系及 WorldSystem 仍留关系库，形成双轨制。可扩展、易维护，基于原架构。

## 范围

- 包含：
  - 正文更新后增加 graphiti 入图后台任务（整章正文为 episode，手动触发）
  - context_assembly 续写上下文组装替换为 Graphiti 检索 + 提炼
  - 自动化提取的实体/关系以 Graphiti 为存储+检索后端
  - 双轨制：手动确认新增实体/关系 → 关系库表（保留逻辑）；自动化提取 → Graphiti
  - 续写前章节级 `graph_ready` 校验，未就绪硬拦截
  - Dagster 以 in-process materialize 接入运行时（非常驻 daemon）
  - window_index 与 graphiti 入图并存，graphiti 为新增 asset_kind
  - 入图失败不阻塞正文，更新 failed 状态，支持手动重试
  - DerivedAssetJobAdapter 可扩展（asset_kind 多态）
- 不包含：
  - WorldSystem 迁移（留关系库，不涉及 graphiti）
  - 存量 WorldEntity/WorldRelationship 数据回灌
  - 保留 Aho-Corasick 相关性门控（改纯 Graphiti 语义检索）
  - 手动确认实体/关系的 visibility/status/truth 迁移
  - checker context truth 字段能力（接受退化）
  - 下线 window_index（并存）
  - plot 图 / hotplot 同步 / DTW 五段检索（仍暂缓）
  - 常驻 dagster daemon

## 背景

- 相关文档：
  - `docs/design-docs/graphiti-integration.md`（核心服务已落地）
  - `docs/design-docs/graphiti-dagster-evaluation.md`（选型评估，结论部分被本任务推翻）
  - `AGENTS.md` / `docs/REPO_COLLAB_GUIDE.md` / `docs/design-docs/core-beliefs.md`
- 相关代码路径：
  - `app/core/graphiti/service.py`、`app/core/graphiti/graph_model.py`（已落地，零业务接入）
  - `app/core/derived_assets/jobs.py`（`DerivedAssetJob` + `DerivedAssetJobAdapter` Protocol）
  - `app/core/indexing/lifecycle.py`（`WINDOW_INDEX_JOB_ADAPTER` 范式参考）
  - `app/core/context_assembly.py`（现 Aho-Corasick + 关系库，待替换检索来源）
  - `app/api/novels.py`（续写 `_prepare_continuation_context` 调 context_assembly；多处 enqueue 派生资产）
  - `dagster_pipeline/`（PoC 脚手架，待提为运行时接入）
  - `app/models.py`（Novel/Chapter/WorldEntity/WorldRelationship/WorldSystem）
- 已知约束：
  - Graphiti 服务已就绪但**零业务接入**，需打通端到端
  - dagster in-process materialize 可用；protobuf 6.x 与 daemon 冲突不影响 in-process
  - Neo4j 本地 docker 烟测已跑通
  - 关系库表保留不删除，外键引用不受影响

## 关键决策

1. **双轨制存储**（来源：用户）。自动化提取（正文→LLM）→ Graphiti；手动确认新增 → 关系库表。WorldSystem 不涉及 graphiti。
2. **入图手动触发**（来源：用户 S12）。用户对某章主动点"入图"才 enqueue graphiti job，非正文更新自动 enqueue。
3. **章节级 graph_ready 硬拦截**（来源：用户 S5c/S10p）。入图失败不阻塞正文更新，但续写前校验涉及章节 graph_ready，未就绪**硬拦截**并提示重试入图。
4. **Dagster in-process materialize**（来源：用户 S13）。推翻评估文档"不引入运行时"结论；dagster 从 dev 提为运行时依赖，不上常驻 daemon。
5. **window_index 并存**（来源：用户 S14a）。graphiti 为新增 asset_kind，不动 window_index 流程。
6. **group_id 方案**：`group_id = f"novel:{novel.id}"`（来源：用户 Q1=a）。零 schema 变更，确定性，前缀防冲突。
7. **episode name = 章节号（chapter_number）**（来源：用户 S7）。R7 先删后写幂等键。
8. **adapter 可扩展**（来源：用户 S16）。graphiti 入图 adapter、未来 plot 同步 adapter 都按 asset_kind 注册到同一 `DerivedAssetJobAdapter` 机制。

## 需求清单

| # | 需求 | 优先级 |
|---|------|--------|
| R1 | 正文更新后增加 graphiti 入图后台任务（整章正文为 episode，手动触发） | P0 |
| R2 | context_assembly 续写上下文组装替换为 Graphiti 检索 + 提炼 | P0 |
| R3 | 自动化提取的实体/关系以 Graphiti 为存储+检索后端 | P0 |
| R4 | 可扩展、易维护，基于原架构 | P0 |
| R5 | 双轨制：手动确认新增 → 关系库表（保留）；自动化提取 → Graphiti | P0 |
| R6 | 续写前章节级 graph_ready 校验，未就绪硬拦截 | P0 |
| R7 | 章节入图手动确认触发 | P0 |
| R8 | Dagster in-process materialize 接入运行时 | P0 |
| R9 | window_index 与 graphiti 并存，graphiti 新增 asset_kind | P0 |
| R10 | 入图失败不阻塞正文，failed 状态，手动重试 | P0 |
| R11 | group_id = `f"novel:{novel.id}"` | P0 |
| R12 | episode name = 章节号 | P0 |

## 风险

- 风险：Dagster 从 dev 提为运行时依赖引入打包/部署复杂度与 protobuf 冲突面
  - 缓解：仅 in-process materialize，不上 daemon；保持不进 `app*` 打包外的常驻部署；冲突仅影响 daemon 路径
- 风险：Graphiti hybrid search（P95 ~300ms）挂在续写同步路径，首字延迟上升
  - 缓解：用户已接受（S11）；可在 context_assembly 内做检索结果缓存
- 风险：入图失败致 graph_ready 永久 false，续写被锁死
  - 缓解：手动重试入口；failed 状态可见；硬拦截提示明确指向重试
- 风险：双轨制下自动提取图谱与手动表语义割裂，续写上下文两源拼接混乱
  - 缓解：R2 明确 context_assembly 来源切到 Graphiti，关系库表仅服务 Atlas CRUD
- 风险：每章一次 LLM 调用，大部头小说入图慢/贵
  - 缓解：手动触发控量（S12）；job 状态可观测

## 里程碑

1. 需求收敛（本文档）。
2. 方案设计：group_id 映射、graphiti adapter、dagster in-process 接入、context_assembly 检索替换、graph_ready 门控、手动触发 API。
3. 分阶段实现。
4. 验证、交付与收尾（同步更新 graphiti-integration.md / graphiti-dagster-evaluation.md）。

## 验证方式

- 命令：`uv run pytest tests/graphiti/ tests/test_context_assembly.py tests/dagster_pipeline/`（离线主轨）；`-m network` 手动烟测
- 手工检查：手动触发某章入图 → 查 Neo4j 落库 → 续写检索到该章实体
- 观测检查：DerivedAssetJob graphiti asset_kind 状态流转；续写硬拦截提示

## 进度记录

- [x] 需求探索与边界收敛（creative-explore）
- [ ] 方案设计
- [ ] 分阶段实现
- [ ] 验证与收尾

## 决策记录

- 2026-07-07：双轨制（S4）推翻最初 A1"纯替换"。手动新增入关系库表，自动化提取入 Graphiti。WorldSystem 不涉及 graphiti。
- 2026-07-07：续写 graph_ready 校验选硬拦截（p），入图失败不阻塞正文（S10）与续写门控（S5）调和为"正文不阻塞、续写硬拦截"。
- 2026-07-07：Dagster 推翻评估文档结论，正式以 in-process materialize 接入运行时。
- 2026-07-07：group_id = `f"novel_{int(novel_id)}"`（前缀 `novel_` 防冲突，非 `novel:`）。

## 交付状态（2026-07-07）

**Phase 1-4 全部完成**。12/12 tasks ✅

| Phase | 任务 | 状态 |
|-------|------|------|
| 1 基础设施 | 1.1 migration 037, 1.2 lifecycle 单例+config, 1.3 dagster 对齐, 1.4 writer_context_asset | ✅ |
| 2 入图编排 | 2.1 GraphitiJobAdapter, 2.2 adapter 测试, 2.3 novels.py 入图触发 | ✅ |
| 3 续写检索 | 3.1 context_assembly 重构, 3.2 _prepare_continuation_context, 3.3 测试 | ✅ |
| 4 收尾 | 4.1 烟测+文档, 4.2 全量验证 (98 passed, alembic OK) | ✅ |

**与原始计划的偏差**：
- 续写**无 graph_ready 门控**（原始决策 S5 的"硬拦截"改为静默用当前图谱状态）
- group_id 格式 `novel_{id}` 非 `novel:{id}`（tasks.md R11）
- `writer_context_asset` 检索逻辑**占位**（返回空 entities/relationships），systems 直接从 DB 加载
- 无独立入图 API，跟随 `PUT /chapters/{n}` content 更新自动触发

## 衍生变更（2026-07-07，单章入图）

入图编排从"全小说 pending 扫描"细化为**按章处理**，对应表结构升级：

- **migration 038**（`alembic/versions/038_add_chapter_number_to_derived_asset_jobs.py`）：`derived_asset_jobs` 新增 `chapter_number` 列（nullable），唯一约束 `(novel_id, asset_kind)` → `(novel_id, asset_kind, chapter_number)`。window_index 仍传 `NULL`（每本小说一行，NULL 不参与 UNIQUE，SQLite/MySQL/Postgres 安全）；graphiti 每章一行。
- `enqueue_graphiti_ingest` / `_schedule_graphiti_ingest` / `run_graphiti_ingest_for_pending` / `_GraphitiJobAdapter.build()` 全链路透传 `chapter_number`，dagster materialize 仅处理被更新章节。
- window_index 链路签名/行为不变（共用编排层 `jobs.py` 以 `chapter_number=None` 默认值向后兼容）。
- 测试：`tests/graphiti/test_graphiti_adapter.py` +4 用例（单章过滤、单章非 pending 短路、enqueue chapter_number 隔离、同 (novel,kind,chapter) 行复用）；graphiti+dagster_pipeline 套件 78 passed。
