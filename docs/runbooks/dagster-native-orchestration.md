# Graphiti Dagster 原生编排运行手册

> 状态：M7 生产入口（2026-07-18）
>
> 适用范围：章节 create/update/delete、手动 retry 触发的 Graphiti 入图。

## 运行链路与进程职责

```text
FastAPI 章节事务
  → graphiti_change_events durable outbox
  → graphiti_change_sensor
  → Dagster daemon submit_run
  → run coordinator / launcher
  → named partitioned graphiti_ingest_job
  → PipelineAssetOutput + Dagster run/materialization history
```

- **Uvicorn / FastAPI**：保存章节并在同一事务写 outbox；HTTP 200 只表示章节和事件已持久化，不表示工作流已经执行。
- **Dagster daemon**：轮询 `graphiti_change_sensor`、推进持久 cursor、注册动态分区并提交 named job。没有 daemon 时，事件只会留在 outbox。
- **Dagster instance**：在 `DAGSTER_HOME` 下保存 sensor 状态、cursor、run、event 和 materialization history。
- **Graphiti / Neo4j / LLM**：由 `graphiti_ingest_job` 的生产 resources 调用。

M7 不存在 Graphiti `BackgroundTasks`、`DerivedAssetJob` 或 `run_pipeline` 兼容入口。

## 本机开发：两个长期运行进程

所有命令都从仓库根目录执行。首次运行先准备依赖和数据库：

```bash
cp .env.example .env
./scripts/setup_python_env.sh
./scripts/uv_run.sh alembic upgrade head
```

本机默认应用数据库是仓库内 `data/novels.db`。若使用其他数据库，必须让 Uvicorn 和 daemon 继承完全相同的 `DATABASE_URL`；不要只在两个进程中分别依赖不同的默认值。`app.database` 在 import 时读取进程环境变量，因此如果 `DATABASE_URL` 只写在 `.env`，仍需在启动两个进程前显式 `export DATABASE_URL=...`。

### 终端 1：FastAPI

```bash
export DAGSTER_HOME="$PWD/.dagster_home"
# 使用非默认数据库时，在两个终端设置同一个值：
# export DATABASE_URL="sqlite:///$PWD/data/novels.db"

./scripts/uv_run.sh uvicorn app.main:app --reload --port 8000
```

### 终端 2：Dagster daemon

```bash
export DAGSTER_HOME="$PWD/.dagster_home"
# 使用非默认数据库时，与终端 1 设置相同的 DATABASE_URL。

./scripts/uv_run.sh dagster-daemon run \
  -m dagster_pipeline.definitions \
  -d "$PWD"
```

本机 `-m dagster_pipeline.definitions` 模式会直接加载代码位置，**不需要再启动独立的 `dagster code-server`**。

注意：

- 两个进程都应从仓库根目录启动，并使用同一个绝对 `DAGSTER_HOME`。
- Dagster CLI 不会因为仓库存在 `.env` 就自动获得 shell 中的 `DAGSTER_HOME`；本机命令应显式 `export`。
- 根目录 `workspace.yaml` 使用 Compose 内部 DNS 名 `dagster-code-server`，只供容器拓扑使用；不要在宿主机直接传 `-w workspace.yaml`。
- 根目录 `dagster.yaml` 使用 `/opt/dagster_home` 容器路径；不要原样复制到本机 `.dagster_home`。

## Compose：API、code-server、daemon 三服务

```bash
docker compose up -d --build \
  scngs-api \
  dagster-code-server \
  dagster-daemon
```

Compose 拓扑中：

- 三个服务通过同一组环境变量获得 `DATABASE_URL`；
- 三个服务挂载同一个 `dagster-home` volume；
- daemon 通过 `/app/workspace.yaml` 连接 `dagster-code-server:4000`；
- code-server 健康后 daemon 才启动。

不要混用“宿主机默认 `data/novels.db` 的 Uvicorn”和“默认 `/data/scngs.db` 的 Compose daemon”。这种组合会让 API 正常写 outbox，但 daemon 查询的是另一套数据库。

## 启动与验收

### 1. 定义、daemon 与 sensor

```bash
export DAGSTER_HOME="$PWD/.dagster_home"

./scripts/uv_run.sh dagster definitions validate \
  -m dagster_pipeline.definitions \
  -d "$PWD"

./scripts/uv_run.sh dagster-daemon liveness-check

./scripts/uv_run.sh dagster sensor list \
  -m dagster_pipeline.definitions \
  -d "$PWD"
```

`graphiti_change_sensor` 对新 Dagster instance 默认是 `RUNNING`。若复用的 instance 中它曾被手动停止：

