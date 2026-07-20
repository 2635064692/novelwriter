# Dagster 原生分区、Sensor、运行历史与新鲜度迁移（M0-M7 已完成）

## 目标

将 Graphiti chapter-ingest 从「FastAPI `BackgroundTasks` + `DerivedAssetJob` + 进程内 `materialize` + `CheckpointPlanner` / `PipelineAssetCheckpoint`」迁为 **Dagster control plane 主导** 的分区资产工作流，且 Pipeline Viewer、手动重试、失败诊断与 Neo4j 幂等语义不退化。

目标终态：

1. 章节粒度用命名 `DynamicPartitionsDefinition` 表达 `(novel_id, chapter_number)`。
2. FastAPI 在同一 DB 事务内提交章节变更与 durable outbox 事件；常驻 sensor/daemon 按单调递增事件序列提交 partition `RunRequest`。
3. 资产**执行状态**由 Dagster run/event/materialization history 投影；`stale/missing` 由当前 source version / outbox 与最近 materialization DataVersion 比较，替代 `PipelineAssetCheckpoint` 的状态职责。
4. 章节**内容身份**由共享 canonical version 算法与 `DataVersion` 表达；**时间 SLA** 由 `FreshnessPolicy` 表达；移除 `graphiti_source_fingerprint` / `CheckpointPlanner` 对 selection 的控制。
5. **可恢复输出**仍由 durable IOManager 提供（run history 不存 Python payload）；`PipelineAssetOutput` 另轨迁移，不与 checkpoint 表同删。

成功判定见文末「最终退出标准」。

## 范围

### 包含

- 6 个 Graphiti ingest assets（与当前代码一致）：
  - `graphiti_source_chapters`
  - `chapter_summary_payload`
  - `graphiti_episode_requests`
  - `chapter_graph_payload`
  - `graphiti_ingest_result`
  - `graphiti_ingest_status`
- 命名 job：`graphiti_ingest_job`（及仍有业务价值时的 `graphiti_prepare_job`）
- partition codec、dynamic partitions、partition backfill
- durable change outbox（章节增删改、手动重试、全局失效）及单调 cursor
- sensor（含 shadow）、daemon、code location、持久 instance 部署
- Pipeline Viewer / API 状态源迁移（兼容期保留路由形状）
- `PipelineAssetCheckpoint` 双读与最终删除；`graphiti_source_fingerprint` / `CheckpointPlanner` 职责迁移
- Graphiti 专用 `DerivedAssetJob` 调度链逐步退出
- 手动重试、失败定位、删除章节、重复更新等边界
- 依赖/打包：`dagster` 进运行时、`dagster_pipeline*` 进包与镜像

### 不包含

- 不迁移 `window_index` 等非 Graphiti `DerivedAssetJob`；不因本计划整表删除 `DerivedAssetJob`
- 不把同步 `writer_context` 查询改成 partitioned sensor workflow
- 不改变 Graphiti 实体/关系抽取 prompt、Neo4j schema、章节摘要格式
- 不强制引入 Dagster Web UI；自建 Pipeline Viewer 可继续作为产品入口
- 迁移初期不删除 `PipelineAssetOutput`；输出存储独立完成 IOManager 演进后再定

## 背景

### 相关文档

- 本计划前身长文（已按模板收敛）：同路径历史版本 / git 历史
- `docs/exec-plans/completed/2026-07-09-graphiti-asset-checkpoint-resume.md`：已退役的 checkpoint + DBIOManager 基线
- `docs/exec-plans/templates/execution-plan.md`：本文结构来源
- `docs/PLANS_GUIDE.md`、`docs/ARCHITECTURE.md`、`docs/RELIABILITY.md`
- histories：`20260709-1231-graphiti-asset-resume`、`20260713-1705-pipeline-checkpoint-compat` 等

### 相关代码路径（2026-07-16 实测）

| 区域 | 路径 | 现状摘要 |
| --- | --- | --- |
| Assets / jobs / defs | `dagster_pipeline/graphiti_assets.py`, `graphiti_jobs.py`, `definitions.py`, `all_defs.py` | 6 asset + 命名 job 已定义；**无** `partitions_def` / sensor / DataVersion / Freshness |
| 执行入口 | `app/core/graphiti/pipeline_runtime.py` | **`materialize(all_assets, selection=...)`**，非 `resolve_job_def` + `execute_in_process` |
| Resume | `app/core/graphiti/checkpoints.py` | `CheckpointPlanner`、`graphiti_source_fingerprint`、`completed_graphiti_assets` 仍是主路径 |
| IO | `dagster_pipeline/io_managers.py` | `GraphitiDBIOManager` **强耦合** checkpoint + output（load 先查 completed checkpoint） |
| 触发 | `app/api/novels.py` `_schedule_graphiti_ingest`；`lifecycle.enqueue_graphiti_ingest` / `run_graphiti_ingest_for_pending` | FastAPI `BackgroundTasks` + `DerivedAssetJob` adapter |
| Viewer / 重试 | `app/api/pipeline.py`；`web/src/pages/PipelinePage.tsx` | **部分**已读 Dagster run/event；`/checkpoints` 与 resume 摘要仍读 app 表；`POST /runs` **同步** `run_pipeline()` 阻塞请求（非 BackgroundTasks） |
| Instance | `app/core/dagster_runtime.py` | 进程内 `DagsterInstance.get()` + `$DAGSTER_HOME` SQLite；Compose 已有 `dagster-home` 卷雏形，**无** daemon/code-server 服务 |
| 模型 | `PipelineAssetCheckpoint` / `PipelineAssetOutput` / `DerivedAssetJob` | Alembic 040 已存在；缺表时 API 有空摘要降级 |
| 配置 | `app/config.py` | `graphiti_enabled`、`dagster_home`、`pipeline_asset_output_retention_versions`；下列 trigger/state flags 为**拟新增**，当前代码不存在 |

