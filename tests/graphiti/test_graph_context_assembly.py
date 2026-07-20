"""assemble_writer_context_via_dagster 单测：mock dagster.materialize 返回 shape，验证 writer_ctx 字段。

不依赖 Neo4j / LLM / Graphiti 运行时。覆盖：
- dagster 不可用时的降级路径
- 正常 materialize → writer_ctx 形状正确
- 续写 endpoint 200
"""

from __future__ import annotations

import builtins
from unittest.mock import MagicMock

import pytest
from starlette.testclient import TestClient

from app.database import Base, get_db
from app.main import app
from app.models import Chapter, Novel


@pytest.fixture
def db_session():
    from sqlalchemy import StaticPool, create_engine
    from sqlalchemy.orm import sessionmaker

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


def _setup_novel_and_chapter(db, novel_title="测试小说"):
    novel = Novel(
        title=novel_title,
        author="tester",
        file_path="/tmp/test_ctx.txt",
        total_chapters=2,
    )
    db.add(novel)
    db.commit()
    db.refresh(novel)
    ch = Chapter(
        novel_id=novel.id,
        chapter_number=1,
        title="第一章",
        content="正文内容",
    )
    db.add(ch)
    db.commit()
    return novel, ch


# ── assemble_writer_context_via_dagster ─────────────────────


class TestAssembleWriterContextViaDagster:
    def test_dagster_unavailable_returns_systems_only(self, db_session, monkeypatch):
        from app.core.context_assembly import assemble_writer_context_via_dagster

        novel, _ch = _setup_novel_and_chapter(db_session)

        _orig_import = builtins.__import__

        def _block_dagster(name, *args, **kwargs):
            if name == "dagster" or name.startswith("dagster."):
                raise ImportError(f"No module named '{name}'")
            return _orig_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", _block_dagster)

        ctx = assemble_writer_context_via_dagster(db_session, novel.id, "test text")
        assert ctx["entities"] == [] and ctx["relationships"] == []
        assert ctx["debug"]["source"] == "graphiti-unavailable"

    def test_materialize_success_returns_shape(self, db_session, monkeypatch):
        from app.core.context_assembly import assemble_writer_context_via_dagster

        novel, _ch = _setup_novel_and_chapter(db_session)
        captured_kwargs = {}

        fake_result = MagicMock()
        fake_result.success = True
        fake_result.output_for_node.return_value = {
            "entities": [
                {"id": 1, "name": "entity1", "aliases": [], "entity_type": "Character",
                 "description": "desc", "attributes": [], "match_count": 1, "matched_terms": ["e1"]}
            ],
            "relationships": [
                {"id": 1, "source_id": 1, "target_id": 2, "label": "friend",
                 "description": "", "visibility": "active"}
            ],
            "systems": [],
            "debug": {"source": "graphiti-placeholder", "novel_id": novel.id},
        }

        def _fake_materialize(*args, **kwargs):
            captured_kwargs.update(kwargs)
            return fake_result

        monkeypatch.setattr("dagster.materialize", _fake_materialize)

        ctx = assemble_writer_context_via_dagster(db_session, novel.id, "test text")
        assert len(ctx["entities"]) == 1
        assert ctx["entities"][0]["name"] == "entity1"
        assert len(ctx["relationships"]) == 1
        assert ctx["relationships"][0]["label"] == "friend"
        assert "instance" not in captured_kwargs

    def test_materialize_failure_returns_empty_graph(self, db_session, monkeypatch):
        from app.core.context_assembly import assemble_writer_context_via_dagster

        novel, _ch = _setup_novel_and_chapter(db_session)

        fake_result = MagicMock()
        fake_result.success = False
        monkeypatch.setattr("dagster.materialize", lambda *a, **k: fake_result)

        ctx = assemble_writer_context_via_dagster(db_session, novel.id, "test text")
        assert ctx["entities"] == []
        assert ctx["relationships"] == []

    def test_result_has_no_output_returns_empty(self, db_session, monkeypatch):
        from app.core.context_assembly import assemble_writer_context_via_dagster

        novel, _ch = _setup_novel_and_chapter(db_session)

        fake_result = MagicMock()
        fake_result.success = True
        fake_result.output_for_node.return_value = None
        monkeypatch.setattr("dagster.materialize", lambda *a, **k: fake_result)

        ctx = assemble_writer_context_via_dagster(db_session, novel.id, "test text")
        assert ctx["entities"] == []
        assert ctx["relationships"] == []


# ── Continuation endpoint (dagster mock → 200) ──────────────


@pytest.fixture
def test_app(db_session):
    app.dependency_overrides[get_db] = lambda: db_session
    yield app
    app.dependency_overrides.pop(get_db, None)


def test_continue_endpoint_200_with_dagster_mock(db_session, test_app, monkeypatch):
    novel, _ch = _setup_novel_and_chapter(db_session)

    # Mock dagster materialize for writer_context_asset
    fake_result = MagicMock()
    fake_result.success = True
    fake_result.output_for_node.return_value = {
        "entities": [],
        "relationships": [],
        "systems": [],
        "debug": {"source": "graphiti-placeholder", "novel_id": novel.id},
    }
    monkeypatch.setattr("dagster.materialize", lambda *a, **k: fake_result)

    # Mock LLM generation to avoid network calls
    async def fake_continue_novel(*, db, novel_id, num_versions, **kwargs):
        from app.models import Continuation

        c = Continuation(
            novel_id=novel_id,
            chapter_number=2,
            content="续写内容",
            prompt_used="test prompt",
        )
        db.add(c)
        db.commit()
        db.refresh(c)
        return [c]

    monkeypatch.setattr("app.api.novels.continue_novel", fake_continue_novel)

    with TestClient(test_app) as client:
        resp = client.post(
            f"/api/novels/{novel.id}/continue",
            json={"num_versions": 1, "prompt": "继续写"},
        )
    assert resp.status_code == 200, f"body={resp.text}"
    data = resp.json()
    assert "continuations" in data
