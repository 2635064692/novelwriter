from __future__ import annotations

from contextlib import contextmanager

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import StaticPool, create_engine
from sqlalchemy.orm import sessionmaker

from app.api import novels as novels_api
from app.core.auth import get_current_user, get_current_user_or_default
from app.database import Base, get_db
from app.models import Chapter, DerivedAssetJob, GraphitiChangeEvent, Novel, User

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
    user = User(username="tester", role="admin", hashed_password="x")
    db.add(user)
    db.flush()
    novel = Novel(
        title="T",
        author="A",
        file_path="/tmp/t.txt",
        owner_id=user.id,
        total_chapters=1,
    )
    db.add(novel)
    db.flush()
    db.add(
        Chapter(
            novel_id=novel.id,
            chapter_number=1,
            title="第一章",
            content="原文",
        )
    )
    db.commit()

    app = FastAPI()
    app.include_router(novels_api.router)

    def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_current_user_or_default] = lambda: user
    try:
        with TestClient(app) as client:
            yield client, db, novel
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)


def _graphiti_jobs(db, novel_id: int):
    return (
        db.query(DerivedAssetJob)
        .filter(
            DerivedAssetJob.novel_id == novel_id,
            DerivedAssetJob.asset_kind == "graphiti",
        )
        .all()
    )


def _enable_graphiti(monkeypatch):
    from app.config import Settings

    monkeypatch.setattr(
        novels_api,
        "get_settings",
        lambda: Settings(graphiti_enabled=True),
    )
    monkeypatch.setattr(novels_api, "_schedule_window_index_rebuild", lambda *a, **k: None)


def test_create_chapter_records_outbox_without_graphiti_derived_job(monkeypatch):
    _enable_graphiti(monkeypatch)
    with _client() as (client, db, novel):
        response = client.post(
            f"/api/novels/{novel.id}/chapters",
            json={"chapter_number": 2, "title": "第二章", "content": "新文"},
        )
        event = db.query(GraphitiChangeEvent).one()

        assert response.status_code == 201
        assert event.operation == "create"
        assert event.chapter_number == 2
        assert _graphiti_jobs(db, novel.id) == []


def test_create_chapter_with_empty_content_skips_graphiti_outbox(monkeypatch):
    _enable_graphiti(monkeypatch)
    with _client() as (client, db, novel):
        response = client.post(
            f"/api/novels/{novel.id}/chapters",
            json={"chapter_number": 2, "title": "空章", "content": "   "},
        )

        assert response.status_code == 201
        assert db.query(GraphitiChangeEvent).count() == 0
        assert _graphiti_jobs(db, novel.id) == []


def test_update_latest_chapter_to_empty_content_skips_graphiti_outbox(monkeypatch):
    _enable_graphiti(monkeypatch)
    with _client() as (client, db, novel):
        response = client.put(
            f"/api/novels/{novel.id}/chapters/1",
            json={"content": ""},
        )
        chapter = db.query(Chapter).filter_by(novel_id=novel.id, chapter_number=1).one()

        assert response.status_code == 200
        assert chapter.content == ""
        assert db.query(GraphitiChangeEvent).count() == 0
        assert _graphiti_jobs(db, novel.id) == []


def test_update_latest_chapter_content_records_outbox_and_marks_stale(monkeypatch):
    _enable_graphiti(monkeypatch)
    with _client() as (client, db, novel):
        response = client.put(
            f"/api/novels/{novel.id}/chapters/1",
            json={"content": "更新正文"},
        )
        chapter = db.query(Chapter).filter_by(novel_id=novel.id, chapter_number=1).one()
        event = db.query(GraphitiChangeEvent).one()

        assert response.status_code == 200
        assert chapter.graph_status == "stale"
        assert event.operation == "update"
        assert event.source_trigger_version
        assert _graphiti_jobs(db, novel.id) == []


