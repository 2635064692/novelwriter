from types import SimpleNamespace

from sqlalchemy import StaticPool, create_engine
from sqlalchemy.orm import sessionmaker

from app.core.derived_assets import DERIVED_ASSET_KIND_GRAPHITI
from app.core.graphiti.change_events import (
    record_chapter_change,
    source_trigger_version_for_chapter,
)
from app.core.graphiti.output_protocol import GRAPHITI_INGEST_ASSET_KEYS
from app.core.graphiti.rerun_policy import (
    build_run_graph_nodes,
    evaluate_graphiti_rerun,
)
from app.database import Base
from app.models import Chapter, Novel, PipelineAssetOutput


def _session():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def _seed_chapter(db):
    novel = Novel(title="N", author="A", file_path="/tmp/n.txt")
    db.add(novel)
    db.flush()
    chapter = Chapter(
        novel_id=novel.id,
        chapter_number=1,
        title="T",
        content="C",
    )
    db.add(chapter)
    db.flush()
    return novel, chapter


def _output(db, chapter, *, data_version: str, asset_key: str):
    row = PipelineAssetOutput(
        novel_id=chapter.novel_id,
        asset_kind=DERIVED_ASSET_KIND_GRAPHITI,
        chapter_number=chapter.chapter_number,
        dagster_asset_key=asset_key,
        input_fingerprint=data_version,
        partition_key=f"v1:{chapter.novel_id}:{chapter.chapter_number}",
        data_version=data_version,
        payload_json={"ok": True},
        payload_hash="hash",
    )
    db.add(row)
    db.commit()
    return row


def test_all_completed_disallows_rerun():
    db = _session()
    _, chapter = _seed_chapter(db)
    version = source_trigger_version_for_chapter(chapter)
    for key in GRAPHITI_INGEST_ASSET_KEYS:
        _output(db, chapter, data_version=version, asset_key=key)

    decision = evaluate_graphiti_rerun(
        db,
        novel_id=chapter.novel_id,
        chapter_number=chapter.chapter_number,
    )
    assert decision["allowed"] is False
    assert decision["reason_code"] == "RERUN_NOT_ALLOWED"


def test_missing_allows_rerun():
    db = _session()
    _, chapter = _seed_chapter(db)
    db.commit()

    decision = evaluate_graphiti_rerun(
        db,
        novel_id=chapter.novel_id,
        chapter_number=chapter.chapter_number,
    )
    assert decision["allowed"] is True


def test_stale_allows_rerun():
    db = _session()
    _, chapter = _seed_chapter(db)
    for key in GRAPHITI_INGEST_ASSET_KEYS:
        _output(db, chapter, data_version="old", asset_key=key)
    chapter.content = "changed"
    record_chapter_change(db, operation="update", chapter=chapter)
    db.commit()

    decision = evaluate_graphiti_rerun(
        db,
        novel_id=chapter.novel_id,
        chapter_number=chapter.chapter_number,
    )
    assert decision["allowed"] is True


def test_in_flight_disallows_rerun():
    db = _session()
    _, chapter = _seed_chapter(db)
    db.commit()
    version = source_trigger_version_for_chapter(chapter)
    record = SimpleNamespace(
        dagster_run=SimpleNamespace(
            run_id="run-1",
            status=SimpleNamespace(value="STARTED"),
            tags={
                "novwr/workflow": "graphiti_ingest",
                "novwr/asset_kind": "graphiti",
                "novwr/novel_id": str(chapter.novel_id),
                "novwr/chapter_number": str(chapter.chapter_number),
                "graphiti/source_trigger_version": version,
            },
        )
    )
    instance = SimpleNamespace(get_run_records=lambda **_: [record])

    decision = evaluate_graphiti_rerun(
        db,
        novel_id=chapter.novel_id,
        chapter_number=chapter.chapter_number,
        instance=instance,
    )
    assert decision["allowed"] is False
    assert decision["reason_code"] == "RERUN_IN_FLIGHT"


def test_deleted_disallows_rerun():
    db = _session()
    _, chapter = _seed_chapter(db)
    novel_id = chapter.novel_id
    chapter_number = chapter.chapter_number
    record_chapter_change(db, operation="delete", chapter=chapter)
    db.delete(chapter)
    db.commit()

    decision = evaluate_graphiti_rerun(
        db,
        novel_id=novel_id,
        chapter_number=chapter_number,
    )
    assert decision["allowed"] is False
    assert decision["reason_code"] == "CHAPTER_DELETED"


def test_unsupported_without_chapter():
    db = _session()
    decision = evaluate_graphiti_rerun(db, novel_id=1, chapter_number=None)
    assert decision["allowed"] is False
    assert decision["reason_code"] == "UNSUPPORTED"


def test_failed_run_allows_rerun():
    db = _session()
    _, chapter = _seed_chapter(db)
    db.commit()
    version = source_trigger_version_for_chapter(chapter)
    _output(db, chapter, data_version=version, asset_key="graphiti_source_chapters")
    record = SimpleNamespace(
        dagster_run=SimpleNamespace(
            run_id="failed-run",
            status=SimpleNamespace(value="FAILURE"),
            tags={
                "novwr/workflow": "graphiti_ingest",
                "novwr/asset_kind": "graphiti",
                "novwr/novel_id": str(chapter.novel_id),
                "novwr/chapter_number": str(chapter.chapter_number),
                "graphiti/source_trigger_version": version,
            },
        )
    )

    decision = evaluate_graphiti_rerun(
        db,
        novel_id=chapter.novel_id,
        chapter_number=chapter.chapter_number,
        instance=SimpleNamespace(get_run_records=lambda **_: [record]),
    )
    assert decision["allowed"] is True


def test_build_run_graph_nodes_linear_chain():
    summary = {
        "asset_order": list(GRAPHITI_INGEST_ASSET_KEYS),
        "checkpoints": [
            {
                "dagster_asset_key": key,
                "status": "completed" if i == 0 else "missing",
                "output": {"id": 10 + i} if i == 0 else None,
                "error": None,
                "partition_key": "v1:1:1",
            }
            for i, key in enumerate(GRAPHITI_INGEST_ASSET_KEYS)
        ],
    }
    graph = build_run_graph_nodes(summary)
    assert len(graph["nodes"]) == 6
    assert graph["nodes"][0]["output_id"] == 10
    assert len(graph["edges"]) == 5
    assert graph["edges"][0] == {
        "source": GRAPHITI_INGEST_ASSET_KEYS[0],
        "target": GRAPHITI_INGEST_ASSET_KEYS[1],
    }
