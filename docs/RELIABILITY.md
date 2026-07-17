# 稳定性与可运维性

## 启动底线

应用启动由 `app.main.lifespan()` 负责，当前关键步骤是：

1. 重新加载 `.env` / 环境变量
2. 执行启动安全校验
3. 初始化数据库
4. seed prompt templates 并预热缓存
5. 配置日志输出

其中两条启动硬门槛已经落到代码里：

- 生产环境禁止 `DEPLOY_MODE=selfhost`
- 生产环境和 hosted 模式都禁止使用默认 JWT secret

## 健康检查

- 端点：`GET /api/health`
- 检查项：
  - 数据库 `SELECT 1`
  - 运行时 uptime
- 输出：
  - `status=healthy|degraded`
  - `db_connected`
  - `uptime_seconds`

CLI、自托管 smoke 和后续部署检查都应以该端点为第一信号。

Dagster 原生编排还要求：

- code-server gRPC 可加载 `dagster_pipeline.definitions`
- daemon liveness/heartbeat 正常
- API、code-server、daemon 使用同一持久 Dagster instance storage
- outbox backlog 与最老未消费事件年龄持续可见

## 日志与请求追踪

- `app.main` 中间件会为非 `/api/health` 请求生成 `X-Request-ID`
- 开发环境使用可读控制台日志
- 生产环境切换为 `structlog` JSON 输出

如果未来接入集中日志或 tracing，应沿用 `request_id` 作为最低限度的关联字段。

## 运行防护

- **限流**：基于 `slowapi`
- **LLM 并发控制**：`app/core/llm_semaphore.py`
- **AI 熔断 / 配额**：`app/core/safety_fuses.py`
- **用户配额**：认证和生成链路都有配额检查
- **世界模型写入审计**：世界编辑会记录事件
- **Graphiti 无损触发**：章节写入与 outbox 同事务，sensor 按 `event_id`
  cursor 消费；相同 source version 由稳定 run key 防重，retry generation
  允许同内容显式重试
- **回滚开关**：触发源与 Viewer 状态源分别由
  `GRAPHITI_TRIGGER_MODE`、`PIPELINE_ASSET_STATE_SOURCE` 控制

## Graphiti cutover 门禁

切到 native-only 状态源或删除 legacy checkpoint 前必须满足执行计划中的量化门禁：

- sensor 提交延迟 P95 ≤ 60 秒、P99 ≤ 120 秒
- daemon 重启后积压恢复且无漏事件
- dual-read 连续至少 7 天并覆盖至少 1,000 事件
- queued/running/completed/failed 一致率 100%，总体一致率 ≥ 99.9%
- checkpoint 生产读写连续 7 天为零，且完成备份/恢复演练

未达到门禁时保持 `legacy`/`dual`，不得执行 checkpoint 删表迁移。

### 运维注意事项

- 两个 Graphiti sensor 默认均为 `STOPPED`，必须显式 start/stop；环境变量只控制
  tick 是否执行，不控制 sensor lifecycle。
- shadow 与 active sensor cursor 相互独立。正式切换前必须记录选择：回放全部
  outbox，或把 active cursor 设置到已批准的 `event_id`；不得无意识地从 0
  重放生产积压。
- 修改 trigger/state/partition flags 后需重建 API、code-server、daemon，
  保证三个进程读取一致配置。
- migration 043 只新增 outbox 与 output version 地址，不删除 checkpoint；
  rollback 不应 downgrade 043，以免丢失已积累的 outbox/history 关联信息。
- 详细命令见 `dagster_pipeline/README.md` 的 “Cutover runbook”。

## 本地验证路径

- 后端：`./scripts/backend_checks.sh`
- Dagster：`.venv/bin/dagster definitions validate -m dagster_pipeline.definitions`
- Compose：`docker compose config --quiet`
- 前端：`cd web && npm run lint && npm run test:run`
- 前后端联动：`cd web && npm run test:e2e:integration`
- 自托管 smoke：`./scripts/selfhost_smoke.sh`

## 当前运维风险

- `scripts/selfhost_smoke.sh` 仍引用仓库快照中缺失的 `deploy/selfhost/docker-compose.yml`，说明自托管交付资产尚未完全闭环。
- 仓库存在 CI / 发布契约漂移，部署前应先核对 `docs/CICD.md` 中的现状说明。
