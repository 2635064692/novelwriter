"""Durable Graphiti change-event and canonical source-version protocol.

All helpers mutate the caller's SQLAlchemy ``Session`` but never commit it.
Callers can therefore persist a chapter mutation and its outbox event in one
database transaction.
"""

from __future__ import annotations

import hashlib
import json
import logging
from typing import Any, Iterable, Literal

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Chapter, GraphitiChangeEvent

logger = logging.getLogger(__name__)

GraphitiChangeOperation = Literal["create", "update", "delete", "retry", "invalidate"]

GRAPHITI_SOURCE_VERSION_SCHEMA = "graphiti-source-v2"
GRAPHITI_PROMPT_VERSION = "graphiti-ingest-v1"
GRAPHITI_PARSER_VERSION = "graphiti-parser-v1"

_OPERATIONS = frozenset({"create", "update", "delete", "retry", "invalidate"})


def _stable_hash(value: Any) -> str:
    encoded = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def canonical_source_trigger_version(
    *,
    novel_id: int,
    chapter_number: int,
    chapter_id: int | None = None,
    title: str = "",
    content: str = "",
    deleted: bool = False,
    prompt_version: str | None = None,
    model_name: str | None = None,
    parser_version: str | None = None,
    schema_version: str | None = None,
) -> str:
    """Return the stable identity used by sensor run keys and DataVersion.

    Explicit version arguments make configuration invalidation deterministic in
    tests and backfills. Runtime callers default the model from application
    settings and use versioned protocol constants for the remaining inputs.

    ``title`` is accepted for call-site compatibility but ignored: chapter
    display-name edits must not invalidate body ingest versions (v2+).
    """

    del title  # display metadata only; not part of body-ingest identity
    settings = get_settings()
    return _stable_hash(
        {
            "schema_version": (
                schema_version
                or settings.graphiti_source_schema_version
                or GRAPHITI_SOURCE_VERSION_SCHEMA
            ),
            "prompt_version": (
                prompt_version
                or settings.graphiti_prompt_version
                or GRAPHITI_PROMPT_VERSION
            ),
            "model_name": model_name or settings.graphiti_llm_model,
            "parser_version": (
                parser_version
                or settings.graphiti_parser_version
                or GRAPHITI_PARSER_VERSION
            ),
            "source": {
                "novel_id": int(novel_id),
                "chapter_id": int(chapter_id) if chapter_id is not None else None,
                "chapter_number": int(chapter_number),
                "content": content or "",
                "deleted": bool(deleted),
            },
        }
    )


def source_trigger_version_for_chapter(
    chapter: Chapter,
    *,
    deleted: bool = False,
    prompt_version: str | None = None,
    model_name: str | None = None,
    parser_version: str | None = None,
    schema_version: str | None = None,
) -> str:
    return canonical_source_trigger_version(
        novel_id=chapter.novel_id,
        chapter_id=chapter.id,
        chapter_number=chapter.chapter_number,
        content=chapter.content or "",
        deleted=deleted,
        prompt_version=prompt_version,
        model_name=model_name,
        parser_version=parser_version,
        schema_version=schema_version,
    )


def record_graphiti_change_event(
    db: Session,
    *,
    novel_id: int,
    chapter_number: int | None,
    operation: GraphitiChangeOperation,
    source_trigger_version: str,
    retry_generation: int = 0,
    event_metadata: dict[str, Any] | None = None,
) -> GraphitiChangeEvent:
    """Append one outbox event without committing the caller's transaction."""

    if operation not in _OPERATIONS:
        raise ValueError(f"Unsupported Graphiti change operation: {operation}")
    if not source_trigger_version:
        raise ValueError("source_trigger_version must not be empty")
    if operation != "invalidate" and chapter_number is None:
        raise ValueError(f"chapter_number is required for {operation}")
    if retry_generation < 0:
        raise ValueError("retry_generation must be non-negative")

    event = GraphitiChangeEvent(
        novel_id=int(novel_id),
        chapter_number=int(chapter_number) if chapter_number is not None else None,
        operation=operation,
        source_trigger_version=source_trigger_version,
        retry_generation=int(retry_generation),
        event_metadata=dict(event_metadata or {}),
    )
    db.add(event)
    db.flush()
    return event


