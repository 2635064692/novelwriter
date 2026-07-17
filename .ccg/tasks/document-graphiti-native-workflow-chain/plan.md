# Graphiti Native 编排：工作流执行链路与触发逻辑

> 基于当前分支实现（M0–M5 代码完成；默认 flag 仍为 rollback-safe）。  
> 对应执行计划：`docs/exec-plans/active/2026-07-13-dagster-native-orchestration-migration.md`。

## 1. 目标 / 范围 / 非目标

- **目标**：用一份 plan-spec 文档说明「改动后」Graphiti chapter-ingest 的**触发逻辑**与**执行链路**（含 dual-mode 默认行为与 sensor cutover 行为）。
- **范围**：
  - 章节写路径（create/update/delete）与 outbox
  - 三种 `GRAPHITI_TRIGGER_MODE`：`background` | `sensor-shadow` | `sensor`
  - Sensor 评估 → partition / RunRequest → named job
  - `run_pipeline` 命名 job 执行、DataVersion、durable IO、状态投影
  - 手动重试 `POST /api/pipeline/runs`
- **非目标**：
  - 不描述 window-index / writer_context 全链路
  - 不替代 M6/M7 生产观察与删表 runbook 全文
  - 不假定 daemon 已在默认部署中 RUNNING（sensor 默认 STOPPED）

## 2. 代码架构（相关层级）

```text
HTTP (novels / pipeline)
    → Outbox / DerivedAssetJob (app DB)
        → Sensor tick (daemon)  [sensor* modes]
        → BackgroundTasks + adapter  [background / sensor-shadow]
            → run_pipeline → named graphiti_ingest_job (partition)
                → assets + GraphitiDBIOManager
                    → Dagster history + PipelineAssetOutput
                        → asset_state / Pipeline Viewer
```

| 层 | 路径 | 类型 | 职责 |
| --- | --- | --- | --- |
| HTTP 写章 | `app/api/novels.py` | 改 | 同事务 stale + 条件 outbox + 条件 legacy enqueue/BackgroundTasks |
| HTTP 管线 | `app/api/pipeline.py` | 改 | sensor 模式 retry→outbox；否则同步 `run_pipeline`；checkpoints dual/dagster |
| Outbox | `app/core/graphiti/change_events.py` | 新 | canonical version；create/update/delete/retry/invalidate 事件（不 commit） |
| 模型 | `app/models.py` `GraphitiChangeEvent` / output 版本列 | 新/改 | 持久 outbox 与 output 双键 |
| Lifecycle | `app/core/graphiti/lifecycle.py` | 改 | enqueue / `run_graphiti_ingest_for_pending`；sensor 模式跳过 legacy 执行 |
| Runtime | `app/core/graphiti/pipeline_runtime.py` | 改 | resolve `graphiti_ingest_job` + partition + tags + resume context |
| Partition | `dagster_pipeline/graphiti_partitions.py` | 新 | `v1:{novel_id}:{chapter_number}` codec |
| Sensor | `dagster_pipeline/graphiti_sensors.py` | 新 | shadow/active；event_id cursor；RunRequest |
| Assets | `dagster_pipeline/graphiti_assets.py` | 改 | partitions；source DataVersion；终态 Freshness |
| IO | `dagster_pipeline/io_managers.py` | 改 | partition+data_version 寻址；可选不写 legacy checkpoint |
| 状态投影 | `app/core/graphiti/asset_state.py` | 新/改 | 不读 checkpoint 表；workflow/version 过滤 run；prefer current version output |
| 部署 | `docker-compose.yml` / `dagster.yaml` / `workspace.yaml` | 新/改 | api + code-server + daemon 共享 `DAGSTER_HOME` |

## 3. 逻辑活动图（主成功路径 · sensor cutover 后）

```mermaid
flowchart TD
  A[PUT/POST 章节变更] --> B[mark graph stale]
  B --> C[record_chapter_change 写 outbox]
  C --> D[db.commit 同事务]
  D --> E[HTTP 立即返回]
  E --> F[daemon: graphiti_change_sensor tick]
  F --> G{mode=sensor 且 partitions on?}
  G -->|否| H[SkipReason]
  G -->|是| I[fetch_after event_id cursor]
  I --> J[encode partition_key]
  J --> K[AddDynamicPartitions + RunRequest]
  K --> L[launcher 跑 graphiti_ingest_job]
  L --> M[source DataVersion 同源]
  M --> N[summary→episodes→extract→ingest→status]
  N --> O[IOManager 落 PipelineAssetOutput]
  O --> P[Chapter.graph_status 投影]
  P --> Q[Viewer: history + native/dual state]
```

**异常注记**

