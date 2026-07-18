# Graphiti 与 Dagster 选型评估

> 状态：历史评估，已被 2026-07 M7 终态部分取代
> 摘要：本文保留早期 Graphiti / Dagster 选型判断的推理过程。当前事实已改变：Graphiti 核心服务已接入，Graphiti 自动入图已迁移到 `outbox → graphiti_change_sensor → Dagster daemon → graphiti_ingest_job` 的生产入口；旧的 `DerivedAssetJob` / `BackgroundTasks` Graphiti 路径已删除。当前运行方式见 `docs/runbooks/dagster-native-orchestration.md`。

---

## 1. 调研目标与边界

| 维度 | 内容 |
|------|------|
| 目的 | 评估技术选型，判断是否引入本项目，而非纯知识沉淀 |
| 落盘形态 | 两个库合并一份对比文档 |
| 不在范围 | 已决定要用的接入方案（结论为暂不引入，故不写接入路径） |
| 证据来源 | Graphiti 官方 GitHub README + arXiv 2501.13956 论文 + Neo4j 官方博客；Dagster 官方 Concepts 文档 + 官方博客；交叉验证见末尾来源 |

置信度声明：两个库的**核心概念与依赖**为高置信（多源 + 官方）；**对本项目是否对症**为中-高置信（基于本项目派生资产/上下文装配代码实证，但未做 PoC 跑通）。

---

## 2. Graphiti：时序上下文图谱

### 2.1 它是什么

Graphiti 是 Zep 开源的**时序上下文图谱（temporal context graph）引擎**，核心服务于 AI agent 的长程记忆与上下文装配。与传统 RAG（静态文档分块检索）和 GraphRAG（静态文档社区摘要）的关键区别是：**它假设事实会随时间变化**，并为每条事实维护"有效区间"，旧事实被失效而非删除 [Zep, GitHub README, 2026]。

### 2.2 核心数据模型（三层子图）

Graphiti 的图谱由三层子图构成，类比人类记忆的 episodic / semantic 区分 [arXiv 2501.13956, §2]：

| 子图 | 节点 | 存储内容 |
|------|------|----------|
| Episode（情景） | EpisodicNode | 原始输入（消息 / 文本 / JSON），**无损保真**，是所有派生事实的溯源锚点 |
| Semantic Entity（语义实体） | EntityNode + EntityEdge | 从 episode 抽取的实体与关系三元组，边即"事实"，带 embedding |
| Community（社区） | CommunityNode | 强连通实体簇的高层摘要，全局视图 |

每条事实边（`Entity --RELATES_TO--> Entity`）携带四元时间戳，实现 **bi-temporal 模型** [codepointer, 2026; blog.getzep.com]：

- `valid_at` / `invalid_at`：**世界时间**——该事实在现实中何时为真 / 何时失效
- `created_at` / `expired_at`：**系统时间**——系统何时得知该事实 / 何时停止相信它

矛盾事实到来时，旧边被打上 `invalid` 标记而非删除，保留完整历史 [neo4j.com, 2026]。

### 2.3 写入与检索

**写入（episode ingestion）**：每次 ingest 一个 episode，触发 LLM 流水线——实体抽取 → 关系抽取（含时间戳推断）→ 实体去重 → 关系去重 → 关系失效判定。**每个 episode 至少一次 LLM 调用**，默认并发受 `SEMAPHORE_LIMIT=10` 限制以防 429 [GitHub README]。Graphiti 强依赖 LLM 的 **Structured Output**（结构化 JSON）能力，小模型 / 非 OpenAI-Anthropic-Gemini 提供方易因 schema 不符导致 ingest 失败 [同上]。

**检索（hybrid search）**：语义 embedding + BM25 全文 + 图遍历三者混合，**检索期不调用 LLM**，Neo4j 官方实测 Zep 实现的 P95 延迟约 300ms [neo4j.com]。支持按中心节点的图距离重排结果，支持按时间点重建历史知识状态。

