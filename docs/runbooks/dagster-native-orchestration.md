# Graphiti Dagster 原生编排运行手册

> 状态：M7 生产入口（2026-07-21 更新：串行提交 + step 重试 3 次 + 失败熔断）
>
> 适用范围：章节 create、**最新章正文** update、delete 清 episode、手动 retry。

## 运行链路与进程职责

```text
FastAPI 章节事务（见触发表）
  → graphiti_change_events durable outbox
  → graphiti_change_sensor
       ├─ failure gate 打开？→ Skip（停后续自动提交）
       ├─ 已有 active Graphiti run？→ Skip（真串行）
       └─ 否则本 tick 最多 1 个 RunRequest（按 outbox 章序）
  → QueuedRunCoordinator (max_concurrent_runs=1)
  → graphiti_ingest_job   (create / update / retry；step RetryPolicy max_retries=3)
  → graphiti_delete_job   (delete → remove_exist_episode)
  → 若 ingest run FAILURE（重试耗尽）
       → graphiti_ingest_failure_gate_sensor 写 durable gate
       → 后续 sensor 全部 Skip，直至手动 retry 清 gate
  → PipelineAssetOutput + Dagster run/materialization history
```
### 何时写 outbox

| 章节操作 | 写 outbox | Job |
|----------|-----------|-----|
| create | 是 | `graphiti_ingest_job` |
| update 正文且为最新 `chapter_number` | 是 | `graphiti_ingest_job` |
| update 仅标题 | 否 | — |
| update 非最新章正文 | 否 | — |
| delete | 是 | `graphiti_delete_job` |
| pipeline retry | 是 | `graphiti_ingest_job` |

- **Uvicorn / FastAPI**：按上表写 outbox；HTTP 200 只表示 SQL/事件已持久化。
- **Dagster daemon**：轮询 sensor、cursor、动态分区、提交 named job；执行 failure-gate sensor。
- **Graphiti / Neo4j / LLM**：ingest job 用生产 resources；delete job **不调 LLM**，
  只 `remove_exist_episode(group=novel_{id}, name=章号)`（与入图 R7 先删一致）。

M7 不存在 Graphiti `BackgroundTasks`、`DerivedAssetJob` 或 `run_pipeline` 兼容入口。

## 串行执行、step 重试与失败熔断

实现提交：`7fed95a`（代码）+ `caa5bf4`（`max_concurrent_runs: 1`）。

### 语义对照

| 能力 | 实现位置 | 含义 |
| --- | --- | --- |
| 全局同时只 **执行** 1 个 run | `dagster.yaml` → `QueuedRunCoordinator.max_concurrent_runs: 1` | Instance 级，**不是** per-novel / per-job |
| 串行 **入队** | `graphiti_change_sensor`：`serial_submit=True` + active-run 检查 | 每 tick 最多提交 1 个 `RunRequest`；有进行中/排队中的 Graphiti run 时 Skip |
| Step 自动重试 | `graphiti_ingest_job` → `RetryPolicy(max_retries=3, delay=30)` | **单 run 内** step 失败后再试最多 3 次（共最多 4 次 step 执行） |
| 硬失败熔断 | `graphiti_ingest_failure_gate_sensor` + `graphiti_run_gate.py` | ingest run **FAILURE** 后写 `$DAGSTER_HOME/graphiti_ingest_queue_gate.json`，sensor 不再自动提交后续章 |
| 手动恢复 | `record_manual_retry`（API `POST /api/pipeline/runs` 或 ops） | 写 outbox `retry` 前 **`clear_gate()`**，队列重新打开 |

### 推荐观测路径

1. Sensor tick 日志：`serial slot` / `queue halted` / `No Graphiti change events`。
2. Gate 文件（容器内）：

```bash
# 单容器 data 卷
cat "${DAGSTER_HOME:-/data/dagster_home}/graphiti_ingest_queue_gate.json"
```

3. 手动重试（checkpoint 允许时走 API；全 completed 但需强制回填时用 ops 调 `record_manual_retry`）。

### 边界

- 熔断默认是 **全局 Graphiti 入图队列** 停，不是 per-novel 闸门。
- Failure gate 目前只监听 **`graphiti_ingest_job` FAILURE**；delete job 失败不写同一 gate。
- `max_retries=3` = 失败后再试 3 次，不是「总共只跑 3 次」。
- Gate 与 sensor cursor 都依赖 **持久 `DAGSTER_HOME`**（见单容器 compose 约束）。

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

