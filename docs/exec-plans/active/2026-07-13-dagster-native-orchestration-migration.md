# Dagster 原生分区、Sensor、运行历史与新鲜度迁移执行计划

## 状态

- 状态：`active / planning`
- 基线分支：`develop`
- 计划日期：2026-07-13
- 本地锁定版本：Dagster `1.13.12`（`uv.lock`）
- 风险等级：高
- 实施原则：分阶段双轨迁移；在运行历史和业务状态达到可验证的一致性前，不删除现有表和回滚入口。

## 目标

将 Graphiti chapter-ingest 从当前“FastAPI 触发 + DerivedAssetJob + in-process materialize + 自建 checkpoint”模式迁移为由 Dagster control plane 主导的资产工作流：

1. 用章节级 Dagster partition 表达 `(novel_id, chapter_number)`。
2. 用常驻 Dagster sensor/daemon 发现章节变化并提交 partition run。
3. 用 Dagster run/event/asset materialization history 投影资产执行状态，替代 `PipelineAssetCheckpoint`。
4. 用 Dagster DataVersion 表达章节内容版本，用 FreshnessPolicy 表达时间新鲜度/SLA，移除应用层 `graphiti_source_fingerprint()` 和 `CheckpointPlanner`。
5. 保持 Pipeline Viewer、手动重试、失败诊断和 Neo4j 幂等语义不退化。

## 需求校准

原始需求需要按 Dagster `1.13.12` 的实际 API 做以下修正。

| 原始需求 | 校准后的目标 | 原因 |
| --- | --- | --- |
| 用 partition 替代 `chapter_number` 参数，需要动态注册 `StaticPartitionsDefinition` | 使用命名的 `DynamicPartitionsDefinition`，partition key 编码 `(novel_id, chapter_number)` | `StaticPartitionsDefinition` 构造后不可动态增加 key；`DynamicPartitionsDefinition.build_add_request()` 才支持运行时注册 |
| 用 sensor 替代 `_schedule_graphiti_ingest` + `BackgroundTasks` | sensor 负责发现变化、注册 partition、提交 `RunRequest`；FastAPI 仅提交 DB 事务 | sensor 依赖常驻 Dagster daemon 和可加载的 code location，不能继续只运行单个 Uvicorn 进程 |
| 用 Dagster run history 替代 `PipelineAssetCheckpoint` | 用 run storage + event log + asset materialization history 替代 checkpoint 状态；保留或替换持久 IOManager 存储实际输出 | run history 保存运行和事件，不保存可供下游 `load_input()` 使用的完整 asset Python 输出 |
| 用 freshness policy 替代 `graphiti_source_fingerprint` | 用 `DataVersion` 替代内容 fingerprint；用 `FreshnessPolicy.time_window()` 或 `.cron()` 表达 SLA；必要时用 `AutomationCondition.data_version_changed()` 驱动重算 | FreshnessPolicy 是时间新鲜度，不等价于内容哈希；旧示例 `FreshnessPolicy(maximum_lag_minutes=60)` 不适用于当前 1.13.12 API |

## 范围

### 包含

- Graphiti ingest 的 6 个 asset：
  - `graphiti_source_chapters`
  - `chapter_summary_payload`
  - `graphiti_episode_requests`
  - `chapter_graph_payload`
  - `graphiti_ingest_result`
  - `graphiti_ingest_status`
- `graphiti_ingest_job` 的 partition 化和命名 job 执行。
- Dagster sensor、daemon、code location 和持久实例部署。
- Pipeline Viewer API 从 Dagster run/event history 构建状态。
- `PipelineAssetCheckpoint` 双读迁移和最终删除。
- `graphiti_source_fingerprint` / `CheckpointPlanner` 的迁移与删除。
- Graphiti 专用 `DerivedAssetJob` 调度链的逐步退出。
- 手动重试、失败定位、删除章节和重复更新等边界。

### 不包含

