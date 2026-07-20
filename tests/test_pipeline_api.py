from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import StaticPool, create_engine
from sqlalchemy.orm import sessionmaker

from app.api import pipeline
from app.core.derived_assets import DERIVED_ASSET_KIND_GRAPHITI
from app.database import Base
from app.models import Chapter, GraphitiChangeEvent, Novel, User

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
    app = FastAPI()
    app.include_router(pipeline.router)

    def override_db():
        yield db

    app.dependency_overrides[pipeline.get_db] = override_db
    app.dependency_overrides[pipeline.get_current_user_or_default] = lambda: User(
        id=1,
        username="tester",
        role="admin",
    )
    try:
        with TestClient(app) as client:
            yield client, db
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)


def _seed_chapter(db, *, chapter_number: int = 3) -> Chapter:
    novel = Novel(title="T", author="A", file_path="/tmp/t.txt")
    db.add(novel)
    db.flush()
    chapter = Chapter(
        novel_id=novel.id,
        chapter_number=chapter_number,
        title="Chapter",
        content="content",
    )
    db.add(chapter)
    db.commit()
    db.refresh(chapter)
    return chapter


def test_get_checkpoints_is_native_only(monkeypatch):
    monkeypatch.setattr(
        pipeline,
        "get_dagster_instance",
        lambda: SimpleNamespace(get_run_records=lambda **_: []),
    )
    with _client() as (client, db):
        chapter = _seed_chapter(db)
        response = client.get(
            "/api/pipeline/checkpoints"
            f"?novel_id={chapter.novel_id}&chapter_number={chapter.chapter_number}"
        )

    assert response.status_code == 200
    body = response.json()
    assert body["state_source"] == "dagster"
    assert body["summary"]["by_status"] == {"missing": 6}
    assert body["partition_key"] == f"v1:{chapter.novel_id}:{chapter.chapter_number}"


def test_manual_retry_always_writes_outbox_and_returns_queued():
    with _client() as (client, db):
        chapter = _seed_chapter(db)
        response = client.post(
            "/api/pipeline/runs",
            json={
                "asset_kind": DERIVED_ASSET_KIND_GRAPHITI,
                "novel_id": chapter.novel_id,
                "chapter_number": chapter.chapter_number,
            },
        )
        event = db.query(GraphitiChangeEvent).one()

    assert response.status_code == 200
    assert response.json()["status"] == "queued"
    assert response.json()["event_id"] == event.event_id
    assert event.operation == "retry"


def test_manual_retry_requires_existing_chapter():
    with _client() as (client, db):
        novel = Novel(title="T", author="A", file_path="/tmp/t.txt")
        db.add(novel)
        db.commit()
        response = client.post(
            "/api/pipeline/runs",
            json={
                "asset_kind": DERIVED_ASSET_KIND_GRAPHITI,
                "novel_id": novel.id,
                "chapter_number": 99,
            },
        )

    assert response.status_code == 404


def test_get_runs_uses_dagster_tags_without_graphiti_derived_job(monkeypatch):
    record = SimpleNamespace(
        dagster_run=SimpleNamespace(
            run_id="run-native",
            job_name="graphiti_ingest_job",
            status=SimpleNamespace(value="SUCCESS"),
            tags={
                pipeline.DAGSTER_TAG_WORKFLOW: "graphiti_ingest",
                pipeline.DAGSTER_TAG_NOVEL_ID: "9",
                pipeline.DAGSTER_TAG_CHAPTER_NUMBER: "3",
                pipeline.DAGSTER_TAG_ASSET_KIND: "graphiti",
            },
        ),
        start_time=1.0,
        end_time=2.0,
        create_timestamp=None,
        storage_id="cursor-1",
    )
    instance = SimpleNamespace(get_run_records=lambda **_: [record])
    monkeypatch.setattr(pipeline, "get_dagster_instance", lambda: instance)

    with _client() as (client, db):
        novel = Novel(id=9, title="T9", author="A", file_path="/tmp/t9.txt")
        db.add(novel)
        db.add(
            Chapter(
                novel_id=9,
                chapter_number=3,
                title="Chapter",
                content="content",
            )
        )
        db.commit()
        response = client.get("/api/pipeline/runs?novel_id=9")

    assert response.status_code == 200
    run = response.json()["runs"][0]
    assert run["workflow_key"] == "graphiti_ingest"
    assert run["chapter_number"] == 3
    assert run["job_status"] is None
    assert run["asset_checkpoints"]["state_source"] == "dagster"


def test_get_jobs_exposes_named_graphiti_job():
    with _client() as (client, _db):
        response = client.get("/api/pipeline/jobs")

    assert response.status_code == 200
    names = {job["name"] for job in response.json()["jobs"]}
    assert "graphiti_ingest_job" in names
