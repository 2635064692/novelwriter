from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import sqlalchemy as sa
from sqlalchemy import StaticPool, create_engine
from sqlalchemy.orm import sessionmaker

from app.api import pipeline
from app.core.derived_assets import DERIVED_ASSET_KIND_GRAPHITI
from app.database import Base
from app.models import (
    Chapter,
    GraphitiChangeEvent,
    Novel,
    PipelineAssetCheckpoint,
    PipelineAssetOutput,
    User,
)


engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


@contextmanager
def _client():
    Base.metadata.create_all(bind=engine)
    db = TestingSessionLocal()
    test_app = FastAPI()
    test_app.include_router(pipeline.router)

    def override_db():
        try:
            yield db
        finally:
            pass

    fake_user = User(id=1, username="tester", role="admin")
    test_app.dependency_overrides[pipeline.get_db] = override_db
    test_app.dependency_overrides[pipeline.get_current_user_or_default] = lambda: fake_user
    try:
        with TestClient(test_app) as client:
            yield client, db
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)


def _seed_checkpoint(db):
    novel = Novel(title="T", author="A", file_path="/tmp/t.txt")
    db.add(novel)
    db.commit()
    db.refresh(novel)
    output = PipelineAssetOutput(
        novel_id=novel.id,
        asset_kind=DERIVED_ASSET_KIND_GRAPHITI,
        chapter_number=3,
        dagster_asset_key="chapter_graph_payload",
        input_fingerprint="fp",
        payload_json=[],
        payload_hash="hash",
    )
    db.add(output)
    db.flush()
    db.add(
        PipelineAssetCheckpoint(
            novel_id=novel.id,
            asset_kind=DERIVED_ASSET_KIND_GRAPHITI,
            chapter_number=3,
            dagster_asset_key="chapter_graph_payload",
            status="failed",
            input_fingerprint="fp",
            output_id=output.id,
            error="JSON parse error",
            details={"payload_hash": "hash", "serializer": "json:v1"},
        )
    )
    db.commit()
    return novel.id


def _seed_novel(db) -> int:
    novel = Novel(title="T", author="A", file_path="/tmp/t.txt")
    db.add(novel)
    db.commit()
    db.refresh(novel)
    return int(novel.id)


def _seed_chapter(db, *, chapter_number: int = 3) -> Chapter:
    novel_id = _seed_novel(db)
    chapter = Chapter(
        novel_id=novel_id,
        chapter_number=chapter_number,
        title="Chapter",
        content="content",
    )
    db.add(chapter)
    db.commit()
    db.refresh(chapter)
    return chapter


