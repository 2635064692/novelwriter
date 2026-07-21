# Dagster 工作流运行详情页改进

> Change ID: `dagster-workflow-ui-improve`  
> Branch: `develop-dagster-native`  
> Strategy: `fullstack-pipeline`  
> Spec: `research/requirement-boundary.md`  
> Layer B: `tasks.md`

## 1. 目标 / 范围 / 非目标

- **目标**：运行详情页可按 Graphiti 资产节点理解一次章节入图（状态、结果、可操作边界）；成功路径不可误触重跑；事件默认可扫读。
- **范围**：
  - 后端：`POST /api/pipeline/runs` 门禁；产物只读 API；events 过滤契约；可选 run 详情节点图字段聚合
  - 前端：`PipelinePage` 重跑 UI、event 精简/debug、产物抽屉、只读 `@xyflow` 节点图
  - UX PNG 生成作为任务项（Phase 4），不阻塞设计审批
- **非目标**：Dify 可编辑编排；成功 force 重跑；非 graphiti job 同等能力；产物编辑；DB schema 迁移

## 2. 代码架构（新增/修改的代码层级）

| 层 | 路径/包 | 新/改 | 职责 |
|----|---------|-------|------|
| HTTP API | `app/api/pipeline.py` | 改+新 | 重跑门禁、events `verbose`、产物 GET、可选 graph DTO |
| Domain policy | `app/core/graphiti/`（新 `rerun_policy.py` 或并入 `asset_state.py`） | 新/改 | `can_rerun` 判定、reason code |
| State projection | `app/core/graphiti/asset_state.py` | 改 | checkpoint 摘要复用；供门禁与节点图 |
| Output store | `PipelineAssetOutput` + `io_managers`（只读） | 读 | payload 加载 |
| Outbox | `app/core/graphiti/change_events.py` | 改（轻） | 仍 `record_manual_retry`；门禁在 API 前 |
| FE page | `web/src/pages/PipelinePage.tsx` | 改 | 详情布局：头 + 图 + 事件 + 抽屉 |
| FE hooks/api/types | `web/src/hooks/pipeline/*`, `services/pipelineApi.ts`, `types/pipeline.ts` | 改+新 | 契约对齐 |
| FE graph | `web/src/components/pipeline/*`（新节点/图组件） | 新 | 只读 xyflow custom node |
| Tests | `tests/**`, `web/src/__tests__/PipelinePage*` | 改+新 | 门禁/产物/过滤/UI |

```text
Browser → pipelineApi → FastAPI pipeline router
                         ├─ rerun_policy + asset_state
                         ├─ record_manual_retry (outbox)
                         ├─ PipelineAssetOutput (payload)
                         └─ DagsterInstance event log
```

## 2b. 前端技术与类 Dify 运行态设计

### 2b.1 体验对齐（Dify 像什么 / 不像什么）

| 对齐 Dify 运行态 | 本项目映射 | 明确不做（Dify 编辑器） |
|------------------|------------|-------------------------|
| 画布上的节点链 + 边 | Graphiti 6 asset 横向/分层 DAG | 拖拽改依赖、加删节点 |
| 节点状态色点/徽标 | checkpoint + run step 投影 | 节点内表单配置 |
| 点节点看执行结果 | `OutputDrawer` + GET outputs | 在节点上编辑 payload |
| 运行头：状态/耗时/重试 | 现有 Run header + 门禁重跑 | 多分支调试器全家桶 |
| 日志可折叠/分级 | Events +「显示 debug」 | 全量 engine 日志默认展开 |

**产品句**：像 Dify **workflow run 详情**，不是 Dify **workflow 编辑器**。

### 2b.2 技术栈（复用优先）

