# dagster_pipeline — Dagster workflows

Contains:

1. a Graphiti chapter-ingest workflow that exercises real LLM-backed graph
   extraction through Dagster's in-process materialize path
2. a writer-context retrieval workflow that uses Graphiti to assemble
   continuation context through Dagster

> **Status:** Graphiti-focused workflow scaffold.
>
> - The Graphiti chapter-ingest track is the first business-facing Dagster
>   workflow in this repo, but it still runs only via in-process materialize
>   and remains decoupled from the FastAPI runtime.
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

#### Asset-level resume checkpoints

Single-chapter Graphiti runs now persist asset outputs in the application DB via
`GraphitiDBIOManager`:

- `PipelineAssetOutput` stores JSON-serialized outputs for each
  `(novel_id, asset_kind, chapter_number, dagster_asset_key, input_fingerprint)`.
- `PipelineAssetCheckpoint` stores the latest per-asset status and output link.
- `run_pipeline(..., chapter_number=N)` passes all 6 asset definitions to
  Dagster and uses `selection=` to materialize only the suffix after the first
  missing/failed asset.

This means a retry after `chapter_graph_payload` fails can reuse
`graphiti_source_chapters`, `chapter_summary_payload`, and
`graphiti_episode_requests`, while a retry after `graphiti_ingest_result` fails
can reuse the LLM-produced
`chapter_graph_payload` and avoid another LLM call. Chapter content changes call
`mark_chapter_graph_stale()`, which marks existing Graphiti checkpoints stale so
old outputs are not reused.

`definitions.py:defs` 与 `all_defs.get_definitions()` 现在都只聚合 active
Graphiti ingest + writer-context workflows。Test-only fake resources live
under `tests/dagster_pipeline/test_graphiti_pipeline.py`.

## Run

```bash
# Resolve environment (dagster is in the dev group)
uv sync

# Materialize the Graphiti ingest workflow by explicitly binding real resources.
# Example shape only — in application code these should come from a DB engine
# and the live Graphiti service.
uv run python -c "from sqlalchemy import create_engine; \
  from dagster import materialize; \
  from dagster_pipeline.definitions import build_graphiti_definitions; \
  from dagster_pipeline.graphiti_assets import graphiti_source_chapters, chapter_summary_payload, graphiti_episode_requests, graphiti_ingest_result, graphiti_ingest_status; \
  from dagster_pipeline.graphiti_resources import SessionFactoryGraphitiChapterSource, LiveGraphitiExtractor, LiveGraphitiEpisodeWriter, make_session_factory; \
  from dagster_pipeline.graphiti_summary_resources import SessionFactoryGraphitiChapterSummaryStore, LiveGraphitiChapterSummarizer; \
  engine = create_engine('sqlite:///example.db'); \
  source = SessionFactoryGraphitiChapterSource(novel_id=1, chapter_number=1); \
  source._session_factory = make_session_factory(engine); \
  summary_store = SessionFactoryGraphitiChapterSummaryStore(); \
  summary_store._session_factory = make_session_factory(engine); \
  graphiti_defs = build_graphiti_definitions(\
    graphiti_chapter_source=source, \
    graphiti_chapter_summarizer=LiveGraphitiChapterSummarizer(), \
    graphiti_chapter_summary_store=summary_store, \
    graphiti_extractor=LiveGraphitiExtractor(), \
    graphiti_episode_writer=LiveGraphitiEpisodeWriter()); \
  print(materialize([graphiti_source_chapters, chapter_summary_payload, graphiti_episode_requests, graphiti_ingest_result, graphiti_ingest_status], resources=graphiti_defs.resources).success)"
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

For real Graphiti ingestion, bind:

- `graphiti_chapter_source=SessionFactoryGraphitiChapterSource(...)`
- `graphiti_chapter_summarizer=LiveGraphitiChapterSummarizer()`
- `graphiti_chapter_summary_store=SessionFactoryGraphitiChapterSummaryStore(...)`
- `graphiti_extractor=LiveGraphitiExtractor()`
- `graphiti_episode_writer=LiveGraphitiEpisodeWriter()`

The live writer reloads `.env`-backed settings during setup and therefore uses
the configured `GRAPHITI_LLM_MODEL` / `GRAPHITI_LLM_SMALL_MODEL`. In the current
repo `.env`, this is expected to be `deepseek-v4-flash`.