def record_chapter_change(
    db: Session,
    *,
    operation: Literal["create", "update", "delete"],
    chapter: Chapter | None = None,
    novel_id: int | None = None,
    chapter_id: int | None = None,
    chapter_number: int | None = None,
    title: str = "",  # accepted for callers; ignored in version identity
    content: str = "",
    prompt_version: str | None = None,
    model_name: str | None = None,
    parser_version: str | None = None,
    schema_version: str | None = None,
    event_metadata: dict[str, Any] | None = None,
) -> GraphitiChangeEvent:
    """Record create/update/delete while preserving transaction ownership.

    For delete, call this helper before ``db.delete(chapter)`` so the tombstone
    version can include the last known chapter identity.
    """

    if operation not in {"create", "update", "delete"}:
        raise ValueError(f"record_chapter_change does not support {operation}")
    if chapter is not None:
        if chapter.id is None:
            db.flush()
        novel_id = chapter.novel_id
        chapter_id = chapter.id
        chapter_number = chapter.chapter_number
        content = chapter.content or ""
    if novel_id is None or chapter_number is None:
        raise ValueError("novel_id and chapter_number are required")
    del title  # display-only; version is content-driven

    version = canonical_source_trigger_version(
        novel_id=novel_id,
        chapter_id=chapter_id,
        chapter_number=chapter_number,
        content=content,
        deleted=operation == "delete",
        prompt_version=prompt_version,
        model_name=model_name,
        parser_version=parser_version,
        schema_version=schema_version,
    )
    return record_graphiti_change_event(
        db,
        novel_id=novel_id,
        chapter_number=chapter_number,
        operation=operation,
        source_trigger_version=version,
        event_metadata=event_metadata,
    )


def record_manual_retry(
    db: Session,
    *,
    chapter: Chapter,
    source_trigger_version: str | None = None,
    prompt_version: str | None = None,
    model_name: str | None = None,
    parser_version: str | None = None,
    schema_version: str | None = None,
    event_metadata: dict[str, Any] | None = None,
) -> GraphitiChangeEvent:
    """Append a retry with a monotonically increasing per-chapter generation."""

    try:
        from dagster_pipeline.graphiti_run_gate import clear_novel_gate

        clear_novel_gate(int(chapter.novel_id))
    except Exception:
        logger.warning(
            "clear_novel_gate failed for novel_id=%s; continuing outbox retry",
            getattr(chapter, "novel_id", None),
            exc_info=True,
        )

    generation = (
        db.query(func.max(GraphitiChangeEvent.retry_generation))
        .filter(
            GraphitiChangeEvent.novel_id == chapter.novel_id,
            GraphitiChangeEvent.chapter_number == chapter.chapter_number,
        )
        .scalar()
        or 0
    ) + 1
    version = source_trigger_version or source_trigger_version_for_chapter(
        chapter,
        prompt_version=prompt_version,
        model_name=model_name,
        parser_version=parser_version,
        schema_version=schema_version,
    )
    return record_graphiti_change_event(
        db,
        novel_id=chapter.novel_id,
        chapter_number=chapter.chapter_number,
        operation="retry",
        source_trigger_version=version,
        retry_generation=generation,
        event_metadata=event_metadata,
    )


def record_global_invalidate(
    db: Session,
    *,
    novel_id: int | None = None,
    chapters: Iterable[Chapter] | None = None,
    prompt_version: str | None = None,
    model_name: str | None = None,
    parser_version: str | None = None,
    schema_version: str | None = None,
    event_metadata: dict[str, Any] | None = None,
) -> list[GraphitiChangeEvent]:
    """Append one invalidate event per affected chapter for safe backfill."""

    if chapters is None:
        db.flush()
        query = db.query(Chapter)
        if novel_id is not None:
            query = query.filter(Chapter.novel_id == int(novel_id))
        chapters = query.order_by(Chapter.novel_id, Chapter.chapter_number).all()

    events = []
    for chapter in chapters:
        version = source_trigger_version_for_chapter(
            chapter,
            prompt_version=prompt_version,
            model_name=model_name,
            parser_version=parser_version,
            schema_version=schema_version,
        )
        events.append(
            record_graphiti_change_event(
                db,
                novel_id=chapter.novel_id,
                chapter_number=chapter.chapter_number,
                operation="invalidate",
                source_trigger_version=version,
                event_metadata=event_metadata,
            )
        )
    return events


__all__ = [
    "GRAPHITI_PARSER_VERSION",
    "GRAPHITI_PROMPT_VERSION",
    "GRAPHITI_SOURCE_VERSION_SCHEMA",
    "GraphitiChangeOperation",
    "canonical_source_trigger_version",
    "record_chapter_change",
    "record_global_invalidate",
    "record_graphiti_change_event",
    "record_manual_retry",
    "source_trigger_version_for_chapter",
]
