# SPDX-FileCopyrightText: 2026 Isaac.X.Ω.Yuan
# SPDX-License-Identifier: AGPL-3.0-only

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

from app.core.chapter_summary_history import (
    ChapterSummaryRecord,
    load_recent_chapter_summaries,
)
from app.core.copilot.prompting import (
    CHAPTER_SUMMARY_MAX_CHARS,
    _build_broad_exploration_world_overview,
    _format_chapter_summaries_for_prompt,
    build_auto_preload,
)
from app.core.copilot.research_tools import tool_load_scope_snapshot
from app.core.copilot.scope import ScopeSnapshot


def _record(num: int, summary: str, title: str = "T") -> ChapterSummaryRecord:
    return ChapterSummaryRecord(
        chapter_id=num,
        chapter_number=num,
        chapter_title=title,
        summary=summary,
        updated_at=None,
        uuid=f"chapter:{num}:summary",
    )


def _snapshot(*, profile: str = "broad_exploration", summaries=None, entities=None) -> ScopeSnapshot:
    novel = SimpleNamespace(id=1, language="zh", title="N")
    entity_list = entities or []
    return ScopeSnapshot(
        novel=novel,  # type: ignore[arg-type]
        novel_language="zh",
        entities=entity_list,
        entities_by_id={e.id: e for e in entity_list},
        relationships=[],
        systems=[],
        attributes_by_entity={},
        draft_entities=[],
        draft_relationships=[],
        draft_systems=[],
        profile=profile,
        focus_variant="whole_book" if profile == "broad_exploration" else "entity",
        focus_entity_id=None,
        chapter_summaries=list(summaries or []),
    )


def test_load_recent_chapter_summaries_desc_and_strip():
    class _Q:
        def __init__(self, rows):
            self._rows = rows

        def filter(self, *a, **k):
            return self

        def order_by(self, *a, **k):
            return self

        def limit(self, n):
            self._rows = self._rows[:n]
            return self

        def all(self):
            return self._rows

    rows = [
        (3, 3, "c3", "  s3  ", None),
        (2, 2, "c2", "   ", None),
        (1, 1, "c1", "s1", None),
    ]
    db = MagicMock()
    db.query.return_value = _Q(rows)
    records = load_recent_chapter_summaries(db, novel_id=1, limit=10)
    assert [r.chapter_number for r in records] == [3, 1]
    assert records[0].summary == "s3"


def test_format_truncates_and_empty_state():
    empty = _format_chapter_summaries_for_prompt(_snapshot(summaries=[]), "zh")
    assert "暂无可用章节概要" in empty

    long = "x" * (CHAPTER_SUMMARY_MAX_CHARS + 50)
    text = _format_chapter_summaries_for_prompt(
        _snapshot(summaries=[_record(1, long, "A")]), "zh"
    )
    assert "第1章" in text
    assert "…" in text
    assert "不是可引用 evidence" in text or "非 evidence" in text


def test_broad_preload_prefers_summaries_over_entity_names():
    entity = SimpleNamespace(
        id="e1", name="AliceSecretName", entity_type="Character", status="confirmed"
    )
    snap = _snapshot(
        profile="broad_exploration",
        summaries=[_record(2, "后事", "二"), _record(1, "开场", "一")],
        entities=[entity],
    )
    preload = build_auto_preload(snap, "zh")
    overview = _build_broad_exploration_world_overview(snap, "zh")
    for blob in (preload, overview):
        assert "开场" in blob and "后事" in blob
        assert "AliceSecretName" not in blob
        assert "find" in blob.lower() or "read" in blob.lower() or "检索" in blob


def test_focused_preload_includes_summaries():
    entity = SimpleNamespace(
        id="focus-1", name="Bob", entity_type="Character", status="confirmed", description=""
    )
    snap = _snapshot(
        profile="focused_research",
        summaries=[_record(5, "五章概要")],
        entities=[entity],
    )
    snap.focus_entity_id = "focus-1"
    text = build_auto_preload(snap, "zh")
    assert "Bob" in text
    assert "五章概要" in text


def test_draft_preload_skips_summaries():
    snap = _snapshot(
        profile="draft_governance",
        summaries=[_record(1, "不应出现")],
    )
    text = build_auto_preload(snap, "zh")
    assert "不应出现" not in text


def test_tool_load_includes_chapter_summaries():
    snap = _snapshot(summaries=[_record(9, "概要九", "九")])
    payload = tool_load_scope_snapshot(snap)
    assert "chapter_summaries" in payload
    assert "概要九" in payload
    assert '"chapter_summary_count": 1' in payload or '"chapter_summary_count":1' in payload