### 需求校准（相对原始口语需求）

| 原始说法 | 校准后 | 原因 |
| --- | --- | --- |
| 动态注册 `StaticPartitionsDefinition` | 命名 `DynamicPartitionsDefinition` + `build_add_request` | Static 构造后不可动态增 key |
| sensor 塞进单 Uvicorn 进程 | daemon + 可加载 code location | sensor 依赖常驻 control plane |
| run history 替代 checkpoint | 替代**状态**；不替代 **payload** | event log 不能 `load_input` |
| Freshness 替代 fingerprint | DataVersion 管内容；Freshness 管时间 SLA | 语义不等价 |

### 已知约束与事实漂移（相对 2026-07-13 原文）

1. **本 worktree 无 `uv.lock`**；计划不得再写死「已锁定 1.13.12」为当前树事实。Phase 0 必须重新生成锁文件并记录真实 `dagster` / protobuf / grpc 版本与 `definitions validate` 结果。
2. `pyproject.toml`：`dagster>=1.10.0` 仅在 optional `graphiti` 与 dependency-group `dev`；`packages.find.include` 为 `app*`、`graphiti_core*`，**不含** `dagster_pipeline*`。
3. 生产 `Dockerfile` / `Dockerfile.local` 仍 `COPY uv.lock`，但本树 **无 lockfile** → 镜像构建当前不可复现；且 `setup_python_env.sh --no-dev` 不装 dagster；只 COPY `app/` 等，**不 COPY `dagster_pipeline/`**。Compose 仅 `scngs` + 已挂载 `dagster-home`/`DAGSTER_HOME`，无 `dagster.yaml` / `workspace.yaml` / daemon / code-server。
4. **命名 job 与 Definitions 已存在**；缺口是生产仍 `materialize()`，不是「从零新建 job」。`build_graphiti_definitions()` **未**绑定生产 durable IOManager；IO 只在 `pipeline_runtime._materialize_resources` 注入——defs 与生产路径分裂。
5. IOManager 与 checkpoint **双向**耦合：load 经 `PipelineAssetCheckpoint.output_id/status` 定位 `PipelineAssetOutput`。停 checkpoint 写路径前必须先改输出寻址；该步前移，不可与「删表」同阶段。
6. 章节更新路径同时 `enqueue_graphiti_ingest` + commit 后 `_schedule_graphiti_ingest`（BackgroundTasks）；sensor 切换须**一次切断** Graphiti 自动触发双入口。
7. 相关计划 `2026-07-09-graphiti-asset-checkpoint-resume` 是历史基线；M7
   完成后不再代表当前生产行为。
8. `Chapter.updated_at` 是数据库时间戳，`(updated_at, chapter_id)` 无法无损表达同一章节同时间精度内的多次更新，也无法发现物理删除或 prompt/model/schema 全局失效；不得作为正式 sensor cursor。

### 目标架构（逻辑）

```text
PUT /api/novels/{id}/chapters/{chapter}
  → 同一事务更新 Chapter + graph_status=stale + GraphitiChangeEvent
        ↓
Dagster sensor (daemon)
  → cursor=event_id
  → AddDynamicPartitionsRequest + RunRequest(job=graphiti_ingest_job, partition_key, run_key)
        ↓
code server: partitioned graphiti_ingest_job
  → source(DataVersion) → summary → episodes → graph → ingest → status(+Freshness)
        ↓
run/event/materialization history + durable IOManager + Chapter.graph_status 投影
        ↓
Pipeline API / Viewer
```

### 关键设计要点（压缩）

**Partition**

- `DynamicPartitionsDefinition(name="graphiti_chapters")`
- key：`novel/{novel_id}/chapter/{chapter_number}` + 统一 encode/decode；非法 key 拒绝
- tags 保留：`novwr/workflow=graphiti_ingest`、`novwr/novel_id`、`novwr/chapter_number`
- source 从 `context.partition_key` 解析；迁移期 `run_pipeline(chapter_number=)` 可作 encode 兼容 wrapper
- 删除章节：默认不删 partition key；metadata 标 `deleted=true`；retention 另案