### 2.4 依赖与运维代价（关键约束）

| 依赖项 | 要求 |
|--------|------|
| Python | ≥ 3.10 |
| 图数据库（强依赖） | Neo4j 5.26 / FalkorDB 1.1.2 / Amazon Neptune / Kuzu（**Kuzu 已 deprecated**，上游停止维护） |
| LLM | 默认 OpenAI；可选 Anthropic / Gemini / Groq / 本地 Ollama（需支持 Structured Output） |
| 嵌入 + 重排器 | OpenAI / Voyage / Gemini 等 |

**自托管 = 自己运维图数据库 + 自己实现检索调优 + 自己做用户/会话管理**。Zep Cloud 才提供 turnkey 的托管与 sub-200ms 性能调优 [GitHub README, Zep vs Graphiti 表]。基准 LongMemEval 上 Graphiti(Zep) 63.8% vs Mem0 49.0%，但这是 **agent 长程记忆场景**的成绩 [vectorize.io, 2026]。

---

## 3. Dagster：软件定义资产编排

### 3.1 它是什么

Dagster 是面向**数据资产**的编排器（data orchestrator），核心抽象是**软件定义资产（Software-Defined Asset, SDA）**：用代码声明"应该存在哪些数据资产、每个资产如何从上游资产计算出来"，编排器的职责是让物理资产状态向代码定义**收敛**（reconciliation）[dagster.io/blog/software-defined-assets]。

与 Airflow（task-centric、命令式 DAG）的关键区别：Dagster 把**数据资产本身**而非**任务**作为一等公民，资产之间通过参数依赖天然形成 lineage，backfill / 增量 / 数据质量都挂在资产维度 [同上]。

### 3.2 核心概念（官方 Concepts 清单）

按官方 Concepts 页的实体关系 [docs.dagster.io/concepts]：

| 概念 | 角色 |
|------|------|
| **Asset / SDA** | 逻辑数据单元（表 / 模型 / 报告），`@dg.asset` 装饰器，自动加入 `Definitions`。**核心抽象** |
| **Op** | 计算 Asset 内容的函数单元；已被 asset 大幅取代，仅用于非 asset 产出（如发邮件副作用） |
| **Graph** | 多个 op 组成的 DAG；用 asset 时通常不直接接触 graph |
| **Job** | asset 子集或 graph 的执行单元，Dagster 的主执行形式 |
| **Schedule / Sensor / AutomationCondition** | 调度（时间触发）/ 事件触发（文件上传等）/ 声明式自动化条件 |
| **Resource** | 外部依赖（DB / API 连接），`ConfigurableResource` 结构化配置 |
| **IOManager** | 定义 asset/op 之间的数据如何存取，分离计算与持久化 |
| **Partition** | 资产的时间/逻辑切片，支撑增量处理 |
| **Asset check** | 资产的数据质量 / 新鲜度 / 完整性校验 |
| **Component / Code location / Definitions** | 工程组织：组件化构建、环境隔离、顶层定义聚合 |

### 3.3 适用场景与代价

Dagster 适合**数据平台级**场景：多源 ETL、数仓建模、dbt 集成、ML 特征/模型管线、需要 lineage 治理与自服务的团队。它带来一个常驻的 web UI（Dagster+ / 开源 dagit）、code location 部署模型、IOManager 抽象。**代价是引入一个独立的编排服务与一套声明式范式**，对单进程、嵌入式、轻量派生任务而言偏重。

---

## 4. 对照本项目：是否对症

### 4.1 本项目现状（实证）

派生资产编排（`app/core/derived_assets/jobs.py`）：