def test_get_checkpoints_returns_per_asset_summary():
    with _client() as (client, db):
        novel_id = _seed_checkpoint(db)

        resp = client.get(
            f"/api/pipeline/checkpoints?novel_id={novel_id}&chapter_number=3"
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["summary"]["by_status"] == {"failed": 1}
    assert body["checkpoints"][0]["dagster_asset_key"] == "chapter_graph_payload"
    assert body["checkpoints"][0]["error"] == "JSON parse error"


def test_get_checkpoints_returns_empty_summary_when_checkpoint_table_missing():
    with _client() as (client, db):
        novel_id = _seed_novel(db)
        db.execute(sa.text("DROP TABLE pipeline_asset_checkpoints"))
        db.commit()

        resp = client.get(
            f"/api/pipeline/checkpoints?novel_id={novel_id}&chapter_number=3"
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["novel_id"] == novel_id
    assert body["chapter_number"] == 3
    assert body["summary"] == {"total": 0, "by_status": {}}
    assert body["checkpoints"] == []


def test_get_checkpoints_can_project_native_state(monkeypatch):
    monkeypatch.setattr(
        pipeline,
        "get_settings",
        lambda: SimpleNamespace(
            pipeline_asset_state_source="dagster",
            graphiti_freshness_max_lag_minutes=60,
        ),
    )
    monkeypatch.setattr(
        pipeline,
        "get_dagster_instance",
        lambda: SimpleNamespace(get_run_records=lambda **_: []),
    )

    with _client() as (client, db):
        chapter = _seed_chapter(db)
        resp = client.get(
            "/api/pipeline/checkpoints"
            f"?novel_id={chapter.novel_id}&chapter_number={chapter.chapter_number}"
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["state_source"] == "dagster"
    assert body["partition_key"] == f"v1:{chapter.novel_id}:{chapter.chapter_number}"
    assert body["summary"]["by_status"] == {"missing": 6}


def test_trigger_run_returns_resume_summary(monkeypatch):
    class FakeResult:
        success = True
        resume_from_asset = "graphiti_ingest_result"
        skipped_asset_keys = ["chapter_graph_payload"]

    monkeypatch.setattr(pipeline, "get_dagster_instance", lambda: object())

    import app.core.graphiti.lifecycle as lifecycle

    monkeypatch.setattr(
        lifecycle,
        "run_pipeline",
        lambda **kwargs: ("run-123", FakeResult()),
    )

    with _client() as (client, db):
        novel_id = _seed_checkpoint(db)
        resp = client.post(
            "/api/pipeline/runs",
            json={
                "asset_kind": DERIVED_ASSET_KIND_GRAPHITI,
                "novel_id": novel_id,
                "chapter_number": 3,
            },
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["run_id"] == "run-123"
    assert body["resume_from_asset"] == "graphiti_ingest_result"
    assert body["skipped_assets"] == ["chapter_graph_payload"]


def test_trigger_run_in_sensor_mode_enqueues_retry_event(monkeypatch):
    monkeypatch.setattr(
        pipeline,
        "get_settings",
        lambda: SimpleNamespace(
            graphiti_trigger_mode="sensor",
            pipeline_asset_state_source="legacy",
        ),
    )

    with _client() as (client, db):
        chapter = _seed_chapter(db)
        resp = client.post(
            "/api/pipeline/runs",
            json={
                "asset_kind": DERIVED_ASSET_KIND_GRAPHITI,
                "novel_id": chapter.novel_id,
                "chapter_number": chapter.chapter_number,
            },
        )
        event = db.query(GraphitiChangeEvent).one()

    assert resp.status_code == 200
    body = resp.json()
    assert body["run_id"] is None
    assert body["status"] == "queued"
    assert body["event_id"] == event.event_id
    assert body["request_id"] == f"graphiti-change-{event.event_id}"
    assert event.operation == "retry"
    assert event.retry_generation == 1


def test_trigger_run_allows_when_existing_job_is_queued(monkeypatch):
    """Stuck queued rows must not permanently block manual rerun."""
    class FakeResult:
        success = True
        resume_from_asset = "graphiti_ingest_result"
        skipped_asset_keys: list[str] = []

    monkeypatch.setattr(pipeline, "get_dagster_instance", lambda: object())
    import app.core.graphiti.lifecycle as lifecycle

    seen: dict[str, object] = {}

    def _fake_run_pipeline(**kwargs):
        seen.update(kwargs)
        return ("run-queued-ok", FakeResult())

    monkeypatch.setattr(lifecycle, "run_pipeline", _fake_run_pipeline)

    with _client() as (client, db):
        novel_id = _seed_checkpoint(db)
        db.add(
            pipeline.DerivedAssetJob(
                novel_id=novel_id,
                asset_kind=DERIVED_ASSET_KIND_GRAPHITI,
                chapter_number=3,
                status="queued",
                result={},
            )
        )
        db.commit()

        resp = client.post(
            "/api/pipeline/runs",
            json={
                "asset_kind": DERIVED_ASSET_KIND_GRAPHITI,
                "novel_id": novel_id,
                "chapter_number": 3,
            },
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["run_id"] == "run-queued-ok"
    assert body["novel_id"] == novel_id
    assert body["chapter_number"] == 3
    assert seen.get("chapter_number") == 3


def test_trigger_run_rejects_fresh_running_job(monkeypatch):
    class FakeResult:
        success = True
        resume_from_asset = None
        skipped_asset_keys: list[str] = []

    monkeypatch.setattr(pipeline, "get_dagster_instance", lambda: object())
    import app.core.graphiti.lifecycle as lifecycle

    called = {"n": 0}

    def _fake_run_pipeline(**kwargs):
        called["n"] += 1
        return ("should-not-run", FakeResult())

    monkeypatch.setattr(lifecycle, "run_pipeline", _fake_run_pipeline)

    with _client() as (client, db):
        novel_id = _seed_checkpoint(db)
        db.add(
            pipeline.DerivedAssetJob(
                novel_id=novel_id,
                asset_kind=DERIVED_ASSET_KIND_GRAPHITI,
                chapter_number=3,
                status="running",
                result={},
            )
        )
        db.commit()

        resp = client.post(
            "/api/pipeline/runs",
            json={
                "asset_kind": DERIVED_ASSET_KIND_GRAPHITI,
                "novel_id": novel_id,
                "chapter_number": 3,
            },
        )

    assert resp.status_code == 409
    assert "already active" in resp.json()["detail"]
    assert called["n"] == 0


def test_trigger_run_allows_stale_running_job(monkeypatch):
    from datetime import datetime, timedelta, timezone

    class FakeResult:
        success = True
        resume_from_asset = "graphiti_ingest_result"
        skipped_asset_keys: list[str] = []

    monkeypatch.setattr(pipeline, "get_dagster_instance", lambda: object())
    import app.core.graphiti.lifecycle as lifecycle

    monkeypatch.setattr(
        lifecycle,
        "run_pipeline",
        lambda **kwargs: ("run-stale-ok", FakeResult()),
    )

    with _client() as (client, db):
        novel_id = _seed_checkpoint(db)
        stale_time = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=2)
        db.add(
            pipeline.DerivedAssetJob(
                novel_id=novel_id,
                asset_kind=DERIVED_ASSET_KIND_GRAPHITI,
                chapter_number=3,
                status="running",
                lease_expires_at=stale_time,
                updated_at=stale_time,
                result={},
            )
        )
        db.commit()

        resp = client.post(
            "/api/pipeline/runs",
            json={
                "asset_kind": DERIVED_ASSET_KIND_GRAPHITI,
                "novel_id": novel_id,
                "chapter_number": 3,
            },
        )

    assert resp.status_code == 200, resp.text
    assert resp.json()["run_id"] == "run-stale-ok"


def test_get_runs_includes_checkpoint_summary_and_failed_asset(monkeypatch):
    fake_record = SimpleNamespace(
        dagster_run=SimpleNamespace(
            run_id="run-1",
            job_name="graphiti_ingest_job",
            status=SimpleNamespace(value="SUCCESS"),
            tags={},
        ),
        start_time=1.0,
        end_time=2.0,
        create_timestamp=None,
        storage_id="cursor-1",
    )
    monkeypatch.setattr(
        pipeline,
        "get_dagster_instance",
        lambda: SimpleNamespace(
            get_run_records=lambda **kwargs: [fake_record],
        ),
    )

    with _client() as (client, db):
        novel_id = _seed_checkpoint(db)
        job = pipeline.DerivedAssetJob(
            novel_id=novel_id,
            asset_kind=DERIVED_ASSET_KIND_GRAPHITI,
            chapter_number=3,
            status="failed",
            dagster_run_id="run-1",
            result={
                "resume_from_asset": "graphiti_ingest_result",
                "skipped_assets": ["chapter_graph_payload"],
            },
        )
        db.add(job)
        db.commit()

        resp = client.get(f"/api/pipeline/runs?novel_id={novel_id}")

    assert resp.status_code == 200
    run = resp.json()["runs"][0]
    assert run["resume_from_asset"] == "graphiti_ingest_result"
    assert run["skipped_assets"] == ["chapter_graph_payload"]
    assert run["last_failed_asset"] == "chapter_graph_payload"
    assert run["asset_checkpoints"]["summary"]["by_status"] == {"failed": 1}


def test_get_runs_returns_empty_checkpoint_summary_when_table_missing(monkeypatch):
    fake_record = SimpleNamespace(
        dagster_run=SimpleNamespace(
            run_id="run-compat",
            job_name="graphiti_ingest_job",
            status=SimpleNamespace(value="SUCCESS"),
            tags={},
        ),
        start_time=1.0,
        end_time=2.0,
        create_timestamp=None,
        storage_id="cursor-compat",
    )
    monkeypatch.setattr(
        pipeline,
        "get_dagster_instance",
        lambda: SimpleNamespace(
            get_run_records=lambda **kwargs: [fake_record],
        ),
    )

    with _client() as (client, db):
        novel_id = _seed_novel(db)
        job = pipeline.DerivedAssetJob(
            novel_id=novel_id,
            asset_kind=DERIVED_ASSET_KIND_GRAPHITI,
            chapter_number=3,
            status="failed",
            dagster_run_id="run-compat",
            result={
                "resume_from_asset": "graphiti_ingest_result",
                "skipped_assets": ["chapter_graph_payload"],
            },
        )
        db.add(job)
        db.commit()
        db.execute(sa.text("DROP TABLE pipeline_asset_checkpoints"))
        db.commit()

        resp = client.get(f"/api/pipeline/runs?novel_id={novel_id}")

    assert resp.status_code == 200
    run = resp.json()["runs"][0]
    assert run["resume_from_asset"] == "graphiti_ingest_result"
    assert run["skipped_assets"] == ["chapter_graph_payload"]
    assert run["last_failed_asset"] is None
    assert run["asset_checkpoints"]["summary"] == {"total": 0, "by_status": {}}
    assert run["asset_checkpoints"]["checkpoints"] == []


def test_get_jobs_exposes_registered_writer_context_workflow():
    with _client() as (client, _db):
        resp = client.get("/api/pipeline/jobs")

    assert resp.status_code == 200
    names = {job["name"] for job in resp.json()["jobs"]}
    assert "writer_context_job" in names


def test_get_runs_falls_back_to_dagster_tags_for_non_job_runs(monkeypatch):
    fake_record = SimpleNamespace(
        dagster_run=SimpleNamespace(
            run_id="run-writer-context",
            job_name="__ASSET_JOB",
            status=SimpleNamespace(value="SUCCESS"),
            tags={
                pipeline.DAGSTER_TAG_WORKFLOW: "writer_context",
                pipeline.DAGSTER_TAG_NOVEL_ID: "9",
            },
        ),
        start_time=1.0,
        end_time=2.0,
        create_timestamp=None,
        storage_id="cursor-9",
    )
    monkeypatch.setattr(
        pipeline,
        "get_dagster_instance",
        lambda: SimpleNamespace(
            get_run_records=lambda **kwargs: [fake_record],
        ),
    )

    with _client() as (client, _db):
        resp = client.get("/api/pipeline/runs?novel_id=9")

    assert resp.status_code == 200
    run = resp.json()["runs"][0]
    assert run["workflow_key"] == "writer_context"
    assert run["novel_id"] == 9
    assert run["asset_kind"] is None