- 不迁移 `window_index` 的 `DerivedAssetJob`；`DerivedAssetJob` 表不能因本计划整体删除。
- 不把同步 writer-context 查询改成 partitioned sensor workflow。
- 不改变 Graphiti 实体/关系抽取 prompt、Neo4j schema 或章节摘要格式。
- 不要求本轮引入 Dagster Web UI；自建 Pipeline Viewer 可继续作为产品入口。
- 不在迁移初期删除 `PipelineAssetOutput`；实际输出存储需要独立完成 IOManager 迁移。

## 当前基线

### 代码路径

- 资产和 jobs：
  - `dagster_pipeline/graphiti_assets.py`
  - `dagster_pipeline/graphiti_jobs.py`
  - `dagster_pipeline/definitions.py`
  - `dagster_pipeline/all_defs.py`
- 当前执行和 resume：
  - `app/core/graphiti/pipeline_runtime.py`
  - `app/core/graphiti/checkpoints.py`
  - `dagster_pipeline/io_managers.py`
- 当前触发和防重：
  - `app/api/novels.py::_schedule_graphiti_ingest`
  - `app/core/graphiti/lifecycle.py`
  - `app/core/derived_assets/jobs.py`
- 当前状态存储：
  - `app/models.py::DerivedAssetJob`
  - `app/models.py::PipelineAssetCheckpoint`
  - `app/models.py::PipelineAssetOutput`
  - `alembic/versions/040_add_pipeline_asset_checkpoints.py`
- 当前运行历史和 Viewer：
  - `app/core/dagster_runtime.py`
  - `app/api/pipeline.py`
  - `web/src/pages/PipelinePage.tsx`

### 版本与 API 实证

本地 `uv.lock` 锁定 Dagster `1.13.12`，已确认存在：

- `DynamicPartitionsDefinition(name=...)`
- `DynamicPartitionsDefinition.build_add_request(partition_keys)`
- `SensorResult(dynamic_partitions_requests=..., run_requests=..., cursor=...)`
- `RunRequest(partition_key=..., run_key=...)`
- `FreshnessPolicy.time_window(...)`
- `FreshnessPolicy.cron(...)`
- `AutomationCondition.eager()`
- `AutomationCondition.data_version_changed()`
- `DataVersion`
- `DagsterInstance.fetch_materializations(...)`
- `DagsterInstance.get_run_records(...)`
- `DagsterInstance.get_records_for_run(...)`

### 当前部署阻塞

迁移前必须解决以下问题：

1. 生产 Dockerfile 使用 `--no-dev`，Dagster 当前只在 optional/dev dependency 中，不保证进入运行镜像。
2. Dockerfile 没有复制 `dagster_pipeline/` 到运行镜像。
3. 当前 Compose 只有 FastAPI/Uvicorn 服务，没有：
   - Dagster daemon
   - Dagster gRPC code server
   - `workspace.yaml`
   - `dagster.yaml`
4. 本地执行：

   ```bash
   .venv/bin/dagster definitions validate -m dagster_pipeline.definitions
   ```

   当前失败：

   ```text
   google.protobuf.runtime_version.VersionError:
   gencode 7.35.0 runtime 6.33.6
   ```

   sensor/daemon 必须加载 code location，因此此 protobuf/gRPC 问题是 Phase 0 硬门禁，不能沿用“只影响 Dagit、不影响 in-process”的旧结论。

## 目标架构

```text
PUT /api/novels/{id}/chapters/{chapter}
        │
        ├─ 更新 Chapter.content / updated_at / graph_status=stale
        └─ DB commit
                │
                ▼
Dagster sensor（daemon 常驻轮询）
        │
        ├─ 发现章节 source version / retry request 变化
        ├─ AddDynamicPartitionsRequest(partition_key)
        └─ RunRequest(
               job=graphiti_ingest_job,
               partition_key=partition_key,
               run_key=source-or-retry-version
           )
                │
                ▼
Dagster code server
        │
        └─ graphiti_ingest_job（命名 partitioned asset job）
                │
                ├─ graphiti_source_chapters
                │      └─ DataVersion(chapter content hash)
                ├─ chapter_summary_payload
                ├─ graphiti_episode_requests
                ├─ chapter_graph_payload
                ├─ graphiti_ingest_result
                └─ graphiti_ingest_status
                        │
                        ├─ Dagster materialization/event/run history
                        ├─ durable IOManager outputs
                        └─ Chapter.graph_status 业务状态投影
                                │
                                ▼
Pipeline API / Pipeline Viewer
```