- 已有 `DerivedAssetJob` 模型：基于 SQLAlchemy 的作业队列，状态机 `queued → running → completed/failed`
- 已有 **lease（租约 + lease_owner + lease_expires_at）** 机制实现并发抢占
- 已有 **revision 版本号**（`target_revision` / `claimed_revision` / `completed_revision`）实现幂等与增量
- 已有 `DerivedAssetJobAdapter` Protocol，按 `asset_kind`（如 `window_index`）注册不同派生任务
- 配套 `indexing/lifecycle.py`、`rebuild.py`、`builder.py` 构成窗口索引的重建/失效链路

实体识别与知识结构（`app/core/context_assembly.py` + `app/models.py`）：

- 实体识别走 **Aho-Corasick 多模式匹配**（`ahocorasick` 库），从 `WorldEntity.name/aliases` 构建词表做**精确命中**，并对"一词多实体"歧义词禁用触发
- 知识结构是关系型表 `WorldEntity / WorldRelationship / WorldSystem`，配合 `world_visibility` 的 `active/hidden/reference` 可见性
- 续写上下文是 **visibility-driven + token budget** 的 prompt 装配，模块**只读 DB**

### 4.2 对症判断

**Dagster —— 不对症（中-高置信）**

| 判断点 | 结论 |
|--------|------|
| 是否缺编排能力？ | 否。`DerivedAssetJob` 已覆盖 SDA 的核心价值：资产声明（asset_kind）、依赖（revision 链）、增量（target/completed revision）、幂等、租约、状态机 |
| 是否有数据平台级多源 ETL / dbt / ML 管线？ | 否。本项目派生资产是单类（窗口索引）的增量重建，嵌入在应用进程内 |
| 引入代价 | 需新增常驻编排服务 + code location 部署模型 + IOManager 范式，对一个嵌入式派生任务过重 |
| 触发再评估的条件 | 出现 ≥3 类异构派生资产且需跨资产 lineage 治理 / 接入 dbt / 多团队自服务时 |

> **脚手架演进说明（2026-07）**：`dagster_pipeline/` 目录当前已收口为 Graphiti 相关工作流（ingest + writer-context）。早期基于 `window_index` 的 Dagster PoC assets/jobs 已移除；应用层真实 `window_index` 能力继续保留在 `app/core/indexing/*`，但不再通过 `dagster_pipeline/` 暴露为 Dagster 资产工作流。M7 后，Graphiti 自动入图依赖常驻 `dagster-daemon` 消费 `graphiti_change_sensor`；运行与边界详见 `dagster_pipeline/README.md` 和 `docs/runbooks/dagster-native-orchestration.md`。

**Graphiti —— 当前不对症，门槛未到（中-高置信）**

| 判断点 | 结论 |
|--------|------|
| 事实是否"随时间动态变化"并需跨时段推理？ | 当前否。世界观实体是相对稳定的人物/地点/设定，关系型表 + visibility 已能表达"当前为真" |
| 实体识别是否需要 LLM 抽取？ | 否。用 Aho-Corasick 精确词表匹配即可，确定性、零 LLM 成本、可测；Graphiti 强依赖 LLM Structured Output，引入非确定性 + 每条 episode 的 token 成本 |
| 是否需要图数据库 / bi-temporal？ | 否。`WorldRelationship` 表已承载结构化关系；没有"旧关系失效但保留历史"的明确诉求 |
| 运维代价 | 自托管需引入 Neo4j / FalkorDB + 图 schema + 检索调优，对一个 Python 单体应用是显著的基础设施扩张 |
| 触发再评估的条件 | 出现"事实随时间演变 + 需回答'某时刻什么为真' + 跨章节长程关系推理"且关系型表力不从心时；届时优先评估 FalkorDB（Docker 友好）而非 Neo4j |

### 4.3 综合结论

