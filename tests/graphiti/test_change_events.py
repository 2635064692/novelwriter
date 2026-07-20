from __future__ import annotations

from sqlalchemy import StaticPool, create_engine
from sqlalchemy.orm import sessionmaker

from app.core.graphiti.change_events import (
    canonical_source_trigger_version,
    record_chapter_change,
    record_global_invalidate,
    record_manual_retry,
)
from app.database import Base
from app.models import Chapter, GraphitiChangeEvent, Novel


def _session_factory():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return engine, sessionmaker(bind=engine, autoflush=False)


def _novel_and_chapter(db, *, number: int = 1) -> tuple[Novel, Chapter]:
    novel = Novel(title="N", author="A", file_path="/tmp/n.txt")
    db.add(novel)
    db.flush()
    chapter = Chapter(
        novel_id=novel.id,
        chapter_number=number,
        title="One",
        content="same content",
    )
    db.add(chapter)
    db.flush()
    return novel, chapter


def test_canonical_version_is_stable_and_covers_source_and_config():
    kwargs = {
        "novel_id": 1,
        "chapter_id": 2,
        "chapter_number": 3,
        "title": "T",
        "content": "C",
        "prompt_version": "p1",
        "model_name": "m1",
        "parser_version": "r1",
        "schema_version": "s1",
    }
    version = canonical_source_trigger_version(**kwargs)
    assert version == canonical_source_trigger_version(**kwargs)
    # title is display-only and must not change body-ingest identity
    assert canonical_source_trigger_version(**(kwargs | {"title": "T2"})) == version
    for field, changed in (
        ("content", "C2"),
        ("prompt_version", "p2"),
        ("model_name", "m2"),
        ("parser_version", "r2"),
        ("schema_version", "s2"),
    ):
        assert canonical_source_trigger_version(**(kwargs | {field: changed})) != version
    assert canonical_source_trigger_version(**kwargs, deleted=True) != version


def test_chapter_and_outbox_share_commit_and_rollback():
    engine, factory = _session_factory()
    with factory() as db:
        _, chapter = _novel_and_chapter(db)
        record_chapter_change(
            db,
            operation="create",
            chapter=chapter,
            model_name="test",
        )
        db.rollback()

    with factory() as db:
        assert db.query(Chapter).count() == 0
        assert db.query(GraphitiChangeEvent).count() == 0
    engine.dispose()


def test_event_ids_are_monotonic_and_same_content_has_same_version():
    engine, factory = _session_factory()
    with factory() as db:
        _, chapter = _novel_and_chapter(db)
        first = record_chapter_change(
            db, operation="create", chapter=chapter, model_name="test"
        )
        second = record_chapter_change(
            db, operation="update", chapter=chapter, model_name="test"
        )
        db.commit()
        assert second.event_id > first.event_id
        assert second.source_trigger_version == first.source_trigger_version
        assert first.retry_generation == second.retry_generation == 0
    engine.dispose()


def test_delete_records_tombstone_before_chapter_is_removed():
    engine, factory = _session_factory()
    with factory() as db:
        _, chapter = _novel_and_chapter(db)
        live = record_chapter_change(
            db, operation="create", chapter=chapter, model_name="test"
        )
        deleted = record_chapter_change(
            db, operation="delete", chapter=chapter, model_name="test"
        )
        db.delete(chapter)
        db.commit()
        assert deleted.source_trigger_version != live.source_trigger_version
        assert deleted.operation == "delete"
        assert db.query(Chapter).count() == 0
        assert db.query(GraphitiChangeEvent).count() == 2
    engine.dispose()


def test_retry_generation_increments_for_unchanged_source():
    engine, factory = _session_factory()
    with factory() as db:
        _, chapter = _novel_and_chapter(db)
        source = record_chapter_change(
            db, operation="create", chapter=chapter, model_name="test"
        )
        first = record_manual_retry(
            db,
            chapter=chapter,
            source_trigger_version=source.source_trigger_version,
        )
        second = record_manual_retry(
            db,
            chapter=chapter,
            source_trigger_version=source.source_trigger_version,
        )
        assert (first.retry_generation, second.retry_generation) == (1, 2)
        assert first.source_trigger_version == second.source_trigger_version
    engine.dispose()


def test_global_invalidate_registers_each_affected_chapter():
    engine, factory = _session_factory()
    with factory() as db:
        novel, _ = _novel_and_chapter(db, number=1)
        db.add(
            Chapter(
                novel_id=novel.id,
                chapter_number=2,
                title="Two",
                content="second",
            )
        )
        db.flush()
        events = record_global_invalidate(
            db,
            novel_id=novel.id,
            prompt_version="p2",
            model_name="m2",
        )
        assert [event.chapter_number for event in events] == [1, 2]
        assert all(event.operation == "invalidate" for event in events)
    engine.dispose()
