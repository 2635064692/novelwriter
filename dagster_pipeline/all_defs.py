"""Unified Definitions aggregating active Graphiti assets and jobs.

Provides ``get_definitions()`` for the code server, sensors, and viewer API.
Graphiti ingest resources are production-capable and resolve the target
chapter from the dynamic partition key.

This module must NOT break:
- ``dagster_pipeline/definitions.py:defs`` (default active Graphiti registry)
- ``dagster_pipeline/definitions.py:build_graphiti_definitions`` (test factory)
"""

from __future__ import annotations

from dagster import Definitions

from .graphiti_assets import (
    chapter_summary_payload,
    chapter_graph_payload,
    graphiti_delete_result,
    graphiti_episode_requests,
    graphiti_ingest_result,
    graphiti_ingest_status,
    graphiti_source_chapters,
    writer_context_asset,
)
from .graphiti_jobs import (
    graphiti_delete_job,
    graphiti_ingest_job,
    graphiti_prepare_job,
    writer_context_job,
)
from .graphiti_resources import (
    GraphitiServiceResource,
    LiveGraphitiEpisodeWriter,
    LiveGraphitiExtractor,
    SessionFactoryGraphitiChapterSource,
    WriterContextInputResource,
)
from .graphiti_summary_resources import (
    LiveGraphitiChapterSummarizer,
    SessionFactoryGraphitiChapterSummaryStore,
)
from .io_managers import build_partitioned_graphiti_io_manager
from .graphiti_sensors import (
    SessionFactoryGraphitiChangeEventSource,
    graphiti_change_sensor,
    graphiti_ingest_failure_gate_sensor,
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
    # graphiti delete (1 asset)
    graphiti_delete_result,
    # writer-context chain (1 asset)
    writer_context_asset,
]

_UNIFIED_JOBS = [
    graphiti_ingest_job,
    graphiti_prepare_job,
    graphiti_delete_job,
    writer_context_job,
]

_UNIFIED_RESOURCES = bind_io_manager({
    "graphiti_chapter_source": SessionFactoryGraphitiChapterSource(novel_id=0),
    "graphiti_chapter_summarizer": LiveGraphitiChapterSummarizer(),
    "graphiti_chapter_summary_store": SessionFactoryGraphitiChapterSummaryStore(),
    "graphiti_extractor": LiveGraphitiExtractor(),
    "graphiti_episode_writer": LiveGraphitiEpisodeWriter(),
    "graphiti_service": GraphitiServiceResource(),
    "writer_context_input": WriterContextInputResource(novel_id=0, chapter_text=""),
    "graphiti_change_event_source": SessionFactoryGraphitiChangeEventSource(),
}, io_manager=build_partitioned_graphiti_io_manager())


def get_definitions() -> Definitions:
    """Return a unified Definitions for asset-graph resolution and job listing.

    Resource setup is lazy; graph resolution does not open DB/LLM connections.
    """
    return Definitions(
        assets=_UNIFIED_ASSETS,
        jobs=_UNIFIED_JOBS,
        sensors=[graphiti_change_sensor, graphiti_ingest_failure_gate_sensor],
        resources=_UNIFIED_RESOURCES,
    )