## 详细设计

### 1. Partition 模型

#### 1.1 定义

新增单一命名动态分区：

```python
graphiti_chapter_partitions = DynamicPartitionsDefinition(
    name="graphiti_chapters",
)
```

全部 ingest assets 使用同一个 `partitions_def`，job 的分区定义从所选 assets 推断。

#### 1.2 Partition key

建议使用稳定、可解析的复合 key：

```text
novel/{novel_id}/chapter/{chapter_number}
```

要求：

- 新增统一 codec：
  - `encode_graphiti_chapter_partition(novel_id, chapter_number) -> str`
  - `decode_graphiti_chapter_partition(key) -> GraphitiChapterPartition`
- 拒绝非法、负数或越界 key。
- Dagster run tags 继续保留：
  - `novwr/workflow=graphiti_ingest`
  - `novwr/novel_id`
  - `novwr/chapter_number`
- Partition key 是 Dagster 主标识，tags 用于 Viewer、搜索和兼容旧 API。

#### 1.3 Asset 输入变化

`graphiti_source_chapters` 不再从 `SessionFactoryGraphitiChapterSource.chapter_number` 获取运行参数，而是：

1. 从 `context.partition_key` 解码 novel/chapter。
2. 通过 DB resource 查询单章。
3. 返回单章或长度为 1 的兼容集合。

当前 `run_pipeline(..., chapter_number=...)` 在最终形态移除；迁移期可保留兼容 wrapper，将 chapter number 转为 partition key。

#### 1.4 Partition 生命周期

- 章节创建或首次更新：sensor 添加 partition。
- 已存在 partition：重复 add 必须幂等。
- 章节删除：
  - 默认不立即删除 dynamic partition，以保留历史可查询性。
  - 用 source asset observation/materialization metadata 标记 `deleted=true`。
  - 后续单独制定 retention 后再调用 delete request。
- 首次部署：提供一次性 partition backfill 脚本，从现有 `chapters` 表注册所有 key。

### 2. Sensor 触发模型

#### 2.1 Sensor 职责

新增 `dagster_pipeline/graphiti_sensors.py`：

- 查询新建、更新、stale 或显式要求重试的 Chapter。
- 对缺失 partition 返回 `AddDynamicPartitionsRequest`。
- 对待执行章节返回 `RunRequest`。
- 使用 sensor cursor 保存 DB 高水位，避免每次全表扫描。
- 单次 tick 设置最大章节数，避免一次产生无界 run。

#### 2.2 Cursor

不建议仅使用秒级 `updated_at`；建议 cursor 至少包含：

```json
{
  "updated_at": "ISO-8601",
  "chapter_id": 123,
  "schema_version": 1
}
```

排序条件使用 `(updated_at, chapter_id)`，保证同一时间戳的多行不会遗漏。

#### 2.3 防重

`RunRequest.run_key` 必须稳定：

```text
graphiti:{partition_key}:{source_trigger_version}
```

`source_trigger_version` 可在迁移初期使用：

- `Chapter.updated_at + Chapter.id`
- 或新增章节级 `graph_trigger_revision`

最终 asset 内容身份由 `DataVersion` 决定；run key 仅用于 sensor 提交防重。

#### 2.4 手动重试

相同内容失败后重试不能继续使用相同 run key，否则 Dagster 会认为请求重复。必须选择一种机制：

1. 推荐：新增章节级 `graph_retry_generation`，手动重试时递增。
2. 备选：新增轻量 retry-request 表，sensor 消费并将 request id 放入 run key。
3. 不推荐：直接修改正文 `updated_at` 冒充内容变化。

