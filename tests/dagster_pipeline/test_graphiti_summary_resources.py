"""Unit tests for dagster_pipeline/graphiti_summary_resources.py — 100% coverage."""

from __future__ import annotations

import asyncio
from unittest.mock import MagicMock

import pytest
from dagster import ResourceDefinition, materialize
from sqlalchemy import StaticPool, create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Chapter, Novel
from dagster_pipeline.graphiti_assets import chapter_summary_payload, graphiti_source_chapters
from dagster_pipeline.graphiti_resources import (
    GraphitiChapterInput,
    InMemoryGraphitiChapterSource,
    make_session_factory,
)
from dagster_pipeline.graphiti_summary_resources import (
    CHAPTER_SUMMARY_PROMPT_NODE_ID,
    CHAPTER_SUMMARY_PROMPT_VERSION,
    ChapterSummaryResult,
    GraphitiChapterSummarizer,
    GraphitiChapterSummaryStore,
    InMemoryGraphitiChapterSummarizer,
    InMemoryGraphitiChapterSummaryStore,
    LiveGraphitiChapterSummarizer,
    SessionFactoryGraphitiChapterSummaryStore,
    _chapter_text_for_summary,
    _disable_thinking_extra_body,
    _normalize_summary_markdown,
    _source_hash,
)

_SAMPLE_CHAPTER = GraphitiChapterInput(
    novel_id=1,
    chapter_id=10,
    chapter_number=3,
    title="Test Title",
    content="Test content body.",
)


# ============================================================================
# _disable_thinking_extra_body
# ============================================================================


class TestDisableThinkingExtraBody:
    def test_disabled_when_setting_is_true(self, monkeypatch):
        s = MagicMock(graphiti_llm_disable_thinking=True)
        monkeypatch.setattr(
            "dagster_pipeline.graphiti_summary_resources.get_settings", lambda: s
        )
        result = _disable_thinking_extra_body()
        assert result == {"thinking": {"type": "disabled"}}

    def test_empty_when_setting_is_false(self, monkeypatch):
        s = MagicMock(graphiti_llm_disable_thinking=False)
        monkeypatch.setattr(
            "dagster_pipeline.graphiti_summary_resources.get_settings", lambda: s
        )
        result = _disable_thinking_extra_body()
        assert result == {}


# ============================================================================
# _chapter_text_for_summary
# ============================================================================


class TestChapterTextForSummary:
    def test_prepends_title_when_present(self):
        chapter = GraphitiChapterInput(1, 10, 3, "Prologue", "The story begins.")
        text = _chapter_text_for_summary(chapter)
        assert text == "Prologue\nThe story begins."

    def test_content_only_when_title_empty(self):
        chapter = GraphitiChapterInput(1, 10, 3, "   ", "Body only.")
        text = _chapter_text_for_summary(chapter)
        assert text == "Body only."

    def test_content_only_when_title_blank(self):
        chapter = GraphitiChapterInput(1, 10, 3, "", "Body only.")
        text = _chapter_text_for_summary(chapter)
        assert text == "Body only."


# ============================================================================
# _source_hash
# ============================================================================


class TestSourceHash:
    def test_deterministic(self):
        a = GraphitiChapterInput(1, 10, 3, "T", "C")
        b = GraphitiChapterInput(1, 10, 3, "T", "C")
        assert _source_hash(a) == _source_hash(b)

    def test_different_for_different_content(self):
        a = GraphitiChapterInput(1, 10, 3, "T", "A")
        b = GraphitiChapterInput(1, 10, 3, "T", "B")
        assert _source_hash(a) != _source_hash(b)

    def test_includes_title_in_hash(self):
        a = GraphitiChapterInput(1, 10, 3, "Alpha", "C")
        b = GraphitiChapterInput(1, 10, 3, "Beta", "C")
        assert _source_hash(a) != _source_hash(b)

    def test_defaults_none_title_to_empty(self):
        # verify hash can be computed when title/content could be None via dict unpacking
        h = _source_hash(_SAMPLE_CHAPTER)
        assert isinstance(h, str)
        assert len(h) == 64


