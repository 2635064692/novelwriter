# SPDX-FileCopyrightText: 2026 Isaac.X.Ω.Yuan
# SPDX-License-Identifier: AGPL-3.0-only

"""Live read-only checks against app DATABASE_URL / default data/novels.db."""

from __future__ import annotations

import os

import pytest
from sqlalchemy import text


def _pick_novel_id(session_factory) -> int | None:
    override = (os.getenv("COPILOT_LIVE_NOVEL_ID") or "").strip()
    db = session_factory()
    try:
        if override:
            row = db.execute(
                text("SELECT id FROM novels WHERE id = :nid LIMIT 1"),
                {"nid": int(override)},
            ).first()
            return int(row[0]) if row else None
        # SQLite-friendly: avoid TRIM() dialect quirks; filter empty in Python if needed.
        row = db.execute(
            text(
                """
                SELECT novel_id, COUNT(*) AS cnt
                FROM chapters
                WHERE summary IS NOT NULL AND summary != ''
                GROUP BY novel_id
                ORDER BY cnt DESC
                LIMIT 1
                """
            )
        ).first()
        return int(row[0]) if row else None
    except Exception:
        return None
    finally:
        db.close()


@pytest.mark.asyncio
async def test_live_load_recent_chapter_summaries_and_history_adapter():
    """Uses the same DB resolution as the app (DATABASE_URL or data/novels.db)."""
    try:
        from app.database import SessionLocal
    except Exception as exc:  # pragma: no cover
        pytest.skip(f"cannot import app.database: {exc}")

    try:
        novel_id = _pick_novel_id(SessionLocal)
    except Exception as exc:  # pragma: no cover - env dependent
        pytest.skip(f"cannot open app database: {exc}")

    if novel_id is None:
        pytest.skip("no novel with non-empty chapters.summary")

    from app.core.chapter_summary_history import (
        load_recent_chapter_summaries,
        load_recent_chapter_summaries_via_factory,
    )
    from app.core.graphiti.service import GraphitiService

    db = SessionLocal()
    try:
        records = load_recent_chapter_summaries(db, novel_id, limit=10)
    finally:
        db.close()

    if not records:
        pytest.skip(f"novel_id={novel_id} has no usable non-empty summaries after strip")

    assert len(records) <= 10
    assert all((r.summary or "").strip() for r in records)
    nums = [r.chapter_number for r in records]
    assert nums == sorted(nums, reverse=True)

    via_factory = load_recent_chapter_summaries_via_factory(
        SessionLocal, novel_id, limit=10
    )
    assert [row["chapter_number"] for row in via_factory] == nums

    svc = GraphitiService()
    svc.set_history_session_factory(SessionLocal)
    history = await svc.query_history_records(f"novel_{novel_id}", limit=10)
    assert [row.get("chapter_number") for row in history] == nums
    assert all(row.get("source") == "chapters.summary" for row in history)
