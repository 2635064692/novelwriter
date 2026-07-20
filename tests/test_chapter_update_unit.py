from __future__ import annotations

import pytest

from app.api.novels import _apply_chapter_update
from app.models import Chapter
from app.schemas import ChapterUpdateRequest


def _chapter() -> Chapter:
    return Chapter(
        novel_id=1,
        chapter_number=1,
        title="旧标题",
        content="旧内容",
    )


def test_apply_chapter_update_updates_title_only():
    chapter = _chapter()

    mutation = _apply_chapter_update(
        chapter,
        ChapterUpdateRequest(title="新标题"),
    )

    assert mutation.updates_title is True
    assert mutation.updates_content is False
    assert chapter.title == "新标题"
    assert chapter.content == "旧内容"


def test_apply_chapter_update_updates_content_only():
    chapter = _chapter()

    mutation = _apply_chapter_update(
        chapter,
        ChapterUpdateRequest(content="新内容"),
    )

    assert mutation.updates_title is False
    assert mutation.updates_content is True
    assert chapter.title == "旧标题"
    assert chapter.content == "新内容"


def test_apply_chapter_update_updates_title_and_content():
    chapter = _chapter()

    mutation = _apply_chapter_update(
        chapter,
        ChapterUpdateRequest(title="新标题", content="新内容"),
    )

    assert mutation.updates_title is True
    assert mutation.updates_content is True
    assert chapter.title == "新标题"
    assert chapter.content == "新内容"


def test_apply_chapter_update_rejects_empty_payload():
    chapter = _chapter()

    with pytest.raises(ValueError, match="Must provide title and/or content"):
        _apply_chapter_update(
            chapter,
            ChapterUpdateRequest(),
        )

    assert chapter.title == "旧标题"
    assert chapter.content == "旧内容"