**Sensor**

- 新文件 `dagster_pipeline/graphiti_sensors.py`
- 正式变更源为 app DB durable outbox；章节变更与事件写入必须同一事务提交
- outbox 最小字段：`event_id`、`novel_id`、`chapter_number`、`operation`、`source_trigger_version`、`retry_generation`、`created_at`
- `operation` 至少支持 `create|update|delete|retry|invalidate`
- cursor：`{last_event_id, schema_version}`；按单调递增 `event_id` 消费，不使用时间戳高水位
- `run_key`：`graphiti:{partition_key}:{source_trigger_version}:retry:{retry_generation}`；普通重复事件保持 generation 不变，手动重试递增 generation
- 单 tick 批量上限配置化；shadow 模式只算请求不提交

**状态与输出**

- 状态投影：queued/running ← run status；completed ← materialization；failed ← STEP/RUN_FAILURE
- `stale`：当前 canonical source version / 最新 outbox version 与最近成功 materialization DataVersion 不一致
- `missing/deleted`：章节不存在、delete outbox 或从未有成功 materialization；删除后仍保留 partition/history
- 配置：`PIPELINE_ASSET_STATE_SOURCE=legacy|dual|dagster`
- `dagster` 模式表示原生混合投影：Dagster history 负责执行态，app DB 当前 source version/outbox 负责 stale/missing；不再读取 checkpoint 状态
- IO 第一阶段：保留 `PipelineAssetOutput`，通过 Alembic 增加 `partition_key` / `data_version`，键迁到 `asset_key + partition_key + data_version`，materialization metadata 记 hash/serializer/schema

**DataVersion / Freshness**

- `source_trigger_version` 在提交 run 前按 canonical JSON 计算并写入 outbox；至少包含 novel/chapter identity、title、content、prompt version、model/extractor/parser/schema version
- source asset 用相同算法产出 `DataVersion`；sensor 侧 trigger version 与 materialization DataVersion 必须可直接比较
- prompt/model/schema 全局变化通过 `invalidate` 事件批量登记受影响章节，不依赖 `Chapter.updated_at`
- Freshness 只挂终态 `graphiti_ingest_status`，窗口配置化
- AutomationCondition 不与 sensor cutover 同一切换；稳定后再评估 `eager` / `data_version_changed`

**Feature flags / 回滚**

```text
GRAPHITI_TRIGGER_MODE=background|sensor-shadow|sensor
PIPELINE_ASSET_STATE_SOURCE=legacy|dual|dagster
GRAPHITI_NATIVE_PARTITIONS_ENABLED=true|false
```

> 上述 feature-flag 回滚属于 M5/M6 迁移期策略。M7 已删除 Graphiti
> background/legacy/checkpoint 路径；终态数据回滚必须恢复升级前备份并部署
> pre-M7 应用。

### 改动架构（现状 → 目标）

#### 控制面与数据面

| 层 | 现状（2026-07-16） | 目标 | 主要里程碑 |
| --- | --- | --- | --- |
| HTTP 写章 | `update_chapter` → `mark stale` + `enqueue_graphiti_ingest` + `_schedule_graphiti_ingest(BackgroundTasks)` | 同一事务写章节/stale/outbox；**切断** Graphiti 自动 enqueue 与 BackgroundTasks | M1、M5 |
| 队列 / 租约 | `DerivedAssetJob` + adapter `build()` 驱动 | Graphiti 自动路径退出 DerivedAssetJob；表保留给其他 kind | M5–M7 |
| 执行入口 | `run_pipeline` → `materialize(all_assets, selection=…)` + 进程内 instance | 可加载 Definitions 上的 **named** `graphiti_ingest_job`；生产由 daemon launcher 跑 partition run | M1、M5 |
| 章节作用域 | resource 上 `novel_id` / `chapter_number` | `DynamicPartitionsDefinition` + `partition_key`；tags 兼容查询 | M2 |
| 内容身份 | `graphiti_source_fingerprint` + `CheckpointPlanner.selection` | source **DataVersion**；planner 不再控 selection | M2、M6 |
| 时间 SLA | 无 | 终态 `FreshnessPolicy`（配置化） | M6 |
| 触发发现 | API 同步调度 | durable outbox `event_id` cursor + `RunRequest`（先 shadow） | M1、M3–M5 |
| 手动重试 | `POST /api/pipeline/runs` **同步** `run_pipeline` | 同事务写 retry outbox / 递增 generation，立即返回，由 sensor 提交 | M1、M3、M5 |
| 资产状态 | `PipelineAssetCheckpoint` + 部分 Dagster runs API | Dagster history 投影执行态 + 当前 source/outbox 投影 stale/missing；`legacy\|dual\|dagster` | M4、M6 |
| 可恢复输出 | `PipelineAssetOutput`，load 经 checkpoint `output_id` | durable IOManager；键 `asset_key + partition_key + data_version`；**不**用 event log 存 payload | M1（解耦）、后续可换存储介质 |
| 部署拓扑 | 单 `scngs` + `DAGSTER_HOME` 卷雏形 | `scngs-api` + `dagster-code-server` + `dagster-daemon` 共享 instance/配置 | M0 |
| 打包 | dagster 在 optional/dev；镜像无 `dagster_pipeline`；无 `uv.lock` | lockfile + 运行时依赖 + 包发现 + 镜像 COPY | M0 |

