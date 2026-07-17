# dagster_pipeline — Dagster workflows

Contains:

1. a partitioned Graphiti chapter-ingest workflow driven by a durable outbox
   sensor and Dagster daemon
2. a writer-context retrieval workflow that uses Graphiti to assemble
   continuation context through Dagster

> **Status:** Graphiti native-orchestration migration is implemented behind
> rollback-safe feature flags.
>
> - Default mode remains `GRAPHITI_TRIGGER_MODE=background`.
> - `sensor-shadow` records/consumes outbox changes without submitting runs.
> - `sensor` makes the daemon sensor the automatic ingest entry and disables
>   the legacy Graphiti `BackgroundTasks` / `DerivedAssetJob` trigger.
> - `window-index` 的 Dagster PoC assets/jobs 已移除；应用层真实
>   `app/core/indexing/*` 能力仍保留，但不再通过 `dagster_pipeline/`
>   暴露为 Dagster 资产工作流。

## What it demonstrates

### Graphiti chapter-ingest workflow

| Concept | Where |
|---------|-------|
| DB-backed chapter source resource | `graphiti_resources.py` — `SessionFactoryGraphitiChapterSource` |
| LLM-backed chapter summary resource | `graphiti_summary_resources.py` — `LiveGraphitiChapterSummarizer` |
| DB-backed chapter summary store | `graphiti_summary_resources.py` — `SessionFactoryGraphitiChapterSummaryStore` |
| LLM-backed extractor resource | `graphiti_resources.py` — `LiveGraphitiExtractor` |
| LLM-backed writer resource | `graphiti_resources.py` — `LiveGraphitiEpisodeWriter` |
| SDA lineage | `graphiti_assets.py` — `graphiti_source_chapters -> {chapter_summary_payload, graphiti_episode_requests -> chapter_graph_payload -> graphiti_ingest_result} -> graphiti_ingest_status` |
| Job | `graphiti_jobs.py` — `graphiti_ingest_job`, `graphiti_prepare_job` |
| Partitions | `graphiti_partitions.py` — named dynamic keys `v1:{novel_id}:{chapter_number}` |
| Change discovery | `graphiti_sensors.py` — independent shadow/active `event_id` cursors |
| Durable outputs | `io_managers.py` — partition + canonical source-version addressing |
| Deployment | `dagster.yaml`, `workspace.yaml`, Compose code-server + daemon |

### Writer-context workflow

| Concept | Where |
|---------|-------|
| Retrieval asset | `graphiti_assets.py` — `writer_context_asset` |
| Resource | `graphiti_resources.py` — `GraphitiServiceResource`, `WriterContextInputResource` |
| Job | `graphiti_jobs.py` — `writer_context_job` |

This workflow is used by `app/core/context_assembly.py::assemble_writer_context_via_dagster`
and shares the same IOManager binding helper as the rest of the pipeline
viewer integration. Unlike ingest, this retrieval path runs with an ephemeral
Dagster instance and does not persist run history.

The Graphiti workflow recreates Dify's chapter-summary branch (node
`1751013956619`) as a SQL-backed `chapter_summary_payload` asset that updates
`chapters.summary`, while keeping the removed vector branch out of scope. It
mirrors the in-scope extraction path:

`chapter text -> chapter summary update (chapter_summary_payload) -> LLM entity/relation extraction (chapter_graph_payload) -> Graphiti persistence (graphiti_ingest_result) -> status`

`chapter_graph_payload` is the independent extraction asset: it calls the
LLM, parses the `entity`/`relation` JSON output, preserves the raw response,
and captures parse errors. `graphiti_ingest_result` skips any chapter with
a non-null `parse_error`, writing only valid structured payloads into Graphiti.

#### Durable outputs and compatibility resume

Single-chapter Graphiti runs now persist asset outputs in the application DB via
`GraphitiDBIOManager`:

- Native sensor runs address `PipelineAssetOutput` by
  `(asset_kind, dagster_asset_key, partition_key, data_version)`.
- The source `DataVersion` and sensor `source_trigger_version` use one canonical
  algorithm covering chapter identity/content plus configured parser/prompt/model
  versions.
- Native sensor runs do not write `PipelineAssetCheckpoint`; Dagster history
  owns execution state. The compatibility `run_pipeline()` path still supports
  checkpoint-based suffix resume while rollback remains available.
- Reads use the new key first and fall back to the legacy fingerprint during
  migration; retention no longer depends on checkpoint `output_id`.

The compatibility path means a retry after `chapter_graph_payload` fails can reuse
`graphiti_source_chapters`, `chapter_summary_payload`, and
`graphiti_episode_requests`, while a retry after `graphiti_ingest_result` fails
can reuse the LLM-produced
`chapter_graph_payload` and avoid another LLM call. Chapter content changes call
`mark_chapter_graph_stale()`, which marks existing Graphiti checkpoints stale so
old outputs are not reused.

