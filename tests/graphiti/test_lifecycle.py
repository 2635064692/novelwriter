from __future__ import annotations

import queue
import threading

import pytest
from sqlalchemy import StaticPool, create_engine
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.database import Base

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
def _reset_singleton():
    import app.core.graphiti.lifecycle as lc

    lc._graphiti_service = None
    yield
    lc._graphiti_service = None


def _settings_enabled() -> Settings:
    return Settings(
        graphiti_enabled=True,
        graphiti_api_key="sk-test",
        graphiti_api_base_url="https://api.example.com/v1",
    )


def _settings_disabled() -> Settings:
    return Settings(graphiti_enabled=False)


# === get_graphiti_service — singleton / disabled / thread safety =============


def test_get_graphiti_service_returns_singleton(monkeypatch):
    monkeypatch.setattr(
        "app.core.graphiti.lifecycle.get_settings", _settings_enabled,
    )
    import app.core.graphiti.lifecycle as lc

    svc1 = lc.get_graphiti_service()
    svc2 = lc.get_graphiti_service()
    assert svc1 is svc2
    assert id(svc1) == id(svc2)


def test_get_graphiti_service_disabled_raises(monkeypatch):
    from app.core.graphiti import GraphitiServiceError

    monkeypatch.setattr(
        "app.core.graphiti.lifecycle.get_settings", _settings_disabled,
    )
    import app.core.graphiti.lifecycle as lc

    with pytest.raises(GraphitiServiceError, match="graphiti_enabled"):
        lc.get_graphiti_service()


