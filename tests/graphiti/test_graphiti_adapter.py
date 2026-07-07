"""_GraphitiJobAdapter offline 单测：build/persist_success/persist_failure。

mock dagster.materialize，不依赖 Neo4j/LLM。验证：
- build() 读 pending 章节（graph_status in missing/stale/failed）→ 调 materialize → 解析 ingested/failed
- persist_success 置 graph_ready=True（ingested）/ graph_status=failed（failed）+ superseded
- persist_failure 置 pending 章节 failed
- mark_chapter_graph_stale / mark_novel_graph_inputs_changed
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from sqlalchemy import StaticPool, create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Chapter, Novel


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


@pytest.fixture
def novel(db):
    n = Novel(title="测试小说", author="tester", file_path="/tmp/test.txt", total_chapters=3)
    db.add(n)
    db.commit()
    db.refresh(n)
    return n


def _add_chapter(db, novel, number, content="正文", graph_status="missing", graph_ready=False):
    ch = Chapter(
        novel_id=novel.id,
        chapter_number=number,
        title=f"第{number}章",
        content=content,
        graph_status=graph_status,
        graph_ready=graph_ready,
    )
    db.add(ch)
    db.commit()
    return ch


def _fake_materialize(ingested_numbers: list[int], skipped_numbers: list[int]):
    """Build a fake dagster ExecuteResult for materialize()."""
    result = MagicMock()
    result.success = True
    result.output_for_node.return_value = {
        "ingested": [{"chapter_number": n} for n in ingested_numbers],
        "skipped": [{"chapter_number": n} for n in skipped_numbers],
    }
    return result


# ----------------- mark helpers -----------------

def test_mark_chapter_graph_stale(db, novel):
    from app.core.graphiti.lifecycle import mark_chapter_graph_stale, GRAPH_STATUS_FRESH

    ch = _add_chapter(db, novel, 1, graph_status=GRAPH_STATUS_FRESH, graph_ready=True)
    mark_chapter_graph_stale(db, novel_id=novel.id, chapter_number=1)
    db.commit()
    db.refresh(ch)
    assert ch.graph_ready is False
    assert ch.graph_status == "stale"


def test_mark_novel_graph_inputs_changed(db, novel):
    from app.core.graphiti.lifecycle import mark_novel_graph_inputs_changed

    assert novel.graph_revision == 0
    r1 = mark_novel_graph_inputs_changed(novel)
    assert r1 == 1 and novel.graph_revision == 1
    r2 = mark_novel_graph_inputs_changed(novel)
    assert r2 == 2 and novel.graph_revision == 2


# ----------------- build() -----------------

def test_build_no_pending_returns_fresh(db, novel, monkeypatch):
    from app.core.graphiti.lifecycle import GRAPHITI_JOB_ADAPTER, GraphitiBuildOutput, GRAPH_STATUS_FRESH

    # no chapters pending (none in DB)
    output = GRAPHITI_JOB_ADAPTER.build(
        novel_id=novel.id, target_revision=1,
        session_factory=TestingSessionLocal, settings=MagicMock(),
    )
    assert isinstance(output, GraphitiBuildOutput)
    assert output.asset_state == GRAPH_STATUS_FRESH
    assert output.ingested == [] and output.failed == []


def test_build_ingests_pending_chapters(db, novel, monkeypatch):
    from app.core.graphiti.lifecycle import GRAPHITI_JOB_ADAPTER

    _add_chapter(db, novel, 1, graph_status="missing")
    _add_chapter(db, novel, 2, graph_status="stale")
    _add_chapter(db, novel, 3, graph_status="fresh", graph_ready=True)  # not pending

    called = {}

    def fake_materialize(assets, resources=None, **kwargs):
        called["assets"] = assets
        called["resources"] = resources
        return _fake_materialize(ingested_numbers=[1, 2], skipped_numbers=[])

    monkeypatch.setattr("dagster.materialize", fake_materialize)
    output = GRAPHITI_JOB_ADAPTER.build(
        novel_id=novel.id, target_revision=1,
        session_factory=TestingSessionLocal, settings=MagicMock(),
    )
    assert output.ingested == [1, 2]
    assert output.failed == []
    assert len(called["assets"]) == 5  # full ingest chain


def test_build_partial_failure_marks_failed(db, novel, monkeypatch):
    from app.core.graphiti.lifecycle import GRAPHITI_JOB_ADAPTER

    _add_chapter(db, novel, 1, graph_status="missing")
    _add_chapter(db, novel, 2, graph_status="missing")

    monkeypatch.setattr(
        "dagster.materialize",
        lambda *a, **k: _fake_materialize(ingested_numbers=[1], skipped_numbers=[2]),
    )
    output = GRAPHITI_JOB_ADAPTER.build(
        novel_id=novel.id, target_revision=1,
        session_factory=TestingSessionLocal, settings=MagicMock(),
    )
    assert output.ingested == [1]
    assert output.failed == [2]


def test_build_materialize_failure_marks_all_failed(db, novel, monkeypatch):
    from app.core.graphiti.lifecycle import GRAPHITI_JOB_ADAPTER

    _add_chapter(db, novel, 1, graph_status="missing")
    _add_chapter(db, novel, 2, graph_status="missing")

    result = MagicMock()
    result.success = False
    monkeypatch.setattr("dagster.materialize", lambda *a, **k: result)
    output = GRAPHITI_JOB_ADAPTER.build(
        novel_id=novel.id, target_revision=1,
        session_factory=TestingSessionLocal, settings=MagicMock(),
    )
    assert output.ingested == []
    assert output.failed == [1, 2]


# ----------------- persist_success() -----------------

def test_persist_success_flips_graph_ready(db, novel):
    from app.core.graphiti.lifecycle import (
        GRAPHITI_JOB_ADAPTER, GraphitiBuildOutput, GRAPH_STATUS_FRESH,
    )
    from app.models import DerivedAssetJob

    ch1 = _add_chapter(db, novel, 1, graph_status="stale")
    ch2 = _add_chapter(db, novel, 2, graph_status="stale")
    job = DerivedAssetJob(
        novel_id=novel.id, asset_kind="graphiti", status="running",
        target_revision=1, claimed_revision=1, result={},
    )
    db.add(job)
    db.commit()

    output = GraphitiBuildOutput(asset_state=GRAPH_STATUS_FRESH, ingested=[1], failed=[2])
    res = GRAPHITI_JOB_ADAPTER.persist_success(
        db=db, job=job, target_revision=1, build_output=output,
    )
    db.commit()
    db.refresh(ch1)
    db.refresh(ch2)
    assert ch1.graph_ready is True and ch1.graph_status == "fresh"
    assert ch2.graph_ready is False and ch2.graph_status == "failed"
    assert res.superseded is True  # had failed chapters
    assert res.completed_revision == 1


def test_persist_success_no_failed_not_superseded(db, novel):
    from app.core.graphiti.lifecycle import (
        GRAPHITI_JOB_ADAPTER, GraphitiBuildOutput, GRAPH_STATUS_FRESH,
    )
    from app.models import DerivedAssetJob

    ch = _add_chapter(db, novel, 1, graph_status="stale")
    job = DerivedAssetJob(
        novel_id=novel.id, asset_kind="graphiti", status="running",
        target_revision=1, claimed_revision=1, result={},
    )
    db.add(job)
    db.commit()

    output = GraphitiBuildOutput(asset_state=GRAPH_STATUS_FRESH, ingested=[1], failed=[])
    res = GRAPHITI_JOB_ADAPTER.persist_success(
        db=db, job=job, target_revision=1, build_output=output,
    )
    db.commit()
    db.refresh(ch)
    assert ch.graph_ready is True and ch.graph_status == "fresh"
    assert res.superseded is False


# ----------------- persist_failure() -----------------

def test_persist_failure_marks_pending_failed(db, novel):
    from app.core.graphiti.lifecycle import GRAPHITI_JOB_ADAPTER
    from app.models import DerivedAssetJob

    ch1 = _add_chapter(db, novel, 1, graph_status="stale")
    ch2 = _add_chapter(db, novel, 2, graph_status="missing")
    ch3 = _add_chapter(db, novel, 3, graph_status="fresh", graph_ready=True)  # not touched
    job = DerivedAssetJob(
        novel_id=novel.id, asset_kind="graphiti", status="running",
        target_revision=1, claimed_revision=1, result={},
    )
    db.add(job)
    db.commit()

    superseded = GRAPHITI_JOB_ADAPTER.persist_failure(
        db=db, job=job, target_revision=1, error="boom",
    )
    db.commit()
    db.refresh(ch1)
    db.refresh(ch2)
    db.refresh(ch3)
    assert ch1.graph_status == "failed" and ch1.graph_error == "boom"
    assert ch2.graph_status == "failed" and ch2.graph_error == "boom"
    assert ch3.graph_status == "fresh"  # untouched


def test_sanitize_error_returns_message():
    from app.core.graphiti.lifecycle import GRAPHITI_JOB_ADAPTER, GRAPHITI_INGEST_FAILED_MESSAGE

    assert GRAPHITI_JOB_ADAPTER.sanitize_error(ValueError("x")) == GRAPHITI_INGEST_FAILED_MESSAGE
