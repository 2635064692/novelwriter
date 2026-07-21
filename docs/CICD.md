# CI/CD 说明

仓库当前已经接入 GitHub Actions，但配置仍有明显漂移，需要文档明确当前“真实状态”。

## 现有工作流

### `ci.yml`

- 后端：
  - `./scripts/setup_python_env.sh`
  - `ruff check app tests scripts`
  - `pytest tests/bootstrap/test_invariants.py -q`
  - `pytest tests/`
  - Dagster migration changes should additionally validate definitions and
    the Graphiti partition/sensor/API suites
- 前端：
  - `npm ci`
  - `npm run lint`
  - `npm run test:run`
  - `npm run build`
- E2E：
  - Playwright mock
  - Playwright integration（真实后端，跳过付费 LLM）
- 其他：
  - Docker build
  - 复用 `ci-selfhost-smoke.yml`

### `ci-selfhost-smoke.yml`

- 通过 `./scripts/selfhost_smoke.sh` 走一次自托管安装 smoke

### `docker-publish.yml`

- 构建并推送多架构镜像到 GHCR

## 本地等价命令

- 后端：`./scripts/backend_checks.sh`
- Dagster definitions：`./scripts/uv_run.sh dagster definitions validate -m dagster_pipeline.definitions -d "$PWD"`
- Dagster/Graphiti targeted tests：`./scripts/uv_run.sh pytest -q tests/dagster_pipeline tests/graphiti tests/test_pipeline_api.py tests/test_chapter_crud.py`
- Dagster daemon 本地 smoke：`export DAGSTER_HOME="$PWD/.dagster_home"` 后执行
  `./scripts/uv_run.sh dagster-daemon liveness-check`、`./scripts/uv_run.sh dagster sensor list -m dagster_pipeline.definitions -d "$PWD"`
- Dagster M7 real live：配置隔离数据库与真实 Graphiti/LLM/Neo4j 后执行
  `./scripts/uv_run.sh pytest -q -m network tests/dagster_pipeline/test_native_orchestration_real_live.py`
- Compose topology：`docker compose config --quiet`
- Wheel packaging：`uv build --wheel`，并确认 wheel 含
  `dagster_pipeline/definitions.py`
- 前端：`cd web && npm run lint && npm run test:run && npm run build`
- Mock E2E：`cd web && npm run test:e2e:mock`
- Integration E2E：`cd web && npm run test:e2e:integration`
- 构建唯一《西游记》测试库模板：`python scripts/build_demo_test_db.py --force`
- 章节更新真实接口 smoke：`./scripts/chapter_update_api_smoke.sh`
- 自托管 smoke：`./scripts/selfhost_smoke.sh`

## 当前风险与漂移

- `ci.yml` 的 push 触发分支仍是 `master`，而当前仓库工作分支是 `main`。
- `docker-publish.yml` 与仓库测试契约之间存在不一致：测试文件仍在断言另一套 publish 触发策略。
- 测试中引用的部分 release / deploy 工作流文件在当前仓库快照中不存在，说明 CI 契约和文件系统没有完全同步。
- `selfhost_smoke.sh` 依赖的 `deploy/selfhost/docker-compose.yml` 当前缺失，会影响真实 smoke 可执行性。
- 默认 Compose 为单容器（API + in-process daemon）；可选
  `docker-compose.dagster-split.yml` 才拆 code-server/daemon。CI 仍应补一条
  daemon heartbeat（及拆分拓扑下的 gRPC health）集成门禁；仅
  `docker compose config` 不能证明服务能长期运行。
- CI 若启用 sensor smoke，必须使用临时数据库与临时 `DAGSTER_HOME`，并显式
  start/stop sensor；禁止连接生产 outbox 或复用生产 cursor。
- 本机与默认单容器均使用 `dagster-daemon run -m dagster_pipeline.definitions`；
  仅 split compose 使用 `/app/workspace.yaml` + `dagster-code-server`。不要混用。

## 运行手册

- Graphiti Dagster 本地/Compose 启动、验收与排障：
  `docs/runbooks/dagster-native-orchestration.md`

## 维护原则

- 先让本地命令可信，再让 CI 复用同一条命令链。
- 每次改 workflow 时，同步更新对应测试与本文档。
- 发布链路和供应链安全约束同步维护到 `docs/SUPPLY_CHAIN_SECURITY.md`。
