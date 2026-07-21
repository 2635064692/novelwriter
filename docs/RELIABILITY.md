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

本机开发的最小 daemon 启动方式：

```bash
export DAGSTER_HOME="$PWD/.dagster_home"
./scripts/uv_run.sh dagster-daemon run \
  -m dagster_pipeline.definitions \
  -d "$PWD"
```

该进程必须与 Uvicorn 共享同一个 `DATABASE_URL` 和 `DAGSTER_HOME`。只启动
Uvicorn 时，章节写入和 outbox 正常，但 Graphiti job 不会被自动提交。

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
- **Graphiti per-novel 串行与熔断**：同 novel×job 分槽；跨 novel 可并行 emit；
  job 级 RetryPolicy×3 后 FAILURE 写 per-novel durable gate；手动 pipeline retry 清闸；
  最新章 ingest 熔断时 API 禁续写（409）
- **单一控制面**：Graphiti 自动执行只允许 outbox + active sensor

## Graphiti cutover 门禁

删除 legacy checkpoint 前必须满足执行计划中的量化门禁：

- sensor 提交延迟 P95 ≤ 60 秒、P99 ≤ 120 秒
- daemon 重启后积压恢复且无漏事件
- dual-read 连续至少 7 天并覆盖至少 1,000 事件
- queued/running/completed/failed 一致率 100%，总体一致率 ≥ 99.9%
- checkpoint 生产读写连续 7 天为零，且完成备份/恢复演练

用户于 2026-07-17 确认 M6 门禁完成后，才允许执行 M7 删表。

### 运维注意事项

- `graphiti_change_sensor` 默认 `RUNNING`；部署验收仍必须确认其运行态与 cursor
  持久化正常。
- active cursor 使用持久 Dagster storage，从最后确认的 `event_id` 继续。
- migration 043 新增 outbox/output version；migration 044 删除 checkpoint 表。
- migration 044 downgrade 只恢复 schema；数据恢复必须使用升级前数据库备份。
- 详细命令见 `docs/runbooks/dagster-native-orchestration.md` 和
  `dagster_pipeline/README.md`。

## 本地验证路径

- 后端：`./scripts/backend_checks.sh`
- Dagster：`./scripts/uv_run.sh dagster definitions validate -m dagster_pipeline.definitions -d "$PWD"`
- Compose：`docker compose config --quiet`
- 前端：`cd web && npm run lint && npm run test:run`
- 前后端联动：`cd web && npm run test:e2e:integration`
- 自托管 smoke：`./scripts/selfhost_smoke.sh`

## 当前运维风险

- `scripts/selfhost_smoke.sh` 仍引用仓库快照中缺失的 `deploy/selfhost/docker-compose.yml`，说明自托管交付资产尚未完全闭环。
- 仓库存在 CI / 发布契约漂移，部署前应先核对 `docs/CICD.md` 中的现状说明。