- `operation=delete`：仍可 add partition 保留历史；**不**发 RunRequest。
- Sensor 评估失败 / 无事件：SkipReason，cursor 不前进（无事件时）或前进到本批最后 `event_id`。
- Asset 失败：run FAILURE；兼容路径可 resume selection；native IO 仍可按 version 键 load 上游。

## 4. 数据活动图

```mermaid
flowchart LR
  CH[Chapter 正文/标题] --> VER[canonical_source_trigger_version]
  VER --> OB[(graphiti_change_events)]
  VER --> DV[DataVersion / run tag]
  OB --> CUR[sensor cursor last_event_id]
  CUR --> RR[RunRequest.run_key]
  DV --> OUT[(pipeline_asset_outputs\npartition_key+data_version)]
  RR --> RUN[(Dagster runs/events)]
  OUT --> ST[graphiti_native_state_summary]
  RUN --> ST
  CH --> ST
  ST --> API[`/api/pipeline/checkpoints` ]
```

**关键身份字段**

| 名称 | 含义 |
| --- | --- |
| `source_trigger_version` | 内容+配置 canonical hash；outbox 与 source DataVersion 同源 |
| `retry_generation` | 同内容手动重试递增值；进入 run_key |
| `partition_key` | `v1:{novel_id}:{chapter_number}` |
| `run_key` | `graphiti:{partition}:{version}:retry:{gen}` 防重 |
| `input_fingerprint` | 兼容 resume/checkpoint 旧列；**不等于** native `data_version` 语义混用时的目标键 |

## 5. 接口协议（相关）

| 方法/路径 | 请求要点 | 响应要点 | 触发副作用 | 兼容 |
| --- | --- | --- | --- | --- |
| `PUT .../chapters/{n}` 等 | 标题/正文 | 章节 DTO | outbox（shadow/sensor）；legacy enqueue+BT（非 sensor） | 兼容 |
| `DELETE .../chapters/{n}` | — | 204 | delete tombstone outbox（若 outbox on） | 兼容 |
| `POST /api/pipeline/runs` | `asset_kind=graphiti`, `novel_id`, `chapter_number` | **sensor**：`queued`+`event_id`；**else**：同步 run 结果 | retry outbox 或 inline `run_pipeline` | 行为随 flag |
| `GET /api/pipeline/checkpoints` | novel/chapter | checkpoint-compatible 摘要 | 读 legacy / dual / dagster | 形状兼容 |
| `GET /api/pipeline/runs` | filters | run 列表 | 读 instance（+ 可选 job 富化） | 兼容 |

## 6. 逻辑细节矩阵

### 6.1 触发开关

| 函数/配置 | 入参 | 响应/副作用 | 方法级注释 | 文件 |
| --- | --- | --- | --- | --- |
| `graphiti_trigger_mode` | env | `background`/`sensor-shadow`/`sensor` | 控制是否写 outbox、是否 legacy 自动跑 | `app/config.py` |
| `graphiti_native_partitions_enabled` | env | bool | Sensor tick 硬门禁；false→SkipReason | 同上 |
| `pipeline_asset_state_source` | env | `legacy`/`dual`/`dagster` | Viewer 状态源；与 trigger 独立 | 同上 |
| `_graphiti_outbox_enabled` | — | bool | mode ∈ {shadow,sensor} | `novels.py` |
| `_graphiti_legacy_trigger_enabled` | — | bool | mode ≠ sensor | `novels.py` |

**模式矩阵**

| mode | 写 outbox | BackgroundTasks / DerivedAssetJob 自动 | Sensor 提交 RunRequest |
| --- | --- | --- | --- |
| `background`（默认） | 否 | 是 | 否（sensor 若误开也因 mode 跳过） |
| `sensor-shadow` | 是 | 是（双轨观察） | 否（shadow 只推进 cursor） |
| `sensor` | 是 | **否** | 是（需 partitions on + sensor RUNNING） |

### 6.2 写路径 / Outbox

| 函数/方法 | 入参 | 响应/副作用 | 方法级注释 | 文件 |
| --- | --- | --- | --- | --- |
| `record_chapter_change` | db, op, chapter | `GraphitiChangeEvent` flush | 不 commit；delete 须在物理删前调用 | `change_events.py` |
| `record_manual_retry` | db, chapter | event + 递增 generation | 同内容 version 不变，run_key 变 | 同上 |
| `canonical_source_trigger_version` | novel/chapter/content/config | hex hash | sensor 与 asset DataVersion 唯一算法 | 同上 |
| `update_chapter` 片段 | req | chapter | stale→可选 outbox→commit→可选 BT | `novels.py` |

### 6.3 Sensor

