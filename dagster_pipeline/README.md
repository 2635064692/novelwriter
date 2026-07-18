# dagster_pipeline — Dagster workflows

This package contains a partitioned Graphiti chapter-ingest workflow and a
writer-context retrieval workflow.

Graphiti M7 is the terminal architecture: `graphiti_change_sensor` is the only
automatic ingest entry. FastAPI writes chapter create/update/delete/retry
events to `graphiti_change_events`; it does not enqueue a Graphiti
`DerivedAssetJob` or run Graphiti through `BackgroundTasks`.

## Graphiti chapter ingest

| Concept | Implementation |
| --- | --- |
| DB source | `SessionFactoryGraphitiChapterSource` |
| Summary | `LiveGraphitiChapterSummarizer` + SQL summary store |
| Extraction / write | `LiveGraphitiExtractor` / `LiveGraphitiEpisodeWriter` |
| Assets | six assets ending at `graphiti_ingest_status` |
| Job | named partitioned `graphiti_ingest_job` |
| Partition | `v1:{novel_id}:{chapter_number}` |
| Trigger | `graphiti_change_sensor`, monotonic `event_id` cursor |
| Version | canonical `source_trigger_version` used as Dagster `DataVersion` |
| Durable output | `PipelineAssetOutput`, partition + data-version addressed |
| State | Dagster runs/materializations + durable output projection |

`PipelineAssetCheckpoint`, checkpoint resume planning, the shadow sensor and
Graphiti-specific `DerivedAssetJob` scheduling were removed in M7. A retry
reruns the complete named job. Durable outputs remain available for Dagster IO
and state/audit projection, but no longer control asset selection.

The generic `DerivedAssetJob` infrastructure remains for non-Graphiti
workflows such as `window_index`.

## Deployment

```bash
./scripts/setup_python_env.sh
alembic upgrade head
.venv/bin/dagster definitions validate -m dagster_pipeline.definitions
docker compose up -d scngs-api dagster-code-server dagster-daemon
docker compose exec dagster-daemon \
  dagster sensor list -w /app/workspace.yaml -l novelwriter
```

The sensor is declared `RUNNING`, so a new persistent Dagster instance enables
the only automatic ingest path without a separate manual start step. Deployment
acceptance must still verify that `graphiti_change_sensor` is running.
API, code-server and daemon must share the application database and persistent
Dagster home/storage.

### M7 backup and restore

Before migration 044:

1. stop `graphiti_change_sensor`;
2. back up the application database and record the backup identifier;
3. verify the backup contains `pipeline_asset_checkpoints`,
   `pipeline_asset_outputs` and `graphiti_change_events`;
4. apply `alembic upgrade 044`;
5. verify the checkpoint table is absent and durable output rows remain;
6. restart the sensor if it was explicitly stopped, verify `RUNNING`, and process
   a create/update/retry smoke event.

`alembic downgrade 043` recreates only the old checkpoint **schema**. It cannot
recover dropped checkpoint rows. A data rollback requires restoring the
pre-044 database backup and redeploying the pre-M7 application.

## Validation

```bash
./scripts/uv_run.sh pytest -q \
  tests/dagster_pipeline \
  tests/graphiti \
  tests/test_pipeline_api.py \
  tests/test_chapter_crud.py \
  tests/test_migration_044_drop_pipeline_asset_checkpoints.py
```

The local live suite uses real SQLite, outbox/session sources, Dagster
instances, named jobs, sensor evaluation and durable IO, with deterministic
in-memory LLM/Neo4j fakes.

For an opt-in external-service validation, populate the repository `.env`
with Graphiti Neo4j, LLM and embedder settings, then run:

```bash
./scripts/uv_run.sh pytest -q -m network \
  tests/dagster_pipeline/test_native_orchestration_real_live.py
```

This suite uses a temporary SQLite database and a reconstructable code
location. It executes a real sensor daemon iteration, dynamic partition
registration, `submit_run`, synchronous coordinator/launcher and the production
named partitioned job. It calls the configured LLM/embedder and Neo4j services,
uses a unique novel/group/episode namespace, and removes the test episode in
`finally`. Never commit the real `.env`.

The daemon test intentionally uses Dagster 1.13.13 internal test/daemon APIs;
run it as an upgrade compatibility gate whenever the pinned Dagster version
changes.