#### 组件边界（目标）

```text
┌─────────────┐  DB only   ┌──────────────────┐  RunRequest   ┌────────────────┐
│  FastAPI    │ ─────────► │  Sensor+Daemon   │ ────────────► │  Code server   │
│  novels API │            │  graphiti sensor │               │  ingest job    │
└─────────────┘            └──────────────────┘               └───────┬────────┘
       │                              │                               │
       │ chapter + outbox             │ event_id cursor               │ materialize
       ▼                              ▼                               ▼
┌─────────────┐            ┌──────────────────┐               ┌────────────────┐
│  App DB     │            │  Dagster storage │◄──────────────│  IOManager     │
│ chapters +  │            │  runs/events     │   metadata    │  outputs       │
│ outbox +    │            │  partitions      │               │  (durable)     │
│ legacy ckpt │            └────────┬─────────┘               └────────────────┘
└─────────────┘                     │
                                    ▼
                           ┌──────────────────┐
                           │ Pipeline API /   │
                           │ Viewer 投影      │
                           └──────────────────┘
```

#### 状态与输出分轨（不变量）

- **执行态**（queued/running/completed/failed）：只信 Dagster run/event/materialization history。
- **源状态**（stale/missing/deleted）：比较 app DB 当前 canonical source version/outbox 与最近成功 materialization DataVersion。
- **输出**（下游 `load_input` 的 Python/JSON payload）：只信 durable IOManager / `PipelineAssetOutput`（或其后继存储）。
- **业务章状态**（`Chapter.graph_status`）：仍由成功/失败路径投影，但不是 asset 级执行态来源。
- **禁止**：用 run history 当 IO；在 IO 仍依赖 checkpoint 行时删除 `pipeline_asset_checkpoints`。

#### 迁移期双轨

| 开关（拟新增） | 作用 |
| --- | --- |
| `GRAPHITI_TRIGGER_MODE` | `background`（现状）→ `sensor-shadow` → `sensor` |
| `GRAPHITI_NATIVE_PARTITIONS_ENABLED` | 是否走 partition 编码与 partitioned job |
| `PIPELINE_ASSET_STATE_SOURCE` | Viewer/API：`legacy` → `dual` → `dagster` |

#### 与既有计划关系

- M0-M6 兼容期保留了旧 resume/IO/API；M7 删除 checkpoint resume 控制，
  只保留 durable output。
- **不吞并** window-index / 其他 `DerivedAssetJob` kind。
- **不强制** Dagit UI；自建 Viewer 保留为产品入口。

## 风险

| 级别 | 风险 | 缓解 |
| --- | --- | --- |
| P0 | 无 lockfile / 镜像不可复现 / code location 不可加载 | M0：恢复 `uv.lock`、frozen install、`definitions validate`、daemon heartbeat；未过禁止 cutover |
| P0 | 删/停 checkpoint 导致跨 run 输出不可恢复 | 输出与状态分轨；IO 寻址解耦前移到 M1 |
| P0 | BackgroundTasks + sensor 双控制面重复写 Neo4j | 单一 `GRAPHITI_TRIGGER_MODE`；shadow 不提交；episode 幂等 |
| P0 | 时间戳 cursor 漏更新、物理删除不可见、daemon 重启丢积压 | 同事务 durable outbox；cursor 只使用单调 `event_id` |
| P1 | DataVersion 仅在 run 后产生，sensor 无法在提交前防重 | canonical `source_trigger_version` 在事务/outbox 中持久化；asset 使用同算法产出 DataVersion |
| P1 | prompt/model/schema 变化不会修改章节时间戳 | 发布 `invalidate` outbox 并批量登记受影响 partition |
| P1 | Viewer 投影与真实 materialization 不一致 | **cutover 前** dual-read + 差异阈值（M4 先于 M5） |
| P1 | 多服务 SQLite 锁竞争 | 开发 SQLite；正式 Postgres-backed Dagster storage |
| P1 | dynamic partition 无界增长 | 统一 codec；删章保留 key；另定 retention |
| P2 | 一次性大改 Viewer 协议 | 先换数据源保响应形状；前端渐进补展示 |

## 里程碑

顺序按 **2026-07-16 实测 + 评审复核** 调整（相对 07-13 原文）：