`definitions.py:defs` 与 `all_defs.get_definitions()` 现在都只聚合 active
Graphiti ingest + writer-context workflows。Test-only fake resources live
under `tests/dagster_pipeline/test_graphiti_pipeline.py`.

## Deployment and run modes

```bash
./scripts/setup_python_env.sh
.venv/bin/dagster definitions validate -m dagster_pipeline.definitions
docker compose up -d scngs-api dagster-code-server dagster-daemon
```

The lockfile pins a compatible Dagster/gRPC/protobuf set. API, code-server, and
daemon mount the same Dagster home/storage. Change `GRAPHITI_TRIGGER_MODE` only
after applying Alembic migration 043 and validating the shadow sensor.

State projection is separately controlled by
`PIPELINE_ASSET_STATE_SOURCE=legacy|dual|dagster`. Keep `legacy` or `dual`
through the observation window.

### Cutover runbook

1. **Prepare without changing traffic**

   ```bash
   alembic upgrade head
   docker compose up -d scngs-api dagster-code-server dagster-daemon
   docker compose ps
   docker compose exec dagster-daemon \
     dagster sensor list -w /app/workspace.yaml -l novelwriter
   ```

   Keep:

   ```dotenv
   GRAPHITI_TRIGGER_MODE=background
   GRAPHITI_NATIVE_PARTITIONS_ENABLED=false
   PIPELINE_ASSET_STATE_SOURCE=legacy
   ```

2. **Shadow observation**

   Set `GRAPHITI_TRIGGER_MODE=sensor-shadow`,
   `GRAPHITI_NATIVE_PARTITIONS_ENABLED=true`, and
   `PIPELINE_ASSET_STATE_SOURCE=dual`; recreate the three services so all
   processes read the same environment, then explicitly start the stopped-by-
   default shadow sensor:

   ```bash
   docker compose up -d --force-recreate \
     scngs-api dagster-code-server dagster-daemon
   docker compose exec dagster-daemon \
     dagster sensor start -w /app/workspace.yaml -l novelwriter \
     graphiti_change_shadow_sensor
   ```

3. **Active sensor cutover**

   Before starting the active sensor, explicitly decide whether its independent
   cursor should replay the accumulated outbox or be seeded to an approved
   `event_id`. Then set `GRAPHITI_TRIGGER_MODE=sensor`, recreate services, stop
   the shadow sensor, and start `graphiti_change_sensor`.

   ```bash
   docker compose exec dagster-daemon \
     dagster sensor stop -w /app/workspace.yaml -l novelwriter \
     graphiti_change_shadow_sensor
   docker compose exec dagster-daemon \
     dagster sensor start -w /app/workspace.yaml -l novelwriter \
     graphiti_change_sensor
   ```

4. **State-source cutover**

   Keep `PIPELINE_ASSET_STATE_SOURCE=dual` until the execution plan's 7-day /
   1,000-event consistency gates pass. Only then change it to `dagster`.

5. **Rollback**

   Stop the active sensor, restore `GRAPHITI_TRIGGER_MODE=background`,
   `GRAPHITI_NATIVE_PARTITIONS_ENABLED=false`, and
   `PIPELINE_ASSET_STATE_SOURCE=legacy`, then recreate the services. Outbox
   records and Dagster history are retained for a later retry.

Sensors are intentionally declared `STOPPED`; changing an environment flag does
not start or stop them. Never run the shadow and active sensors as equivalent
production triggers without an explicit cutover decision.

## Test

```bash
./scripts/uv_run.sh pytest -q tests/dagster_pipeline tests/graphiti

# Real Graphiti validation (requires .env Graphiti/Neo4j config)
uv run pytest tests/dagster_pipeline/test_graphiti_pipeline.py -q -m network
```

## Live resource wiring

The default code-server definitions bind:

- `graphiti_chapter_source=SessionFactoryGraphitiChapterSource(...)`
- `graphiti_chapter_summarizer=LiveGraphitiChapterSummarizer()`
- `graphiti_chapter_summary_store=SessionFactoryGraphitiChapterSummaryStore(...)`
- `graphiti_extractor=LiveGraphitiExtractor()`
- `graphiti_episode_writer=LiveGraphitiEpisodeWriter()`

Resources initialize DB/LLM/Neo4j connections lazily at execution time. The
live writer reloads `.env`-backed settings during setup and therefore uses
the configured `GRAPHITI_LLM_MODEL` / `GRAPHITI_LLM_SMALL_MODEL`. In the current
repo `.env`, this is expected to be `deepseek-v4-flash`.