`POST /api/pipeline/runs` 在最终形态不再同步 `execute_in_process()`，而是创建 retry request，由 sensor/daemon 提交命名 run。

#### 2.5 FastAPI 切换

切换后 `update_chapter()`：

- 保留：
  - `Chapter.graph_status=stale`
  - 清理用户可见 `graph_error`
  - DB commit
- 删除：
  - `_schedule_graphiti_ingest()`
  - `BackgroundTasks.add_task(run_graphiti_ingest_for_pending, ...)`
  - Graphiti 专用 `enqueue_graphiti_ingest()`
- `BackgroundTasks` 如果仍被 window-index 或其他逻辑使用，不整体删除。

### 3. Dagster 运行历史替代 `PipelineAssetCheckpoint`

#### 3.1 状态来源

Pipeline API 的资产状态改为从 DagsterInstance 查询：

- run：
  - `get_run_records(filters=RunsFilter(tags=...))`
- run 内事件：
  - `get_records_for_run(run_id)`
- 按 asset/partition 查询材料化：
  - `fetch_materializations(AssetRecordsFilter(...))`
- 观察事件：
  - `fetch_observations(...)`

状态投影建议：

| UI/业务状态 | Dagster 数据来源 |
| --- | --- |
| queued / starting / running | partition tag 对应的最新 run status |
| completed | asset + partition 最新 materialization |
| failed | 最新相关 run 的 `STEP_FAILURE` / `RUN_FAILURE` |
| stale | source DataVersion 与最近下游 materialization 使用的 upstream version 不一致，或 automation 状态 |
| missing | 该 asset/partition 无 materialization |
| skipped | 本次 run 没有对应 materialization，且 run selection/事件显示未执行 |

#### 3.2 Viewer 兼容

保持当前 API 响应结构，先更换数据源：

- `/api/pipeline/runs`
- `/api/pipeline/runs/{run_id}/events`
- `/api/pipeline/checkpoints`

`/checkpoints` 可在兼容期继续保留路由名，但内部改为 Dagster asset-state projection；前端无需一次性改协议。

#### 3.3 `PipelineAssetOutput` 不由 run history 替代

Dagster run/event history 不存储可恢复的完整 Python 输出。为了让跨进程、跨 run 的下游 asset 能加载输入，必须保留 durable IOManager。

迁移策略：

1. 第一阶段保留 `PipelineAssetOutput`，改造 `GraphitiDBIOManager`：
   - 不再写 `PipelineAssetCheckpoint`
   - 使用 `asset_key + partition_key + data_version` 查找输出
   - 将 payload hash、serializer、schema version 写入 Dagster materialization metadata
2. 后续可评估迁移到：
   - 持久 FilesystemIOManager + shared volume
   - S3/R2/object storage IOManager
   - 独立 DB-backed IOManager 表

不得在删除 `PipelineAssetCheckpoint` 的同时误删所有可恢复输出。

#### 3.4 双读与删除

迁移期增加配置：

```text
PIPELINE_ASSET_STATE_SOURCE=legacy|dual|dagster
```

- `legacy`：只读 `PipelineAssetCheckpoint`
- `dual`：同时读 legacy 和 Dagster，记录差异，以 Dagster run 不影响线上展示
- `dagster`：只读 Dagster

删除表的前提：

- 连续观察期无 P0/P1 差异。
- 所有活跃章节至少有一次 native partition materialization。
- 手动重试、失败恢复、Viewer 状态全部通过。
- 已完成可恢复的数据库备份。

### 4. DataVersion 与 FreshnessPolicy

#### 4.1 DataVersion 替代内容 fingerprint

`graphiti_source_chapters` 计算 source data version，内容至少包含：

- schema/version 常量
- novel id
- chapter id
- chapter number
- title
- content
- summary/extraction 所依赖的 model 或 prompt schema version

使用：

