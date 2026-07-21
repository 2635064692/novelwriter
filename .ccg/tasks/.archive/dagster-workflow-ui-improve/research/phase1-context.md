# Phase 1 Context — Dagster Workflow UI

Date: 2026-07-20
Branch: develop-dagster-native

## Key files

| Area | Path |
|------|------|
| Run detail UI | `web/src/pages/PipelinePage.tsx` (`RunDetailView`, ~L393–823) |
| Event stream hook | `web/src/hooks/pipeline/useRunEvents.ts` |
| Trigger rerun | `web/src/hooks/pipeline/useTriggerPipelineRun.ts` |
| API client | `web/src/services/pipelineApi.ts` |
| Types | `web/src/types/pipeline.ts` |
| Pipeline API | `app/api/pipeline.py` |
| Manual retry outbox | `app/core/graphiti/change_events.py` `record_manual_retry` |
| Checkpoint projection | `app/core/graphiti/asset_state.py` `graphiti_native_state_summary` |
| Durable payloads | `dagster_pipeline/io_managers.py` + `PipelineAssetOutput` |
| Asset key order | `app/core/graphiti/output_protocol.py` `GRAPHITI_INGEST_ASSET_KEYS` |
| Existing React Flow | `web/src/components/world-model/relationships/StarGraph.tsx` (`@xyflow/react`) |
| UX prototypes | `ux/pipeline-viewer/prototype.html`, `web/ux/pipeline/index.html` |

## API surface today

- `GET /api/pipeline/assets` — static lineage nodes (parents/children), no run status
- `GET /api/pipeline/jobs` — job cards
- `GET /api/pipeline/runs` — runs + optional `asset_checkpoints` enrichment
- `GET /api/pipeline/checkpoints?novel_id&chapter_number`
- `GET /api/pipeline/runs/{run_id}/events` — NDJSON full event log (no filter)
- `POST /api/pipeline/runs` — always `record_manual_retry` → status `queued`; **no run-status gate**

**Missing:** `GET` durable asset output payload by `output.id` / partition+asset_key.

## Issue mapping

### 1. Rerun when not failed

- Frontend `canRerunSelected` only checks novel_id / asset_kind / chapter_number — **not** run status or checkpoint failed/stale/missing.
- Backend `trigger_run` also has **no** “only failed” policy; any chapter can enqueue retry.
- Copy says “默认从失败/缺失 checkpoint 续跑” but UI still shows 重跑 on SUCCESS (matches screenshot).

Desired product rule (from user): **未失败不允许重跑** → need explicit gate + optional force path later.

### 2. Node outputs not viewable

- Checkpoint cards show serializer/version/hash only (`output.id`, no body).
- “Outputs” section only shows ASSET_MATERIALIZATION **metadata**, not `payload_json`.
- DB has full payload via IO manager; no read API for UI.

### 3. Dify-like node canvas

- Run detail = header + checkpoint grid + flat events — not node graph with per-node result panel.
- Asset lineage tab = card grid, not edges canvas.
- `@xyflow/react` already depended; only used by world-model `StarGraph` (entity star layout) — **reusable dependency, not reusable workflow node kit**.
- No Dify-style workflow editor component in repo.

### 4. Noisy events

- `_serialize_event_record` emits every Dagster event type (ENGINE_*, LOG, HANDLED_OUTPUT, …).
- Frontend renders full list; no default filter; `level` present but unused for hide-debug.

## Recommended direction (summary)

1. Product gate: disable rerun unless failed/stale/missing (or last_failed_asset); optional force later.
2. Add payload read API + drawer/modal in node detail.
3. Run-scoped asset DAG with `@xyflow/react` + custom node (status/result), driven by `asset_order` + parents from `/assets` + checkpoint/event status — do not fork Dify.
4. Event tiers: default essential (STEP_*, ASSET_MATERIALIZATION, failure/logs ERROR); toggle “显示 debug”.
