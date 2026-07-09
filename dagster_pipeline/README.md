# dagster_pipeline — Dagster workflows

Contains:

1. the original window-index PoC for the Graphiti/Dagster selection review
   (`docs/design-docs/graphiti-dagster-evaluation.md`)
2. a Graphiti chapter-ingest workflow that exercises real LLM-backed graph
   extraction through Dagster's in-process materialize path

> **Status:** mixed experimental scaffold.
>
> - The window-index track is still a PoC validating the selection review.
> - The Graphiti chapter-ingest track is the first business-facing Dagster
>   workflow in this repo, but it still runs only via in-process materialize
>   and remains decoupled from the FastAPI runtime.

## What it demonstrates

### Window-index PoC

Mapping to the Dagster concepts enumerated in design-doc §3.2:

| Concept | Where |
|---------|-------|
| Software-Defined Asset (`@asset`) | `assets.py` — `raw_chapters -> window_index -> index_summary` |
| Resource (`ConfigurableResource`) | `resources.py` — `ChapterSource` (in-memory + session-factory variants) |
| IOManager (`ConfigurableIOManager`) | `resources.py` — `InMemoryIOManager` |
| Job (`define_asset_job`) | `jobs.py` — `full_index_job`, `index_only_job` |
| Schedule (`ScheduleDefinition`) | `jobs.py` — `nightly_index_schedule` |
| Definitions (top-level aggregate) | `definitions.py` — `defs` |

The `window_index` asset reuses `app.core.indexing.build_window_index_artifacts`
as its computation kernel — the same pure function the live
`WINDOW_INDEX_JOB_ADAPTER.build` invokes — so the PoC exercises Dagster's
SDA model against the project's real derived-asset logic, not a stub.

### Graphiti chapter-ingest workflow

| Concept | Where |
|---------|-------|
| DB-backed chapter source resource | `graphiti_resources.py` — `SessionFactoryGraphitiChapterSource` |
| LLM-backed extractor resource | `graphiti_resources.py` — `LiveGraphitiExtractor` |
| LLM-backed writer resource | `graphiti_resources.py` — `LiveGraphitiEpisodeWriter` |
| SDA lineage | `graphiti_assets.py` — `graphiti_source_chapters -> graphiti_episode_requests -> chapter_graph_payload -> graphiti_ingest_result -> graphiti_ingest_status` |
| Job | `graphiti_jobs.py` — `graphiti_ingest_job`, `graphiti_prepare_job` |

The Graphiti workflow does **not** recreate Dify's removed vector/summary
branches. It mirrors Dify's in-scope extraction path:

`chapter text -> LLM entity/relation extraction (chapter_graph_payload) -> Graphiti persistence (graphiti_ingest_result) -> status`

`chapter_graph_payload` is the independent extraction asset: it calls the
LLM, parses the `entity`/`relation` JSON output, preserves the raw response,
and captures parse errors. `graphiti_ingest_result` skips any chapter with
a non-null `parse_error`, writing only valid structured payloads into Graphiti.

#### Asset-level resume checkpoints

Single-chapter Graphiti runs now persist asset outputs in the application DB via
`GraphitiDBIOManager`:

- `PipelineAssetOutput` stores JSON-serialized outputs for each
  `(novel_id, asset_kind, chapter_number, dagster_asset_key, input_fingerprint)`.
- `PipelineAssetCheckpoint` stores the latest per-asset status and output link.
- `run_pipeline(..., chapter_number=N)` passes all 5 asset definitions to
  Dagster and uses `selection=` to materialize only the suffix after the first
  missing/failed asset.

This means a retry after `chapter_graph_payload` fails can reuse
`graphiti_source_chapters` and `graphiti_episode_requests`, while a retry after
`graphiti_ingest_result` fails can reuse the LLM-produced
`chapter_graph_payload` and avoid another LLM call. Chapter content changes call
`mark_chapter_graph_stale()`, which marks existing Graphiti checkpoints stale so
old outputs are not reused.

Unlike the window-index PoC, the Graphiti workflow intentionally has **no
default InMemory placeholder resources in production code** and is **not**
registered on the default `defs` object. Callers must build it explicitly via
`build_graphiti_definitions(...)`. Test-only fake resources live under
`tests/dagster_pipeline/test_graphiti_pipeline.py`.

## Run

```bash
# Resolve environment (dagster is in the dev group)
uv sync

# Materialize the full asset graph in-process (no daemon). Uses the default
# empty in-memory chapter source; override resources for real data.
uv run python -c "from dagster import materialize; \
  from dagster_pipeline.assets import raw_chapters, window_index, index_summary; \
  print(materialize([raw_chapters, window_index, index_summary]).success)"

# Materialize the Graphiti ingest workflow by explicitly binding real resources.
# Example shape only — in application code these should come from a DB engine
# and the live Graphiti service.
uv run python -c "from sqlalchemy import create_engine; \
  from dagster import materialize; \
  from dagster_pipeline.definitions import build_graphiti_definitions; \
  from dagster_pipeline.graphiti_assets import graphiti_source_chapters, graphiti_episode_requests, graphiti_ingest_result, graphiti_ingest_status; \
  from dagster_pipeline.graphiti_resources import SessionFactoryGraphitiChapterSource, LiveGraphitiEpisodeWriter, make_session_factory; \
  engine = create_engine('sqlite:///example.db'); \
  graphiti_defs = build_graphiti_definitions(\
    graphiti_chapter_source=SessionFactoryGraphitiChapterSource(session_factory=make_session_factory(engine), novel_id=1, chapter_number=1), \
    graphiti_episode_writer=LiveGraphitiEpisodeWriter()); \
  print(materialize([graphiti_source_chapters, graphiti_episode_requests, graphiti_ingest_result, graphiti_ingest_status], resources=graphiti_defs.resources).success)"
```

> **Note on `dagster dev` UI.** The Dagster gRPC code-server (`dagster dev`,
> `dagster definitions validate`) currently fails in this environment due to a
> protobuf runtime/gencode mismatch (protobuf 6.x vs. Dagster 1.13 gencode).
> This does **not** affect the in-process `materialize` path, which is what
> the unit tests exercise. If the UI is needed later, pin `protobuf<6` or
> upgrade Dagster once it ships protobuf-6-compatible gencode.

## Test

```bash
uv run pytest tests/dagster_pipeline/ -q

# Real Graphiti validation (requires .env Graphiti/Neo4j config)
uv run pytest tests/dagster_pipeline/test_graphiti_pipeline.py -q -m network
```

## Wiring against the live DB (future)

Swap the default `InMemoryChapterSource` for `SessionFactoryChapterSource`,
passing a `session_factory` built from the app's SQLAlchemy engine and the
target `novel_id`. The asset graph is unchanged; only the resource binding
at the `Definitions` boundary moves. This mirrors the
`session_factory: Callable[[], Session]` contract already used by
`app.core.derived_assets.jobs.DerivedAssetJobAdapter`.

For real Graphiti ingestion, bind:

- `graphiti_chapter_source=SessionFactoryGraphitiChapterSource(...)`
- `graphiti_episode_writer=LiveGraphitiEpisodeWriter()`

The live writer reloads `.env`-backed settings during setup and therefore uses
the configured `GRAPHITI_LLM_MODEL` / `GRAPHITI_LLM_SMALL_MODEL`. In the current
repo `.env`, this is expected to be `deepseek-v4-flash`.