```python
MaterializeResult(
    data_version=DataVersion(source_hash),
    metadata={...},
)
```

或等价 `Output(..., data_version=...)`。

现有 `graphiti_source_fingerprint()` 可先复用为纯 hash helper，但其状态查询职责必须移除；最终重命名并移动到 Dagster asset/version 模块。

#### 4.2 AutomationCondition

如仍由 sensor 直接提交完整 ingest job，AutomationCondition 不是首轮硬依赖。

推荐分两步：

1. sensor 直接提交 partitioned `graphiti_ingest_job`，先完成控制面迁移。
2. 稳定后评估：
   - source asset 只做 observation/data version 上报
   - 下游使用 `AutomationCondition.eager()`，并收敛到 `data_version_changed()` 语义

避免在同一切换中同时引入 sensor、dynamic partitions、declarative automation 三套新行为。

#### 4.3 FreshnessPolicy

Dagster `1.13.12` 使用：

```python
FreshnessPolicy.time_window(
    fail_window=timedelta(minutes=60),
)
```

或：

```python
FreshnessPolicy.cron(
    deadline_cron="0 * * * *",
    lower_bound_delta=timedelta(hours=1),
    timezone="Asia/Shanghai",
)
```

建议只给终态 `graphiti_ingest_status` 配置 freshness policy：

- 避免 6 个内部 asset 同时产生重复告警。
- freshness 代表“章节更新后，终态应在多长时间内完成”。
- 具体窗口必须配置化，不在代码中写死 60 分钟。

FreshnessPolicy 不能单独判断正文内容是否变化；DataVersion 是删除 fingerprint planner 的必要组成。

### 5. Definitions 与执行入口

目标 Definitions 包含：

- 6 个 partitioned ingest assets
- `graphiti_ingest_job`
- `graphiti_prepare_job`（如果仍有业务价值）
- Graphiti chapter sensor
- runtime resources
- durable IOManager

迁移中间态：

- `pipeline_runtime.run_pipeline()` 先改为从 Definitions 解析命名 job。
- 使用 `job.execute_in_process(partition_key=...)` 做本地测试和兼容执行。
- sensor cutover 后，生产执行由 daemon/run launcher 负责，不再从 FastAPI 同步调用 `execute_in_process()`。

## 部署拓扑

### 开发环境

最低需要：

1. FastAPI
2. Dagster gRPC code server
3. Dagster daemon
4. 共享 DAGSTER_HOME 或统一外部 storage

Dagster Web UI 可选。

### 生产/自托管

建议新增 Compose 服务：

```text
scngs-api
dagster-code-server
dagster-daemon
```

三者必须共享：

- 应用数据库配置
- Graphiti/Neo4j/LLM 配置
- Dagster instance 配置
- 可读取的代码和 IOManager output storage

Storage 建议：

- 开发/单进程 smoke：共享卷 SQLite。
- 多进程、daemon、生产：优先使用 Postgres-backed Dagster run/event/schedule storage，避免 SQLite 并发和文件锁风险。

### 依赖与打包

必须：

- 将 Dagster 提升为真实运行时依赖，或确保 Docker 安装 `graphiti` extra。
- `tool.setuptools.packages.find` 包含 `dagster_pipeline*`。
- Dockerfile 复制 `dagster_pipeline/`、workspace 和 Dagster 配置。
- 增加 daemon/code-server health check。

## 实施阶段

### Phase 0：兼容与部署硬门禁

任务：

- 决定 Dagster/protobuf/grpc 兼容组合。
- 修复 `dagster definitions validate` 的 protobuf gencode/runtime mismatch。
- 将 Dagster 和 `dagster_pipeline` 纳入运行镜像。
- 新增 `dagster.yaml`、`workspace.yaml`。
- 启动 gRPC code server 和 daemon，但 sensor 默认停止。
- 验证 daemon heartbeat。

验收：

- Definitions/code location 可加载。
- daemon 可连接 code server。
- FastAPI、daemon、code server 共享同一个 instance storage。
- 当前 ingest 业务行为尚未切换。

