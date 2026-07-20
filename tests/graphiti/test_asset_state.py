from types import SimpleNamespace

from sqlalchemy import StaticPool, create_engine
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.core.derived_assets import DERIVED_ASSET_KIND_GRAPHITI
from app.core.graphiti.asset_state import (
    compare_state_summaries,
    graphiti_native_state_summary,
)
from app.core.graphiti.change_events import (
    record_chapter_change,
    source_trigger_version_for_chapter,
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


def _output(
    db,
    chapter,
    *,
    data_version: str,
    asset_key: str = "graphiti_source_chapters",
):
    row = PipelineAssetOutput(
        novel_id=chapter.novel_id,
        asset_kind=DERIVED_ASSET_KIND_GRAPHITI,
        chapter_number=chapter.chapter_number,
        dagster_asset_key=asset_key,
        input_fingerprint=data_version,
        partition_key=f"v1:{chapter.novel_id}:{chapter.chapter_number}",
        data_version=data_version,
        payload_json=[],
        payload_hash="hash",
    )
    db.add(row)
    db.commit()
    return row


def test_native_state_compares_current_version_with_durable_output():
    db = _session()
    _, chapter = _seed_chapter(db)
    version = source_trigger_version_for_chapter(chapter)
    _output(db, chapter, data_version=version)

    summary = graphiti_native_state_summary(
        db,
        novel_id=chapter.novel_id,
        chapter_number=chapter.chapter_number,
        settings=Settings(graphiti_freshness_max_lag_minutes=60),
    )

    assert summary["state_source"] == "dagster"
    assert summary["source_trigger_version"] == version
    assert summary["summary"]["by_status"] == {"completed": 1, "missing": 5}
    source = summary["checkpoints"][0]
    assert source["materialized_data_version"] == version
    assert source["status"] == "completed"


def test_native_state_marks_outputs_stale_after_source_change():
    db = _session()
    _, chapter = _seed_chapter(db)
    _output(db, chapter, data_version="old")
    chapter.content = "changed"
    record_chapter_change(db, operation="update", chapter=chapter)
    db.commit()

    summary = graphiti_native_state_summary(
        db,
        novel_id=chapter.novel_id,
        chapter_number=chapter.chapter_number,
    )

    assert summary["checkpoints"][0]["status"] == "stale"


def test_native_state_preserves_deleted_partition_history():
    db = _session()
    _, chapter = _seed_chapter(db)
    novel_id = chapter.novel_id
    chapter_number = chapter.chapter_number
    record_chapter_change(db, operation="delete", chapter=chapter)
    db.delete(chapter)
    db.commit()

    summary = graphiti_native_state_summary(
        db,
        novel_id=novel_id,
        chapter_number=chapter_number,
    )

    assert summary["deleted"] is True
    assert summary["summary"]["by_status"] == {"deleted": 6}


def test_active_dagster_run_marks_only_frontier_asset_running():
    db = _session()
    _, chapter = _seed_chapter(db)
    db.commit()
    record = SimpleNamespace(
        dagster_run=SimpleNamespace(
            run_id="run-1",
            status=SimpleNamespace(value="STARTED"),
            tags={
                "novwr/workflow": "graphiti_ingest",
                "novwr/asset_kind": "graphiti",
                "novwr/novel_id": str(chapter.novel_id),
                "novwr/chapter_number": str(chapter.chapter_number),
                "graphiti/source_trigger_version": source_trigger_version_for_chapter(
                    chapter
                ),
            },
        )
    )
    instance = SimpleNamespace(get_run_records=lambda **_: [record])

    summary = graphiti_native_state_summary(
        db,
        novel_id=chapter.novel_id,
        chapter_number=chapter.chapter_number,
        instance=instance,
    )

    assert summary["summary"]["by_status"] == {"running": 1, "missing": 5}
    assert summary["checkpoints"][0]["status"] == "running"
    assert all(item["status"] == "missing" for item in summary["checkpoints"][1:])


def test_active_dagster_run_preserves_completed_prefix_outputs():
    db = _session()
    _, chapter = _seed_chapter(db)
    db.commit()
    version = source_trigger_version_for_chapter(chapter)
    for asset_key in (
        "graphiti_source_chapters",
        "chapter_summary_payload",
        "graphiti_episode_requests",
    ):
        _output(db, chapter, data_version=version, asset_key=asset_key)
    record = SimpleNamespace(
        dagster_run=SimpleNamespace(
            run_id="run-active",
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

    summary = graphiti_native_state_summary(
        db,
        novel_id=chapter.novel_id,
        chapter_number=chapter.chapter_number,
        instance=SimpleNamespace(get_run_records=lambda **_: [record]),
    )

    statuses = {
        item["dagster_asset_key"]: item["status"] for item in summary["checkpoints"]
    }
    assert statuses["graphiti_source_chapters"] == "completed"
    assert statuses["chapter_summary_payload"] == "completed"
    assert statuses["graphiti_episode_requests"] == "completed"
    assert statuses["chapter_graph_payload"] == "running"
    assert statuses["graphiti_ingest_result"] == "missing"
    assert statuses["graphiti_ingest_status"] == "missing"
    assert summary["summary"]["by_status"] == {
        "completed": 3,
        "running": 1,
        "missing": 2,
    }


def test_native_state_ignores_unrelated_or_old_version_runs():
    db = _session()
    _, chapter = _seed_chapter(db)
    db.commit()
    current_version = source_trigger_version_for_chapter(chapter)
    records = [
        SimpleNamespace(
            dagster_run=SimpleNamespace(
                run_id="wrong-workflow",
                status=SimpleNamespace(value="STARTED"),
                tags={
                    "novwr/workflow": "writer_context",
                    "novwr/asset_kind": "graphiti",
                    "novwr/novel_id": str(chapter.novel_id),
                    "novwr/chapter_number": str(chapter.chapter_number),
                    "graphiti/source_trigger_version": current_version,
                },
            )
        ),
        SimpleNamespace(
            dagster_run=SimpleNamespace(
                run_id="old-version",
                status=SimpleNamespace(value="STARTED"),
                tags={
                    "novwr/workflow": "graphiti_ingest",
                    "novwr/asset_kind": "graphiti",
                    "novwr/novel_id": str(chapter.novel_id),
                    "novwr/chapter_number": str(chapter.chapter_number),
                    "graphiti/source_trigger_version": "old",
                },
            )
        ),
    ]
    instance = SimpleNamespace(get_run_records=lambda **_: records)

    summary = graphiti_native_state_summary(
        db,
        novel_id=chapter.novel_id,
        chapter_number=chapter.chapter_number,
        instance=instance,
    )

    assert summary["summary"]["by_status"] == {"missing": 6}


def test_failed_run_preserves_completed_prefix_and_marks_first_missing_asset_failed():
    db = _session()
    _, chapter = _seed_chapter(db)
    db.commit()
    version = source_trigger_version_for_chapter(chapter)
    for asset_key in (
        "graphiti_source_chapters",
        "chapter_summary_payload",
        "graphiti_episode_requests",
    ):
        _output(db, chapter, data_version=version, asset_key=asset_key)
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

    summary = graphiti_native_state_summary(
        db,
        novel_id=chapter.novel_id,
        chapter_number=chapter.chapter_number,
        instance=SimpleNamespace(get_run_records=lambda **_: [record]),
    )

    statuses = {
        item["dagster_asset_key"]: item["status"] for item in summary["checkpoints"]
    }
    assert statuses["graphiti_source_chapters"] == "completed"
    assert statuses["chapter_summary_payload"] == "completed"
    assert statuses["graphiti_episode_requests"] == "completed"
    assert statuses["chapter_graph_payload"] == "failed"
    assert statuses["graphiti_ingest_result"] == "missing"


def test_native_state_prefers_current_version_output_over_later_old_output():
    db = _session()
    _, chapter = _seed_chapter(db)
    current_version = source_trigger_version_for_chapter(chapter)
    current = _output(db, chapter, data_version=current_version)
    old = PipelineAssetOutput(
        novel_id=chapter.novel_id,
        asset_kind=DERIVED_ASSET_KIND_GRAPHITI,
        chapter_number=chapter.chapter_number,
        dagster_asset_key="graphiti_source_chapters",
        input_fingerprint="old",
        partition_key=f"v1:{chapter.novel_id}:{chapter.chapter_number}",
        data_version="old",
        payload_json=[],
        payload_hash="old-hash",
    )
    db.add(old)
    db.commit()
    assert old.id > current.id

    summary = graphiti_native_state_summary(
        db,
        novel_id=chapter.novel_id,
        chapter_number=chapter.chapter_number,
    )

    source = summary["checkpoints"][0]
    assert source["status"] == "completed"
    assert source["materialized_data_version"] == current_version


def test_compare_state_summaries_reports_only_status_differences():
    legacy = {
        "checkpoints": [
            {"dagster_asset_key": "graphiti_source_chapters", "status": "completed"}
        ]
    }
    native = {
        "checkpoints": [
            {"dagster_asset_key": "graphiti_source_chapters", "status": "stale"}
        ]
    }

    differences = compare_state_summaries(legacy, native)

    assert differences[0] == {
        "dagster_asset_key": "graphiti_source_chapters",
        "legacy_status": "completed",
        "native_status": "stale",
    }
