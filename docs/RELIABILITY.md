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

## 本地验证路径

- 后端：`./scripts/backend_checks.sh`
- 前端：`cd web && npm run lint && npm run test:run`
- 前后端联动：`cd web && npm run test:e2e:integration`
- 自托管 smoke：`./scripts/selfhost_smoke.sh`

## 当前运维风险

- `scripts/selfhost_smoke.sh` 仍引用仓库快照中缺失的 `deploy/selfhost/docker-compose.yml`，说明自托管交付资产尚未完全闭环。
- 仓库存在 CI / 发布契约漂移，部署前应先核对 `docs/CICD.md` 中的现状说明。
