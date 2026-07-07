# SPDX-FileCopyrightText: 2026 Isaac.X.Ω.Yuan
# SPDX-License-Identifier: AGPL-3.0-only

"""Software-defined assets for the PoC pipeline.

Asset dependency chain (lineage):

    raw_chapters -> window_index -> index_summary

The window-index asset reuses ``app.core.indexing.build_window_index_artifacts``
as its computation kernel — the same pure function the live
``DerivedAssetJob`` adapter invokes — so this PoC exercises Dagster's SDA
model against the project's real derived-asset logic rather than a stub.
"""

from __future__ import annotations

from typing import Any

from dagster import asset

from app.core.indexing import ChapterText, build_window_index_artifacts

from .resources import ChapterInput, ChapterSource


@asset
def raw_chapters(
    context,
    chapter_source: ChapterSource,
) -> list[ChapterInput]:
    """Load chapter text via the injected chapter source resource."""
    chapters = chapter_source.load()
    context.log.info("Loaded %d chapters", len(chapters))
    return chapters


@asset
def window_index(
    context,
    raw_chapters: list[ChapterInput],
) -> dict[str, Any]:
    """Build the window index from raw chapters.

    Thin Dagster wrapper around the indexing pure function; mirrors what the
    live ``WINDOW_INDEX_JOB_ADAPTER.build`` does, minus DB persistence.
    """
    chapter_texts = [
        ChapterText(chapter_id=c.chapter_id, text=c.text) for c in raw_chapters
    ]
    artifacts = build_window_index_artifacts(chapter_texts)
    context.log.info(
        "Built window index: language=%s candidates=%d entity_windows=%d",
        artifacts.language,
        len(artifacts.candidates),
        len(artifacts.index.entity_windows),
    )
    return {
        "language": artifacts.language,
        "candidate_count": len(artifacts.candidates),
        "entity_window_count": len(artifacts.index.entity_windows),
        "cooccurrence_pair_count": len(artifacts.cooccurrence_pairs),
        "top_terms": sorted(
            artifacts.importance.items(), key=lambda kv: kv[1], reverse=True
        )[:5],
    }


@asset
def index_summary(
    context,
    window_index: dict[str, Any],
) -> dict[str, Any]:
    """Summarize the window index for downstream consumers.

    Pure projection of the upstream window-index asset; persistence is owned
    by the configured IOManager, demonstrating Dagster's compute/persistence
    separation.
    """
    summary = {
        "language": window_index["language"],
        "entity_window_count": window_index["entity_window_count"],
        "cooccurrence_pair_count": window_index["cooccurrence_pair_count"],
        "top_terms": window_index["top_terms"],
    }
    context.log.info("Projected index summary from window index")
    return summary


__all__ = ["raw_chapters", "window_index", "index_summary"]