| 维度 | 结论 |
|------|------|
| Dagster | **Graphiti 自动入图已引入（M7）**。早期“暂不引入”只适用于单一 `window_index` 派生资产；当前 Graphiti ingest 已采用 Dagster native sensor / named partitioned job / daemon。通用 `DerivedAssetJob` 仍保留给非 Graphiti 工作流 |
| Graphiti | **核心服务已引入（2026-07）**。`app/core/graphiti/`（GraphitiService + 节点边模型）承载时序图谱入图/检索，自动入图由 Dagster daemon 提交。DTW 五段检索 / hotplot 同步 / 关系库自动投影仍暂缓 |
| 共同原则 | 遵循 `core-beliefs.md`：优先小而清晰的抽象；能机械检查的约束不靠加依赖解决 |

### 4.4 更新记录

**2026-07-07（历史记录，非当前入口）**: Graphiti 与 Dagster 均以降级形式引入 novelwriter 运行时。
- **Graphiti**: `app/core/graphiti/` 落地核心服务；`dagster_pipeline/graphiti_assets.py` 提供入图 5 资产链 + `writer_context_asset`（检索占位）；`graph_group_id` 规范为 `novel_{id}`（R11）；当时章节更新通过 `BackgroundTasks` 后台入图，已于 M7 删除。
- **Dagster**: `dagster_pipeline/` 已从 dev-only PoC 提升为运行时依赖（`[project.optional-dependencies] graphiti`），承载入图编排与续写上下文检索（`writer_context_asset`）。当时使用 in-process `materialize`，已于 M7 改为 daemon sensor 提交生产 ingest job。
- **TODO**: `writer_context_asset` 内的 Graphiti search + entity/edge 映射 + WorldSystem merge + token budget 逻辑待后续补充。目前返回空 entities/relationships，systems 直接从 DB 加载。

**2026-07-17 / M7**: Graphiti ingest 切换为 Dagster native 生产入口。
- **Graphiti 自动触发**：FastAPI 章节事务只写 durable `graphiti_change_events`；`graphiti_change_sensor` 由常驻 daemon 消费并提交 `graphiti_ingest_job`。
- **Legacy 退场**：删除 Graphiti `DerivedAssetJob` adapter、`BackgroundTasks` 自动入口、shadow sensor、checkpoint 表与 `run_pipeline` 旁路 helper。
- **运行约束**：本机需显式启动 `dagster-daemon run -m dagster_pipeline.definitions -d "$PWD"`；Compose 需 API + code-server + daemon 共享 DB 与 `DAGSTER_HOME`。

---

## 5. 来源（交叉验证）

**Graphiti**
- [getzep/graphiti, GitHub README, 2026] — 核心模型、依赖、Zep vs Graphiti、Graphiti vs GraphRAG、安装与 provider 约束
- [Brandsen et al., arXiv:2501.13956, 2025, §2 Knowledge Graph Construction] — 三层子图（episode/semantic/community）、bi-temporal 形式化定义
- [Neo4j Developer Blog, "Graphiti: Knowledge graph memory", 2026] — bi-temporal 失效语义、P95 ~300ms 检索延迟、hybrid search
- [blog.getzep.com, "Beyond Static Graphs"] — `created_at/expired_at` vs `valid_at/invalid_at` 四元时间戳
- [codepointer.substack.com, 2026] — 边字段代码级核验（`graphiti_core/edges.py`）、Mem0 graph 变体基准对比
- [vectorize.io, "Mem0 vs Zep (Graphiti)", 2026] — LongMemEval 基准、自托管运维代价、license/star 统计

**Dagster**
- [docs.dagster.io/concepts] — 全部核心概念权威清单与实体关系（Asset/Op/Graph/Job/Resource/IOManager/Partition/Schedule/Sensor/Component/Code location/Definitions）
- [dagster.io/blog/software-defined-assets, 2025] — SDA 定义、reconciliation 范式、asset-centric vs task-centric
- [atlan.com, "Dagster for Data Orchestration"] — SDA / op / graph 三件套的入门级说明
- [dagster.io, FAQ & homepage, 2026] — 开源核心 + Dagster+ 云、与 Airflow 差异定位