1. durable outbox 与 canonical trigger version 先于 sensor，实现无损发现与提交前防重
2. IO 解耦、输出表迁移与 named job **入口** 迁移早于删 checkpoint
3. **DataVersion 与 partition 同轨前移**，并与 trigger version 使用同一算法
4. **状态 dual-read 在 sensor 正式切换之前**，保证切换时已有可观测性
5. Freshness / AutomationCondition 后置；AutomationCondition 非硬依赖

### M0 — 依赖、打包与部署可复现

- **目的**：可加载 code location；业务触发不变
- **工作**：恢复并提交 `uv.lock`；固定 dagster/protobuf/grpc；Dagster + `dagster_pipeline*` 进生产安装与镜像；`dagster.yaml` / `workspace.yaml`；Compose 增加 code-server + daemon（sensor 默认停）；共享 instance storage
- **退出**：frozen install；`definitions validate` 通过；daemon heartbeat；API/daemon/code-server 同 storage
- **回滚**：去掉新服务即可；无业务路径变更

### M1 — Outbox 契约 + Named job 入口 + durable IO 解耦

- **目的**：先建立无损变化记录与稳定 trigger identity；生产走可加载 Definitions 上的 `graphiti_ingest_job`；output 寻址不再依赖 checkpoint 状态行
- **工作**：
  - 新增 `GraphitiChangeEvent` durable outbox 与 Alembic migration；章节 create/update/delete、manual retry、全局 invalidate 与事件写入同一事务
  - 定义 canonical `source_trigger_version` 算法和 `retry_generation`；同内容重复事件产生相同普通 run key
  - `build_graphiti_definitions` 绑定生产 resources + IOManager；`run_pipeline` 从裸 `materialize` 迁到 resolve named job
  - 扩展 `PipelineAssetOutput`：增加 `partition_key` / `data_version` 和新唯一约束；新旧键双读，兼容期继续写 legacy fingerprint/checkpoint
  - retention 改为不依赖 checkpoint `output_id`；必要时 backfill 现有 output 的 partition/data version
- **退出**：章节事务回滚时 outbox 也回滚；run 记录 `job_name=graphiti_ingest_job`；跨 run `load_input` 无 checkpoint 行仍成功；新旧 output 双读测试通过
- **回滚**：关闭 outbox 消费；入口 flag 回到 materialize；保留新增列、legacy 双写和旧读取

### M2 — Partition + DataVersion 基础

- **目的**：单章 partition 身份与内容身份就绪，且 sensor trigger version 与 asset DataVersion 同源
- **工作**：`graphiti_partitions.py` codec + `DynamicPartitionsDefinition`；6 asset 统一 partitions；source 从 `partition_key` 读单章并用 canonical 算法写 `DataVersion`；chapters backfill；提供 prompt/model/schema invalidate backfill
- **退出**：单章只读目标章；跨小说同号不冲突；sensor 预计算版本与 source DataVersion 一致；正文或配置变化则 version 变；同内容版本不变；重跑 Neo4j 幂等
- **回滚**：`GRAPHITI_NATIVE_PARTITIONS_ENABLED=false`；兼容 wrapper 仍可用 chapter_number

### M3 — Sensor shadow + 重试协议

- **目的**：验证 outbox 消费、发现和防重逻辑，不改变执行控制面
- **工作**：`graphiti_sensors.py` 按 `event_id` cursor 消费；批量、partition add、run key、retry generation；shadow **不提交**；与 DerivedAssetJob 判定结果比较
- **退出**：新增/更新/删除/重复保存/同事务多次更新/失败重试/invalidate 均可判定；daemon 重启不漏事件；相同普通 run key 不重复提交；shadow 无 Graphiti 写
- **回滚**：保持 `GRAPHITI_TRIGGER_MODE=background`；outbox 继续积累但不消费

### M4 — Run history 状态投影与 dual-read（先于 cutover）

- **目的**：切换执行入口前 Viewer 已能用原生混合投影资产状态
- **工作**：asset-state repository；Dagster history 投影执行态；当前 source/outbox 与最近 DataVersion 比较 stale/missing/deleted；`/checkpoints` dual；`/runs` 降低对 DerivedAssetJob 的硬依赖；前端渐进展示 partition/version
- **退出**：queued/running/completed/failed/stale/missing/deleted 可展示；状态差异都有结构化原因；跨进程 durable output 恢复通过
- **回滚**：`PIPELINE_ASSET_STATE_SOURCE=legacy`

### M5 — Sensor 执行切换

- **目的**：daemon/sensor 成为自动执行唯一入口
- **工作**：开启 outbox RunRequest 提交；去掉 Graphiti BackgroundTasks **与** 自动 enqueue；`POST /runs` 同事务写 retry event 并立即返回；Graphiti DerivedAssetJob 只读/兼容
- **退出**：sensor P95 提交延迟不超过 60 秒、P99 不超过 120 秒；HTTP 不等待 LLM/Neo4j；daemon 重启不丢积压；同 trigger 不重复 run
- **回滚**：停 sensor → `GRAPHITI_TRIGGER_MODE=background`；未消费 outbox 保留供再次切换

