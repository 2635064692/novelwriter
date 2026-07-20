"""Real external-service validation for the terminal M7 production entry.

The end-to-end case executes a real sensor daemon iteration. Dagster creates
the dynamic partition and run, submits it through the run coordinator and
launcher, reconstructs the named job, and uses real LLM/embedder/Neo4j
resources. Test graph data is unique and removed in ``finally``.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
import secrets
import sys

from dagster import DagsterRunStatus
from dagster._core.remote_origin import InProcessCodeLocationOrigin
from dagster._core.scheduler.instigation import TickStatus
from dagster._core.test_utils import (
    InProcessTestWorkspaceLoadTarget,
    create_test_daemon_workspace_context,
    instance_for_test,
)
from dagster._core.types.loadable_target_origin import LoadableTargetOrigin
from dagster._daemon.sensor import execute_sensor_iteration
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import reload_settings
from app.core.graphiti import GraphitiService
from app.core.graphiti.asset_state import graphiti_native_state_summary
from app.core.graphiti.change_events import record_chapter_change
from app.core.graphiti.output_protocol import GRAPHITI_INGEST_ASSET_KEYS
from app.database import Base
from app.models import Chapter, Novel, PipelineAssetOutput
from dagster_pipeline.graphiti_partitions import (
    GRAPHITI_PARTITIONS_NAME,
    encode_graphiti_partition_key,
)
from dagster_pipeline.graphiti_resources import LiveGraphitiExtractor
from dagster_pipeline.graphiti_sensors import decode_sensor_cursor
from graphiti_core.utils.maintenance.graph_data_operations import clear_data

pytestmark = pytest.mark.network


def _require_real_live_settings():
    settings = reload_settings()
    required = {
        "GRAPHITI_ENABLED": settings.graphiti_enabled,
        "GRAPHITI_NEO4J_URL": settings.graphiti_neo4j_url,
        "GRAPHITI_NEO4J_USER": settings.graphiti_neo4j_user,
        "GRAPHITI_NEO4J_PASSWORD": settings.graphiti_neo4j_password,
        "GRAPHITI_API_KEY": settings.graphiti_api_key,
        "GRAPHITI_API_BASE_URL": settings.graphiti_api_base_url,
        "GRAPHITI_LLM_MODEL": settings.graphiti_llm_model,
        "GRAPHITI_EMBEDDER_API_KEY": settings.graphiti_embedder_api_key,
        "GRAPHITI_EMBEDDER_API_BASE_URL": settings.graphiti_embedder_api_base_url,
        "GRAPHITI_EMBEDDER_MODEL": settings.graphiti_embedder_model,
    }
    missing = [key for key, value in required.items() if not value]
    if missing:
        pytest.skip(f"missing real live settings: {', '.join(missing)}")
    return settings


async def _clear_test_group(group_id: str, episode_name: str) -> int:
    service = GraphitiService()
    await service.initialize()
    try:
        await clear_data(service.graphiti.driver, [group_id])
        remaining = await service.search_chapter_in_graph(group_id, episode_name)
        return len(remaining or [])
    finally:
        await service.close()


def _workspace_target(definitions_file: Path) -> InProcessTestWorkspaceLoadTarget:
    loadable_origin = LoadableTargetOrigin(
        executable_path=None,
        python_file=str(definitions_file),
        module_name=None,
        working_directory=str(Path(__file__).parents[2]),
        attribute="defs",
        package_name=None,
        autoload_defs_module_name=None,
    )
    return InProcessTestWorkspaceLoadTarget(
        InProcessCodeLocationOrigin(loadable_origin, location_name="novelwriter")
    )


def test_real_live_neo4j_and_extractor_preflight():
    settings = _require_real_live_settings()

    async def check_neo4j() -> None:
        service = GraphitiService()
        await service.initialize()
        try:
            await service.graphiti.build_indices_and_constraints()
        finally:
            await service.close()

    asyncio.run(check_neo4j())

    extractor = LiveGraphitiExtractor()
    extractor.setup_for_execution(None)
    try:
        model_name = extractor.model_name()
        result = extractor.extract(
            novel_id=990_000_001,
            chapter_id=1,
            chapter_number=1,
            chapter_title="真实 Live 预检",
            group_id="novel_990000001",
            episode_name="1",
            content="林动在青阳镇觉醒祖符，并与雷冲发生冲突。",
        )
    finally:
        extractor.teardown_after_execution(None)

    assert result.parse_error is None
    assert result.entities
    assert result.relationships
    assert settings.graphiti_llm_model == model_name


def test_real_live_sensor_daemon_submits_named_partitioned_job(
    tmp_path: Path,
    monkeypatch,
):
    _require_real_live_settings()
    novel_id = 900_000_000 + secrets.randbelow(90_000_000)
    chapter_number = 70_000 + secrets.randbelow(20_000)
    group_id = f"novel_{novel_id}"
    episode_name = str(chapter_number)
    partition_key = encode_graphiti_partition_key(novel_id, chapter_number)
    db_path = tmp_path / "native-real-live.db"
    engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False},
    )
    session_factory = sessionmaker(
        autocommit=False,
        autoflush=False,
        bind=engine,
    )
    Base.metadata.create_all(bind=engine)

    db = session_factory()
    try:
        novel = Novel(
            id=novel_id,
            title="真实 Native Live 小说",
            author="live-test",
            file_path=str(db_path),
            total_chapters=1,
        )
        db.add(novel)
        db.flush()
        chapter = Chapter(
            novel_id=novel_id,
            chapter_number=chapter_number,
            title="祖符与青阳镇",
            content=(
                "林动在青阳镇发现祖符的力量。雷冲率人阻拦，"
                "林动施展通背拳击退雷冲，并保护了妹妹青檀。"
            ),
        )
        db.add(chapter)
        db.flush()
        event = record_chapter_change(db, operation="create", chapter=chapter)
        source_trigger_version = event.source_trigger_version
        event_id = event.event_id
        db.commit()
    finally:
        db.close()

    monkeypatch.setenv("NOVWR_NATIVE_LIVE_SQLITE_PATH", str(db_path))
    definitions_file = Path(__file__).with_name("native_production_live_defs.py")
    workspace_target = _workspace_target(definitions_file)
    dagster_home = tmp_path / "dagster-home"
    dagster_home.mkdir()
    cleanup_remaining = None
    try:
        with instance_for_test(
            temp_dir=str(dagster_home),
            synchronous_run_coordinator=True,
            synchronous_run_launcher=True,
        ) as instance:
            with create_test_daemon_workspace_context(
                workspace_target, instance
            ) as workspace:
                request_context = workspace.create_request_context()
                code_location = request_context.get_code_location("novelwriter")
                repository = next(iter(code_location.get_repositories().values()))
                remote_sensor = repository.get_sensor("graphiti_change_sensor")
                assert remote_sensor.default_status.value == "RUNNING"
                errors = list(
                    execute_sensor_iteration(
                        workspace,
                        logger=logging.getLogger("native-production-live"),
                        threadpool_executor=None,
                        submit_threadpool_executor=None,
                    )
                )
            assert not [error for error in errors if error]
            assert partition_key in instance.get_dynamic_partitions(
                GRAPHITI_PARTITIONS_NAME
            )
            sensor_state = instance.get_instigator_state(
                remote_sensor.get_remote_origin_id(),
                remote_sensor.selector_id,
            )
            assert decode_sensor_cursor(sensor_state.instigator_data.cursor) == event_id
            ticks = instance.get_ticks(
                remote_sensor.get_remote_origin_id(),
                remote_sensor.selector_id,
            )
            assert len(ticks) == 1
            assert ticks[0].status == TickStatus.SUCCESS

            runs = instance.get_runs()
            assert len(runs) == 1
            run = runs[0]
            assert run.job_name == "graphiti_ingest_job"
            failure_messages = [
                (
                    record.dagster_event.event_specific_data.error.to_string()
                    if record.dagster_event
                    and getattr(
                        record.dagster_event.event_specific_data,
                        "error",
                        None,
                    )
                    else record.message
                )
                for record in instance.all_logs(run.run_id)
                if "fail" in record.message.lower()
                or "error" in record.message.lower()
            ]
            assert run.status == DagsterRunStatus.SUCCESS, "\n".join(failure_messages)
            assert run.tags["dagster/partition"] == partition_key
            assert run.tags["graphiti/event_id"] == str(event_id)
            assert (
                run.tags["graphiti/source_trigger_version"]
                == source_trigger_version
            )

            verify_db = session_factory()
            try:
                outputs = (
                    verify_db.query(PipelineAssetOutput)
                    .filter(
                        PipelineAssetOutput.partition_key == partition_key,
                        PipelineAssetOutput.data_version == source_trigger_version,
                    )
                    .all()
                )
                assert {row.dagster_asset_key for row in outputs} == set(
                    GRAPHITI_INGEST_ASSET_KEYS
                )
                assert {row.dagster_run_id for row in outputs} == {run.run_id}
                chapter = (
                    verify_db.query(Chapter)
                    .filter(
                        Chapter.novel_id == novel_id,
                        Chapter.chapter_number == chapter_number,
                    )
                    .one()
                )
                assert chapter.summary
                projected = graphiti_native_state_summary(
                    verify_db,
                    novel_id=novel_id,
                    chapter_number=chapter_number,
                    instance=instance,
                )
                assert projected["summary"]["by_status"] == {"completed": 6}
            finally:
                verify_db.close()
    finally:
        active_failure = sys.exc_info()[0] is not None
        try:
            cleanup_remaining = asyncio.run(
                _clear_test_group(group_id, episode_name)
            )
        except Exception:
            if active_failure:
                logging.getLogger("native-production-live").exception(
                    "Neo4j live-test group cleanup also failed"
                )
            else:
                raise
        finally:
            engine.dispose()

    assert cleanup_remaining == 0
