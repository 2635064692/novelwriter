"""Unified Definitions aggregating active Graphiti assets and jobs.

Provides ``get_definitions()`` for the viewer API to resolve the asset graph
(``resolve_asset_graph()``) without depending on any particular execution
context. Resources are inert (InMemory variants) -- the actual execution
paths bind their own real resources independently.

This module must NOT break:
- ``dagster_pipeline/definitions.py:defs`` (default active Graphiti registry)
- ``dagster_pipeline/definitions.py:build_graphiti_definitions`` (test factory)
"""

from __future__ import annotations

from dagster import Definitions

from .graphiti_assets import (
    chapter_summary_payload,
    chapter_graph_payload,
    graphiti_episode_requests,
    graphiti_ingest_result,
    graphiti_ingest_status,
    graphiti_source_chapters,
    writer_context_asset,
)
from .graphiti_jobs import graphiti_ingest_job, graphiti_prepare_job, writer_context_job
from .graphiti_resources import (
    GraphitiServiceResource,
    InMemoryGraphitiChapterSource,
    InMemoryGraphitiEpisodeWriter,
    InMemoryGraphitiExtractor,
    WriterContextInputResource,
)
from .graphiti_summary_resources import (
    InMemoryGraphitiChapterSummaryStore,
    InMemoryGraphitiChapterSummarizer,
)
from .resources import bind_io_manager

_UNIFIED_ASSETS = [
    # graphiti ingest chain (6 assets)
    graphiti_source_chapters,
    chapter_summary_payload,
    graphiti_episode_requests,
    chapter_graph_payload,
    graphiti_ingest_result,
    graphiti_ingest_status,
    # writer-context chain (1 asset)
    writer_context_asset,
]

_UNIFIED_JOBS = [
    graphiti_ingest_job,
    graphiti_prepare_job,
    writer_context_job,
]

_UNIFIED_RESOURCES = bind_io_manager({
    "graphiti_chapter_source": InMemoryGraphitiChapterSource(chapters=[]),
    "graphiti_chapter_summarizer": InMemoryGraphitiChapterSummarizer(),
    "graphiti_chapter_summary_store": InMemoryGraphitiChapterSummaryStore(),
    "graphiti_extractor": InMemoryGraphitiExtractor(),
    "graphiti_episode_writer": InMemoryGraphitiEpisodeWriter(),
    "graphiti_service": GraphitiServiceResource(),
    "writer_context_input": WriterContextInputResource(novel_id=0, chapter_text=""),
})


def get_definitions() -> Definitions:
    """Return a unified Definitions for asset-graph resolution and job listing.

    Resources are inert -- graph resolution does not require real execution.
    """
    return Definitions(
        assets=_UNIFIED_ASSETS,
        jobs=_UNIFIED_JOBS,
        resources=_UNIFIED_RESOURCES,
    )
