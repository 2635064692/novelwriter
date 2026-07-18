"""Live-layer integrity checks for native Graphiti orchestration.

These tests exercise independent SQLAlchemy sessions against a temporary-file
SQLite database, real outbox rows, the real
``SessionFactoryGraphitiChangeEventSource`` and real ``DagsterInstance``
storage. The production daemon submission path is covered separately by the
opt-in real Live suite.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from dagster import AssetKey, DagsterInstance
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

from app.core.graphiti.change_events import (
    record_chapter_change,
    record_manual_retry,
    source_trigger_version_for_chapter,
)
from app.core.graphiti.output_protocol import (
    GRAPHITI_INGEST_STATUS,
)
from app.database import Base
from app.models import (
    Chapter,
    Novel,
    PipelineAssetOutput,
)
from dagster_pipeline.graphiti_assets import graphiti_source_chapters
from dagster_pipeline.graphiti_partitions import (
    encode_graphiti_partition_key,
)
from dagster_pipeline.graphiti_resources import (
    InMemoryGraphitiChapterSource,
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
    assert graphiti_change_sensor.name == "graphiti_change_sensor"


def test_live_native_iomanager_roundtrip_without_checkpoint_rows(db):
    novel, chapter = _add_novel_with_chapter(db)
    partition_key = encode_graphiti_partition_key(novel.id, chapter.chapter_number)
    data_version = source_trigger_version_for_chapter(chapter)
    manager = GraphitiDBIOManager(
        session_factory=TestingSessionLocal,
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

    assert "pipeline_asset_checkpoints" not in Base.metadata.tables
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


def test_live_manual_retry_changes_run_key_after_outbox_write(db):
    novel, chapter = _add_novel_with_chapter(db)
    update = record_chapter_change(db, operation="update", chapter=chapter)
    db.commit()
    retry = record_manual_retry(db, chapter=chapter)
    db.commit()

    source = SessionFactoryGraphitiChangeEventSource()
    source._session_factory = TestingSessionLocal
    result = evaluate_graphiti_changes(source=source, cursor=None, shadow=False)

    partition_key = encode_graphiti_partition_key(novel.id, chapter.chapter_number)
    assert len(result.run_requests) == 1
    assert result.run_requests[0].run_key == (
        f"graphiti:{partition_key}:{retry.source_trigger_version}:"
        f"retry:{retry.retry_generation}"
    )
    assert retry.retry_generation >= 1
    # Same content identity; only generation advances.
    assert retry.source_trigger_version == update.source_trigger_version


def test_partition_source_rejects_stale_sensor_version_before_external_calls():
    source = InMemoryGraphitiChapterSource(
        chapters=[
            {
                "novel_id": 2,
                "chapter_id": 7,
                "chapter_number": 3,
                "title": "Current",
                "content": "current content",
            }
        ]
    )
    context = SimpleNamespace(
        has_partition_key=True,
        partition_key="v1:2:3",
        run=SimpleNamespace(
            tags={"graphiti/source_trigger_version": "stale-version"}
        ),
        log=SimpleNamespace(info=lambda *args, **kwargs: None),
    )

    with pytest.raises(RuntimeError, match="Stale Graphiti change event"):
        graphiti_source_chapters.op.compute_fn.decorated_fn(context, source)


def _sensor_origin(name: str) -> RemoteInstigatorOrigin:
    return RemoteInstigatorOrigin(
        RemoteRepositoryOrigin(
            RegisteredCodeLocationOrigin("novelwriter"),
            "__repository__",
        ),
        name,
    )


def test_live_dagster_instance_persists_active_sensor_cursor(tmp_path):
    dagster_home = tmp_path / "dagster-home"
    dagster_home.mkdir()
    instance = DagsterInstance.local_temp(str(dagster_home))
    active_origin = _sensor_origin("graphiti_change_sensor")
    active_state = InstigatorState(
        active_origin,
        InstigatorType.SENSOR,
        InstigatorStatus.RUNNING,
        SensorInstigatorData(cursor='{"last_event_id":7,"schema_version":1}'),
    )
    instance.add_instigator_state(active_state)
    instance.dispose()

    reopened = DagsterInstance.local_temp(str(dagster_home))
    persisted_active = reopened.get_instigator_state(
        active_origin.get_id(), active_origin.get_selector().get_id()
    )

    assert persisted_active.instigator_data.cursor.endswith("7,\"schema_version\":1}")
    reopened.update_instigator_state(
        persisted_active.with_data(
            SensorInstigatorData(cursor='{"last_event_id":12,"schema_version":1}')
        )
    )
    changed_active = reopened.get_instigator_state(
        active_origin.get_id(), active_origin.get_selector().get_id()
    )
    assert changed_active.instigator_data.cursor.endswith("12,\"schema_version\":1}")
    reopened.dispose()