### Phase 1：命名 job 与 runtime-safe Definitions

任务：

- `build_graphiti_definitions()` 支持运行时资源和 durable IOManager。
- DB-backed chapter source 使用 hardcoded resource，避免 `_session_factory` PrivateAttr 丢失。
- `pipeline_runtime` 改用 `Definitions.resolve_job_def()`。
- 兼容路径使用 `job.execute_in_process(partition_key=...)`。

验收：

- 全链路 named run 的 `job_name=graphiti_ingest_job`。
- 资源生命周期、run id、tags、Viewer 无回归。

### Phase 2：Dynamic partition 基础

任务：

- 新增 partition codec 和 `DynamicPartitionsDefinition`。
- 6 个 ingest asset 统一使用该 partitions definition。
- chapter source 从 `context.partition_key` 解析业务上下文。
- 增加现有章节 partition backfill 命令。

验收：

- 单章 partition run 只读取目标章节。
- 多小说相同 chapter number 不冲突。
- 同一 partition 重跑保持 Neo4j 幂等。

### Phase 3：Sensor shadow mode

任务：

- 新增 DB polling sensor。
- sensor 生成 dynamic partition request 和 run request，但 shadow 模式不真正提交。
- 将 sensor 计算结果与现有 `_schedule_graphiti_ingest` / `DerivedAssetJob` 结果对比。
- 补 cursor、批量上限和删除章节处理。

验收：

- 对新增、更新、重复保存、同秒多更新、失败章节的判定和旧路径一致。
- shadow mode 不产生重复 Graphiti run。

### Phase 4：Sensor 执行切换

任务：

- 开启 sensor run submission。
- FastAPI 停止 Graphiti BackgroundTasks 调度。
- 手动重试改为 retry request。
- Graphiti 专用 DerivedAssetJob 进入只读/兼容状态。

验收：

- 章节保存后在配置的 sensor 延迟内出现 partition run。
- API 请求不等待 LLM/Neo4j。
- daemon 重启后未处理章节不会丢失。
- 同一 trigger version 不产生重复 run。

### Phase 5：DataVersion 与 Freshness

任务：

- source asset 写入 DataVersion。
- 下游 materialization metadata 记录使用的 source version。
- 添加终态 freshness policy。
- 评估或引入基于 data-version-changed 的 AutomationCondition。
- 停止 `CheckpointPlanner` 对 selection 的控制。

验收：

- 正文不变时不会因普通 sensor tick 重算。
- 正文变化时下游被判定 stale 并重新材料化。
- freshness 状态反映“终态超时”，而非内容 hash。

### Phase 6：Run history 状态投影

任务：

- 新建 Dagster asset-state repository。
- Pipeline API 使用 run/event/materialization history 生成 checkpoint-compatible 响应。
- 开启 `dual` 模式并记录差异。
- 前端补 partition、data version、freshness 展示。

验收：

- Viewer 能展示 queued/running/completed/failed/stale/missing。
- 失败资产与 run event 一致。
- legacy 与 Dagster 状态在观察期达到验收阈值。

### Phase 7：删除 legacy Graphiti checkpoint 编排

任务：

- 将状态源切换为 `dagster`。
- 删除 Graphiti 对 `DerivedAssetJob` 的调度依赖。
- 删除：
  - `_schedule_graphiti_ingest`
  - `CheckpointPlanner`
  - `completed_graphiti_assets`
  - checkpoint selection 逻辑
  - `PipelineAssetCheckpoint` 写路径
- 保留/迁移 durable output IOManager。
- 经备份和观察期后用 Alembic 删除 `pipeline_asset_checkpoints`。

验收：

- 代码中没有 Graphiti `PipelineAssetCheckpoint` 读写。
- Graphiti ingest 不创建 `DerivedAssetJob`。
- daemon/sensor 是唯一自动执行入口。
- 回滚窗口结束后归档本计划。

## 文件影响矩阵

