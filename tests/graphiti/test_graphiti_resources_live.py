"""graphiti Live resources 单测：setup/teardown lifecycle + _parse_response."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import StaticPool, create_engine

from app.database import Base
from app.models import Chapter, Novel
from dagster_pipeline.graphiti_resources import (
    GraphitiServiceResource,
    LiveGraphitiEpisodeWriter,
    LiveGraphitiExtractor,
    SessionFactoryGraphitiChapterSource,
    WriterContextInputResource,
    make_session_factory,
)


# ============================================================================
# Task 1: _parse_response 纯函数单测
# ============================================================================


class TestParseResponse:
    def test_parse_response_strips_think_prefix(self):
        raw = '</think>\n```json\n{"entity": [{"name": "test"}], "relation": []}\n```'
        entities, relationships, parse_error = LiveGraphitiExtractor._parse_response(raw)
        assert entities == [{"name": "test"}]
        assert relationships == []
        assert parse_error is None

    def test_parse_response_extracts_last_json_fence_block(self):
        raw = (
            '```json\n{"entity": [1], "relation": []}\n```\n'
            'some text\n'
            '```json\n{"entity": [2], "relation": [3]}\n```'
        )
        entities, relationships, parse_error = LiveGraphitiExtractor._parse_response(raw)
        assert entities == [2]
        assert relationships == [3]
        assert parse_error is None

    def test_parse_response_empty_on_invalid_json(self):
        raw = "not json at all"
        entities, relationships, parse_error = LiveGraphitiExtractor._parse_response(raw)
        assert entities == []
        assert relationships == []
        assert parse_error is not None
        assert "JSON parse error" in parse_error


# ============================================================================
# Task 2: LiveGraphitiEpisodeWriter lifecycle
# ============================================================================


class TestLiveWriterLifecycle:
    def test_live_writer_setup_creates_loop_and_service(self, monkeypatch):
        mock_loop = MagicMock()
        monkeypatch.setattr(asyncio, "new_event_loop", lambda: mock_loop)
        monkeypatch.setattr(asyncio, "set_event_loop", MagicMock())
        mock_settings = MagicMock()
        mock_settings.graphiti_llm_model = "test-model"
        monkeypatch.setattr(
            "dagster_pipeline.graphiti_resources.reload_settings",
            lambda: mock_settings,
        )
        mock_service = MagicMock()
        mock_service.initialize = MagicMock()
        monkeypatch.setattr(
            "dagster_pipeline.graphiti_resources.GraphitiService",
            lambda: mock_service,
        )

        writer = LiveGraphitiEpisodeWriter()
        writer.setup_for_execution(MagicMock())

        assert writer._service is not None
        assert writer._loop is not None

    def test_live_writer_teardown_closes_and_cleans(self, monkeypatch):
        mock_loop = MagicMock()
        monkeypatch.setattr(asyncio, "new_event_loop", lambda: mock_loop)
        mock_set_event_loop = MagicMock()
        monkeypatch.setattr(asyncio, "set_event_loop", mock_set_event_loop)
        mock_settings = MagicMock()
        mock_settings.graphiti_llm_model = "test-model"
        monkeypatch.setattr(
            "dagster_pipeline.graphiti_resources.reload_settings",
            lambda: mock_settings,
        )
        mock_service = MagicMock()
        mock_service.initialize = MagicMock()
        monkeypatch.setattr(
            "dagster_pipeline.graphiti_resources.GraphitiService",
            lambda: mock_service,
        )

        writer = LiveGraphitiEpisodeWriter()
        writer.setup_for_execution(MagicMock())

        mock_set_event_loop.reset_mock()
        writer.teardown_after_execution(MagicMock())

        assert writer._service is None
        assert writer._loop is None
        mock_set_event_loop.assert_called_once_with(None)


# ============================================================================
# Task 3: LiveGraphitiEpisodeWriter runtime
# ============================================================================


class TestLiveWriterRuntime:
    def test_live_writer_ingest_episode_delegates(self):
        writer = LiveGraphitiEpisodeWriter()
        mock_loop = MagicMock()
        mock_loop.run_until_complete.return_value = "ep-uuid"
        mock_service = MagicMock()
        mock_service.add_episode = AsyncMock(return_value="ep-uuid")

        writer._service = mock_service
        writer._loop = mock_loop

        result = writer.ingest_episode(name="n", group="g", content="c")
        assert result == "ep-uuid"
        mock_service.add_episode.assert_called_once_with(
            name="n",
            group="g",
            content="c",
            source_description="章节内容文本提取",
        )

    def test_live_writer_ingest_episode_raises_when_not_initialized(self):
        writer = LiveGraphitiEpisodeWriter()
        writer._service = None
        with pytest.raises(RuntimeError, match="not initialized"):
            writer.ingest_episode(name="n", group="g", content="c")

    def test_live_writer_ingest_graph_payload_delegates(self, monkeypatch):
        writer = LiveGraphitiEpisodeWriter()
        mock_loop = MagicMock()
        mock_result = MagicMock()
        mock_result.relation_count = 2
        mock_result.entity_count = 3
        mock_loop.run_until_complete.return_value = mock_result
        mock_service = MagicMock()
        mock_service.graphiti = MagicMock(name="graphiti_client")
        writer._service = mock_service
        writer._loop = mock_loop

        add_mock = AsyncMock(return_value=mock_result)
        monkeypatch.setattr(
            "dagster_pipeline.graphiti_resources.add_extracted_triplets",
            add_mock,
        )
        payload = {"entity": [{"name": "A"}], "relation": [{"type": "KNOWS"}]}

        result = writer.ingest_graph_payload(name="12", group="g7", payload=payload)
        assert "ingested triplets" in result
        assert "relations=2" in result
        assert "entities=3" in result
        mock_loop.run_until_complete.assert_called_once()
        add_mock.assert_called_once_with(
            mock_service.graphiti,
            name="12",
            group="g7",
            payload=payload,
            source_description="章节内容文本提取",
        )

    def test_live_writer_delete_episode_uses_safe_delete(self, monkeypatch):
        writer = LiveGraphitiEpisodeWriter()
        mock_loop = MagicMock()
        mock_loop.run_until_complete.return_value = None
        mock_service = MagicMock()
        mock_service.graphiti = MagicMock(name="graphiti_client")
        mock_service.remove_exist_episode = AsyncMock()
        writer._service = mock_service
        writer._loop = mock_loop

        remove_mock = AsyncMock(return_value=None)
        monkeypatch.setattr(
            "dagster_pipeline.graphiti_resources.remove_exist_triplet_episode",
            remove_mock,
        )

        result = writer.delete_episode(name="12", group="g7")
        assert result == "deleted:g7:12"
        mock_loop.run_until_complete.assert_called_once()
        remove_mock.assert_called_once_with(mock_service.graphiti, "g7", "12")
        mock_service.remove_exist_episode.assert_not_called()

    def test_live_writer_ingest_graph_payload_raises_when_not_initialized(self):
        writer = LiveGraphitiEpisodeWriter()
        writer._service = None
        with pytest.raises(RuntimeError, match="not initialized"):
            writer.ingest_graph_payload(
                name="n",
                group="g",
                payload={"entity": [], "relation": []},
            )

    def test_live_writer_model_name_returns_from_settings(self):
        writer = LiveGraphitiEpisodeWriter()
        writer._model_name = "deepseek-v4"
        assert writer.model_name() == "deepseek-v4"


# ============================================================================
# Task 4: LiveGraphitiExtractor lifecycle
# ============================================================================


class TestLiveExtractorLifecycle:
    def test_live_extractor_setup_creates_client(self, monkeypatch):
        mock_loop = MagicMock()
        monkeypatch.setattr(asyncio, "new_event_loop", lambda: mock_loop)
        monkeypatch.setattr(asyncio, "set_event_loop", MagicMock())
        mock_settings = MagicMock()
        mock_settings.graphiti_llm_model = "test-model"
        mock_settings.graphiti_api_key = "test-key"
        mock_settings.graphiti_api_base_url = "http://test"
        monkeypatch.setattr(
            "dagster_pipeline.graphiti_resources.reload_settings",
            lambda: mock_settings,
        )
        mock_client = MagicMock()
        monkeypatch.setattr(
            "app.core.ai_client.AsyncOpenAI",
            lambda **kw: mock_client,
        )

        extractor = LiveGraphitiExtractor()
        extractor.setup_for_execution(MagicMock())

        assert extractor._client is not None
        assert extractor._loop is not None

    def test_live_extractor_teardown_closes_client(self, monkeypatch):
        mock_loop = MagicMock()
        monkeypatch.setattr(asyncio, "new_event_loop", lambda: mock_loop)
        mock_set_event_loop = MagicMock()
        monkeypatch.setattr(asyncio, "set_event_loop", mock_set_event_loop)
        mock_settings = MagicMock()
        mock_settings.graphiti_llm_model = "test-model"
        mock_settings.graphiti_api_key = "test-key"
        mock_settings.graphiti_api_base_url = "http://test"
        monkeypatch.setattr(
            "dagster_pipeline.graphiti_resources.reload_settings",
            lambda: mock_settings,
        )
        mock_client = MagicMock()
        monkeypatch.setattr(
            "app.core.ai_client.AsyncOpenAI",
            lambda **kw: mock_client,
        )

        extractor = LiveGraphitiExtractor()
        extractor.setup_for_execution(MagicMock())

        mock_set_event_loop.reset_mock()
        extractor.teardown_after_execution(MagicMock())

        assert extractor._client is None
        assert extractor._loop is None
        mock_set_event_loop.assert_called_once_with(None)

    def test_live_extractor_extract_raises_when_not_initialized(self):
        extractor = LiveGraphitiExtractor()
        extractor._client = None
        extractor._loop = None
        with pytest.raises(RuntimeError):
            extractor.extract(
                novel_id=1,
                chapter_id=1,
                chapter_number=1,
                chapter_title="t",
                group_id="g",
                episode_name="1",
                content="c",
            )


# ============================================================================
# Task 5: GraphitiServiceResource lifecycle
# ============================================================================


class TestServiceResourceLifecycle:
    def test_service_resource_setup_initializes(self, monkeypatch):
        mock_loop = MagicMock()
        monkeypatch.setattr(asyncio, "new_event_loop", lambda: mock_loop)
        monkeypatch.setattr(asyncio, "set_event_loop", MagicMock())

        resource = GraphitiServiceResource()
        mock_svc = MagicMock()
        mock_svc.initialize = MagicMock()
        resource._svc = mock_svc

        resource.setup_for_execution(MagicMock())

        mock_svc.initialize.assert_called_once()

    def test_service_resource_teardown_closes(self, monkeypatch):
        mock_loop = MagicMock()
        monkeypatch.setattr(asyncio, "new_event_loop", lambda: mock_loop)
        monkeypatch.setattr(asyncio, "set_event_loop", MagicMock())

        resource = GraphitiServiceResource()
        mock_svc = MagicMock()
        mock_svc.initialize = MagicMock()
        mock_svc.close = MagicMock()
        resource._svc = mock_svc

        resource.setup_for_execution(MagicMock())
        resource.teardown_after_execution(MagicMock())

        mock_svc.close.assert_called_once()
        mock_loop.close.assert_called_once()

    def test_service_resource_assemble_delegates(self, monkeypatch):
        mock_loop = MagicMock()
        mock_loop.run_until_complete.return_value = {"entities": [{"a": 1}]}
        monkeypatch.setattr(asyncio, "new_event_loop", lambda: mock_loop)
        monkeypatch.setattr(asyncio, "set_event_loop", MagicMock())

        resource = GraphitiServiceResource()
        mock_svc = MagicMock()
        mock_svc.initialize = MagicMock()
        mock_svc.assemble_writer_context_async = AsyncMock(
            return_value={"entities": [{"a": 1}]}
        )
        resource._svc = mock_svc

        resource.setup_for_execution(MagicMock())
        result = resource.assemble(novel_id=1, chapter_text="t", novel_code="n")

        assert result == {"entities": [{"a": 1}]}
        mock_svc.assemble_writer_context_async.assert_called_once_with(
            novel_id=1,
            chapter_guides="t",
            novel_code="n",
        )

    def test_service_resource_assemble_raises_when_not_initialized(self):
        resource = GraphitiServiceResource()
        with pytest.raises(RuntimeError, match="not initialized"):
            resource.assemble(novel_id=1, chapter_text="t", novel_code="n")


# ============================================================================
# Task 6: SessionFactoryGraphitiChapterSource chapter_id 筛选
# ============================================================================


class TestSessionFactoryChapterSource:
    def test_session_factory_source_filters_by_chapter_id(self):
        engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(bind=engine)
        Session = make_session_factory(engine)
        db = Session()
        novel = Novel(title="T", author="A", file_path="/tmp/t.txt")
        db.add(novel)
        db.commit()
        db.refresh(novel)
        db.add_all(
            [
                Chapter(
                    novel_id=novel.id, chapter_number=1, title="One", content="C1"
                ),
                Chapter(
                    novel_id=novel.id, chapter_number=2, title="Two", content="C2"
                ),
                Chapter(
                    novel_id=novel.id, chapter_number=3, title="Three", content="C3"
                ),
            ]
        )
        db.commit()
        novel_id = novel.id
        chapters = db.query(Chapter).filter(Chapter.novel_id == novel_id).all()
        target_chapter_id = chapters[1].id
        db.close()

        source = SessionFactoryGraphitiChapterSource(
            novel_id=novel_id,
            chapter_id=target_chapter_id,
        )
        source._session_factory = Session
        result = source.load()

        assert len(result) == 1
        assert result[0].chapter_id == target_chapter_id
        assert result[0].chapter_number == 2

        Base.metadata.drop_all(bind=engine)


# ============================================================================
# Task 7: WriterContextInputResource.load
# ============================================================================


class TestWriterContextInputResource:
    def test_writer_context_input_resource_load_returns_correct_shape(self):
        resource = WriterContextInputResource(novel_id=7, chapter_text="test content")
        result = resource.load()
        assert result.novel_id == 7
        assert result.chapter_text == "test content"