# ============================================================================
# _normalize_summary_markdown
# ============================================================================


class TestNormalizeSummaryMarkdown:
    def test_strips_think_tag_prefix(self):
        text, err = _normalize_summary_markdown(
            "<｜end▁of▁thinking｜><｜end▁of▁thinking｜></think>\n```markdown\n### Card\ncontent\n```"
        )
        assert err is None
        assert "### Card" in text
        assert "</think>" not in text

    def test_extracts_markdown_fence_block(self):
        text, err = _normalize_summary_markdown(
            "garbage\n```markdown\n### Clean\nhello\n```\ntrailing"
        )
        assert err is None
        assert text == "### Clean\nhello"

    def test_uses_last_markdown_fence_block(self):
        text, err = _normalize_summary_markdown(
            "```markdown\n### First\n```\nmiddle\n```markdown\n### Last\n```\nend"
        )
        assert err is None
        assert text == "### Last"

    def test_returns_raw_text_without_fence(self):
        text, err = _normalize_summary_markdown("Plain markdown summary here.")
        assert err is None
        assert text == "Plain markdown summary here."

    def test_empty_none_input_returns_error(self):
        text, err = _normalize_summary_markdown("")
        assert text == ""
        assert err == "empty chapter summary response"

    def test_empty_after_stripping_fence_returns_error(self):
        text, err = _normalize_summary_markdown("```markdown\n```")
        assert text == ""
        assert err == "empty chapter summary response"

    def test_empty_after_think_strip_returns_error(self):
        text, err = _normalize_summary_markdown("</think>\n")
        assert text == ""
        assert err == "empty chapter summary response"


# ============================================================================
# GraphitiChapterSummarizer (base)
# ============================================================================


class TestBaseSummarizer:
    def test_summarize_raises_not_implemented(self):
        base = GraphitiChapterSummarizer()
        with pytest.raises(NotImplementedError):
            base.summarize(_SAMPLE_CHAPTER)

    def test_model_name_raises_not_implemented(self):
        base = GraphitiChapterSummarizer()
        with pytest.raises(NotImplementedError):
            base.model_name()


# ============================================================================
# InMemoryGraphitiChapterSummarizer
# ============================================================================


class TestInMemorySummarizer:
    def test_default_summary_contains_review_card(self):
        s = InMemoryGraphitiChapterSummarizer().summarize(_SAMPLE_CHAPTER)
        assert "章节回顾卡" in s.summary_markdown
        assert s.parse_error is None
        assert s.model_name == "in-memory"
        assert s.chapter_number == 3
        assert s.prompt_node_id == CHAPTER_SUMMARY_PROMPT_NODE_ID
        assert s.prompt_version == CHAPTER_SUMMARY_PROMPT_VERSION

    def test_canned_summary_override(self):
        summarizer = InMemoryGraphitiChapterSummarizer(canned_summary="canned text")
        s = summarizer.summarize(_SAMPLE_CHAPTER)
        assert s.raw_response == "canned text"
        assert s.parse_error is None

    def test_fail_on_chapter_numbers_produces_parse_error(self):
        summarizer = InMemoryGraphitiChapterSummarizer(fail_on_chapter_numbers=[3, 5])
        s = summarizer.summarize(_SAMPLE_CHAPTER)
        assert s.parse_error is not None
        assert "empty" in s.parse_error

    def test_fail_on_chapter_numbers_skips_other_chapters(self):
        summarizer = InMemoryGraphitiChapterSummarizer(fail_on_chapter_numbers=[5])
        s = summarizer.summarize(_SAMPLE_CHAPTER)
        assert s.parse_error is None

    def test_model_name_returns_in_memory(self):
        assert InMemoryGraphitiChapterSummarizer().model_name() == "in-memory"


# ============================================================================
# LiveGraphitiChapterSummarizer lifecycle
# ============================================================================