```bash
./scripts/uv_run.sh dagster sensor start graphiti_change_sensor \
  -m dagster_pipeline.definitions \
  -d "$PWD"
```

### 2. 章节更新后的数据链路

调用章节 create/update 后，依次确认：

1. API 返回成功；
2. `graphiti_change_events` 出现更大的 `event_id`；
3. daemon 日志出现 sensor tick / run submission；
4. Dagster run 列表出现 `graphiti_ingest_job`；
5. Pipeline API / Viewer 最终显示 `completed`，或给出可诊断的 `failed`。

查看最近 outbox：

```bash
./scripts/uv_run.sh python - <<'PY'
from app.database import SessionLocal
from app.models import GraphitiChangeEvent

with SessionLocal() as db:
    rows = (
        db.query(GraphitiChangeEvent)
        .order_by(GraphitiChangeEvent.event_id.desc())
        .limit(10)
        .all()
    )
    for row in rows:
        print(
            row.event_id,
            row.novel_id,
            row.chapter_number,
            row.operation,
            row.retry_generation,
        )
PY
```

查看最近 Dagster runs：

```bash
./scripts/uv_run.sh dagster run list --limit 10
```

## daemon 晚启动与积压恢复

- 章节先更新、daemon 后启动：**会触发**。outbox 是持久表，active sensor 从 Dagster instance 中保存的 cursor 后继续消费。
- daemon 重启：未超过 cursor 的事件不会重复消费；cursor 之后的积压会继续处理。
- 同一章节同一 source version 通过稳定 run key 防止重复提交。
- 若 cursor 已经越过目标事件，或需要重跑已完成/失败的同一内容，不要手改 cursor；调用 `POST /api/pipeline/runs` 写一条 retry outbox，提升 `retry_generation` 后由 sensor 正常提交。

## 常见故障

| 现象 | 优先检查 | 处理 |
| --- | --- | --- |
| `PUT /chapters/{n}` 返回 200，outbox 有记录，但没有 run | daemon 未启动或无 heartbeat | 启动 daemon，执行 `dagster-daemon liveness-check` |
| daemon 存活，但 sensor 不评估 | definitions 未加载或 sensor 为 STOPPED | 运行 definitions validate、sensor list；必要时 sensor start |
| API 有 outbox，daemon 查询不到 | `DATABASE_URL` 不一致 | 比较两个进程继承的绝对数据库地址；不要混用 host/Compose 默认库 |
| daemon 已提交，Pipeline Viewer 看不到 run | `DAGSTER_HOME` 不一致 | 让 API、CLI、daemon 共享同一个绝对 `DAGSTER_HOME` |
| 宿主机报 `dagster-code-server` 无法解析 | 错用了 Compose `workspace.yaml` | 本机改用 `-m dagster_pipeline.definitions -d "$PWD"` |
| 本机加载 `dagster.yaml` 后出现 `/opt/dagster_home` 路径问题 | 复制了容器配置 | 删除本机副本，使用默认本地 storage，或将所有路径改成本机绝对路径 |
| daemon 启动后旧章节仍未重跑 | cursor 已越过事件或 run key 已存在 | 通过 `POST /api/pipeline/runs` 创建 retry，不直接修改 cursor |

## 测试门禁

本地稳定 Live（真实 SQLite、outbox、Dagster instance、sensor、named job；外部服务使用 deterministic fake）：

```bash
./scripts/uv_run.sh pytest -q \
  tests/dagster_pipeline/test_native_orchestration_live.py
```

M7 生产入口真实 Live（真实 daemon iteration、`submit_run`、launcher、named job、配置的 LLM/embedder/Neo4j）：

```bash
./scripts/uv_run.sh pytest -q -m network \
  tests/dagster_pipeline/test_native_orchestration_real_live.py
```

该 network 套件读取本地真实配置但使用隔离 SQLite 与唯一 Graphiti namespace；禁止提交 `.env`。

其他交付检查：

```bash
./scripts/uv_run.sh pytest -q \
  tests/dagster_pipeline \
  tests/graphiti \
  tests/test_pipeline_api.py \
  tests/test_chapter_crud.py \
  tests/test_migration_044_drop_pipeline_asset_checkpoints.py

docker compose config --quiet
```

## 关联文档

- `dagster_pipeline/README.md`：资产、job、sensor、M7 backup/restore 与测试范围。
- `docs/ARCHITECTURE.md`：系统拓扑与 Graphiti 原生编排边界。
- `docs/RELIABILITY.md`：daemon、cursor、积压与 cutover 稳定性约束。
- `docs/exec-plans/completed/2026-07-13-dagster-native-orchestration-migration.md`：M0-M7 决策与验收记录。
