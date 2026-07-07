# Dagster 自定义前端查看器（无 daemon / 纯 API）— Execution Plan

> 目标：不嵌入 Dagit、不起 daemon，用 Dagster Python API（`execute_run_iterator` + 持久化 `DagsterInstance`）
> 自建 React 查看器页面，展示资产谱系 + 实时进度 + 节点自定义输出 + 运行历史。
> 触发仍走 FastAPI 后台自动触发（现有逻辑不变），查看器为只读展示 + 手动重跑。

## 0. 决策记录（已与用户确认）

| 维度 | 决策 |
|---|---|
| 集成形态 | 自建 API + 前端页面（**不**用 Dagit iframe） |
| daemon | **不起** daemon/webserver |
| 触发方式 | 后台自动触发（现有 `_schedule_graphiti_ingest` 不变） + 查看页支持手动重跑 |
| 历史持久化 | 持久化（固定 DAGSTER_HOME + SQLite，重启不丢） |
| Dagster 表构建 | **无需手写迁移**。Dagster 自管 schema，首次 `DagsterInstance.get()` 自动建表，与项目 alembic 完全隔离 |
| 页面范围 | **通用 Dagster 运行查看器**（当前承载 Graphiti，可扩展 window-index） |

## 1. 技术验证结论（已实测，非假设）

| 能力 | 验证结果 |
|---|---|
| `materialize(instance=...)` 支持持久化 instance | ✅ params: `assets, run_config, instance, resources, ...` |
| `execute_run_iterator`（流式事件生成器） | ✅ 位于 `dagster._core.execution.api`，流式产出 `DagsterEvent` |
| `DagsterInstance` 事件查询 | ✅ `get_records_for_run`、`get_event_records`、`get_latest_materialization_events` |
| 事件类型覆盖进度+输出 | ✅ `STEP_START/SUCCESS/FAILURE`、`ASSET_MATERIALIZATION`（带 metadata）、`ASSET_OBSERVATION` |
| FastAPI NDJSON 同步流式 | ✅ 现有 `novels.py:1072` `StreamingResponse(event_generator(), "application/x-ndjson")` |
| 前端 NDJSON 消费 | ✅ `api.ts:199-201` `getReader()+TextDecoder()` 现成模式 |
| **protobuf 冲突** | ✅ **不影响本方案**。冲突仅存在于 `dagster dev`/webserver 的 gRPC code-server 路径（`grpc_health` health_pb2 gencode=7.x vs runtime=6.x）。纯 API（materialize / execute_run_iterator）走进程内执行，**不碰 grpc_health**。实测：protobuf 6.33.6 + 无 webserver，`execute_run_iterator` 与完整 `lifecycle.py` import 均无冲突，materialize 引擎正常运行。**故本方案不改动 protobuf / 不装 webserver，保持项目原依赖**。 |
| **Dagster schema 自治** | ✅ 实测：指向全新 DAGSTER_HOME 调用 `DagsterInstance.get()`，自动建表（`history/runs.db`：`runs/run_tags/snapshots/daemon_heartbeats/...`；`history/runs/index.db`：`event_logs/asset_keys/asset_event_tags/...`）。各库内含**独立的 `alembic_version`**，由 Dagster 自管迁移，不进项目 alembic。`materialize(instance=inst)` 后 run+events 持久化进该 SQLite，`get_run_records()` / `get_records_for_run()` 可读回。 |

> README 中"protobuf 冲突阻断 Dagit"的记录仅对 Dagit 方案成立；本方案规避了该问题。

## 2. 架构

```
触发路径（不变）：
  novels.py 章节 CRUD → BackgroundTasks → run_graphiti_ingest_for_pending
    → DerivedAssetJobAdapter.build()
        改造：materialize(instance=PERSISTENT_INSTANCE, ...)
              ↓ run SQLite（runs + events）
        新增：DerivedAssetJob.dagster_run_id 记录关联

查看路径（新增）：
  前端 /pipeline（通用查看器）
    ├─ 资产谱系：GET /api/pipeline/assets         → Definitions.resolve_asset_graph()
    ├─ 运行列表：GET /api/pipeline/runs           → DagsterInstance.get_run_records()
    ├─ 单次进度：GET /api/pipeline/runs/{id}/events (NDJSON 流)
    │            → DagsterInstance.get_records_for_run(run_id) 实时回放
    └─ 手动重跑：POST /api/pipeline/runs  (body: {asset_kind, novel_id, chapter_number})
                 → 走与后台相同的执行入口，返回 run_id，前端订阅事件流

执行入口（后台触发与手动重跑共用）：
  run_pipeline(asset_kind, novel_id, chapter_number, instance) -> run_id
    由 _GraphitiJobAdapter.build() 调用；手动重跑 API 也调用同一函数。
```

