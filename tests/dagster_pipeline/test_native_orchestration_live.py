"""Live-layer integrity checks for native Graphiti orchestration.

These tests exercise independent SQLAlchemy sessions against a temporary-file
SQLite database, real outbox rows, the real
``SessionFactoryGraphitiChangeEventSource``, real ``DagsterInstance`` storage,
and the production ``run_pipeline`` named-job entry. LLM/Neo4j sides use the
existing in-memory fakes so the suite stays local and deterministic.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, ClassVar

import pytest
from dagster import AssetKey, DagsterInstance, build_sensor_context
from dagster._core.remote_origin import (
    RegisteredCodeLocationOrigin,
    RemoteInstigatorOrigin,
    RemoteRepositoryOrigin,
)
from dagster._core.scheduler.instigation import (
    InstigatorState,
    InstigatorStatus,
    SensorInstigatorData,
)
from dagster._core.definitions.run_request import InstigatorType
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.graphiti.asset_state import graphiti_native_state_summary
from app.core.graphiti.change_events import (
    record_chapter_change,
    record_manual_retry,
    source_trigger_version_for_chapter,
)
from app.core.graphiti.checkpoints import (
    CHAPTER_GRAPH_PAYLOAD,
    GRAPHITI_EPISODE_REQUESTS,
    GRAPHITI_INGEST_RESULT,
    GRAPHITI_INGEST_STATUS,
    GRAPHITI_SOURCE_CHAPTERS,
)
from app.core.graphiti.lifecycle import run_pipeline
from app.database import Base
from app.models import (
    Chapter,
    Novel,
    PipelineAssetCheckpoint,
    PipelineAssetOutput,
)
from dagster_pipeline.graphiti_partitions import (
    GRAPHITI_PARTITIONS_NAME,
    encode_graphiti_partition_key,
)
from dagster_pipeline.graphiti_resources import (
    GraphitiEpisodeWriter,
    GraphitiExtractionResult,
    GraphitiExtractor,
    InMemoryGraphitiEpisodeWriter,
)
from dagster_pipeline.graphiti_sensors import (
    SessionFactoryGraphitiChangeEventSource,
    evaluate_graphiti_changes,
    graphiti_change_sensor,
)
from dagster_pipeline.io_managers import (
    GraphitiDBIOManager,
    load_graphiti_output,
)


TestingSessionLocal = None


@pytest.fixture(scope="function")
def db(tmp_path):
    global TestingSessionLocal
    engine = create_engine(f"sqlite:///{tmp_path / 'native-live.db'}")
    TestingSessionLocal = sessionmaker(
        autocommit=False,
        autoflush=False,
        bind=engine,
    )
    Base.metadata.create_all(bind=engine)
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()
        TestingSessionLocal = None


@pytest.fixture(autouse=True)
def _reset_writer():
    InMemoryGraphitiEpisodeWriter.writes.clear()
    yield
    InMemoryGraphitiEpisodeWriter.writes.clear()


def _add_novel_with_chapter(
    db,
    *,
    chapter_number: int = 1,
    title: str = "Ch",
    content: str = "陈凡在青石镇设局。",
) -> tuple[Novel, Chapter]:
    novel = Novel(title="T", author="A", file_path="/tmp/t.txt")
    db.add(novel)
    db.flush()
    chapter = Chapter(
        novel_id=novel.id,
        chapter_number=chapter_number,
        title=title,
        content=content,
    )
    db.add(chapter)
    db.commit()
    db.refresh(novel)
    db.refresh(chapter)
    return novel, chapter


class CountingExtractor(GraphitiExtractor):
    calls: ClassVar[int] = 0

    def extract(self, **kwargs: Any) -> GraphitiExtractionResult:
        type(self).calls += 1
        return GraphitiExtractionResult(
            novel_id=kwargs["novel_id"],
            chapter_id=kwargs["chapter_id"],
            chapter_number=kwargs["chapter_number"],
            chapter_title=kwargs["chapter_title"],
            group_id=kwargs["group_id"],
            episode_name=kwargs["episode_name"],
            text_length=kwargs.get("text_length", 0),
            entities=[{"id": 1, "type": "Character", "content": {"name": "陈凡"}}],
            relationships=[],
            raw_response="{}",
            parse_error=None,
        )

    def model_name(self) -> str:
        return "test-extractor"


class MustNotRunExtractor(CountingExtractor):
    def extract(self, **kwargs: Any) -> GraphitiExtractionResult:
        raise AssertionError("extractor must not run when upstream output is reusable")


class FailingWriter(GraphitiEpisodeWriter):
    def ingest_episode(
        self,
        *,
        name: str,
        group: str,
        content: str,
        source_description: str | None = None,
    ) -> str:
        raise RuntimeError("neo4j failed")

    def model_name(self) -> str:
        return "test-writer"


def test_live_outbox_source_feeds_active_and_shadow_sensors(db):
    novel, chapter = _add_novel_with_chapter(db)
    event = record_chapter_change(db, operation="update", chapter=chapter)
    db.commit()

    source = SessionFactoryGraphitiChangeEventSource()
    source._session_factory = TestingSessionLocal

    active = evaluate_graphiti_changes(source=source, cursor=None, shadow=False)
    shadow = evaluate_graphiti_changes(source=source, cursor=None, shadow=True)

    partition_key = encode_graphiti_partition_key(novel.id, chapter.chapter_number)
    assert active.run_requests[0].partition_key == partition_key
    assert active.run_requests[0].job_name == "graphiti_ingest_job"
    assert active.run_requests[0].run_key.endswith(f":{event.source_trigger_version}:retry:0")
    assert active.dynamic_partitions_requests[0].partition_keys == [partition_key]
    assert shadow.run_requests == []
    assert shadow.dynamic_partitions_requests == []
    assert active.cursor == shadow.cursor

    # Live sensor defs honor the exact default trigger-mode gate.
    context = build_sensor_context(
        resources={"graphiti_change_event_source": source},
        cursor=None,
    )
    # Defaults are background + partitions off → SkipReason.
    tick = graphiti_change_sensor.evaluate_tick(context)
    assert tick.skip_message == "GRAPHITI_TRIGGER_MODE is not sensor"


def test_live_named_partition_run_matches_outbox_data_version_and_persists_outputs(db):
    novel, chapter = _add_novel_with_chapter(db)
    event = record_chapter_change(db, operation="create", chapter=chapter)
    db.commit()

    expected_version = source_trigger_version_for_chapter(chapter)
    assert event.source_trigger_version == expected_version
    partition_key = encode_graphiti_partition_key(novel.id, chapter.chapter_number)

    CountingExtractor.calls = 0
    instance = DagsterInstance.ephemeral()
    run_id, result = run_pipeline(
        novel_id=novel.id,
        chapter_number=chapter.chapter_number,
        session_factory=TestingSessionLocal,
        instance=instance,
        extractor=CountingExtractor(),
        episode_writer=InMemoryGraphitiEpisodeWriter(),
    )

    assert result.success is True
    assert run_id
    assert CountingExtractor.calls == 1
    assert len(InMemoryGraphitiEpisodeWriter.writes) == 1

    # Named job / partition identity is visible on the live instance.
    records = instance.get_run_records()
    assert records
    dagster_run = records[0].dagster_run
    assert dagster_run.job_name == "graphiti_ingest_job"
    assert dagster_run.tags.get("dagster/partition") == partition_key
    assert dagster_run.tags.get("novwr/novel_id") == str(novel.id)
    assert dagster_run.tags.get("novwr/chapter_number") == str(chapter.chapter_number)

    # Source DataVersion must equal the durable outbox trigger version.
    source_events = list(
        instance.fetch_materializations(
            records_filter=AssetKey("graphiti_source_chapters"),
            limit=5,
        ).records
    )
    assert source_events
    mat_event = source_events[0].asset_materialization
    assert mat_event is not None
    assert mat_event.tags.get("dagster/data_version") == expected_version
    meta_value = mat_event.metadata["source_trigger_version"]
    assert getattr(meta_value, "value", meta_value) == expected_version

    outputs = (
        db.query(PipelineAssetOutput)
        .filter(
            PipelineAssetOutput.novel_id == novel.id,
            PipelineAssetOutput.chapter_number == chapter.chapter_number,
        )
        .all()
    )
    by_key = {row.dagster_asset_key: row for row in outputs}
    for key in (
        GRAPHITI_SOURCE_CHAPTERS,
        GRAPHITI_EPISODE_REQUESTS,
        CHAPTER_GRAPH_PAYLOAD,
        GRAPHITI_INGEST_RESULT,
        GRAPHITI_INGEST_STATUS,
    ):
        assert key in by_key
        assert by_key[key].partition_key == partition_key
        assert by_key[key].data_version == expected_version
        assert by_key[key].input_fingerprint
        assert by_key[key].payload_json is not None


def test_live_native_iomanager_roundtrip_without_checkpoint_rows(db):
    novel, chapter = _add_novel_with_chapter(db)
    partition_key = encode_graphiti_partition_key(novel.id, chapter.chapter_number)
    data_version = source_trigger_version_for_chapter(chapter)
    manager = GraphitiDBIOManager(
        session_factory=TestingSessionLocal,
        write_legacy_checkpoint=False,
    )
    payload = {
        "ingested": [{"chapter_number": chapter.chapter_number}],
        "skipped": [],
    }
    context = SimpleNamespace(
        asset_key=AssetKey(GRAPHITI_INGEST_STATUS),
        partition_key=partition_key,
        run_id="native-run-1",
        run_tags={"graphiti/source_trigger_version": data_version},
        log=SimpleNamespace(info=lambda *a, **k: None),
        output_metadata={},
        add_output_metadata=lambda metadata: context.output_metadata.update(metadata),
    )
    manager.handle_output(context, payload)

    assert db.query(PipelineAssetCheckpoint).count() == 0
    row = (
        db.query(PipelineAssetOutput)
        .filter(
            PipelineAssetOutput.partition_key == partition_key,
            PipelineAssetOutput.data_version == data_version,
            PipelineAssetOutput.dagster_asset_key == GRAPHITI_INGEST_STATUS,
        )
        .one()
    )
    assert row.payload_json == payload

    loaded = load_graphiti_output(
        TestingSessionLocal,
        novel_id=novel.id,
        chapter_number=chapter.chapter_number,
        asset_key=GRAPHITI_INGEST_STATUS,
        input_fingerprint=data_version,
        partition_key=partition_key,
        data_version=data_version,
    )
    assert loaded == payload


def test_live_resume_after_writer_failure_uses_persisted_upstream(db):
    novel, chapter = _add_novel_with_chapter(db)
    CountingExtractor.calls = 0
    instance = DagsterInstance.ephemeral()

    _, first = run_pipeline(
        novel_id=novel.id,
        chapter_number=chapter.chapter_number,
        session_factory=TestingSessionLocal,
        instance=instance,
        extractor=CountingExtractor(),
        episode_writer=FailingWriter(),
    )
    assert first.success is False
    assert CountingExtractor.calls == 1

    _, second = run_pipeline(
        novel_id=novel.id,
        chapter_number=chapter.chapter_number,
        session_factory=TestingSessionLocal,
        instance=instance,
        extractor=MustNotRunExtractor(),
        episode_writer=InMemoryGraphitiEpisodeWriter(),
    )
    assert second.success is True
    assert second.is_node_untouched(CHAPTER_GRAPH_PAYLOAD)
    assert second.is_node_success(GRAPHITI_INGEST_RESULT)
    assert len(InMemoryGraphitiEpisodeWriter.writes) == 1


def test_live_manual_retry_changes_run_key_after_outbox_write(db):
    novel, chapter = _add_novel_with_chapter(db)
    update = record_chapter_change(db, operation="update", chapter=chapter)
    db.commit()
    retry = record_manual_retry(db, chapter=chapter)
    db.commit()

    source = SessionFactoryGraphitiChangeEventSource()
    source._session_factory = TestingSessionLocal
    result = evaluate_graphiti_changes(source=source, cursor=None, shadow=False)

    keys = [req.run_key for req in result.run_requests]
    partition_key = encode_graphiti_partition_key(novel.id, chapter.chapter_number)
    assert (
        f"graphiti:{partition_key}:{update.source_trigger_version}:retry:0" in keys
    )
    assert f"graphiti:{partition_key}:{retry.source_trigger_version}:retry:{retry.retry_generation}" in keys
    assert retry.retry_generation >= 1
    # Same content identity; only generation advances.
    assert retry.source_trigger_version == update.source_trigger_version


def test_live_asset_state_projection_after_successful_partition_run(db):
    novel, chapter = _add_novel_with_chapter(db)
    record_chapter_change(db, operation="update", chapter=chapter)
    db.commit()
    instance = DagsterInstance.ephemeral()
    run_pipeline(
        novel_id=novel.id,
        chapter_number=chapter.chapter_number,
        session_factory=TestingSessionLocal,
        instance=instance,
        extractor=CountingExtractor(),
        episode_writer=InMemoryGraphitiEpisodeWriter(),
    )

    projected = graphiti_native_state_summary(
        db,
        novel_id=novel.id,
        chapter_number=chapter.chapter_number,
        instance=instance,
    )
    assert projected["partition_key"] == encode_graphiti_partition_key(
        novel.id, chapter.chapter_number
    )
    assert projected["deleted"] is False
    checkpoints = {
        item["dagster_asset_key"]: item for item in projected.get("checkpoints", [])
    }
    for key in GRAPHITI_SOURCE_CHAPTERS, GRAPHITI_INGEST_STATUS:
        assert key in checkpoints
        assert checkpoints[key]["status"] == "completed"
        assert checkpoints[key]["source_trigger_version"] == (
            source_trigger_version_for_chapter(chapter)
        )
        assert checkpoints[key]["materialized_data_version"] == (
            source_trigger_version_for_chapter(chapter)
        )


def test_live_sensor_to_run_pipeline_end_to_end(db, monkeypatch):
    """Outbox → RunRequest evaluation → manually invoked named partition job."""
    novel, chapter = _add_novel_with_chapter(db, content="第一次入图正文。")
    event = record_chapter_change(db, operation="create", chapter=chapter)
    db.commit()

    source = SessionFactoryGraphitiChangeEventSource()
    source._session_factory = TestingSessionLocal
    sensor_result = evaluate_graphiti_changes(source=source, cursor=None, shadow=False)
    assert len(sensor_result.run_requests) == 1
    request = sensor_result.run_requests[0]
    assert request.partition_key == encode_graphiti_partition_key(
        novel.id, chapter.chapter_number
    )

    instance = DagsterInstance.ephemeral()
    # Apply dynamic partition add the way a daemon would honor SensorResult.
    for add_req in sensor_result.dynamic_partitions_requests:
        instance.add_dynamic_partitions(add_req.partitions_def_name, add_req.partition_keys)
    assert request.partition_key in instance.get_dynamic_partitions(GRAPHITI_PARTITIONS_NAME)

    CountingExtractor.calls = 0
    run_id, result = run_pipeline(
        novel_id=int(request.tags["novwr/novel_id"]),
        chapter_number=int(request.tags["novwr/chapter_number"]),
        session_factory=TestingSessionLocal,
        instance=instance,
        extractor=CountingExtractor(),
        episode_writer=InMemoryGraphitiEpisodeWriter(),
    )
    assert result.success is True
    assert run_id
    assert CountingExtractor.calls == 1

    # Cursor advance leaves no backlog for a subsequent tick.
    second = evaluate_graphiti_changes(
        source=source, cursor=sensor_result.cursor, shadow=False
    )
    from dagster import SkipReason

    assert isinstance(second, SkipReason)

    # Content change creates a new outbox version and a distinct run key.
    chapter.content = "第二次改写正文。"
    db.add(chapter)
    changed = record_chapter_change(db, operation="update", chapter=chapter)
    db.commit()
    assert changed.source_trigger_version != event.source_trigger_version
    third = evaluate_graphiti_changes(
        source=source, cursor=sensor_result.cursor, shadow=False
    )
    assert len(third.run_requests) == 1
    assert third.run_requests[0].run_key != request.run_key


def _sensor_origin(name: str) -> RemoteInstigatorOrigin:
    return RemoteInstigatorOrigin(
        RemoteRepositoryOrigin(
            RegisteredCodeLocationOrigin("novelwriter"),
            "__repository__",
        ),
        name,
    )


def test_live_dagster_instance_persists_shadow_and_active_cursors_independently(
    tmp_path,
):
    dagster_home = tmp_path / "dagster-home"
    dagster_home.mkdir()
    instance = DagsterInstance.local_temp(str(dagster_home))
    shadow_origin = _sensor_origin("graphiti_change_shadow_sensor")
    active_origin = _sensor_origin("graphiti_change_sensor")
    shadow_state = InstigatorState(
        shadow_origin,
        InstigatorType.SENSOR,
        InstigatorStatus.RUNNING,
        SensorInstigatorData(cursor='{"last_event_id":11,"schema_version":1}'),
    )
    active_state = InstigatorState(
        active_origin,
        InstigatorType.SENSOR,
        InstigatorStatus.RUNNING,
        SensorInstigatorData(cursor='{"last_event_id":7,"schema_version":1}'),
    )
    instance.add_instigator_state(shadow_state)
    instance.add_instigator_state(active_state)
    instance.dispose()

    reopened = DagsterInstance.local_temp(str(dagster_home))
    persisted_shadow = reopened.get_instigator_state(
        shadow_origin.get_id(), shadow_origin.get_selector().get_id()
    )
    persisted_active = reopened.get_instigator_state(
        active_origin.get_id(), active_origin.get_selector().get_id()
    )

    assert persisted_shadow.instigator_data.cursor.endswith("11,\"schema_version\":1}")
    assert persisted_active.instigator_data.cursor.endswith("7,\"schema_version\":1}")
    reopened.update_instigator_state(
        persisted_active.with_data(
            SensorInstigatorData(cursor='{"last_event_id":12,"schema_version":1}')
        )
    )
    unchanged_shadow = reopened.get_instigator_state(
        shadow_origin.get_id(), shadow_origin.get_selector().get_id()
    )
    changed_active = reopened.get_instigator_state(
        active_origin.get_id(), active_origin.get_selector().get_id()
    )
    assert unchanged_shadow.instigator_data.cursor.endswith("11,\"schema_version\":1}")
    assert changed_active.instigator_data.cursor.endswith("12,\"schema_version\":1}")
    reopened.dispose()