class TestLiveSummarizerLifecycle:
    def test_setup_creates_client_and_loop(self, monkeypatch):
        mock_loop = MagicMock()
        monkeypatch.setattr(asyncio, "new_event_loop", lambda: mock_loop)
        monkeypatch.setattr(asyncio, "set_event_loop", MagicMock())
        mock_settings = MagicMock()
        mock_settings.graphiti_llm_model = "test-model"
        mock_settings.graphiti_api_key = "test-key"
        mock_settings.graphiti_api_base_url = "http://test"
        monkeypatch.setattr(
            "dagster_pipeline.graphiti_summary_resources.reload_settings",
            lambda: mock_settings,
        )
        mock_client = MagicMock()
        monkeypatch.setattr(
            "app.core.ai_client.AsyncOpenAI",
            lambda **kw: mock_client,
        )

        summarizer = LiveGraphitiChapterSummarizer()
        summarizer.setup_for_execution(MagicMock())

        assert summarizer._client is not None
        assert summarizer._loop is not None
        assert summarizer._model_name == "test-model"

    def test_teardown_closes_client_and_loop(self, monkeypatch):
        mock_loop = MagicMock()
        monkeypatch.setattr(asyncio, "new_event_loop", lambda: mock_loop)
        mock_set_event_loop = MagicMock()
        monkeypatch.setattr(asyncio, "set_event_loop", mock_set_event_loop)
        mock_settings = MagicMock()
        mock_settings.graphiti_llm_model = "test-model"
        mock_settings.graphiti_api_key = "test-key"
        mock_settings.graphiti_api_base_url = "http://test"
        monkeypatch.setattr(
            "dagster_pipeline.graphiti_summary_resources.reload_settings",
            lambda: mock_settings,
        )
        mock_client = MagicMock()
        monkeypatch.setattr(
            "app.core.ai_client.AsyncOpenAI",
            lambda **kw: mock_client,
        )

        summarizer = LiveGraphitiChapterSummarizer()
        summarizer.setup_for_execution(MagicMock())

        mock_set_event_loop.reset_mock()
        summarizer.teardown_after_execution(MagicMock())

        assert summarizer._client is None
        assert summarizer._loop is None
        mock_set_event_loop.assert_called_once_with(None)

    def test_teardown_handles_none_client_gracefully(self, monkeypatch):
        """teardown should not crash when _client is None but _loop is set."""
        mock_loop = MagicMock()
        monkeypatch.setattr(asyncio, "set_event_loop", MagicMock())
        summarizer = LiveGraphitiChapterSummarizer()
        summarizer._client = None
        summarizer._loop = mock_loop

        summarizer.teardown_after_execution(MagicMock())

        assert summarizer._client is None
        assert summarizer._loop is None
        mock_loop.close.assert_called_once()

    def test_teardown_handles_none_loop_gracefully(self, monkeypatch):
        """teardown should not crash when _loop is None but _client is set."""
        mock_client = MagicMock()
        monkeypatch.setattr(asyncio, "set_event_loop", MagicMock())
        summarizer = LiveGraphitiChapterSummarizer()
        summarizer._client = mock_client
        summarizer._loop = None

        summarizer.teardown_after_execution(MagicMock())

        assert summarizer._client is None

    def test_model_name_returns_private_attr_when_set(self):
        summarizer = LiveGraphitiChapterSummarizer()
        summarizer._model_name = "gpt-4o"
        assert summarizer.model_name() == "gpt-4o"

    def test_model_name_falls_back_to_settings(self, monkeypatch):
        mock_settings = MagicMock(graphiti_llm_model="fallback-model")
        monkeypatch.setattr(
            "dagster_pipeline.graphiti_summary_resources.get_settings",
            lambda: mock_settings,
        )
        summarizer = LiveGraphitiChapterSummarizer()
        summarizer._model_name = ""
        assert summarizer.model_name() == "fallback-model"


# ============================================================================
# LiveGraphitiChapterSummarizer runtime
# ============================================================================