def test_title_only_update_skips_outbox_and_graph_stale(monkeypatch):
    _enable_graphiti(monkeypatch)
    with _client() as (client, db, novel):
        chapter_before = db.query(Chapter).filter_by(novel_id=novel.id, chapter_number=1).one()
        status_before = chapter_before.graph_status
        revision_before = getattr(novel, "graph_revision", None)

        response = client.put(
            f"/api/novels/{novel.id}/chapters/1",
            json={"title": "新标题"},
        )
        db.refresh(chapter_before)
        db.refresh(novel)

        assert response.status_code == 200
        assert chapter_before.title == "新标题"
        assert db.query(GraphitiChangeEvent).count() == 0
        assert chapter_before.graph_status == status_before
        if revision_before is not None:
            assert novel.graph_revision == revision_before
        assert _graphiti_jobs(db, novel.id) == []


def test_non_latest_chapter_content_update_skips_outbox(monkeypatch):
    _enable_graphiti(monkeypatch)
    with _client() as (client, db, novel):
        db.add(
            Chapter(
                novel_id=novel.id,
                chapter_number=2,
                title="第二章",
                content="第二章原文",
            )
        )
        novel.total_chapters = 2
        db.commit()

        ch1_before = db.query(Chapter).filter_by(novel_id=novel.id, chapter_number=1).one()
        status_before = ch1_before.graph_status
        revision_before = getattr(novel, "graph_revision", None)

        response = client.put(
            f"/api/novels/{novel.id}/chapters/1",
            json={"content": "改写旧章正文"},
        )
        db.refresh(ch1_before)
        db.refresh(novel)

        assert response.status_code == 200
        assert ch1_before.content == "改写旧章正文"
        assert db.query(GraphitiChangeEvent).count() == 0
        assert ch1_before.graph_status == status_before
        if revision_before is not None:
            assert novel.graph_revision == revision_before
        assert _graphiti_jobs(db, novel.id) == []


def test_latest_chapter_content_update_with_older_chapters_records_outbox(monkeypatch):
    _enable_graphiti(monkeypatch)
    with _client() as (client, db, novel):
        db.add(
            Chapter(
                novel_id=novel.id,
                chapter_number=2,
                title="第二章",
                content="第二章原文",
            )
        )
        novel.total_chapters = 2
        db.commit()

        response = client.put(
            f"/api/novels/{novel.id}/chapters/2",
            json={"content": "最新章新正文"},
        )
        chapter = db.query(Chapter).filter_by(novel_id=novel.id, chapter_number=2).one()
        event = db.query(GraphitiChangeEvent).one()

        assert response.status_code == 200
        assert chapter.content == "最新章新正文"
        assert chapter.graph_status == "stale"
        assert event.operation == "update"
        assert event.chapter_number == 2
        assert _graphiti_jobs(db, novel.id) == []


def test_delete_chapter_records_tombstone_without_submitting_graphiti_job(monkeypatch):
    _enable_graphiti(monkeypatch)
    with _client() as (client, db, novel):
        response = client.delete(f"/api/novels/{novel.id}/chapters/1")
        event = db.query(GraphitiChangeEvent).one()

        assert response.status_code == 204
        assert event.operation == "delete"
        assert event.chapter_number == 1
        assert db.query(Chapter).filter_by(novel_id=novel.id).count() == 0
        assert _graphiti_jobs(db, novel.id) == []


def test_empty_update_is_rejected_without_outbox_event():
    with _client() as (client, db, novel):
        response = client.put(f"/api/novels/{novel.id}/chapters/1", json={})

        assert response.status_code == 400
        assert db.query(GraphitiChangeEvent).count() == 0


def test_window_index_derived_job_remains_supported(monkeypatch):
    monkeypatch.setattr(novels_api, "_schedule_window_index_rebuild", lambda *a, **k: None)
    with _client() as (client, db, novel):
        response = client.post(
            f"/api/novels/{novel.id}/chapters",
            json={"chapter_number": 2, "title": "第二章", "content": "新文"},
        )
        kinds = {
            row.asset_kind
            for row in db.query(DerivedAssetJob)
            .filter(DerivedAssetJob.novel_id == novel.id)
            .all()
        }

        assert response.status_code == 201
        assert "window_index" in kinds
        assert "graphiti" not in kinds