| 函数/方法 | 入参 | 响应/副作用 | 方法级注释 | 文件 |
| --- | --- | --- | --- | --- |
| `SessionFactory…fetch_after` | event_id, limit | records | 按 `event_id` 单调消费 | `graphiti_sensors.py` |
| `evaluate_graphiti_changes` | source, cursor, shadow | SensorResult/Skip | shadow 无 run/partition add；delete 无 run | 同上 |
| `graphiti_change_sensor` | context, source | tick 结果 | 要求 mode=sensor + partitions | 同上 |
| `graphiti_change_shadow_sensor` | context, source | tick 结果 | 要求 mode=sensor-shadow + partitions | 同上 |

### 6.4 执行

| 函数/方法 | 入参 | 响应/副作用 | 方法级注释 | 文件 |
| --- | --- | --- | --- | --- |
| `run_pipeline` | novel/chapter/session/instance/fakes | `(run_id, result)` | 生产入口；内部 named job | `pipeline_runtime.py` |
| `_execute_graphiti_job` | assets, resources, instance… | ExecuteInProcessResult | add dynamic partition；tags 含 version | 同上 |
| `_plan_resume_context` | chapter… | fingerprint + data_version + plan | fingerprint 兼容；data_version=canonical | 同上 |
| `graphiti_source_chapters` | context, source | MaterializeResult | partition 单章；DataVersion=canonical | `graphiti_assets.py` |
| `GraphitiDBIOManager.handle_output` | context, obj | DB output±checkpoint | 键：partition + source version tag | `io_managers.py` |
| `run_graphiti_ingest_for_pending` | novel_id… | None | mode=sensor 时直接 return | `lifecycle.py` |

### 6.5 状态

| 函数/方法 | 入参 | 响应/副作用 | 方法级注释 | 文件 |
| --- | --- | --- | --- | --- |
| `graphiti_native_state_summary` | db, novel, chapter, instance | checkpoint-compatible dict | 不读 checkpoint 表；run 过滤 workflow/kind/version；prefer current version output | `asset_state.py` |
| checkpoints API 分支 | settings.source | summary | legacy / dual / dagster | `pipeline.py` |

## 7. 测试四维（摘要）

1. **单测**：partition codec、cursor、evaluate_graphiti_changes、change_events 事务回滚、asset_state 过滤与 prefer-version。
2. **Mock / 本地集成**：`test_native_orchestration_live.py`——文件 SQLite outbox、SessionFactory source、ephemeral/persistent Dagster instance、named job、IO 无 checkpoint、resume、cursor 独立；LLM/Neo4j 内存 fake。
3. **远端真调**：`test_chapter_update_live_summary.py`（network，需 LLM+Neo4j 配置）；非默认 CI。
4. **服务启动后**：Compose api+code-server+daemon；flag 切 sensor+partitions；写章后查 outbox/run/Viewer；**尚未**作为默认门禁自动化（P2-1）。

## 8. 风险与开放问题

1. 默认 `background`：文档读者易误以为已全量 native-only。  
2. `sensor-shadow` 双控制面：必须观察防重与 Neo4j 幂等。  
3. Daemon 真提交路径 live 自动化仍弱于 evaluate+手工 `run_pipeline`。  
4. Shadow/active **独立 cursor**：cutover 时 active 需 seed/replay 决策。  
5. M6 dual 观察与 M7 删 checkpoint 表仍为生产门禁。

## 9. 执行模式

本文档为**说明性产出**（research/docs），不进入代码实现 HARD STOP。  
若后续实现 P2-1 Compose 真提交测试，再选 Agent Teams / Codex / Claude。

---

## 附录 A · 默认 vs Cutover 配置

| 变量 | 默认 | 原生自动入口 |
| --- | --- | --- |
| `GRAPHITI_TRIGGER_MODE` | `background` | `sensor` |
| `GRAPHITI_NATIVE_PARTITIONS_ENABLED` | `false` | `true` |
| `PIPELINE_ASSET_STATE_SOURCE` | `legacy` | 观察后 `dual`→`dagster` |
| Sensors default_status | STOPPED | 显式 start |

## 附录 B · Asset 执行顺序

`graphiti_source_chapters` → `chapter_summary_payload` → `graphiti_episode_requests` → `chapter_graph_payload` → `graphiti_ingest_result` → `graphiti_ingest_status`（+ FreshnessPolicy time window）

## 附录 C · 触发时序（background 默认）

```text
update_chapter
  → stale + (no outbox)
  → enqueue DerivedAssetJob
  → commit
  → BackgroundTasks: run_graphiti_ingest_for_pending
       → adapter.build → run_pipeline(named job, partition)
```

## 附录 D · 触发时序（sensor）

```text
update_chapter
  → stale + record_chapter_change (same txn)
  → commit
  → (no BT)
daemon sensor tick
  → RunRequest(graphiti_ingest_job, partition_key, run_key)
code-server / launcher
  → execute partitioned assets
```