## Compose：默认单容器（API + daemon 三合一）

镜像入口 `scripts/selfhost_entrypoint.sh` 在同一容器内启动：

1. `app.selfhost_db_bootstrap`
2. `dagster-daemon run -m dagster_pipeline.definitions`（可用 `NOVWR_ENABLE_DAGSTER_DAEMON=false` 关闭）
3. `uvicorn`（API + 静态前端）

```bash
docker compose up -d --build
```

- `DAGSTER_HOME` 默认 `/data/dagster_home`（落在 data 卷内，单挂载即可持久化）
- 使用 `-m` 加载 definitions，**不需要**独立 code-server
- **必须**让 `DAGSTER_HOME` 落在 data 卷内（compose 写死 `DAGSTER_HOME=/data/dagster_home`）。写到容器内 `/opt/dagster_home` 且未挂载时，删容器会丢 sensor cursor 与 failure gate，重启后会像「重扫全部 outbox」

### 可选：三容器拆分
需要进程隔离时：

```bash
docker compose -f docker-compose.dagster-split.yml up -d --build
```

拆分拓扑中 API 应设 `NOVWR_ENABLE_DAGSTER_DAEMON=false`，由 `dagster-code-server` + `dagster-daemon` 承担编排；daemon 通过 `/app/workspace.yaml` 连接 `dagster-code-server:4000`。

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

### 2. 章节变更后的数据链路

对 **会写 outbox** 的操作（create / 最新章正文 update / delete / retry）依次确认：

1. API 返回成功；
2. `graphiti_change_events` 出现更大的 `event_id`（仅标题 / 非最新章 update **不应**有新事件）；
3. daemon 日志出现 sensor tick / run submission；
4. Dagster run 列表：
   - 入图类 → `graphiti_ingest_job`
   - 删章 → `graphiti_delete_job`
5. Pipeline API / Viewer 最终 `completed` 或可诊断的 `failed`。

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
- **失败熔断打开时**：即使 outbox 有积压，sensor 也会 Skip；必须先 **手动 retry（清 gate）** 再继续串行消费。
- **`DAGSTER_HOME` 落在非持久路径**（如未挂载的 `/opt/dagster_home`）：重启会丢 cursor 与 gate，表现像「重扫全部 outbox」。单容器必须把 `DAGSTER_HOME` 放在 data 卷（见 compose）。

## 常见故障

| 现象 | 优先检查 | 处理 |
| --- | --- | --- |
| 改标题 / 改旧章正文 200 但无 outbox | **预期行为**（触发已收窄） | 仅最新章正文 / create / delete / retry 写 outbox |
| `PUT` 最新章正文 200，有 outbox 无 run | daemon 未启动或无 heartbeat | 启动 daemon，`dagster-daemon liveness-check` |
| 有 outbox、sensor 一直 Skip「serial slot」 | 前一章 run 仍 queued/started | 等当前 run 结束；查 `dagster run list` |
| 有 outbox、sensor Skip「queue halted / hard failure」 | `$DAGSTER_HOME/graphiti_ingest_queue_gate.json` | 查失败 run；`POST /api/pipeline/runs` 或 `record_manual_retry` 清 gate |
| 删章 200，有 outbox 但无 `graphiti_delete_job` | definitions 未含 delete job / sensor 未绑定双 job | `definitions validate`；确认 sensor jobs 含 ingest+delete |
| daemon 存活但 sensor 不评估 | definitions 未加载或 sensor STOPPED | sensor list / start |
| API 有 outbox，daemon 查不到 | `DATABASE_URL` 不一致 | 统一绝对库地址；勿混 host/Compose 默认库 |
| daemon 已提交，Viewer 无 run | `DAGSTER_HOME` 不一致 | API/CLI/daemon 共用同一绝对路径 |
| 宿主机 `dagster-code-server` 解析失败 | 错用 Compose `workspace.yaml` | 本机用 `-m dagster_pipeline.definitions -d "$PWD"` |
| daemon 启动后旧事件未跑 | cursor 已越过或 run key 已存在 | `POST /api/pipeline/runs` 写 retry，勿手改 cursor |
| 每次 `docker rm` 后重跑历史章 | `DAGSTER_HOME` 未在 data 卷 | compose 固定 `DAGSTER_HOME=/data/dagster_home` |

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