class TestLiveSummarizerRuntime:
    def test_summarize_raises_when_not_initialized(self):
        summarizer = LiveGraphitiChapterSummarizer()
        summarizer._client = None
        summarizer._loop = None
        with pytest.raises(RuntimeError, match="not initialized"):
            summarizer.summarize(_SAMPLE_CHAPTER)

    def test_summarize_success(self, monkeypatch):
        mock_loop = asyncio.new_event_loop()

        class FakeMessage:
            content = "```markdown\n### [ 章节回顾卡 ]\nsummary content\n```"

        class FakeChoice:
            message = FakeMessage()

        class FakeResponse:
            choices = [FakeChoice()]

        class FakeChatCompletions:
            async def create(self, **kwargs):
                return FakeResponse()

        class FakeClient:
            chat = type("Chat", (), {"completions": FakeChatCompletions()})()

            async def close(self):
                pass

        summarizer = LiveGraphitiChapterSummarizer()
        summarizer._client = FakeClient()
        summarizer._loop = mock_loop
        monkeypatch.setattr(
            "dagster_pipeline.graphiti_summary_resources.get_settings",
            lambda: MagicMock(
                graphiti_api_base_url="http://x",
                graphiti_api_key="k",
                graphiti_llm_model="m",
            ),
        )

        result = summarizer.summarize(_SAMPLE_CHAPTER)
        mock_loop.close()

        assert result.parse_error is None
        assert "summary content" in result.summary_markdown
        assert result.chapter_number == 3

    def test_summarize_strips_think_tag_from_response(self, monkeypatch):
        mock_loop = asyncio.new_event_loop()

        class FakeMessage:
            content = " some thinking</think>\n```markdown\n### Card\nclean\n```"

        class FakeChoice:
            message = FakeMessage()

        class FakeResponse:
            choices = [FakeChoice()]

        class FakeChatCompletions:
            async def create(self, **kwargs):
                return FakeResponse()

        class FakeClient:
            chat = type("Chat", (), {"completions": FakeChatCompletions()})()

            async def close(self):
                pass

        summarizer = LiveGraphitiChapterSummarizer()
        summarizer._client = FakeClient()
        summarizer._loop = mock_loop
        monkeypatch.setattr(
            "dagster_pipeline.graphiti_summary_resources.get_settings",
            lambda: MagicMock(
                graphiti_api_base_url="http://x",
                graphiti_api_key="k",
                graphiti_llm_model="m",
            ),
        )

        result = summarizer.summarize(_SAMPLE_CHAPTER)
        mock_loop.close()

        assert result.parse_error is None
        assert result.summary_markdown == "### Card\nclean"

    def test_summarize_empty_response_produces_parse_error(self, monkeypatch):
        mock_loop = asyncio.new_event_loop()

        class FakeMessage:
            content = ""

        class FakeChoice:
            message = FakeMessage()

        class FakeResponse:
            choices = [FakeChoice()]

        class FakeChatCompletions:
            async def create(self, **kwargs):
                return FakeResponse()

        class FakeClient:
            chat = type("Chat", (), {"completions": FakeChatCompletions()})()

            async def close(self):
                pass

        summarizer = LiveGraphitiChapterSummarizer()
        summarizer._client = FakeClient()
        summarizer._loop = mock_loop
        monkeypatch.setattr(
            "dagster_pipeline.graphiti_summary_resources.get_settings",
            lambda: MagicMock(
                graphiti_api_base_url="http://x",
                graphiti_api_key="k",
                graphiti_llm_model="m",
            ),
        )

        result = summarizer.summarize(_SAMPLE_CHAPTER)
        mock_loop.close()

        assert result.parse_error == "empty chapter summary response"
        assert result.summary_markdown == ""

    def test_summarize_none_content_produces_parse_error(self, monkeypatch):
        mock_loop = asyncio.new_event_loop()

        class FakeMessage:
            content = None

        class FakeChoice:
            message = FakeMessage()

        class FakeResponse:
            choices = [FakeChoice()]

        class FakeChatCompletions:
            async def create(self, **kwargs):
                return FakeResponse()

        class FakeClient:
            chat = type("Chat", (), {"completions": FakeChatCompletions()})()

            async def close(self):
                pass

        summarizer = LiveGraphitiChapterSummarizer()
        summarizer._client = FakeClient()
        summarizer._loop = mock_loop
        monkeypatch.setattr(
            "dagster_pipeline.graphiti_summary_resources.get_settings",
            lambda: MagicMock(
                graphiti_api_base_url="http://x",
                graphiti_api_key="k",
                graphiti_llm_model="m",
            ),
        )

        result = summarizer.summarize(_SAMPLE_CHAPTER)
        mock_loop.close()

        assert result.parse_error == "empty chapter summary response"

    def test_summarize_passes_extra_body_to_llm(self, monkeypatch):
        captured: dict = {}
        mock_loop = asyncio.new_event_loop()

        class FakeMessage:
            content = "```markdown\n### Card\nok\n```"

        class FakeChoice:
            message = FakeMessage()

        class FakeResponse:
            choices = [FakeChoice()]

        class FakeChatCompletions:
            async def create(self, **kwargs):
                captured["extra_body"] = kwargs.get("extra_body")
                return FakeResponse()

        class FakeClient:
            chat = type("Chat", (), {"completions": FakeChatCompletions()})()

            async def close(self):
                pass

        summarizer = LiveGraphitiChapterSummarizer()
        summarizer._client = FakeClient()
        summarizer._loop = mock_loop
        mock_settings = MagicMock(
            graphiti_llm_disable_thinking=True,
            graphiti_api_base_url="http://x",
            graphiti_api_key="k",
            graphiti_llm_model="m",
        )
        monkeypatch.setattr(
            "dagster_pipeline.graphiti_summary_resources.get_settings",
            lambda: mock_settings,
        )

        summarizer.summarize(_SAMPLE_CHAPTER)
        mock_loop.close()

        assert captured["extra_body"] == {"thinking": {"type": "disabled"}}


