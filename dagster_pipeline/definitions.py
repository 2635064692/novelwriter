# SPDX-FileCopyrightText: 2026 Isaac.X.Ω.Yuan
# SPDX-License-Identifier: AGPL-3.0-only

"""Definitions entrypoints for the active Graphiti workflows in this package."""

from __future__ import annotations

from dagster import Definitions, ResourceDefinition

from .all_defs import get_definitions as get_active_definitions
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
from .graphiti_sensors import (
    GraphitiChangeEventSource,
    InMemoryGraphitiChangeEventSource,
    graphiti_change_sensor,
    graphiti_ingest_failure_gate_sensor,
)
from .graphiti_resources import (
    GraphitiChapterSource,
    GraphitiEpisodeWriter,
    GraphitiExtractor,
    GraphitiServiceResource,
    WriterContextInputResource,
)
from .graphiti_summary_resources import (
    GraphitiChapterSummaryStore,
    GraphitiChapterSummarizer,
    InMemoryGraphitiChapterSummaryStore,
    InMemoryGraphitiChapterSummarizer,
)
from .resources import bind_io_manager

defs = get_active_definitions()


def build_graphiti_definitions(
    *,
    graphiti_chapter_source: GraphitiChapterSource,
    graphiti_extractor: GraphitiExtractor,
    graphiti_episode_writer: GraphitiEpisodeWriter,
    graphiti_chapter_summarizer: GraphitiChapterSummarizer | None = None,
    graphiti_chapter_summary_store: GraphitiChapterSummaryStore | None = None,
    graphiti_change_event_source: GraphitiChangeEventSource | None = None,
    io_manager=None,
) -> Definitions:
    """Build Graphiti workflow Definitions with explicit resource bindings.

    The caller must provide real (or test-local fake) resources. This keeps the
    production implementation free of default placeholder bindings.
    """

    summary_store = graphiti_chapter_summary_store or InMemoryGraphitiChapterSummaryStore()
    return Definitions(
        assets=[
            graphiti_source_chapters,
            chapter_summary_payload,
            graphiti_episode_requests,
            chapter_graph_payload,
            graphiti_ingest_result,
            graphiti_ingest_status,
            graphiti_delete_result,
        ],
        jobs=[graphiti_ingest_job, graphiti_prepare_job, graphiti_delete_job],
        sensors=[graphiti_change_sensor, graphiti_ingest_failure_gate_sensor],
        resources=bind_io_manager({
            "graphiti_chapter_source": graphiti_chapter_source,
            "graphiti_chapter_summarizer": (
                graphiti_chapter_summarizer or InMemoryGraphitiChapterSummarizer()
            ),
            "graphiti_chapter_summary_store": ResourceDefinition.hardcoded_resource(
                summary_store
            ),
            "graphiti_extractor": graphiti_extractor,
            "graphiti_episode_writer": graphiti_episode_writer,
            "graphiti_change_event_source": (
                graphiti_change_event_source or InMemoryGraphitiChangeEventSource()
            ),
        }, io_manager=io_manager),
    )


def build_writer_context_definitions(
    *,
    graphiti_service: GraphitiServiceResource,
    writer_context_input: WriterContextInputResource,
) -> Definitions:
    """Build writer-context retrieval Definitions with explicit resource bindings.

    Requires a GraphitiServiceResource that manages Neo4j connection lifecycle.
    The writer_context_input carries the continuation query (novel_id, chapter_text)
    into the writer_context_asset.
    """

    return Definitions(
        assets=[writer_context_asset],
        jobs=[writer_context_job],
        resources=bind_io_manager({
            "graphiti_service": graphiti_service,
            "writer_context_input": writer_context_input,
        }),
    )


__all__ = ["defs", "build_graphiti_definitions", "build_writer_context_definitions"]
