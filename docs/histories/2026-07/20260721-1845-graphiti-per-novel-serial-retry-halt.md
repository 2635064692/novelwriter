## [2026-07-21 18:45] | Task: Graphiti per-novel 串行/并行 + 重试熔断 + 续写门禁

### 🤖 Execution Context

- **Agent ID**: `team graphiti-serial-halt` (backend-gate / backend-api / frontend-studio / lead)
- **Base Model**: `sonnet[1m]` + Agent Teams
- **Runtime**: Claude Code / HAPI

### 📥 User Query

> Graphiti 同 novel 串行/跨 novel 真并行 + RetryPolicy 熔断 + 最新章 ingest 禁续写；plan 批准；UX V1 `studio-inline-banner`；跳过生图；Agent Teams 并行实施。

### 🛠 Changes Overview

**Scope:** `dagster_pipeline/`, `app/core/graphiti/`, `app/api/`, `web/src/`, `dagster.yaml`, docs

**Key Actions:**

- **[Gate v2]**: `graphiti_run_gate.py` multi-novel `blocked_novels` block/clear
- **[Sensor]**: 分槽 active、公平 cursor、多 novel emit、`graphiti_failure_gate_sensor`
- **[Jobs]**: ingest+delete `RetryPolicy(max_retries=3)`；`max_concurrent_runs` 默认 3
- **[Continue]**: `assert_continue_allowed` + 409；novel/dashboard `graphiti_halt`
- **[UI V1]**: ContinuationSetup 顶栏横幅 + CTA disabled + Pipeline 入口
- **[Manual retry]**: `record_manual_retry` / pipeline 清闸

### 🧠 Design Intent (Why)

全局串行与全局闸与「跨 novel 并行」矛盾；熔断须 per-novel；续写须在错误最新 ingest 上下文上硬禁，API+UI 双保险。

### 📁 Files Modified

- `dagster_pipeline/graphiti_run_gate.py` (new)
- `dagster_pipeline/graphiti_sensors.py`, `graphiti_jobs.py`, `all_defs.py`, `definitions.py`
- `app/core/graphiti/continue_gate.py`, `change_events.py`
- `app/api/novels.py`, `pipeline.py`, `dashboard.py`, `app/schemas.py`
- `web/src/types/api.ts`, `lib/graphitiHalt.ts`, ContinuationSetup/Results, NovelStudioPage, i18n, tests
- `dagster.yaml`, `scripts/selfhost_entrypoint.sh`
- `docs/runbooks/dagster-native-orchestration.md`, `docs/RELIABILITY.md`, this history

### ✅ Verification

- `.venv` pytest: `test_continue_gate` + gate/sensor/change_events 相关 **37 passed**
- 全量 Compose 双 novel 真并行联调：运维侧按 runbook 在 daemon 存活环境验收（任务 4.2 检查项）
