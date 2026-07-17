from __future__ import annotations

from types import SimpleNamespace
from typing import Any, ClassVar

import pytest
from dagster import AssetKey, DagsterInstance
from sqlalchemy import StaticPool, create_engine
from sqlalchemy.orm import sessionmaker

from app.core.graphiti.checkpoints import (
    CHAPTER_GRAPH_PAYLOAD,
    CHECKPOINT_STATUS_COMPLETED,
    CHECKPOINT_STATUS_FAILED,
    CHECKPOINT_STATUS_STALE,
    GRAPHITI_EPISODE_REQUESTS,
    GRAPHITI_INGEST_RESULT,
    GRAPHITI_SOURCE_CHAPTERS,
    prune_graphiti_asset_outputs,
)
from app.core.graphiti.lifecycle import mark_chapter_graph_stale, run_pipeline
from app.database import Base
from app.models import Chapter, Novel, PipelineAssetCheckpoint, PipelineAssetOutput
from dagster_pipeline.graphiti_resources import (
    GraphitiEpisodeWriter,
    GraphitiExtractionResult,
    GraphitiExtractor,
    InMemoryGraphitiEpisodeWriter,
)
from dagster_pipeline.io_managers import (
    GraphitiDBIOManager,
    load_graphiti_output,
    prune_graphiti_asset_outputs as prune_versioned_graphiti_outputs,
)


engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


@pytest.fixture(scope="function")
def db():
    Base.metadata.create_all(bind=engine)
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture(autouse=True)
def _reset_writes():
    InMemoryGraphitiEpisodeWriter.writes.clear()
    yield
    InMemoryGraphitiEpisodeWriter.writes.clear()


def _add_novel_with_chapter(db, *, chapter_number: int = 1) -> Novel:
    novel = Novel(title="T", author="A", file_path="/tmp/t.txt")
    db.add(novel)
    db.commit()
    db.refresh(novel)
    db.add(
        Chapter(
            novel_id=novel.id,
            chapter_number=chapter_number,
            title="Ch",
            content="陈凡在青石镇设局。",
        )
    )
    db.commit()
    return novel


def _checkpoints(db, novel_id: int) -> dict[str, PipelineAssetCheckpoint]:
    rows = (
        db.query(PipelineAssetCheckpoint)
        .filter(PipelineAssetCheckpoint.novel_id == novel_id)
        .all()
    )
    return {row.dagster_asset_key: row for row in rows}


def test_partitioned_io_manager_persists_without_legacy_checkpoint(db):
    novel = _add_novel_with_chapter(db)
    partition_key = f"v1:{novel.id}:1"
    source_version = "source-v1"
    manager = GraphitiDBIOManager(
        session_factory=TestingSessionLocal,
        write_legacy_checkpoint=False,
    )
    output_context = SimpleNamespace(
        asset_key=AssetKey("graphiti_ingest_status"),
        partition_key=partition_key,
        run_id="sensor-run",
        run_tags={"graphiti/source_trigger_version": source_version},
    )

    manager.handle_output(output_context, {"status": "success"})

    output = db.query(PipelineAssetOutput).one()
    assert output.novel_id == novel.id
    assert output.chapter_number == 1
    assert output.partition_key == partition_key
    assert output.data_version == source_version
    assert db.query(PipelineAssetCheckpoint).count() == 0

    input_context = SimpleNamespace(
        upstream_output=SimpleNamespace(
            asset_key=AssetKey("graphiti_ingest_status"),
            partition_key=partition_key,
        ),
        partition_key=partition_key,
        run_tags={"graphiti/source_trigger_version": source_version},
    )
    assert manager.load_input(input_context) == {"status": "success"}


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
        )

    def model_name(self) -> str:
        return "test-model"


class FailingExtractor(CountingExtractor):
    def extract(self, **kwargs: Any) -> GraphitiExtractionResult:
        type(self).calls += 1
        raise RuntimeError("llm failed")


class ParseErrorExtractor(CountingExtractor):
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
            raw_response="garbage",
            parse_error="JSON parse error",
        )


class MustNotRunExtractor(CountingExtractor):
    def extract(self, **kwargs: Any) -> GraphitiExtractionResult:
        raise AssertionError("extractor should not run when payload checkpoint exists")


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