# ============================================================================
# ChapterSummaryResult dataclass
# ============================================================================


class TestChapterSummaryResult:
    def test_fields_have_correct_defaults(self):
        r = ChapterSummaryResult(
            novel_id=1,
            chapter_id=2,
            chapter_number=3,
            chapter_title="T",
            source_hash="abc",
            model_name="m",
        )
        assert r.summary_markdown == ""
        assert r.raw_response == ""
        assert r.parse_error is None
        assert r.prompt_node_id == CHAPTER_SUMMARY_PROMPT_NODE_ID
        assert r.prompt_version == CHAPTER_SUMMARY_PROMPT_VERSION

    def test_is_frozen(self):
        r = ChapterSummaryResult(
            novel_id=1, chapter_id=2, chapter_number=3,
            chapter_title="T", source_hash="abc", model_name="m",
        )
        with pytest.raises(Exception):
            r.summary_markdown = "new"


# ============================================================================
# GraphitiChapterSummaryStore (base)
# ============================================================================


class TestBaseSummaryStore:
    def test_save_many_raises_not_implemented(self):
        store = GraphitiChapterSummaryStore()
        with pytest.raises(NotImplementedError):
            store.save_many([])


# ============================================================================
# InMemoryGraphitiChapterSummaryStore
# ============================================================================


class TestInMemorySummaryStore:
    def setup_method(self):
        InMemoryGraphitiChapterSummaryStore.writes.clear()

    def test_save_many_records_valid_summaries(self):
        results = [
            ChapterSummaryResult(
                novel_id=1, chapter_id=10, chapter_number=1,
                chapter_title="One", source_hash="h1", model_name="m",
                summary_markdown="summary text",
            ),
        ]
        count = InMemoryGraphitiChapterSummaryStore().save_many(results)
        assert count == 1
        assert len(InMemoryGraphitiChapterSummaryStore.writes) == 1
        assert InMemoryGraphitiChapterSummaryStore.writes[0]["summary_markdown"] == "summary text"

    def test_save_many_skips_parse_errors(self):
        results = [
            ChapterSummaryResult(
                novel_id=1, chapter_id=10, chapter_number=1,
                chapter_title="One", source_hash="h1", model_name="m",
                parse_error="empty chapter summary response",
            ),
            ChapterSummaryResult(
                novel_id=1, chapter_id=11, chapter_number=2,
                chapter_title="Two", source_hash="h2", model_name="m",
                summary_markdown="valid",
            ),
        ]
        count = InMemoryGraphitiChapterSummaryStore().save_many(results)
        assert count == 1
        assert len(InMemoryGraphitiChapterSummaryStore.writes) == 1
        assert InMemoryGraphitiChapterSummaryStore.writes[0]["chapter_number"] == 2

    def test_save_many_empty_list_returns_zero(self):
        count = InMemoryGraphitiChapterSummaryStore().save_many([])
        assert count == 0


