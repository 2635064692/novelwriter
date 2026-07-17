"""Tests for Chapter CRUD endpoints (Phase 3)."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.core.indexing import mark_window_index_build_succeeded
from app.database import get_db
from app.models import Chapter, DerivedAssetJob, GraphitiChangeEvent
from app.testing.demo_database import (
    create_demo_test_engine,
    disposable_demo_test_db,
    get_demo_novel,
)

DEMO_CHAPTER_NUMBER = 26
DEMO_CHAPTER_TITLE = "孙悟空三岛求方 观世音甘泉活树"


@pytest.fixture(scope="function")
def db(tmp_path):
    with disposable_demo_test_db(
        parent=tmp_path,
        filename="chapter-crud.db",
    ) as db_path:
        engine = create_demo_test_engine(db_path)
        TestingSessionLocal = sessionmaker(
            autocommit=False,
            autoflush=False,
            bind=engine,
        )
        session = TestingSessionLocal()
        try:
            yield session
        finally:
            session.close()
            engine.dispose()


@pytest.fixture
def novel(db):
    return get_demo_novel(db)


@pytest.fixture
def client(db):
    from app.api import novels
    from app.core.auth import get_current_user, get_current_user_or_default
    from app.testing.demo_database import get_demo_user

    test_app = FastAPI()
    test_app.include_router(novels.router)

    def override_get_db():
        try:
            yield db
        finally:
            pass

    user = get_demo_user(db)
    test_app.dependency_overrides[get_db] = override_get_db
    test_app.dependency_overrides[get_current_user] = lambda: user
    test_app.dependency_overrides[get_current_user_or_default] = lambda: user

    with TestClient(test_app) as c:
        yield c
    test_app.dependency_overrides.clear()


class TestCreateChapter:
    def test_create_chapter(self, client, db, novel):
        new_chapter_number = novel.total_chapters + 1
        resp = client.post(
            f"/api/novels/{novel.id}/chapters",
            json={
                "chapter_number": new_chapter_number,
                "title": "测试新增章",
                "content": "测试新增内容",
            },
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["chapter_number"] == new_chapter_number
        assert data["title"] == "测试新增章"
        assert data["source_chapter_label"] is None
        assert data["source_chapter_number"] is None
        assert data["content"] == "测试新增内容"
        assert data["novel_id"] == novel.id
        assert "updated_at" in data

        db.refresh(novel)
        assert novel.total_chapters == 28

    def test_create_chapter_auto_number(self, client, db, novel):
        resp = client.post(
            f"/api/novels/{novel.id}/chapters",
            json={"title": "自动编号章", "content": "自动内容"},
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["chapter_number"] == 28
        assert data["source_chapter_label"] is None
        assert data["source_chapter_number"] is None

        db.refresh(novel)
        assert novel.total_chapters == 28

    def test_sensor_mode_create_records_outbox_event(
        self, client, db, novel, monkeypatch
    ):
        from types import SimpleNamespace

        from app.api import novels as novels_api

        monkeypatch.setattr(
            novels_api,
            "get_settings",
            lambda: SimpleNamespace(
                graphiti_trigger_mode="sensor",
                deploy_mode="selfhost",
            ),
        )
        chapter_number = novel.total_chapters + 1

        resp = client.post(
            f"/api/novels/{novel.id}/chapters",
            json={
                "chapter_number": chapter_number,
                "title": "Sensor 新章",
                "content": "Sensor 新章内容",
            },
        )

        assert resp.status_code == 201
        event = (
            db.query(GraphitiChangeEvent)
            .filter(
                GraphitiChangeEvent.novel_id == novel.id,
                GraphitiChangeEvent.chapter_number == chapter_number,
            )
            .one()
        )
        assert event.operation == "create"
        assert event.source_trigger_version

    def test_create_chapter_auto_number_fills_gap_after_delete(self, client, db, novel):
        # Delete chapter 2 -> gap at 2 in the 27-chapter demo novel.
        resp = client.delete(f"/api/novels/{novel.id}/chapters/2")
        assert resp.status_code == 204

        db.refresh(novel)
        assert novel.total_chapters == 26

        # Auto-create should fill the smallest missing number (2), not max+1.
        resp = client.post(
            f"/api/novels/{novel.id}/chapters",
            json={"title": "补洞章", "content": "补洞内容"},
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["chapter_number"] == 2

        db.refresh(novel)
        assert novel.total_chapters == 27

    def test_create_chapter_duplicate_number(self, client, novel):
        resp = client.post(
            f"/api/novels/{novel.id}/chapters",
            json={"chapter_number": 1, "title": "重复", "content": "重复内容"},
        )
        assert resp.status_code == 409

    def test_get_chapters_meta_preserves_source_metadata(self, client, db, novel):
        resp = client.get(f"/api/novels/{novel.id}/chapters/meta")

        assert resp.status_code == 200
        payload = resp.json()
        chapter_meta = next(item for item in payload if item["chapter_number"] == 26)
        assert chapter_meta["title"] == "孙悟空三岛求方 观世音甘泉活树"
        assert chapter_meta["source_chapter_label"] == "第二十六回 孙悟空三岛求方 观世音甘泉活树"
        assert chapter_meta["source_chapter_number"] == 26


class TestUpdateChapter:
    def test_update_chapter(self, client, db, novel, monkeypatch):
        from app.api import novels as novels_api

        monkeypatch.setattr(novels_api, "_schedule_graphiti_ingest", lambda *a, **kw: None)
        resp = client.put(
            f"/api/novels/{novel.id}/chapters/{DEMO_CHAPTER_NUMBER}",
            json={"title": "新标题", "content": "新内容"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["title"] == "新标题"
        assert data["source_chapter_label"] == "第二十六回 孙悟空三岛求方 观世音甘泉活树"
        assert data["source_chapter_number"] == DEMO_CHAPTER_NUMBER
        assert data["content"] == "新内容"
        assert data["chapter_number"] == DEMO_CHAPTER_NUMBER

    def test_update_chapter_content_only(self, client, db, novel, monkeypatch):
        from app.api import novels as novels_api

        monkeypatch.setattr(novels_api, "_schedule_graphiti_ingest", lambda *a, **kw: None)
        resp = client.put(
            f"/api/novels/{novel.id}/chapters/{DEMO_CHAPTER_NUMBER}",
            json={"content": "仅更新内容"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["title"] == DEMO_CHAPTER_TITLE
        assert data["content"] == "仅更新内容"

    def test_update_chapter_title_only(self, client, db, novel):
        original_content = (
            db.query(Chapter.content)
            .filter(
                Chapter.novel_id == novel.id,
                Chapter.chapter_number == DEMO_CHAPTER_NUMBER,
            )
            .scalar()
        )
        resp = client.put(
            f"/api/novels/{novel.id}/chapters/{DEMO_CHAPTER_NUMBER}",
            json={"title": "仅更新标题"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["title"] == "仅更新标题"
        assert data["content"] == original_content

    def test_update_chapter_empty_payload(self, client, novel):
        resp = client.put(
            f"/api/novels/{novel.id}/chapters/{DEMO_CHAPTER_NUMBER}",
            json={},
        )
        assert resp.status_code == 400

    def test_update_chapter_not_found(self, client, novel):
        resp = client.put(
            f"/api/novels/{novel.id}/chapters/99",
            json={"content": "不存在"},
        )
        assert resp.status_code == 404


class TestUpdateChapterMockedOrchestration:
    def test_update_content_calls_graphiti_orchestration(self, client, db, novel, monkeypatch):
        from app.api import novels as novels_api

        calls: list[tuple[str, tuple, dict]] = []

        def _record(name):
            def _inner(*args, **kwargs):
                calls.append((name, args, kwargs))
                if name == "mark_novel_graph_inputs_changed":
                    return 7
                return None
            return _inner

        monkeypatch.setattr(novels_api, "mark_chapter_graph_stale", _record("mark_chapter_graph_stale"))
        monkeypatch.setattr(novels_api, "mark_novel_graph_inputs_changed", _record("mark_novel_graph_inputs_changed"))
        monkeypatch.setattr(novels_api, "enqueue_graphiti_ingest", _record("enqueue_graphiti_ingest"))
        monkeypatch.setattr(novels_api, "_schedule_graphiti_ingest", _record("_schedule_graphiti_ingest"))
        monkeypatch.setattr(novels_api, "record_event", _record("record_event"))

        resp = client.put(
            f"/api/novels/{novel.id}/chapters/{DEMO_CHAPTER_NUMBER}",
            json={"content": "mock 编排新内容"},
        )

        assert resp.status_code == 200
        chapter = (
            db.query(Chapter)
            .filter(
                Chapter.novel_id == novel.id,
                Chapter.chapter_number == DEMO_CHAPTER_NUMBER,
            )
            .first()
        )
        assert chapter is not None
        assert chapter.content == "mock 编排新内容"

        called = {name for name, _args, _kwargs in calls}
        assert called == {
            "mark_chapter_graph_stale",
            "mark_novel_graph_inputs_changed",
            "enqueue_graphiti_ingest",
            "_schedule_graphiti_ingest",
            "record_event",
        }

        enqueue_call = next(item for item in calls if item[0] == "enqueue_graphiti_ingest")
        assert enqueue_call[2]["novel_id"] == novel.id
        assert enqueue_call[2]["chapter_number"] == DEMO_CHAPTER_NUMBER
        assert enqueue_call[2]["target_revision"] == 7

        schedule_call = next(item for item in calls if item[0] == "_schedule_graphiti_ingest")
        assert schedule_call[2]["novel_id"] == novel.id
        assert schedule_call[2]["chapter_number"] == DEMO_CHAPTER_NUMBER

        event_call = next(item for item in calls if item[0] == "record_event")
        assert event_call[1][1] > 0
        assert event_call[1][2] == "chapter_save"
        assert event_call[2]["novel_id"] == novel.id
        assert event_call[2]["meta"] == {"chapter": DEMO_CHAPTER_NUMBER}

    def test_update_title_only_runs_graphiti_orchestration(
        self, client, db, novel, monkeypatch
    ):
        from app.api import novels as novels_api

        calls: list[tuple[str, tuple, dict]] = []

        def _record(name):
            def _inner(*args, **kwargs):
                calls.append((name, args, kwargs))
                return None
            return _inner

        monkeypatch.setattr(novels_api, "mark_chapter_graph_stale", _record("mark_chapter_graph_stale"))
        monkeypatch.setattr(novels_api, "mark_novel_graph_inputs_changed", _record("mark_novel_graph_inputs_changed"))
        monkeypatch.setattr(novels_api, "enqueue_graphiti_ingest", _record("enqueue_graphiti_ingest"))
        monkeypatch.setattr(novels_api, "_schedule_graphiti_ingest", _record("_schedule_graphiti_ingest"))
        monkeypatch.setattr(novels_api, "record_event", _record("record_event"))

        original_content = (
            db.query(Chapter.content)
            .filter(
                Chapter.novel_id == novel.id,
                Chapter.chapter_number == DEMO_CHAPTER_NUMBER,
            )
            .scalar()
        )
        resp = client.put(
            f"/api/novels/{novel.id}/chapters/{DEMO_CHAPTER_NUMBER}",
            json={"title": "仅更新标题（mock）"},
        )

        assert resp.status_code == 200
        chapter = (
            db.query(Chapter)
            .filter(
                Chapter.novel_id == novel.id,
                Chapter.chapter_number == DEMO_CHAPTER_NUMBER,
            )
            .first()
        )
        assert chapter is not None
        assert chapter.title == "仅更新标题（mock）"
        assert chapter.content == original_content

        called = [name for name, _args, _kwargs in calls]
        assert called == [
            "mark_chapter_graph_stale",
            "mark_novel_graph_inputs_changed",
            "enqueue_graphiti_ingest",
            "_schedule_graphiti_ingest",
            "record_event",
        ]
        event_call = calls[-1]
        assert event_call[2]["meta"] == {"chapter": DEMO_CHAPTER_NUMBER}


class TestDeleteChapter:
    def test_delete_chapter(self, client, db, novel):
        resp = client.delete(f"/api/novels/{novel.id}/chapters/2")
        assert resp.status_code == 204

        db.refresh(novel)
        assert novel.total_chapters == 26

        chapter = (
            db.query(Chapter)
            .filter(Chapter.novel_id == novel.id, Chapter.chapter_number == 2)
            .first()
        )
        assert chapter is None

    def test_sensor_mode_delete_records_tombstone_event(
        self, client, db, novel, monkeypatch
    ):
        from types import SimpleNamespace

        from app.api import novels as novels_api

        monkeypatch.setattr(
            novels_api,
            "get_settings",
            lambda: SimpleNamespace(
                graphiti_trigger_mode="sensor",
                deploy_mode="selfhost",
            ),
        )

        resp = client.delete(
            f"/api/novels/{novel.id}/chapters/{DEMO_CHAPTER_NUMBER}"
        )

        assert resp.status_code == 204
        assert (
            db.query(Chapter)
            .filter(
                Chapter.novel_id == novel.id,
                Chapter.chapter_number == DEMO_CHAPTER_NUMBER,
            )
            .first()
            is None
        )
        event = (
            db.query(GraphitiChangeEvent)
            .filter(
                GraphitiChangeEvent.novel_id == novel.id,
                GraphitiChangeEvent.chapter_number == DEMO_CHAPTER_NUMBER,
            )
            .order_by(GraphitiChangeEvent.event_id.desc())
            .first()
        )
        assert event is not None
        assert event.operation == "delete"
        assert event.source_trigger_version

    def test_delete_chapter_not_found(self, client, novel):
        resp = client.delete(f"/api/novels/{novel.id}/chapters/99")
        assert resp.status_code == 404


class TestWindowIndexLifecycle:
    def _seed_fresh_index(self, db, novel):
        mark_window_index_build_succeeded(
            novel,
            index_payload=b"old-index",
            revision=1,
        )
        db.commit()

    def test_create_chapter_rebuilds_window_index(self, client, db, novel):
        self._seed_fresh_index(db, novel)

        resp = client.post(
            f"/api/novels/{novel.id}/chapters",
            json={"chapter_number": 28, "title": "测试章", "content": "Alice met Bob again."},
        )

        assert resp.status_code == 201
        db.refresh(novel)
        assert novel.window_index_status == "fresh"
        assert novel.window_index_revision == 2
        assert novel.window_index_built_revision == 2
        assert novel.window_index is not None
        assert novel.window_index != b"old-index"
        assert novel.window_index_error is None

    def test_update_chapter_preserves_window_index(self, client, db, novel, monkeypatch):
        from app.api import novels as novels_api

        self._seed_fresh_index(db, novel)

        # Prevent graphiti ingest background task from interfering
        monkeypatch.setattr(novels_api, "_schedule_graphiti_ingest", lambda *a, **kw: None)

        resp = client.put(
            f"/api/novels/{novel.id}/chapters/{DEMO_CHAPTER_NUMBER}",
            json={"content": "更新后的内容"},
        )

        assert resp.status_code == 200
        db.refresh(novel)
        # update_chapter no longer triggers window index rebuild; graphiti ingest is
        # scheduled instead.  Window index should stay untouched.
        assert novel.window_index_status == "fresh"
        assert novel.window_index_revision == 1
        assert novel.window_index_built_revision == 1
        assert novel.window_index is not None

    def test_delete_chapter_rebuilds_window_index(self, client, db, novel):
        self._seed_fresh_index(db, novel)

        resp = client.delete(f"/api/novels/{novel.id}/chapters/2")

        assert resp.status_code == 204
        db.refresh(novel)
        assert novel.window_index_status == "fresh"
        assert novel.window_index_revision == 2
        assert novel.window_index_built_revision == 2
        assert novel.window_index is not None
        assert novel.window_index_error is None


# === TestUpdateChapterGraphiti ===


class TestUpdateChapterGraphiti:
    @staticmethod
    def _mock_graphiti_ingest(monkeypatch):
        from unittest.mock import MagicMock

        from app.api import novels as novels_api

        mock = MagicMock()
        monkeypatch.setattr(novels_api, "_schedule_graphiti_ingest", mock)
        return mock

    def test_update_content_marks_graph_stale(self, client, db, novel, monkeypatch):
        self._mock_graphiti_ingest(monkeypatch)
        resp = client.put(
            f"/api/novels/{novel.id}/chapters/{DEMO_CHAPTER_NUMBER}",
            json={"content": "新内容"},
        )
        assert resp.status_code == 200
        chapter = db.query(Chapter).filter(
            Chapter.novel_id == novel.id,
            Chapter.chapter_number == DEMO_CHAPTER_NUMBER,
        ).first()
        db.refresh(chapter)
        assert chapter.graph_status == "stale"
        assert chapter.graph_ready is False

    def test_update_content_bumps_graph_revision(self, client, db, novel, monkeypatch):
        self._mock_graphiti_ingest(monkeypatch)
        resp = client.put(
            f"/api/novels/{novel.id}/chapters/{DEMO_CHAPTER_NUMBER}",
            json={"content": "新内容"},
        )
        assert resp.status_code == 200
        db.refresh(novel)
        assert novel.graph_revision > 0

    def test_update_content_enqueues_derived_asset_job(self, client, db, novel, monkeypatch):
        self._mock_graphiti_ingest(monkeypatch)
        resp = client.put(
            f"/api/novels/{novel.id}/chapters/{DEMO_CHAPTER_NUMBER}",
            json={"content": "新内容"},
        )
        assert resp.status_code == 200
        db.refresh(novel)
        job = (
            db.query(DerivedAssetJob)
            .filter(
                DerivedAssetJob.novel_id == novel.id,
                DerivedAssetJob.asset_kind == "graphiti",
                DerivedAssetJob.chapter_number == DEMO_CHAPTER_NUMBER,
            )
            .first()
        )
        assert job is not None
        assert job.target_revision == novel.graph_revision

    def test_update_title_marks_graph_stale_and_triggers_graphiti(
        self, client, db, novel, monkeypatch
    ):
        self._mock_graphiti_ingest(monkeypatch)
        original_revision = novel.graph_revision
        resp = client.put(
            f"/api/novels/{novel.id}/chapters/{DEMO_CHAPTER_NUMBER}",
            json={"title": "仅更新标题"},
        )
        assert resp.status_code == 200
        db.refresh(novel)
        chapter = db.query(Chapter).filter(
            Chapter.novel_id == novel.id,
            Chapter.chapter_number == DEMO_CHAPTER_NUMBER,
        ).first()
        db.refresh(chapter)
        assert chapter.graph_status == "stale"
        assert novel.graph_revision == original_revision + 1
        job = (
            db.query(DerivedAssetJob)
            .filter(
                DerivedAssetJob.novel_id == novel.id,
                DerivedAssetJob.asset_kind == "graphiti",
            )
            .first()
        )
        assert job is not None

    def test_sensor_mode_records_outbox_without_legacy_job(
        self, client, db, novel, monkeypatch
    ):
        from types import SimpleNamespace
        from unittest.mock import MagicMock

        from app.api import novels as novels_api

        monkeypatch.setattr(
            novels_api,
            "get_settings",
            lambda: SimpleNamespace(
                graphiti_trigger_mode="sensor",
                deploy_mode="selfhost",
            ),
        )
        mock_schedule = MagicMock()
        monkeypatch.setattr(novels_api, "_schedule_graphiti_ingest", mock_schedule)

        resp = client.put(
            f"/api/novels/{novel.id}/chapters/{DEMO_CHAPTER_NUMBER}",
            json={"content": "sensor 内容"},
        )

        assert resp.status_code == 200
        event = (
            db.query(GraphitiChangeEvent)
            .filter(
                GraphitiChangeEvent.novel_id == novel.id,
                GraphitiChangeEvent.chapter_number == DEMO_CHAPTER_NUMBER,
            )
            .order_by(GraphitiChangeEvent.event_id.desc())
            .first()
        )
        assert event is not None
        assert event.operation == "update"
        assert event.source_trigger_version
        assert (
            db.query(DerivedAssetJob)
            .filter(
                DerivedAssetJob.novel_id == novel.id,
                DerivedAssetJob.asset_kind == "graphiti",
                DerivedAssetJob.chapter_number == DEMO_CHAPTER_NUMBER,
            )
            .first()
            is None
        )
        mock_schedule.assert_not_called()

    def test_shadow_mode_records_outbox_and_keeps_legacy_trigger(
        self, client, db, novel, monkeypatch
    ):
        from types import SimpleNamespace
        from unittest.mock import MagicMock

        from app.api import novels as novels_api

        monkeypatch.setattr(
            novels_api,
            "get_settings",
            lambda: SimpleNamespace(
                graphiti_trigger_mode="sensor-shadow",
                deploy_mode="selfhost",
            ),
        )
        mock_schedule = MagicMock()
        monkeypatch.setattr(novels_api, "_schedule_graphiti_ingest", mock_schedule)

        resp = client.put(
            f"/api/novels/{novel.id}/chapters/{DEMO_CHAPTER_NUMBER}",
            json={"content": "shadow 内容"},
        )

        assert resp.status_code == 200
        event = (
            db.query(GraphitiChangeEvent)
            .filter(
                GraphitiChangeEvent.novel_id == novel.id,
                GraphitiChangeEvent.chapter_number == DEMO_CHAPTER_NUMBER,
            )
            .order_by(GraphitiChangeEvent.event_id.desc())
            .first()
        )
        assert event is not None
        assert event.operation == "update"
        assert (
            db.query(DerivedAssetJob)
            .filter(
                DerivedAssetJob.novel_id == novel.id,
                DerivedAssetJob.asset_kind == "graphiti",
                DerivedAssetJob.chapter_number == DEMO_CHAPTER_NUMBER,
            )
            .first()
            is not None
        )
        mock_schedule.assert_called_once()

    def test_update_content_schedules_background_ingest(self, client, db, novel, monkeypatch):
        from unittest.mock import MagicMock

        from app.api import novels as novels_api

        mock_schedule = MagicMock()
        monkeypatch.setattr(novels_api, "_schedule_graphiti_ingest", mock_schedule)

        resp = client.put(
            f"/api/novels/{novel.id}/chapters/{DEMO_CHAPTER_NUMBER}",
            json={"content": "新内容"},
        )
        assert resp.status_code == 200
        mock_schedule.assert_called_once()
        kwargs = mock_schedule.call_args.kwargs
        assert kwargs["novel_id"] == novel.id
        assert kwargs["chapter_number"] == DEMO_CHAPTER_NUMBER

    def test_update_novel_not_found_returns_404(self, client):
        resp = client.put(
            "/api/novels/99999/chapters/1",
            json={"content": "新内容"},
        )
        assert resp.status_code == 404