| 能力 | 选型 | 依据 |
|------|------|------|
| 画布 | 已有依赖 `@xyflow/react` ^12 | `package.json`；参考 `StarGraph.tsx` 用法，**不复用**人物关系布局 |
| 样式 | Tailwind + CSS 变量（`:root` dark 默认） | `web/src/index.css` |
| 卡片壳 | `SurfaceCard` | `web/src/components/pipeline/SurfaceCard.tsx` |
| 数据 | `@tanstack/react-query` + 现有 pipeline hooks | `usePipelineRuns/Checkpoints`、`useRunEvents` |
| 图标 | `lucide-react` | 与 PipelinePage 一致 |
| 路由壳 | `PageShell` + `NovelShellLayout` / Tabs | 保持四 Tab：工作流/谱系/列表/**运行详情** |

### 2b.3 运行详情信息架构（固定分区）

```text
┌─ Tabs ─────────────────────────────────────────────┐
│ 运行详情 active                                      │
├─ RunHeader ────────────────────────────────────────┤
│ runId · status · kind · chapter · duration · progress│
│ [重跑本章] + reason 文案 / queued 反馈                 │
├─ PipelineRunGraph（主视觉，类 Dify 画布）────────────┤
│  [node]→[node]→…  选中环  状态点  点击→开抽屉         │
├─（可选折叠）Checkpoint 摘要条 / 跳过资产提示 ────────┤
├─ EventsPanel ──────────────────────────────────────┤
│ 标题 Events(n) · Switch 显示 debug · 精简/全量列表   │
└─ OutputDrawer（右滑/侧栏，覆盖或 split）────────────┘
   节点名 · status · JSON/空态/截断 · 关闭
```

- **主路径**：Graph **替换**详情区视觉中心；旧 5 列 checkpoint 大卡片降为次要或折叠（避免与节点状态双份噪音）。
- **资产谱系 Tab** 仍为静态 lineage 卡片；**不**在本迭代改成编辑器。

### 2b.4 组件树（拟新增/改造）

| 组件 | 新/改 | 职责 |
|------|-------|------|
| `RunDetailView` | 改 | 组装 Header + Graph + Events + Drawer |
| `PipelineRunGraph` | 新 | ReactFlow：nodes/edges、fitView、禁止 connect |
| `PipelineAssetNode` | 新 | custom node：短名、status chip、error 摘要一行 |
| `OutputDrawer` | 新 | 只读 JSON / 空态 / truncated banner |
| `EventsPanel` | 新（从详情拆出） | debug switch + 行渲染 |
| `rerunReason` / `filterEvents` / `buildGraphFromCheckpoints` | 新 util | 纯函数，易测 |
| `useRunEvents` | 改 | 支持 `verbose` 重拉 |
| `pipelineApi` / types | 改 | outputs + events query + reason 字段 |

**ReactFlow 约束（只读）**

- `nodesDraggable={false}` `nodesConnectable={false}` `elementsSelectable={true}`
- 无 `onConnect`；`panOnDrag` + `zoom` 保留以便长链查看
- 布局：按 `GRAPHITI_INGEST_ASSET_KEYS` **从左到右**固定 x 间距（首版无需 dagre）；边 = asset parents∩本链
- 节点 `data`: `{ assetKey, label, status, outputId?, error?, isSelected }`

### 2b.5 UI 状态机（运行详情）

| 状态 | 条件 | 界面 |
|------|------|------|
| `idle` | 未选 run | 空态「未选择运行」；无重跑 |
| `loading_meta` | 有 runId，checkpoint/run 加载中 | Header skeleton；图画布 skeleton nodes |
| `streaming` | events streaming | 进度条/Spinner；节点随 STEP_* 更新（能推则推） |
| `ready` | events complete 或静态 | 全量可点节点 |
| `drawer_open` | 选中节点 | 右侧/抽屉产物 |
| `rerun_blocked` | can_rerun=false | 按钮 disabled + `reason_message` |
| `rerun_allowed` | can_rerun=true | 主按钮可点 |
| `rerun_queued` | POST 成功 queued | 琥珀提示 request/event_id |
| `events_debug_on` | switch on | verbose 列表 |
| `error` | stream/API 失败 | Alert + 可重试 |

**节点 status → 色（对齐现有 PipelinePage helper）**

| status | 点/边语义 | token 方向 |
|--------|-----------|------------|
| completed / success | 绿 | `--color-status-confirmed` / `nw-accent-green` |
| failed | 红 | `--color-danger` |
| running / queued | 蓝 accent | `--accent` 217 91% 60% |
| stale | 琥珀 | `--color-warning` / mystery |
| missing / skipped | 灰 muted | `--muted-foreground` |
| deleted | 红/灰删除态 | danger + 文案 |

### 2b.6 设计 Token（必须跟站内 dark 默认）

摘自 `web/src/index.css`（实现时用 `hsl(var(--…))`，禁止硬编码新色板）：

- 背景 `--background` 230 15% 7%；卡片 `--card`；边框 `--border`
- 主交互 `--accent` 217 91% 60%；成功 142 71% 45%；危险 0 84% 60%；警告 38 92% 50%
- 圆角 `--radius` 0.75rem；文案 primary/muted 已有
- 组件：`SurfaceCard` 边框+半透明表面；status pill 沿用 `statusBadgeClass` / `statusDotClass`

### 2b.7 关键交互规格

1. **重跑**：仅 graphiti+chapter；disabled 时 helper 必显（R7）；in_flight 不可点（R8）；成功且全 completed 不可点（R1/R14）。
2. **点节点**：有 `output_id` → 拉产物；无 → 抽屉空态「无持久化产物」（S10）。
3. **Debug**：默认 off；on → `verbose=true` 重拉或本地滤（与 §5 一致优先服务端）。
4. **Queued**：展示 `request_id`/`event_id`，`refetchRuns` 轮询直到出现新 run（R10）。
5. **截断**：抽屉顶栏 `truncated` banner；可选「请求完整」`full=1`（R11）。

### 2b.8 与 UX 变体关系

| 变体 | 落地关系 |
|------|----------|
| `canvas-primary` | **默认主实现**（图为主 + 底事件） |
| `split-detail-drawer` | 宽屏 Graph | Drawer 分栏；窄屏改为 overlay drawer |
| `events-debug-toggle` | EventsPanel 交互细则，并入主实现 |

PNG 任务（4.x）仅可视化确认，**不**另开技术栈。

## 3. 逻辑活动图

```mermaid
flowchart TD
  A[用户打开运行详情] --> B[加载 run + checkpoints + events]
  B --> C[渲染只读节点图与精简事件]
  C --> D{用户操作}
  D -->|查看节点| E[GET 产物 / 空态]
  D -->|开 debug| F[显示全量/ verbose 事件]
  D -->|点重跑| G{can_rerun?}
  G -->|否| H[按钮禁用 + reason 文案]
  G -->|是| I[POST /runs]
  I --> J{门禁通过?}
  J -->|否| K[4xx + reason_code]
  J -->|是| L[record_manual_retry + queued 反馈]
  L --> M[刷新 runs / 等待新 run_id]
```

## 4. 数据活动图

```mermaid
flowchart TD
  S[Chapter + GraphitiChangeEvent] --> V[source_trigger_version]
  V --> O[PipelineAssetOutput 按 asset 最新行]
  V --> R[Dagster run status 匹配分区]
  O --> C[checkpoint status: completed/stale/missing/...]
  R --> C
  C --> P[can_rerun + reason]
  C --> N[节点图 DTO: status + output_id]
  O --> Q[GET payload 截断预览]
  E[Dagster event log] --> F{verbose?}
  F -->|false| G[essential types]
  F -->|true| H[全量序列化]
  G --> UI[前端列表]
  H --> UI
  N --> UI
  Q --> UI
```

## 5. 接口协议

| 方法/路径 | 请求 | 响应 | 错误码/语义 | 兼容性 | 修改上下文 |
|-----------|------|------|-------------|--------|------------|
| `POST /api/pipeline/runs` | 现有 `{asset_kind, novel_id, chapter_number}`；**不接受 force** | 成功仍 `status=queued` + `event_id`；**新增** `allowed`/`reason_code`/`reason_message`（失败时） | `400` 参数；`403`/`409` 门禁拒绝（`RERUN_NOT_ALLOWED` / `RERUN_IN_FLIGHT`）；`404` 章不存在 | 兼容成功体；新增拒绝语义 | **R1/R7/R8/R14**：现状任意章节可 retry、成功 run 仍可点重跑；需服务端权威门禁 + 可展示 reason，禁止 force |
| `GET /api/pipeline/runs/{run_id}/events?verbose=false` | `verbose` 默认 `false` | NDJSON `PipelineEvent`；默认只 essential | `404`/error event | **兼容**：默认变少；`verbose=true` 恢复旧行为 | **R4/R13**：`_serialize_event_record` 全量吐 ENGINE/LOG，前端无过滤导致「All events」噪音；默认 essential，debug 开 verbose |
| `GET /api/pipeline/outputs/{output_id}` | path id | `{id, novel_id, chapter_number, dagster_asset_key, serializer, schema_version, payload_hash, payload, truncated, total_bytes?}` | `404`；`403` 无小说权限 | **新接口** | **R2/R11/R12**：checkpoint 仅有 output 元数据、IO Manager 已落 `payload_json` 但无读 API；节点抽屉要看产物且需鉴权/截断 |
| `GET /api/pipeline/outputs?novel_id&chapter_number&asset_key` | query 三元组 | 同上（解析最新匹配 output） | 同上 | **新接口**（二选一实现，推荐同时支持 id 与 query） | **R2/§2b**：前端点节点时常有 asset_key+章节、未必先持有 output_id；query 形态避免二次查找 |
| `GET /api/pipeline/runs` / checkpoints | 现有 | **可选扩展** `run_graph` 或前端本地拼：`nodes[{key,status,output_id,error}]` + `edges` 来自 `/assets` | — | 兼容；字段 additive | **R3/§2b 类 Dify 画布**：详情页要以节点状态链展示；可后端 additive 或前端用 `/assets`+checkpoints 拼，降低首版后端压力 |

**重跑允许集合（服务端权威）**

| 条件 | 允许 | reason_code |
|------|------|-------------|
| asset_kind ≠ graphiti / 缺 chapter | 否 | `UNSUPPORTED` |
| 章级 run 为 queued/running（匹配当前 source version） | 否 | `RERUN_IN_FLIGHT` |
| 任一 checkpoint ∈ {failed, missing, stale} 或 run failure | 是 | — |
| 全部 completed 且无失败 run | 否 | `RERUN_NOT_ALLOWED` |
| deleted | 否 | `CHAPTER_DELETED` |

**Essential event types（默认）**：`STEP_START`, `STEP_SUCCESS`, `STEP_FAILURE`, `ASSET_MATERIALIZATION`, `RUN_START`, `RUN_SUCCESS`, `RUN_FAILURE`, `type=error`；以及 `level` ∈ {ERROR, CRITICAL} 的 LOG。其余仅 `verbose=true`。

**产物截断**：JSON `payload` 序列化后超过阈值（建议 256KiB 响应上限）则 `truncated=true` 并截断字符串/数组深度；完整体可同接口 `?full=1` 或后续 download（P1 可先 full 仅小 payload）。

## 6. 逻辑细节矩阵

| 函数/方法 | 入参 | 响应/副作用 | 方法级注释（职责·约束·不变量） | 文件 | 修改上下文 |
|-----------|------|-------------|-------------------------------|------|------------|
| `evaluate_graphiti_rerun` | `db, novel_id, chapter_number, instance?` | `{allowed: bool, reason_code?, reason_message?, checkpoint_summary?}` | 唯一门禁；不写库；成功全 completed ⇒ false | `app/core/graphiti/rerun_policy.py`（新） | **R1/R8/R14**：门禁逻辑从 API/UI 散落收敛；复用 `graphiti_native_state_summary` 的 failed/missing/stale，避免只看 run 绿标 |
| `trigger_run` | body + user | 200 queued / 4xx | 先 `evaluate_*` 再 `record_manual_retry`；无 force | `app/api/pipeline.py` | 现状直接 `record_manual_retry` 无校验；对齐 R9 仅 graphiti 章节，拒绝时返回 reason 供 UI（R7） |
| `get_run_events` | `run_id, verbose=False` | NDJSON stream | 过滤在 serialize 后；verbose 透传全量 | `app/api/pipeline.py` | **R4**：默认 essential 减噪；debug 开 `verbose=true` 恢复排障能力，兼容旧全量消费者 |
| `_serialize_event_record` | record | dict\|None | 保持字段；过滤层外置 | `app/api/pipeline.py` | 不在此函数掺业务过滤，避免与 verbose 开关缠死；过滤上移 get_run_events |
| `get_pipeline_output` | `output_id` 或 scope keys | payload DTO | 校验 novel 归属/用户可见；只读 | `app/api/pipeline.py` | **R2/R12**：补读路径；禁止跨 novel 读 payload；支撑类 Dify「点节点看结果」 |
| `load_output_payload` | `db, output_id` | row + json | 不写；blob 若有则拒绝或转 json | helper | IO Manager 已写 `PipelineAssetOutput`；抽取加载避免 API 层直接堆 SQL |
| `build_run_graph_nodes` | checkpoint_summary + asset parents | nodes/edges | 顺序=`GRAPHITI_INGEST_ASSET_KEYS`；边来自 asset graph 子集 | domain 或 API | **R3/§2b**：详情从 checkpoint 网格升级为可点节点链；数据形状供 xyflow |
| `canRerunSelected` / `rerunReason` | run + checkpoints | bool + message | 与后端 code 对齐文案；仅 UI 预检 | `PipelinePage.tsx` | 现状 `canRerunSelected` 只校验 id 字段；需与 reason_code 文案表对齐，服务端仍最终裁决 |
| `filterEvents(events, debug)` | list, flag | list | 无 debug 时 essential；有则全量 | FE util | 本地兜底过滤（流式已到前端时切换 debug 不必重拉）；集合与后端 essential 一致 |
| `useRunEvents` | runId, verbose | stream | 切换 verbose 可重拉或本地滤 | hook | 现 hook 无 verbose；对接 §5 query 与 EventsPanel 开关 |
| `PipelineRunGraph` | nodes, onSelect | xyflow view | 只读；点节点打开产物 | 新组件 | **§2b 类 Dify 运行态**：复用 `@xyflow/react`，禁 connect/drag 改边；非 StarGraph 业务复用 |
| `OutputDrawer` | outputId\|null | UI | 空态/截断/JSON | 新组件 | **R2/R11/S10**：元数据不够；无产物空态、大 JSON 截断 banner |

## 7. 测试四维（摘要）

1. **单测**：`evaluate_graphiti_rerun` 矩阵（success+all completed / stale / failed / in_flight / missing）；event filter 集合；output 404/归属。
2. **Mock**：API testclient：POST 拒绝/接受；GET events 默认条数 < verbose；GET output 截断标志；FE vitest：按钮 disabled 文案、filter toggle。
3. **远端真调**：可选连真实 DagsterInstance 抽一条 historical run 的 events（CI 可 skip）。
4. **服务启动后**：手工/ e2e：第 N 章成功禁用重跑；制造 stale/fail 可点；抽屉见 payload；debug 开关条数变化。

## 8. 风险与开放问题（≤5）

1. **run 成功 + 全 stale**：按 R1 允许重跑 — 产品需在文案标明「数据已失效」。
2. **queued 无 run_id**：R10 依赖 sensor；UI 只能展示 request/event_id 轮询 runs。
3. **大 payload**：截断阈值需可配置，避免 OOM。
4. **事件默认过滤**是否服务端做：本 plan 选 **服务端默认 + 前端开关重拉 verbose**（Q1 定稿）。
5. **节点图 DTO**：可前端用 `/assets`+checkpoints 拼装以减小后端；后端 additive 字段可选。

## 9. 执行模式（HARD STOP 选项）

设计与本 plan 审批通过后，写代码前须选择：

1. **Agent Teams** — 前后端并行  
2. **Codex** — 后端优先实现  
3. **Claude** — 本会话直接改  

**当前 HARD STOP**：请审批本 `plan.md`（及层 B `tasks.md`）。  
**UX PNG（tasks 4.x）**：不阻塞本审批；image API 恢复后再跑。
