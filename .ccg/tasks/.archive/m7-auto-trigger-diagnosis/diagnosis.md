# M7 自动触发诊断（2026-07-17，2026-07-18 验证恢复）

## 现象
- `PUT /api/novels/1/chapters/30` → **200 OK**
- 章节内容已更新，但 **无 Graphiti 工作流 run**

## 拓扑（当前本机）
| 组件 | 状态 |
|------|------|
| FastAPI (`uvicorn :8000`) | 运行中 |
| `DATABASE_URL` | 默认 SQLite `data/novels.db` |
| `GRAPHITI_ENABLED` | `true`（运行时 settings） |
| `DAGSTER_HOME` | `.dagster_home`（本地 SQLite instance） |
| `dagster-daemon` | **未运行** |
| `dagster-code-server` | **未运行** |
| Compose 中 daemon/code-server 定义 | 存在（`docker-compose.yml`）但未 `up` |

## 库表证据

### chapters（novel=1, chapter=30）
- `id=30`, `content_len=1987`
- `graph_status=stale`, `graph_ready=False`
- `updated_at=2026-07-17 10:32:24`（UTC）

### graphiti_change_events（outbox）
| event_id | op | novel | chapter | created_at (UTC) |
|----------|-----|-------|---------|------------------|
| 1 | create | 1 | 30 | 2026-07-17 10:30:27 |
| 2 | update | 1 | 30 | 2026-07-17 10:32:24 |

→ **写路径正常**：`update_chapter` 在 `graphiti_enabled` 下调用了 `record_chapter_change`，与 chapter 同事务 commit。

### Dagster instance
- `instigator count = 0`
- `schedules.db`: `jobs=0`, `instigators=0`, `job_ticks=0`
- 近 200 条 run 中 **无** `v1:1:30` / `novwr/chapter_number=30`
- 历史 run 多为 `novel=1 chapter=1` 成功、`chapter=26` 失败（测试/手工物化），与本次 PUT 无关

## 根因（置信度：High）

**应用侧 outbox 已写入，但没有常驻 `dagster-daemon` 轮询 `graphiti_change_sensor`，因此不会产生 `RunRequest` / partition run。**

M7 设计（`graphiti_sensors.py` + exec-plan）：
```
PUT chapter → same-tx outbox(event_id) → sensor(cursor) → RunRequest(graphiti_ingest_job, partition v1:{novel}:{chapter})
```
Sensor 只在 daemon + 已加载 code location 下 tick；当前仅起了 API，sensor 链路完全断开。

次要观察：
- `dagster.yaml` 未在 `DAGSTER_HOME` 内（instance 用默认 SQLite 配置，警告可见，但不是本次主因）
- 即使启动 daemon，也必须与 API **共享同一 `DATABASE_URL`（outbox）与 `DAGSTER_HOME`（cursor/runs）**

## 非根因（已排除）
1. ~~outbox 未写~~ — 有 event_id 1/2
2. ~~`graphiti_enabled=false`~~ — settings 为 true，且有 outbox
3. ~~PUT 未改 title/content~~ — 有 update 事件 + content 变更
4. ~~sensor cursor 已越过事件~~ — 无 instigator/cursor 状态
5. ~~run 提交后失败~~ — 无 chapter 30 的 run 记录

## 修复 / 恢复步骤（运维，非代码 bug）

本机开发推荐其一：

```bash
# A. 本机 daemon（与当前 uvicorn 同工作目录、DAGSTER_HOME 和 DB）
export DAGSTER_HOME="$(pwd)/.dagster_home"
./scripts/uv_run.sh dagster-daemon run \
  -m dagster_pipeline.definitions \
  -d "$(pwd)"

# B. Compose
docker compose up -d scngs-api dagster-code-server dagster-daemon
# API/code-server/daemon 必须共享同一应用 DB 与 DAGSTER_HOME 卷
```

启动后期望：
1. `schedules.db` 出现 `graphiti_change_sensor` instigator
2. tick 消费 event_id>cursor → `AddDynamicPartitions` + `RunRequest`
3. 出现 `graphiti_ingest_job` partition `v1:1:30`
4. 成功后 chapter `graph_status` 离开 `stale`

积压：当前 outbox 仅 2 条且均未消费；daemon 首次 tick 应从 cursor `0` 拉到 event 2 并合并同 partition 最新事件后提交 **一次** run。

## 恢复验证

- 2026-07-18：用户确认启动 daemon 后自动触发验证通过。
- 结论：本次问题属于本地运行拓扑缺少常驻 daemon，不是 outbox、sensor
  evaluation 或章节写事务缺陷。

## 可选代码/文档加固（非阻塞）
- API 健康检查暴露 “daemon heartbeat / sensor running” 以便前端提示
- README 明确：**仅起 uvicorn 不会自动 Graphiti ingest**
