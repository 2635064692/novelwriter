"""Dagster Definitions 构造契约测试（§13.1）。"""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import Mock

from dagster import AssetKey

from dagster_pipeline.graphiti_resources import (
    InMemoryGraphitiChapterSource,
    InMemoryGraphitiEpisodeWriter,
    InMemoryGraphitiExtractor,
)
from dagster_pipeline.graphiti_summary_resources import (
    InMemoryGraphitiChapterSummaryStore,
    InMemoryGraphitiChapterSummarizer,
)


# === all_defs — active registry 构造契约 ====================================


def test_get_definitions_constructs_with_active_assets_only():
    from dagster_pipeline.all_defs import get_definitions

    defs = get_definitions()
    asset_keys = {ak.to_user_string() for ak in defs.resolve_asset_graph().get_all_asset_keys()}

    assert {
        "graphiti_source_chapters",
        "chapter_summary_payload",
        "graphiti_episode_requests",
        "chapter_graph_payload",
        "graphiti_ingest_result",
        "graphiti_ingest_status",
        "graphiti_delete_result",
        "writer_context_asset",
    }.issubset(asset_keys)
    assert {"raw_chapters", "window_index", "index_summary"}.isdisjoint(asset_keys)


def test_get_definitions_registers_only_active_jobs():
    from dagster_pipeline.all_defs import get_definitions

    repo = get_definitions().get_repository_def()
    job_names = {j.name for j in repo.get_all_jobs()}
    assert {
        "graphiti_ingest_job",
        "graphiti_prepare_job",
        "graphiti_delete_job",
        "writer_context_job",
    }.issubset(job_names)
    assert {"full_index_job", "index_only_job"}.isdisjoint(job_names)


# === definitions.py:defs — active registry 别名验证 ===========================


def test_defs_matches_active_registry_jobs():
    from dagster_pipeline.definitions import defs

    repo = defs.get_repository_def()
    job_names = {j.name for j in repo.get_all_jobs()}
    assert {
        "graphiti_ingest_job",
        "graphiti_prepare_job",
        "graphiti_delete_job",
        "writer_context_job",
    }.issubset(job_names)


def test_defs_has_no_window_index_assets_or_schedules():
    from dagster_pipeline.definitions import defs

    asset_keys = {ak.to_user_string() for ak in defs.resolve_asset_graph().get_all_asset_keys()}
    assert {"raw_chapters", "window_index", "index_summary"}.isdisjoint(asset_keys)

    repo = defs.get_repository_def()
    schedule_names = {s.name for s in repo.schedule_defs}
    assert "nightly_index_schedule" not in schedule_names


def test_active_definitions_register_only_terminal_active_sensor():
    from dagster_pipeline.definitions import defs

    sensors = defs.get_repository_def().sensor_defs
    sensor_names = {sensor.name for sensor in sensors}
    assert "graphiti_change_sensor" in sensor_names
    assert "graphiti_failure_gate_sensor" in sensor_names
    assert "graphiti_change_shadow_sensor" not in sensor_names
    graphiti_sensors = {
        sensor.name: sensor.minimum_interval_seconds
        for sensor in sensors
        if sensor.name.startswith("graphiti_change_")
    }
    assert graphiti_sensors == {"graphiti_change_sensor": 15}


def test_terminal_graphiti_asset_has_configured_freshness_policy():
    from dagster_pipeline.definitions import defs

    asset_node = defs.resolve_asset_graph().get(AssetKey("graphiti_ingest_status"))

    assert asset_node.freshness_policy is not None
    assert asset_node.freshness_policy.fail_window.to_timedelta() == timedelta(hours=1)


# === build_graphiti_definitions — Graphiti workflow 契约 =====================


def test_build_graphiti_definitions_registers_all_6_assets():
    from dagster_pipeline.definitions import build_graphiti_definitions

    defs = build_graphiti_definitions(
        graphiti_chapter_source=InMemoryGraphitiChapterSource(chapters=[]),
        graphiti_chapter_summarizer=InMemoryGraphitiChapterSummarizer(),
        graphiti_chapter_summary_store=InMemoryGraphitiChapterSummaryStore(),
        graphiti_extractor=InMemoryGraphitiExtractor(),
        graphiti_episode_writer=InMemoryGraphitiEpisodeWriter(),
    )
    asset_keys = {ak.to_user_string() for ak in defs.resolve_asset_graph().get_all_asset_keys()}
    assert {
        "graphiti_source_chapters",
        "chapter_summary_payload",
        "graphiti_episode_requests",
        "chapter_graph_payload",
        "graphiti_ingest_result",
        "graphiti_ingest_status",
    }.issubset(asset_keys)


def test_build_graphiti_definitions_registers_both_jobs():
    from dagster_pipeline.definitions import build_graphiti_definitions

    defs = build_graphiti_definitions(
        graphiti_chapter_source=InMemoryGraphitiChapterSource(chapters=[]),
        graphiti_chapter_summarizer=InMemoryGraphitiChapterSummarizer(),
        graphiti_chapter_summary_store=InMemoryGraphitiChapterSummaryStore(),
        graphiti_extractor=InMemoryGraphitiExtractor(),
        graphiti_episode_writer=InMemoryGraphitiEpisodeWriter(),
    )
    repo = defs.get_repository_def()
    job_names = {j.name for j in repo.get_all_jobs()}
    assert {
        "graphiti_ingest_job",
        "graphiti_prepare_job",
        "graphiti_delete_job",
    }.issubset(job_names)


# === build_writer_context_definitions — Writer context 契约 ==================


def test_build_writer_context_definitions_registers_writer_asset():
    from dagster_pipeline.definitions import build_writer_context_definitions

    defs = build_writer_context_definitions(
        graphiti_service=Mock(),
        writer_context_input=Mock(),
    )
    asset_keys = {ak.to_user_string() for ak in defs.resolve_asset_graph().get_all_asset_keys()}
    assert "writer_context_asset" in asset_keys
    repo = defs.get_repository_def()
    assert "writer_context_job" in {job.name for job in repo.get_all_jobs()}


def test_build_writer_context_definitions_resources_bound():
    from dagster_pipeline.definitions import build_writer_context_definitions

    defs = build_writer_context_definitions(
        graphiti_service=Mock(),
        writer_context_input=Mock(),
    )
    assert set(defs.resources.keys()) == {
        "graphiti_service",
        "writer_context_input",
        "io_manager",
    }