def test_resume_from_payload_after_llm_asset_failure(db):
    novel = _add_novel_with_chapter(db)
    FailingExtractor.calls = 0

    _, first = run_pipeline(
        novel_id=novel.id,
        chapter_number=1,
        session_factory=TestingSessionLocal,
        instance=DagsterInstance.ephemeral(),
        extractor=FailingExtractor(),
        episode_writer=InMemoryGraphitiEpisodeWriter(),
    )

    assert first.success is False
    assert FailingExtractor.calls == 1
    checkpoints = _checkpoints(db, novel.id)
    assert checkpoints[GRAPHITI_SOURCE_CHAPTERS].status == CHECKPOINT_STATUS_COMPLETED
    assert checkpoints[GRAPHITI_EPISODE_REQUESTS].status == CHECKPOINT_STATUS_COMPLETED
    assert checkpoints[CHAPTER_GRAPH_PAYLOAD].status == CHECKPOINT_STATUS_FAILED

    CountingExtractor.calls = 0
    _, second = run_pipeline(
        novel_id=novel.id,
        chapter_number=1,
        session_factory=TestingSessionLocal,
        instance=DagsterInstance.ephemeral(),
        extractor=CountingExtractor(),
        episode_writer=InMemoryGraphitiEpisodeWriter(),
    )

    assert second.success is True
    assert second.is_node_untouched(GRAPHITI_SOURCE_CHAPTERS)
    assert second.is_node_untouched(GRAPHITI_EPISODE_REQUESTS)
    assert second.is_node_success(CHAPTER_GRAPH_PAYLOAD)
    assert CountingExtractor.calls == 1
    assert len(InMemoryGraphitiEpisodeWriter.writes) == 1


def test_resume_from_ingest_after_neo4j_writer_failure_without_reextracting(db):
    novel = _add_novel_with_chapter(db)
    CountingExtractor.calls = 0

    _, first = run_pipeline(
        novel_id=novel.id,
        chapter_number=1,
        session_factory=TestingSessionLocal,
        instance=DagsterInstance.ephemeral(),
        extractor=CountingExtractor(),
        episode_writer=FailingWriter(),
    )

    assert first.success is False
    assert CountingExtractor.calls == 1
    checkpoints = _checkpoints(db, novel.id)
    assert checkpoints[CHAPTER_GRAPH_PAYLOAD].status == CHECKPOINT_STATUS_COMPLETED
    assert checkpoints[GRAPHITI_INGEST_RESULT].status == CHECKPOINT_STATUS_FAILED

    _, second = run_pipeline(
        novel_id=novel.id,
        chapter_number=1,
        session_factory=TestingSessionLocal,
        instance=DagsterInstance.ephemeral(),
        extractor=MustNotRunExtractor(),
        episode_writer=InMemoryGraphitiEpisodeWriter(),
    )

    assert second.success is True
    assert second.is_node_untouched(CHAPTER_GRAPH_PAYLOAD)
    assert second.is_node_success(GRAPHITI_INGEST_RESULT)
    assert len(InMemoryGraphitiEpisodeWriter.writes) == 1


def test_parse_error_payload_is_saved_but_not_reused_as_completed(db):
    novel = _add_novel_with_chapter(db)
    ParseErrorExtractor.calls = 0

    _, first = run_pipeline(
        novel_id=novel.id,
        chapter_number=1,
        session_factory=TestingSessionLocal,
        instance=DagsterInstance.ephemeral(),
        extractor=ParseErrorExtractor(),
        episode_writer=InMemoryGraphitiEpisodeWriter(),
    )

    assert first.success is True
    assert ParseErrorExtractor.calls == 1
    checkpoints = _checkpoints(db, novel.id)
    assert checkpoints[CHAPTER_GRAPH_PAYLOAD].status == CHECKPOINT_STATUS_FAILED
    assert checkpoints[CHAPTER_GRAPH_PAYLOAD].output_id is not None
    assert checkpoints[CHAPTER_GRAPH_PAYLOAD].error == "JSON parse error"

    CountingExtractor.calls = 0
    _, second = run_pipeline(
        novel_id=novel.id,
        chapter_number=1,
        session_factory=TestingSessionLocal,
        instance=DagsterInstance.ephemeral(),
        extractor=CountingExtractor(),
        episode_writer=InMemoryGraphitiEpisodeWriter(),
    )

    assert second.success is True
    assert second.is_node_untouched(GRAPHITI_SOURCE_CHAPTERS)
    assert second.is_node_untouched(GRAPHITI_EPISODE_REQUESTS)
    assert second.is_node_success(CHAPTER_GRAPH_PAYLOAD)
    assert CountingExtractor.calls == 1


def test_mark_chapter_graph_stale_marks_existing_checkpoints_stale(db):
    novel = _add_novel_with_chapter(db)
    _, result = run_pipeline(
        novel_id=novel.id,
        chapter_number=1,
        session_factory=TestingSessionLocal,
        instance=DagsterInstance.ephemeral(),
        extractor=CountingExtractor(),
        episode_writer=InMemoryGraphitiEpisodeWriter(),
    )
    assert result.success is True

    mark_chapter_graph_stale(db, novel_id=novel.id, chapter_number=1)
    db.commit()

    statuses = {row.status for row in _checkpoints(db, novel.id).values()}
    assert statuses == {CHECKPOINT_STATUS_STALE}


