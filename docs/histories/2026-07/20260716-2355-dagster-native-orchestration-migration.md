# Dagster 原生编排迁移

## 用户诉求

按照 active execution plan 实施 Graphiti Dagster native orchestration
迁移，维护任务清单，补齐完善测试；验收后不提交 Git。

## 主要改动

- 固定 Dagster、gRPC、protobuf 运行依赖并恢复 `uv.lock`，将
  `dagster_pipeline` 纳入生产包和镜像。
- 新增 code-server / daemon Compose 拓扑、`dagster.yaml` 与
  `workspace.yaml`，共享持久 Dagster instance storage。
- 新增事务型 `GraphitiChangeEvent` outbox、canonical
  `source_trigger_version`、retry generation、invalidate 和 delete
  tombstone 协议。
- 6 个 Graphiti ingest assets 统一改为命名 dynamic chapter partitions；
  source asset 使用同源 `DataVersion`，终态 asset 配置时间窗口
  `FreshnessPolicy`。
- 新增 shadow/active sensors，以单调 `event_id` cursor 消费 outbox，
  注册 partition 并用稳定 run key 提交命名 `graphiti_ingest_job`。
- `PipelineAssetOutput` 增加 partition/data-version 地址与双读迁移；
  native sensor IOManager 跨 run 保存 payload 且不再写 legacy checkpoint。
- Pipeline Viewer/API 增加 Dagster 混合状态投影、dual-read 差异、
  partition/version/freshness/deleted 展示。
- `sensor` 模式切断 Graphiti 自动 `BackgroundTasks` 与
  `DerivedAssetJob` enqueue；手动重试改为写 retry outbox 并立即返回。
- 补充迁移、outbox、partition、sensor、IOManager、状态投影、章节 CRUD、
  Pipeline API 与前端 Viewer 测试。

## 设计动机

- 变化发现必须 durable 且与章节事务一致，避免进程重启或时间戳 cursor
  导致漏事件。
- Dagster history 只负责执行状态；可恢复 Python payload 仍需要独立 durable
  IOManager。
- 内容身份与时间新鲜度分离：DataVersion 表达内容，FreshnessPolicy 表达 SLA。
- trigger 和 Viewer 状态源使用独立 feature flags，保证 shadow、dual-read
  与快速回滚。

## 关键文件

- `app/core/graphiti/change_events.py`
- `app/core/graphiti/asset_state.py`
- `dagster_pipeline/graphiti_partitions.py`
- `dagster_pipeline/graphiti_sensors.py`
- `dagster_pipeline/io_managers.py`
- `app/api/novels.py`
- `app/api/pipeline.py`
- `docker-compose.yml`
- `alembic/versions/043_add_graphiti_change_events_and_output_versions.py`

## 验证

- 后端/Dagster/Graphiti/API 组合测试通过。
- Pipeline Viewer 目标前端测试通过。
- 相关变更文件 Ruff 检查、Dagster definitions validate、
  `docker compose config --quiet` 通过。
- 完整镜像构建受外部 Docker Hub layer 下载停滞影响，未在本轮完成。

## 尚未执行的生产门禁

M6/M7 的连续 7 天、至少 1,000 事件 dual-read 观察、延迟分位数、
checkpoint 零读写、备份恢复和实际删表属于生产观察门禁，本地实现不能替代。
因此保留默认 rollback-safe flags 与 legacy checkpoint 表。

## 2026-07-17 文档与提交前复核

- 补充 migration、shadow、active cutover、状态源切换与 rollback 的可执行
  runbook。
- 明确两个 sensor 默认停止、环境变量变更需要重建三类服务，以及 shadow /
  active cursor 独立带来的 backlog replay/seed 决策。
- 将 `GRAPHITI_SENSOR_MIN_INTERVAL_SECONDS` 接入 sensor definition，并让
  `GRAPHITI_NATIVE_PARTITIONS_ENABLED` 成为 shadow/active tick 的显式门禁，
  避免文档化配置与运行行为漂移。
- 重新执行目标测试、definitions、Ruff、Compose 与 wheel 打包检查后提交。
- 最终目标后端套件为 `283 passed, 1 skipped, 7 deselected`，Pipeline
  Viewer 为 `8 passed`，变更相关前端 ESLint 通过。全仓前端 ESLint 的
  53 个既有错误未纳入本次迁移范围。

## 2026-07-17 Live 交叉审查优化

- 新增 `test_native_orchestration_live.py`，用临时文件 SQLite、真实 outbox
  session source、Dagster instance、named partitioned job 与 durable output
  覆盖本地稳定的 live 编排链路；LLM/Neo4j 继续使用内存 fake。
- 复核发现兼容 `run_pipeline` 已将 legacy fingerprint 与 canonical
  DataVersion 分列保存，原“成功后误报 stale”的 P1 不成立；测试改为精确
  断言 output/materialization/projected version 相等且状态为 `completed`。
- 增加 shadow/active sensor cursor 在持久 Dagster instance 中独立保存、
  重开 instance 后恢复及单边推进不互相覆盖的验证。
- native 状态投影只采用 workflow、asset kind、chapter 与当前 source version
  匹配的 run，并在旧 run 晚完成时优先选择当前 canonical version output。
- 仍未模拟 daemon/run coordinator/launcher 的真实提交；该项继续作为 Compose
  集成门禁，而不是由手工衔接 `SensorResult` 与 `run_pipeline` 冒充覆盖。
- 优化后 live 文件为 `8 passed`，live + asset-state 为 `15 passed`；完整
  Dagster/Graphiti/API 目标组合套件为 `293 passed, 1 skipped, 7 deselected`。