## 3. 实施步骤

### Step 1 — 持久化 DagsterInstance

新建 `app/core/dagster_runtime.py`：
- `get_dagster_instance() -> DagsterInstance`：指向 `${DAGSTER_HOME}`（默认 `./.dagster_home`；docker 卷 `/opt/dagster_home`）。
- 模块级 lazy 单例，lifespan 时校验目录可写并写入 `dagster.yaml`（SQLite storage：runs / event_log / schedule）。
- `get_definitions() -> Definitions`：返回统一 Definitions（见 Step 2），供查看器解析。

**存储与建表约束（已实测确认）**：
- Dagster 表**自身带、首次 `DagsterInstance.get()` 自动建**，无需手写迁移、不进项目 alembic。
- Dagster 用自己库内的 `alembic_version` 自管 schema 迁移，与应用 alembic 完全隔离。
- 实际文件：`$DAGSTER_HOME/history/runs.db`（runs 主表）+ `$DAGSTER_HOME/history/runs/index.db`（事件日志）。
- **必须与应用 DB（`DATABASE_URL`，如 `scngs.db`）分离为不同文件/目录**，避免两套 schema 混库带来迁移与锁冲突风险。DAGSTER_HOME 与应用 data dir 可共卷但不可共库。

`.env` / `.env.example` 新增 `DAGSTER_HOME`。

### Step 2 — 统一 Definitions（通用查看器前提）

当前资产分散：window-index 在 `definitions.py:defs`，Graphiti 仅在 `build_graphiti_definitions`（未挂载到默认 Definitions）。
新增 `dagster_pipeline/all_defs.py`：
- 聚合所有资产链（Graphiti ingest 5 资产 + window-index 3 资产）到一个 `Definitions`，绑定真实资源（DB session source、live extractor/writer）+ 注册 asset job。
- 通用查看器从此 Definitions 解析资产谱系 + job 列表。
- 资源的真实绑定（SessionFactory / Live）通过 `setup_for_execution` lazy 读 settings/engine（与 `LiveGraphitiEpisodeWriter.setup_for_execution` 模式一致）。
- 不破坏现有 `definitions.py:defs`（window-index PoC）与 `build_graphiti_definitions`（测试用 factory）。

### Step 3 — DerivedAssetJob 加 dagster_run_id

`app/models.py` DerivedAssetJob 加 `dagster_run_id = Column(String(64), nullable=True, index=True)`。
新建 alembic 迁移 `039_add_dagster_run_id_to_derived_asset_jobs.py`（项目已有 038 作为模板）。

### Step 4 — 改造 _GraphitiJobAdapter.build() 落 instance + 提取执行入口

`lifecycle.py`：
- 抽取 `run_pipeline(asset_kind, novel_id, chapter_number, instance) -> tuple[run_id, MaterializeResult]` 作为单一执行入口，后台 build() 与手动重跑（Step 5 POST）共用。
- `build()` 改为调用该入口：`materialize([...], instance=get_dagster_instance(), raise_on_error=False)`。
- run 提交后从返回值拿 `run_id`，回填 `DerivedAssetJob.dagster_run_id`。
- persist_success/failure 仍按原逻辑读 `result.output_for_node(...)`（materialize 同步返回，语义不变）。
> build() 仍是同步阻塞（跑在 BackgroundTasks 线程），对 DerivedAssetJob 框架零改动，仅多传 instance。

### Step 5 — 后端查看器 API