### M6 — Freshness、观察期与状态源切 dagster

- **目的**：时间 SLA + 稳定观察后关掉 legacy checkpoint 状态读
- **工作**：终态 `FreshnessPolicy`（配置化）；可选评估 AutomationCondition（默认非硬依赖）；停止 `CheckpointPlanner` 对 selection 的生产控制；达到量化门禁后切 `PIPELINE_ASSET_STATE_SOURCE=dagster`
- **退出**：
  - 连续观察至少 7 天并覆盖至少 1,000 个 outbox 事件；低流量环境以回放/压测补足
  - queued/running/completed/failed 一致率 100%；全部状态总体一致率至少 99.9%；不存在未归因差异
  - 正文和配置版本不变不重算；freshness 只表示时间超限
  - daemon 重启、积压恢复、状态源回切各演练至少一次
- **回滚**：状态源回 dual/legacy；保留 checkpoint 表和旧触发入口

### M7 — 删除 legacy Graphiti checkpoint 编排

- **目的**：去掉 Graphiti 专用 checkpoint 与 DerivedAssetJob 调度依赖
- **工作**：删生产路径上的 planner/checkpoint 读写/Graphiti enqueue 调度；备份后 Alembic 删表；保留已解耦 durable output
- **退出**：Graphiti checkpoint 生产读写连续 7 天为零；ingest 不建 DerivedAssetJob；sensor 为唯一自动入口；删表恢复演练通过；归档本计划
- **回滚**：migration downgrade 仅重建 schema；数据恢复必须使用升级前备份并
  回退到 pre-M7 应用

### 文件影响矩阵

| 区域 | 预计文件 | 变更性质 | 主要里程碑 |
| --- | --- | --- | --- |
| 依赖 / 打包 | `pyproject.toml`（runtime deps、`packages.find` 含 `dagster_pipeline*`）、`uv.lock`（恢复并提交）、`.python-version` / 安装脚本如需 | 修改 + 新增 lock | M0 |
| 容器 / Compose | `Dockerfile`、`Dockerfile.local`、`docker-compose.yml`、`docker-compose.override.yml` | 复制 `dagster_pipeline/`、装 dagster、多服务 | M0 |
| Dagster 部署配置 | 新增 `dagster.yaml`、`workspace.yaml`；可选 health 脚本 | 新增 | M0 |
| Outbox / 版本协议 | 新增 `app/core/graphiti/change_events.py`（或等价 repository）；章节写路径调用 canonical version/event API | 新增 + 修改 | M1–M3、M5 |
| Partitions | 新增 `dagster_pipeline/graphiti_partitions.py`；backfill CLI/脚本（如 `scripts/` 或 `app/cli`） | 新增 | M2 |
| Sensors | 新增 `dagster_pipeline/graphiti_sensors.py`；挂入 `definitions.py` / `all_defs.py` | 新增 | M3–M5 |
| Assets / jobs | `dagster_pipeline/graphiti_assets.py`、`graphiti_jobs.py` | partitions、DataVersion、Freshness、metadata | M1–M2、M6 |
| Definitions | `dagster_pipeline/definitions.py`、`all_defs.py` | 统一 resources + IOManager + sensors + jobs | M0–M1、M3 |
| Resources / IO | `dagster_pipeline/graphiti_resources.py`、`graphiti_summary_resources.py`、`io_managers.py`、`resources.py` | partition 感知 source；IO 寻址解耦 checkpoint | M1–M2 |
| 运行时入口 | `graphiti_sensors.py`、`definitions.py`、`all_defs.py`、Dagster daemon/launcher | outbox sensor 提交 named partitioned job | M1、M5、M7 |
| Checkpoint 逻辑 | `app/core/graphiti/checkpoints.py` | planner/fingerprint 职责收缩 → 删除生产路径 | M2、M6–M7 |
| HTTP 触发 | `app/api/novels.py` | 同事务写 outbox；去掉 `_schedule_graphiti_ingest` / Graphiti enqueue | M1、M5 |
| Pipeline API | `app/api/pipeline.py`；可选新 `app/core/graphiti/asset_state.py`（或等价 repository） | dual/dagster 投影；`POST /runs` 异步 retry | M4–M5 |
| Instance / 配置 | `app/core/dagster_runtime.py`、`app/config.py`、`.env.example` | flags、storage 文档化 | M0、M3–M6 |
| 模型 / 迁移 | `app/models.py`；`alembic/versions/*`（outbox；output partition/data-version 双键；最终删 checkpoint 表） | 修改 + 新迁移 | M1、M7 |
| 前端 Viewer | `web/src/pages/PipelinePage.tsx`；pipeline hooks/types/services/tests | partition / version / freshness 展示 | M4、M6 |
| 后端测试 | `tests/dagster_pipeline/*`、`tests/graphiti/*`、`tests/test_pipeline_api.py`、`tests/test_chapter_crud.py` | 门禁与回归 | 各 M |
| 前端测试 | `web/src/__tests__/PipelinePage.test.tsx` 等 | Viewer 契约 | M4、M6 |
| 文档 | `dagster_pipeline/README.md`、`docs/ARCHITECTURE.md`、`docs/RELIABILITY.md`、`docs/CICD.md`；完成后移 `docs/exec-plans/completed/` | 同步 | 全程 / M7 |

