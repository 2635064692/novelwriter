# SPDX-FileCopyrightText: 2026 Isaac.X.Ω.Yuan
# SPDX-License-Identifier: AGPL-3.0-only

"""Shared SQL loader for chapters.summary narrative history."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session


@dataclass(frozen=True, slots=True)
class ChapterSummaryRecord:
    chapter_id: int
    chapter_number: int
    chapter_title: str
    summary: str
    updated_at: datetime | None
    uuid: str
    source: str = "chapters.summary"

    def to_history_dict(self) -> dict[str, Any]:
        return {
            "content": self.summary,
            "name": str(self.chapter_number),
            "chapter_number": self.chapter_number,
            "chapter_title": self.chapter_title,
            "valid_at": self.updated_at.isoformat() if self.updated_at else None,
            "uuid": self.uuid,
            "source": self.source,
        }


def load_recent_chapter_summaries(
    db: Session,
    novel_id: int,
    limit: int = 10,
) -> list[ChapterSummaryRecord]:
    """Load recent non-empty chapter summaries ordered by chapter_number DESC."""
    from app.models import Chapter

    if limit <= 0:
        return []

    rows = (
        db.query(
            Chapter.id,
            Chapter.chapter_number,
            Chapter.title,
            Chapter.summary,
            Chapter.updated_at,
        )
        .filter(Chapter.novel_id == int(novel_id))
        .filter(Chapter.summary.is_not(None))
        .order_by(Chapter.chapter_number.desc())
        .limit(int(limit) * 3)
        .all()
    )

    records: list[ChapterSummaryRecord] = []
    for summary_id, chapter_number, chapter_title, summary_markdown, updated_at in rows:
        text = (summary_markdown or "").strip()
        if not text:
            continue
        records.append(
            ChapterSummaryRecord(
                chapter_id=int(summary_id),
                chapter_number=int(chapter_number),
                chapter_title=chapter_title or "",
                summary=text,
                updated_at=updated_at,
                uuid=f"chapter:{summary_id}:summary",
            )
        )
        if len(records) >= int(limit):
            break
    return records


def load_recent_chapter_summaries_via_factory(
    session_factory: Any,
    novel_id: int,
    limit: int = 10,
) -> list[dict[str, Any]]:
    """Open a short-lived session and return writer-compatible history dicts (DESC)."""
    db = session_factory()
    try:
        return [
            record.to_history_dict()
            for record in load_recent_chapter_summaries(db, novel_id, limit=limit)
        ]
    finally:
        db.close()