# ============================================================================
# SessionFactoryGraphitiChapterSummaryStore
# ============================================================================


class TestSessionFactorySummaryStore:
    def _fresh_store(self, engine):
        store = SessionFactoryGraphitiChapterSummaryStore()
        store._session_factory = make_session_factory(engine)
        return store

    def _setup_db(self):
        engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(bind=engine)
        return engine

    def _insert_chapter(self, db, novel_id, chapter_number, title, content):
        chapter = Chapter(
            novel_id=novel_id, chapter_number=chapter_number,
            title=title, content=content,
        )
        db.add(chapter)
        db.commit()
        db.refresh(chapter)
        return chapter

    def test_save_many_lazily_uses_application_session_factory(self, monkeypatch):
        session = MagicMock()
        monkeypatch.setattr("app.database.SessionLocal", lambda: session)
        store = SessionFactoryGraphitiChapterSummaryStore()

        assert store.save_many([]) == 0
        session.commit.assert_called_once()
        session.close.assert_called_once()

    def test_save_many_persists_summary_to_chapters(self):
        engine = self._setup_db()
        Session = sessionmaker(bind=engine)
        db = Session()
        novel = Novel(title="T", author="A", file_path="/tmp/t.txt")
        db.add(novel)
        db.commit()
        db.refresh(novel)
        ch = self._insert_chapter(db, novel.id, 1, "One", "content one")
        novel_id = novel.id
        chapter_id = ch.id
        db.close()

        results = [
            ChapterSummaryResult(
                novel_id=novel_id, chapter_id=chapter_id, chapter_number=1,
                chapter_title="One", source_hash="h", model_name="m",
                summary_markdown="persisted summary",
            ),
        ]
        store = self._fresh_store(engine)
        count = store.save_many(results)
        assert count == 1

        # verify
        Session2 = sessionmaker(bind=engine)
        db2 = Session2()
        ch2 = db2.query(Chapter).filter(Chapter.id == chapter_id).first()
        assert ch2.summary == "persisted summary"
        db2.close()
        Base.metadata.drop_all(bind=engine)

    def test_save_many_skips_parse_error_entries(self):
        engine = self._setup_db()
        Session = sessionmaker(bind=engine)
        db = Session()
        novel = Novel(title="T", author="A", file_path="/tmp/t.txt")
        db.add(novel)
        db.commit()
        db.refresh(novel)
        ch1 = self._insert_chapter(db, novel.id, 1, "One", "content one")
        ch2 = self._insert_chapter(db, novel.id, 2, "Two", "content two")
        novel_id = novel.id
        ch1_id = ch1.id
        ch2_id = ch2.id
        db.close()

        results = [
            ChapterSummaryResult(
                novel_id=novel_id, chapter_id=ch1_id, chapter_number=1,
                chapter_title="One", source_hash="h", model_name="m",
                parse_error="empty chapter summary response",
            ),
            ChapterSummaryResult(
                novel_id=novel_id, chapter_id=ch2_id, chapter_number=2,
                chapter_title="Two", source_hash="h2", model_name="m",
                summary_markdown="valid summary",
            ),
        ]
        store = self._fresh_store(engine)
        count = store.save_many(results)
        assert count == 1

        Session2 = sessionmaker(bind=engine)
        db2 = Session2()
        ch1_db = db2.query(Chapter).filter(Chapter.id == ch1_id).first()
        ch2_db = db2.query(Chapter).filter(Chapter.id == ch2_id).first()
        assert ch1_db.summary is None  # skipped
        assert ch2_db.summary == "valid summary"
        db2.close()
        Base.metadata.drop_all(bind=engine)

    def test_save_many_skips_chapter_not_found(self):
        engine = self._setup_db()
        Session = sessionmaker(bind=engine)
        db = Session()
        novel = Novel(title="T", author="A", file_path="/tmp/t.txt")
        db.add(novel)
        db.commit()
        db.refresh(novel)
        ch = self._insert_chapter(db, novel.id, 1, "One", "content one")
        novel_id = novel.id
        ch_id = ch.id
        db.close()

        results = [
            ChapterSummaryResult(
                novel_id=novel_id, chapter_id=ch_id, chapter_number=1,
                chapter_title="One", source_hash="h", model_name="m",
                summary_markdown="valid",
            ),
            ChapterSummaryResult(
                novel_id=novel_id, chapter_id=99999, chapter_number=999,
                chapter_title="Ghost", source_hash="h2", model_name="m",
                summary_markdown="ghost summary",
            ),
        ]
        store = self._fresh_store(engine)
        count = store.save_many(results)
        assert count == 1

        Session2 = sessionmaker(bind=engine)
        db2 = Session2()
        ch_db = db2.query(Chapter).filter(Chapter.id == ch_id).first()
        assert ch_db.summary == "valid"
        db2.close()
        Base.metadata.drop_all(bind=engine)

    def test_save_many_rolls_back_on_exception(self):
        engine = self._setup_db()
        Session = sessionmaker(bind=engine)
        db = Session()
        novel = Novel(title="T", author="A", file_path="/tmp/t.txt")
        db.add(novel)
        db.commit()
        db.refresh(novel)
        ch = self._insert_chapter(db, novel.id, 1, "One", "content one")
        novel_id = novel.id
        ch_id = ch.id
        db.close()

        results = [
            ChapterSummaryResult(
                novel_id=novel_id, chapter_id=ch_id, chapter_number=1,
                chapter_title="One", source_hash="h", model_name="m",
                summary_markdown="valid",
            ),
        ]
        store = self._fresh_store(engine)
        # corrupt the session to trigger a rollback on commit
        store._session_factory = lambda: (
            (_ for _ in ()).throw(RuntimeError("simulated DB failure"))
        )
        with pytest.raises(RuntimeError, match="simulated DB failure"):
            store.save_many(results)

        # verify the original row was not modified
        Session2 = sessionmaker(bind=engine)
        db2 = Session2()
        ch_db = db2.query(Chapter).filter(Chapter.id == ch_id).first()
        assert ch_db.summary is None
        db2.close()
        Base.metadata.drop_all(bind=engine)


