# SPDX-FileCopyrightText: 2026 Isaac.X.Ω.Yuan
# SPDX-License-Identifier: AGPL-3.0-only

"""Jobs for the Graphiti chapter-ingest workflow."""

from __future__ import annotations

from dagster import AssetSelection, define_asset_job

from .graphiti_assets import (
    chapter_graph_payload,
    graphiti_episode_requests,
    graphiti_ingest_result,
    graphiti_ingest_status,
    graphiti_source_chapters,
)

_GRAPHITI_ALL_ASSETS = [
    graphiti_source_chapters,
    graphiti_episode_requests,
    chapter_graph_payload,
    graphiti_ingest_result,
    graphiti_ingest_status,
]

graphiti_ingest_job = define_asset_job(
    name="graphiti_ingest_job",
    selection=AssetSelection.assets(*_GRAPHITI_ALL_ASSETS),
)

graphiti_prepare_job = define_asset_job(
    name="graphiti_prepare_job",
    selection=AssetSelection.assets(
        graphiti_source_chapters,
        graphiti_episode_requests,
        chapter_graph_payload,
    ),
)

__all__ = ["graphiti_ingest_job", "graphiti_prepare_job"]
