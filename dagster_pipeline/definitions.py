# SPDX-FileCopyrightText: 2026 Isaac.X.Ω.Yuan
# SPDX-License-Identifier: AGPL-3.0-only

"""Definitions entrypoints for the pipelines in this package.

Load with ``dagster dev -m dagster_pipeline.definitions`` (see README.md).
Only the window-index PoC is exposed as the default ``defs`` object. The
Graphiti workflow is intentionally created via a factory so callers must pass
explicit resources instead of inheriting placeholder bindings.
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
    writer_context_asset,
)
from .graphiti_jobs import graphiti_ingest_job, graphiti_prepare_job
from .graphiti_resources import (
    GraphitiChapterSource,
    GraphitiEpisodeWriter,
    GraphitiExtractor,
    GraphitiServiceResource,
    WriterContextInputResource,
)
from .jobs import full_index_job, index_only_job, nightly_index_schedule
from .resources import InMemoryChapterSource, InMemoryIOManager

# Default resources: self-contained so `dagster dev` boots without a DB.
_DEFAULT_RESOURCES = {
    "chapter_source": InMemoryChapterSource(chapters=[]),
    "io_manager": InMemoryIOManager(store={}),
}

defs = Definitions(
    assets=[raw_chapters, window_index, index_summary],
    jobs=[full_index_job, index_only_job],
    schedules=[nightly_index_schedule],
    resources=_DEFAULT_RESOURCES,
)


def build_graphiti_definitions(
    *,
    graphiti_chapter_source: GraphitiChapterSource,
    graphiti_extractor: GraphitiExtractor,
    graphiti_episode_writer: GraphitiEpisodeWriter,
) -> Definitions:
    """Build Graphiti workflow Definitions with explicit resource bindings.

    The caller must provide real (or test-local fake) resources. This keeps the
    production implementation free of default placeholder bindings.
    """

    return Definitions(
        assets=[
            graphiti_source_chapters,
            graphiti_episode_requests,
            chapter_graph_payload,
            graphiti_ingest_result,
            graphiti_ingest_status,
        ],
        jobs=[graphiti_ingest_job, graphiti_prepare_job],
        resources={
            "graphiti_chapter_source": graphiti_chapter_source,
            "graphiti_extractor": graphiti_extractor,
            "graphiti_episode_writer": graphiti_episode_writer,
        },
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
        resources={
            "graphiti_service": graphiti_service,
            "writer_context_input": writer_context_input,
        },
    )


__all__ = ["defs", "build_graphiti_definitions", "build_writer_context_definitions"]