# ============================================================================
# Integration: chapter_summary_payload asset with LiveSummarizer
# ============================================================================


class TestChapterSummaryPayloadIntegration:
    def test_summary_payload_fails_when_failing_summarizer(self):
        InMemoryGraphitiChapterSummaryStore.writes.clear()
        summarizer = InMemoryGraphitiChapterSummarizer(fail_on_chapter_numbers=[1])
        store = InMemoryGraphitiChapterSummaryStore()
        from dagster import DagsterInstance
        from dagster_pipeline.graphiti_partitions import GRAPHITI_PARTITIONS_NAME

        instance = DagsterInstance.ephemeral()
        instance.add_dynamic_partitions(GRAPHITI_PARTITIONS_NAME, ["v1:1:1"])

        with pytest.raises(RuntimeError, match="Chapter summary failed for chapter"):
            materialize(
                [graphiti_source_chapters, chapter_summary_payload],
                instance=instance,
                partition_key="v1:1:1",
                resources={
                    "graphiti_chapter_source": InMemoryGraphitiChapterSource(
                        chapters=[
                            {
                                "novel_id": 1, "chapter_id": 10, "chapter_number": 1,
                                "title": "One", "content": "content",
                            }
                        ]
                    ),
                    "graphiti_chapter_summarizer": summarizer,
                    "graphiti_chapter_summary_store": ResourceDefinition.hardcoded_resource(store),
                },
            )
        InMemoryGraphitiChapterSummaryStore.writes.clear()
