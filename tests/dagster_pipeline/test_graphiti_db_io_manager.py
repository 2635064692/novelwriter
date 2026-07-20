from __future__ import annotations

from types import MappingProxyType, SimpleNamespace

import pytest
from dagster import AssetKey
from sqlalchemy import StaticPool, create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Chapter, Novel, PipelineAssetOutput
from dagster_pipeline.io_managers import (
    GraphitiDBIOManager,
    MissingPipelineAssetOutput,
    load_graphiti_output,
    prune_graphiti_asset_outputs,
)

engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


@pytest.fixture
def db():
    Base.metadata.create_all(bind=engine)
    session = TestingSessionLocal()
    novel = Novel(title="T", author="A", file_path="/tmp/t.txt")
    session.add(novel)
    session.flush()
    session.add(
        Chapter(
            novel_id=novel.id,
            chapter_number=1,
            title="Ch",
            content="正文",
        )
    )
    session.commit()
    try:
        yield session, novel
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


def _output_context(novel_id: int, version: str):
    return SimpleNamespace(
        asset_key=AssetKey("graphiti_ingest_status"),
        partition_key=f"v1:{novel_id}:1",
        run_id=f"run-{version}",
        run_tags={"graphiti/source_trigger_version": version},
    )


def _input_context(novel_id: int, version: str):
    partition_key = f"v1:{novel_id}:1"
    return SimpleNamespace(
        upstream_output=SimpleNamespace(
            asset_key=AssetKey("graphiti_ingest_status"),
            partition_key=partition_key,
        ),
        partition_key=partition_key,
        run_tags={"graphiti/source_trigger_version": version},
    )


def test_partitioned_io_manager_persists_and_loads_without_checkpoint_table(db):
    session, novel = db
    manager = GraphitiDBIOManager(session_factory=TestingSessionLocal)

    manager.handle_output(_output_context(novel.id, "source-v1"), {"status": "success"})

    output = session.query(PipelineAssetOutput).one()
    assert output.partition_key == f"v1:{novel.id}:1"
    assert output.data_version == "source-v1"
    assert output.output_metadata["output_protocol"] == "graphiti-output-v2"
    assert manager.load_input(_input_context(novel.id, "source-v1")) == {
        "status": "success"
    }
    assert "pipeline_asset_checkpoints" not in Base.metadata.tables


def test_partitioned_io_manager_accepts_immutable_run_tags(db):
    session, novel = db
    context = _output_context(novel.id, "source-v1")
    context.run_tags = MappingProxyType(context.run_tags)
    manager = GraphitiDBIOManager(session_factory=TestingSessionLocal)

    manager.handle_output(context, {"status": "success"})

    assert session.query(PipelineAssetOutput).one().data_version == "source-v1"


def test_partitioned_io_manager_reads_tags_from_step_context(db):
    session, novel = db
    context = _output_context(novel.id, "ignored")
    del context.run_tags
    context.step_context = SimpleNamespace(
        dagster_run=SimpleNamespace(
            tags={"graphiti/source_trigger_version": "source-v2"}
        )
    )
    manager = GraphitiDBIOManager(session_factory=TestingSessionLocal)

    manager.handle_output(context, {"status": "success"})

    assert session.query(PipelineAssetOutput).one().data_version == "source-v2"


def test_load_graphiti_output_uses_partition_and_version(db):
    session, novel = db
    manager = GraphitiDBIOManager(session_factory=TestingSessionLocal)
    manager.handle_output(_output_context(novel.id, "source-v2"), {"status": "fresh"})

    assert load_graphiti_output(
        TestingSessionLocal,
        novel_id=novel.id,
        chapter_number=1,
        asset_key="graphiti_ingest_status",
        input_fingerprint="source-v2",
        partition_key=f"v1:{novel.id}:1",
        data_version="source-v2",
    ) == {"status": "fresh"}


def test_missing_version_raises_explicit_error(db):
    _session, novel = db
    with pytest.raises(MissingPipelineAssetOutput):
        load_graphiti_output(
            TestingSessionLocal,
            novel_id=novel.id,
            chapter_number=1,
            asset_key="graphiti_ingest_status",
            input_fingerprint="missing",
            partition_key=f"v1:{novel.id}:1",
            data_version="missing",
        )


def test_retention_is_independent_of_removed_checkpoint_table(db):
    session, novel = db
    manager = GraphitiDBIOManager(session_factory=TestingSessionLocal)
    for version in ("v1", "v2", "v3"):
        manager.handle_output(_output_context(novel.id, version), {"version": version})

    deleted = prune_graphiti_asset_outputs(
        session,
        novel_id=novel.id,
        chapter_number=1,
        dagster_asset_key="graphiti_ingest_status",
        keep_latest=2,
    )
    session.commit()

    assert deleted == 1
    assert session.query(PipelineAssetOutput).count() == 2