| 区域 | 预计文件 |
| --- | --- |
| Dependencies / packaging | `pyproject.toml`, `uv.lock`, `Dockerfile`, `docker-compose.yml` |
| Dagster deployment | `dagster.yaml`, `workspace.yaml`, Compose service definitions |
| Partitions | 新增 `dagster_pipeline/graphiti_partitions.py` |
| Sensors | 新增 `dagster_pipeline/graphiti_sensors.py` |
| Assets/jobs/defs | `graphiti_assets.py`, `graphiti_jobs.py`, `definitions.py`, `all_defs.py` |
| Resources/IO | `graphiti_resources.py`, `io_managers.py`, `resources.py` |
| Runtime transition | `app/core/graphiti/pipeline_runtime.py`, `lifecycle.py` |
| HTTP trigger | `app/api/novels.py`, `app/api/pipeline.py` |
| Models/migration | `app/models.py`, `alembic/versions/*` |
| Viewer | `web/src/pages/PipelinePage.tsx`, pipeline hooks/types/services |
| Tests | `tests/dagster_pipeline/*`, `tests/graphiti/*`, `tests/test_pipeline_api.py`, frontend pipeline tests |
| Docs | `dagster_pipeline/README.md`, `docs/ARCHITECTURE.md`, `docs/RELIABILITY.md`, `docs/CICD.md` |

## 风险

### P0：daemon/code location 当前不可加载

- 原因：protobuf gencode/runtime mismatch。
- 缓解：
  - Phase 0 单独解决依赖组合。
  - 未通过 Definitions validation 和 daemon heartbeat 前禁止 sensor cutover。

### P0：Run history 不能恢复 asset 输出

- 原因：事件日志不是 IO payload storage。
- 缓解：
  - 保留 durable IOManager。
  - `PipelineAssetOutput` 单独迁移，不能和 checkpoint 表一起直接删除。

### P1：Sensor 延迟和失败重试语义变化

- 缓解：
  - sensor interval 配置化。
  - cursor + run_key 防重。
  - 显式 retry generation。
  - daemon 重启和积压 smoke。

### P1：Dynamic partition 数量无界增长

- 缓解：
  - composite key 有统一 codec。
  - 删除章节默认保留历史 key。
  - 定义归档/retention，而非请求内直接删除。

### P1：双控制面产生重复 Neo4j 写入

- 缓解：
  - shadow sensor 不提交 run。
  - cutover 使用单一 feature flag。
  - Graphiti 保持“同 group + episode name 先删后写”幂等契约。

### P1：SQLite 在多服务拓扑下锁竞争

- 缓解：
  - SQLite 仅作开发 smoke。
  - 正式多进程部署使用 Postgres-backed Dagster storage。

## 回滚策略

迁移期间保留以下开关：

```text
GRAPHITI_TRIGGER_MODE=background|sensor-shadow|sensor
PIPELINE_ASSET_STATE_SOURCE=legacy|dual|dagster
GRAPHITI_NATIVE_PARTITIONS_ENABLED=true|false
```

回滚路径：

1. 停止 sensor。
2. 将 `GRAPHITI_TRIGGER_MODE` 切回 `background`。
3. 将 Viewer 状态源切回 `legacy`。
4. 保留原 checkpoint 表和 Graphiti DerivedAssetJob adapter，直到最终观察期结束。
5. 如果已写入 native materialization history，不删除历史；旧路径可忽略这些记录。

## 验证方式

### 定义和部署

```bash
./scripts/uv_run.sh python -c "import dagster; print(dagster.__version__)"
.venv/bin/dagster definitions validate -m dagster_pipeline.definitions
.venv/bin/dagster-daemon liveness-check
```

### 后端测试

```bash
./scripts/uv_run.sh pytest -q \
  tests/dagster_pipeline \
  tests/graphiti \
  tests/test_pipeline_api.py \
  tests/test_chapter_crud.py
```

### 前端测试

```bash
cd web
npm run lint
npm run test:run -- src/__tests__/PipelinePage.test.tsx
```

