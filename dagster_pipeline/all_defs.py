"""Unified Definitions aggregating all pipeline assets and jobs.

Provides ``get_definitions()`` for the viewer API to resolve the asset graph
(``resolve_asset_graph()``) without depending on any particular execution
context. Resources are inert (InMemory variants) -- the actual execution
paths (``_GraphitiJobAdapter.build()``, ``WINDOW_INDEX_JOB_ADAPTER.build()``)
bind their own real resources independently.

This module must NOT break:
- ``dagster_pipeline/definitions.py:defs`` (window-index PoC)
- ``dagster_pipeline/definitions.py:build_graphiti_definitions`` (test factory)
"""

from __future__ import annotations

from dagster import Definitions

from .assets import index_summary, raw_chapters, window_index
from .graphiti_assets import (
    chapter_graph_payload,
    graphiti_episode_requests,
    graphiti_ingest_result,
    graphiti_ingest_status,
    graphiti_source_chapters,
)
from .graphiti_jobs import graphiti_ingest_job, graphiti_prepare_job
from .graphiti_resources import (
    InMemoryGraphitiChapterSource,
    InMemoryGraphitiEpisodeWriter,
    InMemoryGraphitiExtractor,
)
from .jobs import full_index_job, index_only_job
from .resources import InMemoryChapterSource, InMemoryIOManager

_UNIFIED_ASSETS = [
    # window-index chain (3 assets)
    raw_chapters,
    window_index,
    index_summary,
    # graphiti ingest chain (5 assets)
    graphiti_source_chapters,
    graphiti_episode_requests,
    chapter_graph_payload,
    graphiti_ingest_result,
    graphiti_ingest_status,
]

_UNIFIED_JOBS = [
    full_index_job,
    index_only_job,
    graphiti_ingest_job,
    graphiti_prepare_job,
]

_UNIFIED_RESOURCES = {
    "chapter_source": InMemoryChapterSource(chapters=[]),
    "io_manager": InMemoryIOManager(store={}),
    "graphiti_chapter_source": InMemoryGraphitiChapterSource(chapters=[]),
    "graphiti_extractor": InMemoryGraphitiExtractor(),
    "graphiti_episode_writer": InMemoryGraphitiEpisodeWriter(),
}


def get_definitions() -> Definitions:
    """Return a unified Definitions for asset-graph resolution and job listing.

    Resources are inert -- graph resolution does not require real execution.
    """
    return Definitions(
        assets=_UNIFIED_ASSETS,
        jobs=_UNIFIED_JOBS,
        resources=_UNIFIED_RESOURCES,
    )
