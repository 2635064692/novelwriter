# dagster_pipeline — Dagster PoC

Evaluation scaffold for the Graphiti/Dagster selection review
(`docs/design-docs/graphiti-dagster-evaluation.md`).

> **Status: PoC, not adopted.** The selection review concluded Dagster is
> **not** introduced into the runtime: the in-repo `DerivedAssetJob`
> already covers the core SDA orchestration needs at the current scale.
> This package exists to validate that conclusion hands-on and to provide a
> ready scaffold if the re-evaluation triggers in the design doc ever fire.
> It is **decoupled** from `app/`: not imported by the FastAPI runtime, not
> included in the `app*` setuptools package find, and `dagster` lives in the
> `dev` dependency group only.

## What it demonstrates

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

## Run

```bash
# Resolve environment (dagster is in the dev group)
uv sync

# Materialize the full asset graph in-process (no daemon). Uses the default
# empty in-memory chapter source; override resources for real data.
uv run python -c "from dagster import materialize; \
  from dagster_pipeline.assets import raw_chapters, window_index, index_summary; \
  print(materialize([raw_chapters, window_index, index_summary]).success)"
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
```

## Wiring against the live DB (future)

Swap the default `InMemoryChapterSource` for `SessionFactoryChapterSource`,
passing a `session_factory` built from the app's SQLAlchemy engine and the
target `novel_id`. The asset graph is unchanged; only the resource binding
at the `Definitions` boundary moves. This mirrors the
`session_factory: Callable[[], Session]` contract already used by
`app.core.derived_assets.jobs.DerivedAssetJobAdapter`.