def test_get_graphiti_service_thread_safety(monkeypatch):
    monkeypatch.setattr(
        "app.core.graphiti.lifecycle.get_settings", _settings_enabled,
    )
    import app.core.graphiti.lifecycle as lc

    lc._graphiti_service = None
    results = queue.Queue()

    def _fetch():
        try:
            svc = lc.get_graphiti_service()
            results.put(id(svc))
        except Exception as exc:
            results.put(exc)

    threads = [threading.Thread(target=_fetch) for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    ids = []
    while not results.empty():
        item = results.get()
        assert not isinstance(item, Exception), f"thread raised {item}"
        ids.append(item)

    assert len(ids) == 10
    assert len(set(ids)) == 1


# === mark helpers ============================================================


def test_mark_chapter_graph_stale_sets_status(db):
    from app.core.graphiti.lifecycle import (
        GRAPH_STATUS_FRESH,
        mark_chapter_graph_stale,
    )
    from app.models import Chapter, Novel

    novel = Novel(title="T", author="A", file_path="/tmp/t.txt")
    db.add(novel)
    db.commit()
    db.refresh(novel)

    ch = Chapter(
        novel_id=novel.id,
        chapter_number=1,
        title="Ch1",
        content="content",
        graph_status=GRAPH_STATUS_FRESH,
        graph_ready=True,
    )
    db.add(ch)
    db.commit()

    mark_chapter_graph_stale(db, novel_id=novel.id, chapter_number=1)
    db.commit()
    db.refresh(ch)

    assert ch.graph_status == "stale"
    assert ch.graph_ready is False
    assert ch.graph_error is None


def test_mark_novel_graph_inputs_changed_increments(db):
    from app.core.graphiti.lifecycle import mark_novel_graph_inputs_changed
    from app.models import Novel

    novel = Novel(title="T", author="A", file_path="/tmp/t.txt", graph_revision=0)
    db.add(novel)
    db.commit()
    db.refresh(novel)

    r1 = mark_novel_graph_inputs_changed(novel)
    assert r1 == 1
    assert novel.graph_revision == 1

    r2 = mark_novel_graph_inputs_changed(novel)
    assert r2 == 2
    assert novel.graph_revision == 2


# === init / close lifecycle ==================================================


@pytest.mark.asyncio
async def test_init_graphiti_service_skips_when_disabled(monkeypatch):
    from unittest.mock import AsyncMock

    monkeypatch.setattr(
        "app.core.graphiti.lifecycle.get_settings", _settings_disabled,
    )
    import app.core.graphiti.lifecycle as lc

    fake_get = AsyncMock()
    monkeypatch.setattr(lc, "get_graphiti_service", fake_get)

    await lc.init_graphiti_service()
    fake_get.assert_not_called()


@pytest.mark.asyncio
async def test_init_graphiti_service_initializes_when_enabled(monkeypatch):
    from unittest.mock import AsyncMock, MagicMock

    monkeypatch.setattr(
        "app.core.graphiti.lifecycle.get_settings", _settings_enabled,
    )
    import app.core.graphiti.lifecycle as lc

    mock_svc = MagicMock()
    mock_svc._graphiti = None
    mock_svc.initialize = AsyncMock()
    monkeypatch.setattr(lc, "get_graphiti_service", lambda: mock_svc)

    await lc.init_graphiti_service()
    mock_svc.initialize.assert_called_once()


@pytest.mark.asyncio
async def test_close_graphiti_service_releases(monkeypatch):
    from unittest.mock import AsyncMock, MagicMock

    import app.core.graphiti.lifecycle as lc

    mock_svc = MagicMock()
    mock_svc.close = AsyncMock()
    lc._graphiti_service = mock_svc

    await lc.close_graphiti_service()
    mock_svc.close.assert_called_once()
    assert lc._graphiti_service is None


@pytest.mark.asyncio
async def test_close_graphiti_service_handles_exception(monkeypatch):
    from unittest.mock import AsyncMock, MagicMock

    import app.core.graphiti.lifecycle as lc

    mock_svc = MagicMock()
    mock_svc.close = AsyncMock(side_effect=RuntimeError("close failed"))
    lc._graphiti_service = mock_svc

    await lc.close_graphiti_service()
    assert lc._graphiti_service is None


# === run_pipeline ============================================================


@pytest.fixture
def _pipeline_db():
    Base.metadata.create_all(bind=engine)
    session = TestingSessionLocal()
    try:
        yield session
        session.commit()
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


def test_run_pipeline_executes_named_job_with_all_assets(monkeypatch, _pipeline_db):
    from unittest.mock import MagicMock

    from app.models import Chapter, Novel

    novel = Novel(title="T", author="A", file_path="/tmp/t.txt")
    _pipeline_db.add(novel)
    _pipeline_db.commit()
    _pipeline_db.refresh(novel)

    _pipeline_db.add(
        Chapter(
            novel_id=novel.id,
            chapter_number=1,
            title="Ch1",
            content="test content",
        )
    )
    _pipeline_db.commit()

    mock_result = MagicMock()
    mock_result.success = True
    mock_result.run_id = "fake-run-id"
    mock_result.output_for_node.return_value = {
        "ingested": [{"chapter_number": 1}],
        "skipped": [],
    }
    execute_job_mock = MagicMock(return_value=mock_result)
    monkeypatch.setattr(
        "app.core.graphiti.pipeline_runtime._execute_graphiti_job",
        execute_job_mock,
    )

    from app.core.graphiti.pipeline_runtime import run_pipeline

    run_id, result = run_pipeline(
        novel_id=novel.id,
        session_factory=TestingSessionLocal,
        instance=MagicMock(),
    )
    assert run_id == "fake-run-id"
    assert result.success is True
    execute_job_mock.assert_called_once()
    call = execute_job_mock.call_args.kwargs
    assert call["execution_context"] is None
    assert "graphiti_chapter_source" in call["resources"]
    assert call["novel_id"] == novel.id
    assert call["chapter_number"] is None


def test_run_pipeline_named_job_failure(monkeypatch, _pipeline_db):
    from unittest.mock import MagicMock

    from app.models import Chapter, Novel

    novel = Novel(title="T", author="A", file_path="/tmp/t.txt")
    _pipeline_db.add(novel)
    _pipeline_db.commit()
    _pipeline_db.refresh(novel)

    _pipeline_db.add(
        Chapter(
            novel_id=novel.id,
            chapter_number=1,
            title="Ch1",
            content="test content",
        )
    )
    _pipeline_db.commit()

    mock_result = MagicMock()
    mock_result.success = False
    mock_result.run_id = "fail-run-id"
    monkeypatch.setattr(
        "app.core.graphiti.pipeline_runtime._execute_graphiti_job",
        MagicMock(return_value=mock_result),
    )

    from app.core.graphiti.pipeline_runtime import run_pipeline

    run_id, result = run_pipeline(
        novel_id=novel.id,
        session_factory=TestingSessionLocal,
        instance=MagicMock(),
    )
    assert run_id == "fail-run-id"
    assert result.success is False


def test_run_pipeline_with_db_backed_source_through_materialize(_pipeline_db):
    """SessionFactoryGraphitiChapterSource 通过真实 dagster.materialize() 执行。

    验证 §11.5 框架生命周期边界：ConfigurableResource 实例（含 PrivateAttr）
    在 Dagster 资源初始化后状态不丢失。这是 test_chapter_crud.py（mock
    _schedule_graphiti_ingest）和 test_run_pipeline_materializes_all_assets
    （mock dagster.materialize）都未覆盖的缺失层。
    """
    from app.models import Chapter, Novel
    from app.core.graphiti.pipeline_runtime import run_pipeline
    from dagster_pipeline.graphiti_resources import (
        InMemoryGraphitiEpisodeWriter,
        InMemoryGraphitiExtractor,
    )

    novel = Novel(title="T", author="A", file_path="/tmp/t.txt")
    _pipeline_db.add(novel)
    _pipeline_db.commit()
    _pipeline_db.refresh(novel)

    _pipeline_db.add(
        Chapter(
            novel_id=novel.id,
            chapter_number=1,
            title="Ch1",
            content="test content",
        )
    )
    _pipeline_db.commit()

    InMemoryGraphitiEpisodeWriter.writes.clear()
    canned_entities = [{"id": 1, "type": "Character", "content": {"name": "Test"}}]
    canned_relations = [{"type": "RELATED", "from": 1, "to": 2}]

    run_id, result = run_pipeline(
        novel_id=novel.id,
        session_factory=TestingSessionLocal,
        chapter_number=1,
        extractor=InMemoryGraphitiExtractor(
            canned_entities=canned_entities,
            canned_relationships=canned_relations,
            canned_raw="{}",
        ),
        episode_writer=InMemoryGraphitiEpisodeWriter(),
    )

    assert result.success, "Pipeline failed"
    chapters = result.output_for_node("graphiti_source_chapters")
    assert len(chapters) == 1
    assert chapters[0].chapter_number == 1
    assert chapters[0].title == "Ch1"
    assert len(InMemoryGraphitiEpisodeWriter.writes) == 1
