# SPDX-FileCopyrightText: 2026 Isaac.X.Ω.Yuan
# SPDX-License-Identifier: AGPL-3.0-only

"""Jobs for the Graphiti chapter-ingest workflow."""

from __future__ import annotations

from dagster import AssetSelection, RetryPolicy, define_asset_job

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

_GRAPHITI_ALL_ASSETS = [
    graphiti_source_chapters,
    chapter_summary_payload,
    graphiti_episode_requests,
    chapter_graph_payload,
    graphiti_ingest_result,
    graphiti_ingest_status,
]

# max_retries=3 → up to 3 automatic re-attempts after first failure (4 attempts total).
_GRAPHITI_RETRY = RetryPolicy(max_retries=3, delay=30)

graphiti_ingest_job = define_asset_job(
    name="graphiti_ingest_job",
    selection=AssetSelection.assets(*_GRAPHITI_ALL_ASSETS),
    description="Run the full Graphiti ingest chain from chapter source to ingest status.",
    op_retry_policy=_GRAPHITI_RETRY,
)

graphiti_prepare_job = define_asset_job(
    name="graphiti_prepare_job",
    selection=AssetSelection.assets(
        graphiti_source_chapters,
        chapter_summary_payload,
        graphiti_episode_requests,
        chapter_graph_payload,
    ),
    description="Prepare Graphiti extraction payloads without writing to Graphiti.",
)

graphiti_delete_job = define_asset_job(
    name="graphiti_delete_job",
    selection=AssetSelection.assets(graphiti_delete_result),
    description=(
        "Delete a chapter episode via remove_exist_episode "
        "(same R7 pre-delete as latest-chapter re-ingest)."
    ),
    op_retry_policy=_GRAPHITI_RETRY,
)

writer_context_job = define_asset_job(
    name="writer_context_job",
    selection=AssetSelection.assets(writer_context_asset),
    description="Assemble continuation writer context via Graphiti retrieval.",
)

__all__ = [
    "graphiti_ingest_job",
    "graphiti_prepare_job",
    "graphiti_delete_job",
    "writer_context_job",
]