新建 `app/api/pipeline.py`（注册到 `main.py include_router`）：
- `GET /api/pipeline/assets`：返回资产节点 + 依赖边（谱系图数据），源自 `get_definitions().resolve_asset_graph()`。
- `GET /api/pipeline/jobs`：返回可用 job。
- `GET /api/pipeline/runs?novel_id=&asset_kind=`：分页运行列表（`DagsterInstance.get_run_records()`），左联 DerivedAssetJob 业务信息。
- `GET /api/pipeline/runs/{run_id}/events`（NDJSON StreamingResponse）：流式回放该 run 的 DagsterEvent，结构化输出：
  - 进度：step 名 + start/success/failure + 耗时
  - 节点输出：`ASSET_MATERIALIZATION.metadata`（extraction entities 数、ingest summary 等）
  - 运行中 run：轮询 `get_records_for_run` 增量推流直到结束；已完成 run：一次性回放。
- `POST /api/pipeline/runs`（手动重跑）：body `{asset_kind, novel_id, chapter_number?}`，调 `run_pipeline()`，返回 run_id（前端随后订阅 events 流）。

事件序列化：`DagsterEvent` → 精简 dict（`type, step_key, asset_key, status, metadata, timestamp`）。

### Step 6 — 前端通用查看器

`web/src/pages/PipelinePage.tsx` + `web/src/hooks/pipeline/`：
- 路由 `/pipeline`（`App.tsx` RequireAuth 保护）。
- 三视图：
  1. **资产谱系**：节点依赖图（轻量 DAG 渲染，或表格树）。
  2. **运行列表**：表格（run_id、资产、小说、状态、时间、耗时）。
  3. **运行详情**：进度条 + 逐节点卡片（实时 NDJSON 订阅 `/events`），展示节点自定义输出。
- 复用 `api.ts` NDJSON 消费模式（`getReader()+TextDecoder()`）+ `@tanstack/react-query`。
- 导航入口：navbar/settings 加"流水线"链接。

### Step 7 — docker 卷 + 文档

- `docker-compose.yml`：FastAPI 服务挂载 `dagster-home:/opt/dagster_home`，env `DAGSTER_HOME=/opt/dagster_home`。
- 更新 `dagster_pipeline/README.md`：澄清 protobuf 冲突仅限 Dagit 路径；新增"自定义 API 查看器"说明。
- 按 `docs/HISTORY_GUIDE.md` 记 history。
- 更新 `docs/ARCHITECTURE.md`（dagster 查看器组件）。

## 4. 风险与回退

| 风险 | 缓解 |
|---|---|
| DagsterInstance 并发（后台 job 写 + 查看器读） | DagsterInstance SQLite 支持 WAL 读写并发；查看器只读，无锁竞争 |
| 手动重跑与后台自动触发重复 | 重跑前检查 DerivedAssetJob 状态（queued/running 则拒绝或幂等合并） |
| run_id 回填失败致关联丢失 | build() 失败兜底：dagster_run_id 留空，查看器降级显示 |
| 通用查看器对 window-index 资源的适配 | Step 2 统一 Definitions 已包含；window-index 暂无后台触发入口，查看器仅展示其资产定义 |
| InMemoryIOManager.store 类属性 bug（实测发现） | 本方案 build() 用真实资源 + 持久化 instance，不走 InMemoryIOManager；该 PoC bug 不影响生产路径，仅在 PoC 测试中显现 |

## 5. 验收标准

1. 触发章节 ingest 后，`DerivedAssetJob.dagster_run_id` 被回填，DAGSTER_HOME SQLite 出现该 run。
2. `GET /api/pipeline/assets` 返回 Graphiti 5 资产 + window-index 3 资产 + 依赖边。
3. `GET /api/pipeline/runs/{id}/events` 流式返回该 run 的 step 进度 + 节点 metadata。
4. 前端 `/pipeline` 能看资产谱系、运行列表、单 run 实时进度与节点输出。
5. `tests/` 全量通过（无 protobuf / 依赖回归）。
6. docker compose up 后 DAGSTER_HOME 卷持久化，重启历史仍在。
7. 手动重跑 POST 与后台自动触发共用执行入口，结果一致。

## 6. 实施顺序

Step 1 + 2（instance + 统一 Definitions）→ 验收 2 基础
Step 3 + 4（run_id + build 落 instance）→ 验收 1,7
Step 5（查看器 API）→ 验收 2,3
Step 6（前端查看器）→ 验收 4
Step 7（docker + 文档）→ 验收 5,6

每步验证后再进下一步，止损不冒进。
