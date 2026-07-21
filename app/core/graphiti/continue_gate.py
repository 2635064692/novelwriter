# SPDX-FileCopyrightText: 2026 Isaac.X.Ω.Yuan
# SPDX-License-Identifier: AGPL-3.0-only

"""Continue-writing gate: block only when latest-chapter ingest is halted."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models import Chapter

REASON_CODE_LATEST_INGEST_HALTED = "GRAPHITI_LATEST_INGEST_HALTED"
REASON_MESSAGE_LATEST_INGEST_HALTED = (
    "最新章入图失败且队列已熔断，请手动重试入图后再续写"
)


def _latest_chapter_number(db: Session, novel_id: int) -> int | None:
    latest = (
        db.query(func.max(Chapter.chapter_number))
        .filter(Chapter.novel_id == int(novel_id))
        .scalar()
    )
    return int(latest) if latest is not None else None


def _normalize_job_kind(raw: Any) -> str | None:
    if raw is None:
        return None
    kind = str(raw).strip().lower()
    return kind or None


def graphiti_halt_payload(
    db: Session,
    novel_id: int,
    *,
    dagster_home: str | None = None,
) -> dict[str, Any] | None:
    """Build optional ``graphiti_halt`` DTO for novel/dashboard responses.

    Returns a payload whenever the novel gate is set (any job_kind). The
    ``blocks_continue`` flag is true only for latest-chapter ingest failures.
    """
    try:
        from dagster_pipeline.graphiti_run_gate import get_novel_gate
    except Exception:
        return None

    try:
        gate = get_novel_gate(int(novel_id), dagster_home=dagster_home)
    except Exception:
        return None
    if not gate:
        return None

    job_kind = _normalize_job_kind(gate.get("job_kind"))
    chapter_number = gate.get("chapter_number")
    try:
        chapter_number_int = int(chapter_number) if chapter_number is not None else None
    except (TypeError, ValueError):
        chapter_number_int = None

    latest = _latest_chapter_number(db, novel_id)
    blocks_continue = (
        job_kind == "ingest"
        and chapter_number_int is not None
        and latest is not None
        and chapter_number_int == latest
    )
    message = str(gate.get("message") or "").strip() or (
        REASON_MESSAGE_LATEST_INGEST_HALTED
        if blocks_continue
        else "Graphiti automatic queue halted; manual retry required"
    )
    return {
        "blocked": True,
        "blocks_continue": blocks_continue,
        "chapter_number": chapter_number_int,
        "job_kind": job_kind,
        "message": message,
        "requires_manual_retry": True,
    }


def assert_continue_allowed(
    db: Session,
    novel_id: int,
    *,
    dagster_home: str | None = None,
) -> None:
    """Raise 409 when latest-chapter ingest gate blocks continuation."""
    try:
        from dagster_pipeline.graphiti_run_gate import get_novel_gate
    except Exception:
        return

    try:
        gate = get_novel_gate(int(novel_id), dagster_home=dagster_home)
    except Exception:
        return
    if not gate:
        return

    job_kind = _normalize_job_kind(gate.get("job_kind"))
    if job_kind != "ingest":
        return

    chapter_number = gate.get("chapter_number")
    try:
        chapter_number_int = int(chapter_number) if chapter_number is not None else None
    except (TypeError, ValueError):
        return
    if chapter_number_int is None:
        return

    latest = _latest_chapter_number(db, novel_id)
    if latest is None or chapter_number_int != latest:
        return

    raise HTTPException(
        status_code=409,
        detail={
            "allowed": False,
            "reason_code": REASON_CODE_LATEST_INGEST_HALTED,
            "reason_message": REASON_MESSAGE_LATEST_INGEST_HALTED,
            "novel_id": int(novel_id),
            "chapter_number": chapter_number_int,
            "requires_manual_retry": True,
        },
    )


__all__ = [
    "REASON_CODE_LATEST_INGEST_HALTED",
    "REASON_MESSAGE_LATEST_INGEST_HALTED",
    "assert_continue_allowed",
    "graphiti_halt_payload",
]