### 必补测试

- partition codec 属性测试。
- sensor cursor 同秒多更新测试。
- dynamic partition add 幂等测试。
- sensor `RunRequest.run_key` 防重测试。
- manual retry generation 测试。
- DataVersion 变/不变测试。
- terminal asset freshness 测试。
- daemon restart 后积压恢复测试。
- run history 与 legacy checkpoint 双读对比测试。
- status-only / downstream-only materialization 的 IOManager 恢复测试。
- 删除章节 partition 历史可查询测试。

### 手工验收

1. 保存单章，确认 HTTP 快速返回且不创建 Graphiti BackgroundTask。
2. 等待 sensor tick，确认创建对应 partition run。
3. 确认 run tags、partition key、asset materializations 正确。
4. 相同内容重复保存，不产生重复业务写入。
5. 修改正文，确认 DataVersion 变化并重新材料化。
6. 模拟 LLM/Neo4j 失败，确认 Viewer 能定位失败 asset。
7. 手动重试相同正文，确认能创建新 run。
8. 重启 daemon/code server，确认历史和待处理章节不丢失。

## 完成标准

- Graphiti 自动 ingest 不再依赖 FastAPI BackgroundTasks。
- 所有 Graphiti ingest run 都是带 partition key 的命名 `graphiti_ingest_job`。
- `PipelineAssetCheckpoint` 不再有生产读写。
- 章节内容身份由 Dagster DataVersion 表达。
- FreshnessPolicy 只承担时间健康/SLA。
- Pipeline Viewer 状态完全由 Dagster run/event/materialization history 投影。
- durable IOManager 能在跨 run、跨进程场景加载上游输出。
- daemon/code server 部署、健康检查和故障恢复有文档及 smoke。

## 进度记录

- [x] 核对本地 Dagster 版本和关键 API。
- [x] 识别 Static/Dynamic partition 和 freshness/fingerprint 语义差异。
- [x] 盘点当前触发、checkpoint、IOManager、Viewer 和部署边界。
- [x] 确认当前 code location validation 被 protobuf 版本冲突阻塞。
- [ ] Phase 0：兼容与部署硬门禁。
- [ ] Phase 1：命名 job 与 runtime-safe Definitions。
- [ ] Phase 2：Dynamic partition 基础。
- [ ] Phase 3：Sensor shadow mode。
- [ ] Phase 4：Sensor 执行切换。
- [ ] Phase 5：DataVersion 与 Freshness。
- [ ] Phase 6：Run history 状态投影。
- [ ] Phase 7：删除 legacy Graphiti checkpoint 编排。

## 决策记录

- 2026-07-13：动态章节 key 使用 `DynamicPartitionsDefinition`，不使用动态注册 `StaticPartitionsDefinition`。
- 2026-07-13：`graphiti_source_fingerprint` 的内容版本职责迁移到 DataVersion；FreshnessPolicy 只负责时间新鲜度。
- 2026-07-13：Dagster run/event history 替代 `PipelineAssetCheckpoint`，但不替代 durable IOManager 的实际输出存储。
- 2026-07-13：sensor cutover 前必须引入 daemon/code server，并解决当前 protobuf gencode/runtime mismatch。
- 2026-07-13：采用 shadow → dual-read → native-only 的渐进迁移，禁止一次性删除旧表和旧触发入口。

## 官方参考

- Dagster partitions：
  - https://docs.dagster.io/guides/build/partitions-and-backfills/data-retention
- Declarative automation 与 sensor 迁移：
  - https://docs.dagster.io/guides/automate/declarative-automation/migrating-from-sensors
- Asset sensors：
  - https://docs.dagster.io/guides/automate/asset-sensors
- Asset data versioning：
  - https://docs.dagster.io/guides/build/assets/asset-versioning-and-caching
- Dagster instance storage：
  - https://docs.dagster.io/deployment/dagster-instance
- Freshness：
  - https://docs.dagster.io/guides/labs/freshness
