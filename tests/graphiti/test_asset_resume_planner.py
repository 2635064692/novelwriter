from __future__ import annotations

import pytest

from app.core.graphiti.checkpoints import (
    CHAPTER_GRAPH_PAYLOAD,
    CHAPTER_SUMMARY_PAYLOAD,
    GRAPHITI_EPISODE_REQUESTS,
    GRAPHITI_INGEST_ASSET_KEYS,
    GRAPHITI_INGEST_RESULT,
    GRAPHITI_INGEST_STATUS,
    GRAPHITI_SOURCE_CHAPTERS,
    CheckpointPlanner,
)


def test_planner_selects_full_chain_when_no_checkpoints():
    plan = CheckpointPlanner.plan(completed_assets=set())

    assert plan.selected_asset_keys == GRAPHITI_INGEST_ASSET_KEYS
    assert plan.skipped_asset_keys == ()
    assert plan.resume_from_asset == GRAPHITI_SOURCE_CHAPTERS


def test_planner_resumes_from_first_missing_asset():
    plan = CheckpointPlanner.plan(
        completed_assets={
            GRAPHITI_SOURCE_CHAPTERS,
            CHAPTER_SUMMARY_PAYLOAD,
            GRAPHITI_EPISODE_REQUESTS,
        }
    )

    assert plan.selected_asset_keys == (
        CHAPTER_GRAPH_PAYLOAD,
        GRAPHITI_INGEST_RESULT,
        GRAPHITI_INGEST_STATUS,
    )
    assert plan.skipped_asset_keys == (
        GRAPHITI_SOURCE_CHAPTERS,
        CHAPTER_SUMMARY_PAYLOAD,
        GRAPHITI_EPISODE_REQUESTS,
    )
    assert plan.resume_from_asset == CHAPTER_GRAPH_PAYLOAD


def test_planner_resumes_from_summary_when_only_source_completed():
    plan = CheckpointPlanner.plan(completed_assets={GRAPHITI_SOURCE_CHAPTERS})

    assert plan.selected_asset_keys[0] == CHAPTER_SUMMARY_PAYLOAD
    assert plan.skipped_asset_keys == (GRAPHITI_SOURCE_CHAPTERS,)
    assert plan.resume_from_asset == CHAPTER_SUMMARY_PAYLOAD


def test_planner_skips_llm_when_payload_completed():
    plan = CheckpointPlanner.plan(
        completed_assets={
            GRAPHITI_SOURCE_CHAPTERS,
            CHAPTER_SUMMARY_PAYLOAD,
            GRAPHITI_EPISODE_REQUESTS,
            CHAPTER_GRAPH_PAYLOAD,
        }
    )

    assert plan.selected_asset_keys == (
        GRAPHITI_INGEST_RESULT,
        GRAPHITI_INGEST_STATUS,
    )
    assert plan.resume_from_asset == GRAPHITI_INGEST_RESULT


def test_planner_reports_cache_hit_when_all_completed():
    plan = CheckpointPlanner.plan(completed_assets=set(GRAPHITI_INGEST_ASSET_KEYS))

    assert plan.selected_asset_keys == ()
    assert plan.is_cache_hit is True
    assert plan.resume_from_asset is None


def test_planner_manual_from_asset_overrides_completed_set():
    plan = CheckpointPlanner.plan(
        completed_assets=set(GRAPHITI_INGEST_ASSET_KEYS),
        from_asset=CHAPTER_GRAPH_PAYLOAD,
    )

    assert plan.selected_asset_keys == (
        CHAPTER_GRAPH_PAYLOAD,
        GRAPHITI_INGEST_RESULT,
        GRAPHITI_INGEST_STATUS,
    )
    assert plan.skipped_asset_keys == (
        GRAPHITI_SOURCE_CHAPTERS,
        CHAPTER_SUMMARY_PAYLOAD,
        GRAPHITI_EPISODE_REQUESTS,
    )


def test_planner_rejects_unknown_manual_asset():
    with pytest.raises(ValueError, match="Unknown Graphiti asset"):
        CheckpointPlanner.plan(completed_assets=set(), from_asset="missing_asset")