**所有权约定（实施时）**

- 同一时刻单写者：`io_managers.py`、输出 schema 与 `checkpoints.py` 耦合变更应同一切片（M1）。
- Outbox 写入必须与章节业务变更在同一 DB 事务；禁止先 commit 章节再补事件。
- Sensor cutover（M5）与 `novels.py` / `lifecycle.py` 同 PR 或同 flag 原子切换，避免双触发窗口。
- Alembic 删表仅 M7，且独立于应用代码删写路径的合并窗口（先停写，再观察，再删表）。

## 验证方式

### 命令

```bash
# 依赖与 definitions（M0）
./scripts/uv_run.sh python -c "import dagster; print(dagster.__version__)"
./scripts/uv_run.sh dagster definitions validate -m dagster_pipeline.definitions -d "$PWD"
export DAGSTER_HOME="$PWD/.dagster_home"
# 另开终端保持 daemon 前台运行；随后在原终端做 liveness-check
./scripts/uv_run.sh dagster-daemon run -m dagster_pipeline.definitions -d "$PWD"
./scripts/uv_run.sh dagster-daemon liveness-check

# 后端
./scripts/uv_run.sh pytest -q \
  tests/dagster_pipeline \
  tests/graphiti \
  tests/test_pipeline_api.py \
  tests/test_chapter_crud.py

# 前端
cd web && npm run lint && npm run test:run -- src/__tests__/PipelinePage.test.tsx
```

### 必补测试

- partition codec 属性测试
- outbox 与章节 create/update/delete 同事务提交、回滚；`event_id` 单调消费
- sensor 同一章节连续更新、dynamic partition add 幂等、普通 `run_key` 防重
- manual retry generation 递增后可对相同 DataVersion 创建新 run
- canonical trigger version 与 source DataVersion 一致；正文/prompt/model/schema 变与不变
- invalidate 批量登记；删除事件可见且不会运行不存在的 source
- daemon 重启积压恢复；cursor 前移只发生在事件成功处理后
- dual-read 对比；IOManager 无 checkpoint 行时的 load
- output 新旧 key 双读、backfill、retention 不依赖 checkpoint `output_id`
- 删章后 partition 历史可查

### 手工检查

1. 保存单章：章节与 outbox 同事务落库；HTTP 快返回；M5 后无 Graphiti BackgroundTask / 自动 enqueue
2. sensor tick 后正确 partition named run、tags、materializations；cursor 更新到对应 `event_id`
3. 同内容重复保存不重复写；改正文 DataVersion 变并重跑
4. 修改 prompt/model/schema 版本后，invalidate 为受影响章节生成待处理事件
5. LLM/Neo4j 失败：Viewer 定位失败 asset；同正文靠 retry generation 新 run
6. 删除章节：delete 事件可查，partition/run 历史保留，不尝试读取已删除正文
7. 重启 daemon/code-server：历史与待处理 outbox 不丢
8. 观察期内演练：停 sensor → 旧触发恢复 → Viewer 回 `legacy`

### 观测检查

- daemon heartbeat / code location 健康
- outbox backlog、最老未消费事件年龄、cursor event id
- sensor P50/P95/P99 lag、重复抑制数量、失败 run 率
- dual 差异日志包含状态、partition、expected/actual version 与归因
- checkpoint 生产读/写计数；连续 7 天为零后才允许删表

### 最终退出标准（压缩）

- [x] `uv.lock` 存在且 frozen install / definitions validate 通过
- [x] 镜像可 import `dagster_pipeline`；daemon/code-server 共享 instance
- [x] 章节变更与 outbox 同事务；sensor 只按 `event_id` cursor 消费
- [x] 自动 ingest 唯一入口为 sensor；`POST /runs` 异步写 retry event
- [x] named partitioned `graphiti_ingest_job`；trigger version 与 DataVersion 同源；终态 Freshness
- [x] 跨 run durable output 可恢复；partition/data-version key 迁移完成
- [x] sensor P95 ≤ 60 秒、P99 ≤ 120 秒；daemon 重启不漏事件（M6 用户确认）
- [x] dual 连续观察至少 7 天 / 1,000 事件；执行态一致率 100%，总体一致率 ≥ 99.9%，无未归因差异（M6 用户确认）
- [x] checkpoint 生产读写连续 7 天为零；migration 044 删表与 schema 恢复测试完成

## 进度记录