def test_retention_prunes_old_outputs_but_keeps_current_checkpoint(db):
    novel = _add_novel_with_chapter(db)
    outputs = []
    for index in range(5):
        output = PipelineAssetOutput(
            novel_id=novel.id,
            asset_kind="graphiti",
            chapter_number=1,
            dagster_asset_key=CHAPTER_GRAPH_PAYLOAD,
            input_fingerprint=f"fp-{index}",
            payload_json=[],
            payload_hash=f"hash-{index}",
        )
        db.add(output)
        db.flush()
        outputs.append(output)
    db.add(
        PipelineAssetCheckpoint(
            novel_id=novel.id,
            asset_kind="graphiti",
            chapter_number=1,
            dagster_asset_key=CHAPTER_GRAPH_PAYLOAD,
            status=CHECKPOINT_STATUS_COMPLETED,
            input_fingerprint="fp-0",
            output_id=outputs[0].id,
        )
    )
    db.commit()

    deleted = prune_graphiti_asset_outputs(
        db,
        novel_id=novel.id,
        chapter_number=1,
        dagster_asset_key=CHAPTER_GRAPH_PAYLOAD,
        keep_latest=2,
    )
    db.commit()

    remaining_ids = {
        row.id
        for row in db.query(PipelineAssetOutput)
        .filter(PipelineAssetOutput.novel_id == novel.id)
        .all()
    }
    assert deleted == 2
    assert outputs[0].id in remaining_ids
    assert outputs[-1].id in remaining_ids
    assert outputs[-2].id in remaining_ids


def test_load_output_without_checkpoint_uses_partition_version_key(db):
    novel = _add_novel_with_chapter(db)
    db.add(
        PipelineAssetOutput(
            novel_id=novel.id,
            asset_kind="graphiti",
            chapter_number=1,
            dagster_asset_key=GRAPHITI_EPISODE_REQUESTS,
            input_fingerprint="legacy-fingerprint",
            partition_key=f"v1:{novel.id}:1",
            data_version="data-v2",
            payload_json=[{"episode": "one"}],
            payload_hash="hash",
        )
    )
    db.commit()

    assert (
        db.query(PipelineAssetCheckpoint)
        .filter(PipelineAssetCheckpoint.novel_id == novel.id)
        .count()
        == 0
    )
    loaded = load_graphiti_output(
        TestingSessionLocal,
        novel_id=novel.id,
        chapter_number=1,
        asset_key=GRAPHITI_EPISODE_REQUESTS,
        input_fingerprint="not-the-legacy-key",
        partition_key=f"v1:{novel.id}:1",
        data_version="data-v2",
    )
    assert loaded == [{"episode": "one"}]


def test_load_output_falls_back_to_legacy_fingerprint_without_checkpoint(db):
    novel = _add_novel_with_chapter(db)
    db.add(
        PipelineAssetOutput(
            novel_id=novel.id,
            asset_kind="graphiti",
            chapter_number=1,
            dagster_asset_key=GRAPHITI_EPISODE_REQUESTS,
            input_fingerprint="legacy-only",
            payload_json=[{"episode": "legacy"}],
            payload_hash="hash",
        )
    )
    db.commit()

    loaded = load_graphiti_output(
        TestingSessionLocal,
        novel_id=novel.id,
        chapter_number=1,
        asset_key=GRAPHITI_EPISODE_REQUESTS,
        input_fingerprint="legacy-only",
    )
    assert loaded == [{"episode": "legacy"}]


def test_versioned_retention_does_not_keep_checkpoint_references(db):
    novel = _add_novel_with_chapter(db)
    outputs = []
    for index in range(4):
        output = PipelineAssetOutput(
            novel_id=novel.id,
            asset_kind="graphiti",
            chapter_number=1,
            dagster_asset_key=CHAPTER_GRAPH_PAYLOAD,
            input_fingerprint=f"version-{index}",
            partition_key=f"v1:{novel.id}:1",
            data_version=f"version-{index}",
            payload_json=[],
            payload_hash=f"hash-{index}",
        )
        db.add(output)
        db.flush()
        outputs.append(output)
    db.add(
        PipelineAssetCheckpoint(
            novel_id=novel.id,
            asset_kind="graphiti",
            chapter_number=1,
            dagster_asset_key=CHAPTER_GRAPH_PAYLOAD,
            status=CHECKPOINT_STATUS_COMPLETED,
            input_fingerprint="version-0",
            output_id=outputs[0].id,
        )
    )
    db.commit()

    deleted = prune_versioned_graphiti_outputs(
        db,
        novel_id=novel.id,
        chapter_number=1,
        dagster_asset_key=CHAPTER_GRAPH_PAYLOAD,
        keep_latest=2,
    )
    db.commit()

    remaining = {
        row.data_version
        for row in db.query(PipelineAssetOutput)
        .filter(PipelineAssetOutput.novel_id == novel.id)
        .all()
    }
    assert deleted == 2
    assert remaining == {"version-2", "version-3"}