- [x] 2026-07-13：首轮方案与 API 调研（Dynamic partition / DataVersion vs Freshness / history≠payload）
- [x] 2026-07-16：重核仓库事实（无 lockfile、镜像、materialize 入口、IO↔checkpoint 双向耦合、POST 同步阻塞）
- [x] 2026-07-16：按 `templates/execution-plan.md` 重构本文；吸收里程碑重排（DataVersion 前移、dual-read 先于 cutover）
- [x] 2026-07-16：评审后改为 durable outbox + canonical trigger version + 原生混合状态投影，并补齐 output schema 迁移和量化门禁
- [x] 2026-07-16：完成本地实现与测试矩阵；保留生产观察/删表门禁，不伪造 M6/M7 结论
- [x] M0：依赖、打包与部署基线（lock、definitions、Compose 拓扑）
- [x] M1：Outbox 契约 + Named job 入口 + durable IO 解耦
- [x] M2：Partition + DataVersion 基础
- [x] M3：Sensor shadow + 重试协议
- [x] M4：状态投影 dual-read
- [x] M5：Sensor 执行切换代码与 rollback flags
- [x] 2026-07-17：用户确认 M6 观察、延迟与一致率门禁完成
- [x] M6：状态源终态为 Dagster native projection
- [x] M7：删除 checkpoint ORM/module/planner/read/write、shadow sensor、
  Graphiti DerivedAssetJob/BackgroundTask 自动入口；新增 migration 044
- [x] M7：保留 `PipelineAssetOutput`，重试改为完整 named job；补齐删表、
  downgrade schema、outbox-only CRUD/API 与 live 回归测试
- [x] 2026-07-17：M0-M7 完成，计划归档到 `completed/`

### 2026-07-16 本地验收结果

- `283 passed, 1 skipped, 7 deselected`：Dagster、Graphiti、迁移、Pipeline
  API、章节 CRUD 组合测试。
- Pipeline Viewer：`8 passed`。
- 本次变更的 3 个前端文件 ESLint 通过；全仓前端 ESLint 仍有 53 个与本次
  迁移无关的既有错误，未在本任务扩大 scope 修复。
- 相关变更范围 Ruff 检查通过。
- `dagster definitions validate -m dagster_pipeline.definitions` 通过。
- `docker compose config --quiet` 通过。
- code-server gRPC 与 daemon liveness 基线已由 Compose/本地命令验证；
  完整 Docker image build 因外部 Docker Hub layer 下载停滞未完成。
- 该条为 2026-07-16 的阶段性结论；2026-07-17 用户确认 M6 门禁完成后，
  M7 已删除 legacy 路径并执行 migration 044。仓库内完成了 SQLite
  pre-044 副本备份/升级/恢复数据演练；生产备份标识仍由发布操作记录。

## 决策记录

- 2026-07-13：动态章节 key 用 `DynamicPartitionsDefinition`，不用可动态注册的 Static。
- 2026-07-13：内容身份 → DataVersion；Freshness 只做时间 SLA。
- 2026-07-13：run/event history 替代 checkpoint 执行状态，不替代 durable 输出。
- 2026-07-13：sensor cutover 前必须 daemon/code-server 且 definitions 可加载。
- 2026-07-13：shadow → dual-read → native-only；禁止无 flag 双写与一次删表。
- 2026-07-16：模板收敛长计划；**Dagster 版本以重新生成的 lockfile 为准**，不假设 1.13.12。
- 2026-07-16：named job **已存在**；迁移的是执行入口，不是新建 job 定义。
- 2026-07-16：**IO 寻址解耦必须早于** checkpoint 表退出（M1 ≫ M7）。
- 2026-07-16：**DataVersion 前移到 M2**（与 partition 同轨），避免 sensor 仍绑旧 fingerprint。
- 2026-07-16：**Viewer dual-read（M4）先于 sensor cutover（M5）**，切换时必须已有可观测性。
- 2026-07-16：`POST /runs` 目标是异步 retry request，不是继续同步 `run_pipeline`。
- 2026-07-16：AutomationCondition 为后续优化，非首轮硬依赖。
- 2026-07-16：承接 2026-07-09 asset checkpoint resume；兼容 wrapper 保留至 M5。
- 2026-07-16：正式 sensor 变更源采用同事务 durable outbox + 单调 `event_id`，不采用 `(updated_at, chapter_id)` 时间戳 cursor。
- 2026-07-16：`source_trigger_version` 在 run 前计算并持久化，source asset 用同一算法产出 DataVersion；prompt/model/schema 变化走 invalidate 事件。
- 2026-07-16：原生状态源为混合投影：Dagster history 负责执行态，当前 source/outbox 与 DataVersion 比较负责 stale/missing/deleted。
- 2026-07-16：M1 同步迁移 `PipelineAssetOutput` 的 partition/data-version 寻址；未完成双读与 retention 解耦前禁止停 checkpoint 写。
