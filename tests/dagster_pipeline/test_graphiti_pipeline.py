from __future__ import annotations

from typing import Any

import pytest
from dagster import DagsterInstance, materialize
from sqlalchemy import StaticPool, create_engine
from sqlalchemy.orm import sessionmaker

from app.config import reload_settings
from app.core.graphiti.change_events import canonical_source_trigger_version
from app.database import Base
from app.models import Chapter, Novel
from dagster_pipeline.definitions import build_graphiti_definitions
from dagster_pipeline.graphiti_assets import (
    chapter_summary_payload,
    chapter_graph_payload,
    graphiti_episode_requests,
    graphiti_ingest_result,
    graphiti_ingest_status,
    graphiti_source_chapters,
    writer_context_asset,
)
from dagster_pipeline.graphiti_resources import (
    GraphitiExtractionResult,
    GraphitiExtractor,
    GraphitiServiceResource,
    InMemoryGraphitiChapterSource,
    InMemoryGraphitiEpisodeWriter,
    InMemoryGraphitiExtractor,
    LiveGraphitiEpisodeWriter,
    LiveGraphitiExtractor,
    SessionFactoryGraphitiChapterSource,
    WriterContextInputResource,
    make_session_factory,
)
from dagster_pipeline.graphiti_partitions import GRAPHITI_PARTITIONS_NAME
from dagster_pipeline.graphiti_summary_resources import (
    InMemoryGraphitiChapterSummaryStore,
    InMemoryGraphitiChapterSummarizer,
)


def _materialize_partitioned(assets, *, partition_key, **kwargs):
    instance = DagsterInstance.ephemeral()
    instance.add_dynamic_partitions(GRAPHITI_PARTITIONS_NAME, [partition_key])
    return materialize(
        assets, partition_key=partition_key, instance=instance, **kwargs
    )

TEST_GRAPHITI_GROUP_PREFIX = "test_novel_"

@pytest.fixture(autouse=True)
def _reset_writes():
    InMemoryGraphitiEpisodeWriter.writes.clear()
    InMemoryGraphitiChapterSummaryStore.writes.clear()
    yield
    InMemoryGraphitiEpisodeWriter.writes.clear()
    InMemoryGraphitiChapterSummaryStore.writes.clear()


# ---------------------------------------------------------------------------
# Test data
# ---------------------------------------------------------------------------

SAMPLE_ROWS = [
    {
        "novel_id": 7,
        "chapter_id": 101,
        "chapter_number": 12,
        "title": "绝境智取",
        "content": "陈凡在青石镇设局反杀李家杀手。",
    }
]

CANNED_ENTITIES = [
    {"id": 1, "type": "Character", "content": {"name": "陈凡", "role": "主角"}},
    {"id": 2, "type": "Location", "content": {"name": "青石镇"}},
]

CANNED_RELATIONS = [
    {"type": "LOCATED_AT", "from": 1, "to": 2, "content": {"status": "当前位于"}},
]

CANNED_RAW = '```json\n{"entity": [...], "relation": [...]}\n```'


@pytest.fixture(autouse=True)
def _test_graphiti_group_prefix(monkeypatch):
    import dagster_pipeline.graphiti_assets as assets_mod

    monkeypatch.setattr(
        assets_mod,
        "_graph_group_id",
        lambda novel_id: f"{TEST_GRAPHITI_GROUP_PREFIX}{int(novel_id)}",
    )


def _resources(rows: list[dict]) -> dict:
    return {
        "graphiti_chapter_source": InMemoryGraphitiChapterSource(chapters=rows),
        "graphiti_chapter_summarizer": InMemoryGraphitiChapterSummarizer(),
        "graphiti_chapter_summary_store": InMemoryGraphitiChapterSummaryStore(),
        "graphiti_extractor": InMemoryGraphitiExtractor(
            canned_entities=CANNED_ENTITIES,
            canned_relationships=CANNED_RELATIONS,
            canned_raw=CANNED_RAW,
        ),
        "graphiti_episode_writer": InMemoryGraphitiEpisodeWriter(),
    }


def _graphiti_defs(rows: list[dict] | None = None):
    rows = SAMPLE_ROWS if rows is None else rows
    return build_graphiti_definitions(
        graphiti_chapter_source=InMemoryGraphitiChapterSource(chapters=rows),
        graphiti_chapter_summarizer=InMemoryGraphitiChapterSummarizer(),
        graphiti_chapter_summary_store=InMemoryGraphitiChapterSummaryStore(),
        graphiti_extractor=InMemoryGraphitiExtractor(
            canned_entities=CANNED_ENTITIES,
            canned_relationships=CANNED_RELATIONS,
            canned_raw=CANNED_RAW,
        ),
        graphiti_episode_writer=InMemoryGraphitiEpisodeWriter(),
    )


# --- Asset lineage ---------------------------------------------------------


def test_full_lineage_materializes_all_assets():
    result = _materialize_partitioned(
        [
            graphiti_source_chapters,
            chapter_summary_payload,
            graphiti_episode_requests,
            chapter_graph_payload,
            graphiti_ingest_result,
            graphiti_ingest_status,
        ],
        resources=_resources(SAMPLE_ROWS),
        partition_key="v1:7:12",
    )
    assert result.success

    payloads = result.output_for_node("chapter_graph_payload")
    assert len(payloads) == 1
    assert payloads[0].entities == CANNED_ENTITIES
    assert payloads[0].relationships == CANNED_RELATIONS
    assert payloads[0].raw_response == CANNED_RAW
    assert payloads[0].parse_error is None

    summary = result.output_for_node("chapter_summary_payload")
    assert summary["stored_count"] == 1
    assert summary["prompt_node_id"] == "1751013956619"
    assert len(InMemoryGraphitiChapterSummaryStore.writes) == 1

    ingest = result.output_for_node("graphiti_ingest_result")
    assert ingest["ingested_count"] == 1
    assert ingest["skipped_count"] == 0
    assert ingest["model_name"] == "in-memory"

    status = result.output_for_node("graphiti_ingest_status")
    assert status["status"] == "success"
    assert status["extraction_ok"] == 1
    assert status["extraction_failed"] == 0


# --- Extraction: parse error isolation -------------------------------------


class FaultyExtractor(GraphitiExtractor):
    """Extractor that simulates parse failures."""

    def extract(self, **kwargs: Any) -> GraphitiExtractionResult:
        return GraphitiExtractionResult(
            novel_id=kwargs["novel_id"],
            chapter_id=kwargs["chapter_id"],
            chapter_number=kwargs["chapter_number"],
            chapter_title=kwargs["chapter_title"],
            group_id=kwargs["group_id"],
            episode_name=kwargs["episode_name"],
            text_length=kwargs.get("text_length", 0),
            entities=[],
            relationships=[],
            raw_response="garbage",
            parse_error="JSON parse error: Expecting value",
        )

    def model_name(self) -> str:
        return "faulty"


def test_parse_error_skips_ingest_records_as_skipped():
    resources = {
        "graphiti_chapter_source": InMemoryGraphitiChapterSource(chapters=SAMPLE_ROWS),
        "graphiti_chapter_summarizer": InMemoryGraphitiChapterSummarizer(),
        "graphiti_chapter_summary_store": InMemoryGraphitiChapterSummaryStore(),
        "graphiti_extractor": FaultyExtractor(),
        "graphiti_episode_writer": InMemoryGraphitiEpisodeWriter(),
    }
    result = _materialize_partitioned(
        [
            graphiti_source_chapters,
            chapter_summary_payload,
            graphiti_episode_requests,
            chapter_graph_payload,
            graphiti_ingest_result,
            graphiti_ingest_status,
        ],
        resources=resources,
        partition_key="v1:7:12",
    )
    assert result.success

    payloads = result.output_for_node("chapter_graph_payload")
    assert payloads[0].parse_error is not None

    ingest = result.output_for_node("graphiti_ingest_result")
    assert ingest["ingested_count"] == 0
    assert ingest["skipped_count"] == 1
    assert ingest["skipped"][0]["skipped_reason"] == payloads[0].parse_error

    status = result.output_for_node("graphiti_ingest_status")
    assert status["status"] == "failed"
    assert status["extraction_failed"] == 1

    # Writer should NOT be called for failed chapters
    assert len(InMemoryGraphitiEpisodeWriter.writes) == 0


# --- Multi-chapter partial failure ----------------------------------------


MULTI_ROWS = [
    {
        "novel_id": 7,
        "chapter_id": 101,
        "chapter_number": 1,
        "title": "第一章",
        "content": "正文A",
    },
    {
        "novel_id": 7,
        "chapter_id": 102,
        "chapter_number": 2,
        "title": "第二章",
        "content": "正文B",
    },
    {
        "novel_id": 7,
        "chapter_id": 103,
        "chapter_number": 3,
        "title": "第三章",
        "content": "正文C",
    },
]


class PartialFaultyExtractor(GraphitiExtractor):
    """Fails extraction for chapter 2 only."""

    def extract(self, **kwargs: Any) -> GraphitiExtractionResult:
        if kwargs["chapter_number"] == 2:
            return GraphitiExtractionResult(
                novel_id=kwargs["novel_id"],
                chapter_id=kwargs["chapter_id"],
                chapter_number=kwargs["chapter_number"],
                chapter_title=kwargs["chapter_title"],
                group_id=kwargs["group_id"],
                episode_name=kwargs["episode_name"],
                text_length=kwargs["text_length"],
                entities=[],
                relationships=[],
                raw_response="",
                parse_error="failed to parse",
            )
        return GraphitiExtractionResult(
            novel_id=kwargs["novel_id"],
            chapter_id=kwargs["chapter_id"],
            chapter_number=kwargs["chapter_number"],
            chapter_title=kwargs["chapter_title"],
            group_id=kwargs["group_id"],
            episode_name=kwargs["episode_name"],
            text_length=kwargs["text_length"],
            entities=CANNED_ENTITIES,
            relationships=CANNED_RELATIONS,
            raw_response="ok",
        )

    def model_name(self) -> str:
        return "partial-faulty"


def test_partial_failure_ingests_ok_chapters_and_flags_failed():
    resources = {
        "graphiti_chapter_source": InMemoryGraphitiChapterSource(chapters=MULTI_ROWS),
        "graphiti_chapter_summarizer": InMemoryGraphitiChapterSummarizer(),
        "graphiti_chapter_summary_store": InMemoryGraphitiChapterSummaryStore(),
        "graphiti_extractor": PartialFaultyExtractor(),
        "graphiti_episode_writer": InMemoryGraphitiEpisodeWriter(),
    }
    results = [
        _materialize_partitioned(
            [
                graphiti_source_chapters,
                chapter_summary_payload,
                graphiti_episode_requests,
                chapter_graph_payload,
                graphiti_ingest_result,
                graphiti_ingest_status,
            ],
            resources=resources,
            partition_key=f"v1:7:{chapter_number}",
        )
        for chapter_number in (1, 2, 3)
    ]
    assert all(result.success for result in results)
    ingests = [result.output_for_node("graphiti_ingest_result") for result in results]
    assert sum(item["ingested_count"] for item in ingests) == 2
    assert sum(item["skipped_count"] for item in ingests) == 1
    statuses = [result.output_for_node("graphiti_ingest_status") for result in results]
    assert [item["status"] for item in statuses].count("failed") == 1

    # Only ok chapters should reach the writer
    assert len(InMemoryGraphitiEpisodeWriter.writes) == 2


def test_chapter_summary_payload_persists_to_sqlalchemy():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    novel = Novel(title="T", author="A", file_path="/tmp/t.txt")
    db.add(novel)
    db.commit()
    db.refresh(novel)
    chapter = Chapter(novel_id=novel.id, chapter_number=1, title="One", content="第一章内容")
    db.add(chapter)
    db.commit()

    from dagster_pipeline.graphiti_summary_resources import (
        SessionFactoryGraphitiChapterSummaryStore,
    )

    store = SessionFactoryGraphitiChapterSummaryStore()
    store._session_factory = make_session_factory(engine)
    from dagster import ResourceDefinition

    result = _materialize_partitioned(
        [graphiti_source_chapters, chapter_summary_payload],
        resources={
            "graphiti_chapter_source": InMemoryGraphitiChapterSource(chapters=[
                {
                    "novel_id": novel.id,
                    "chapter_id": chapter.id,
                    "chapter_number": 1,
                    "title": "One",
                    "content": "第一章内容",
                }
            ]),
            "graphiti_chapter_summarizer": InMemoryGraphitiChapterSummarizer(),
            "graphiti_chapter_summary_store": ResourceDefinition.hardcoded_resource(store),
        },
        partition_key=f"v1:{novel.id}:1",
    )
    assert result.success
    db.refresh(chapter)
    assert chapter.summary is not None
    assert "章节回顾卡" in chapter.summary
    db.close()
    Base.metadata.drop_all(bind=engine)


# --- Resource injection ----------------------------------------------------


def test_fake_graphiti_source_skips_blank_content():
    rows = [
        {"novel_id": 1, "chapter_number": 1, "title": "A", "content": "   "},
        {"novel_id": 1, "chapter_number": 2, "title": "B", "content": "林动觉醒祖符。"},
    ]
    result = _materialize_partitioned(
        [graphiti_source_chapters],
        resources=_resources(rows),
        partition_key="v1:1:2",
    )
    chapters = result.output_for_node("graphiti_source_chapters")
    assert len(chapters) == 1
    assert chapters[0].chapter_number == 2


def test_partitioned_source_data_version_matches_canonical_trigger_version():
    row = SAMPLE_ROWS[0]
    result = _materialize_partitioned(
        [graphiti_source_chapters],
        resources=_resources(SAMPLE_ROWS),
        partition_key="v1:7:12",
    )
    materialization = result.asset_materializations_for_node("graphiti_source_chapters")[0]
    expected = canonical_source_trigger_version(
        novel_id=row["novel_id"],
        chapter_id=row["chapter_id"],
        chapter_number=row["chapter_number"],
        title=row["title"],
        content=row["content"],
    )
    assert materialization.tags["dagster/data_version"] == expected


def test_session_factory_graphiti_source_reads_target_chapter_from_sqlalchemy():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    novel = Novel(title="T", author="A", file_path="/tmp/t.txt")
    db.add(novel)
    db.commit()
    db.refresh(novel)
    db.add_all(
        [
            Chapter(novel_id=novel.id, chapter_number=1, title="One", content="第一章内容"),
            Chapter(novel_id=novel.id, chapter_number=2, title="Two", content="第二章内容"),
        ]
    )
    db.commit()
    novel_id = novel.id
    db.close()

    source = SessionFactoryGraphitiChapterSource(
        novel_id=novel_id,
        chapter_number=2,
    )
    source._session_factory = make_session_factory(engine)
    chapters = source.load()
    assert len(chapters) == 1
    assert chapters[0].chapter_number == 2
    assert chapters[0].title == "Two"

    Base.metadata.drop_all(bind=engine)


# --- Writer records structured payloads ------------------------------------


def test_fake_writer_records_structured_episode_payloads():
    result = _materialize_partitioned(
        [
            graphiti_source_chapters,
            graphiti_episode_requests,
            chapter_graph_payload,
            graphiti_ingest_result,
        ],
        resources=_resources(SAMPLE_ROWS),
        partition_key="v1:7:12",
    )
    assert result.success
    assert len(InMemoryGraphitiEpisodeWriter.writes) == 1
    write = InMemoryGraphitiEpisodeWriter.writes[0]
    assert write["group"] == "test_novel_7"
    assert write["name"] == "12"
    assert write["kind"] == "graph_payload"
    assert write["payload"]["entity"] == CANNED_ENTITIES
    assert write["payload"]["relation"] == CANNED_RELATIONS


# --- Jobs & definitions ----------------------------------------------------


def _job_asset_keys(job_name: str) -> set[str]:
    repo = _graphiti_defs().get_repository_def()
    job = next(j for j in repo.get_all_jobs() if j.name == job_name)
    return {k.to_user_string() for k in job.asset_layer.selected_asset_keys}


def test_graphiti_ingest_job_selects_full_lineage():
    assert _job_asset_keys("graphiti_ingest_job") == {
        "graphiti_source_chapters",
        "chapter_summary_payload",
        "graphiti_episode_requests",
        "chapter_graph_payload",
        "graphiti_ingest_result",
        "graphiti_ingest_status",
    }


def test_graphiti_prepare_job_excludes_ingest_and_status():
    assert _job_asset_keys("graphiti_prepare_job") == {
        "graphiti_source_chapters",
        "chapter_summary_payload",
        "graphiti_episode_requests",
        "chapter_graph_payload",
    }


def test_graphiti_delete_job_selects_delete_asset_only():
    assert _job_asset_keys("graphiti_delete_job") == {"graphiti_delete_result"}


def test_build_graphiti_definitions_registers_all_assets_and_jobs():
    graphiti_defs = _graphiti_defs()
    graph_keys = {ak.to_user_string() for ak in graphiti_defs.resolve_asset_graph().get_all_asset_keys()}
    assert {
        "graphiti_source_chapters",
        "chapter_summary_payload",
        "graphiti_episode_requests",
        "chapter_graph_payload",
        "graphiti_ingest_result",
        "graphiti_ingest_status",
        "graphiti_delete_result",
    }.issubset(graph_keys)

    assert set(graphiti_defs.resources.keys()) == {
        "graphiti_chapter_source",
        "graphiti_chapter_summarizer",
        "graphiti_chapter_summary_store",
        "graphiti_extractor",
        "graphiti_episode_writer",
        "graphiti_change_event_source",
        "io_manager",
    }

    repo = graphiti_defs.get_repository_def()
    job_names = {j.name for j in repo.get_all_jobs()}
    assert {
        "graphiti_ingest_job",
        "graphiti_prepare_job",
        "graphiti_delete_job",
    }.issubset(job_names)


# --- Failure handling ------------------------------------------------------


def test_graphiti_asset_failure_fails_run(monkeypatch):
    import dagster_pipeline.graphiti_assets as assets_mod

    def _boom(*args, **kwargs):
        raise RuntimeError("graphiti exploded")

    monkeypatch.setattr(assets_mod, "_graph_group_id", _boom)
    result = materialize(
        [graphiti_source_chapters, graphiti_episode_requests],
        resources=_resources(SAMPLE_ROWS),
        raise_on_error=False,
    )
    assert not result.success


# --- char-0 / ingestion failure isolation ---------------------------------


class CharZeroWriter(InMemoryGraphitiEpisodeWriter):
    """Writer that simulates Graphiti's internal LLM returning empty content.

    Reproduces the prod failure: deepseek thinking exhausts max_tokens, content
    is "", json.loads("") -> JSONDecodeError char 0, retries exhausted -> raise.
    """

    def ingest_episode(self, *, name, group, content, source_description=None):
        import json

        raise json.JSONDecodeError("Expecting value: line 1 column 1 (char 0)", "", 0)

    def ingest_graph_payload(self, *, name, group, payload, source_description=None):
        import json

        raise json.JSONDecodeError("Expecting value: line 1 column 1 (char 0)", "", 0)


def test_ingest_char0_failure_fails_step():
    """Pin current behavior: a char-0 JSONDecodeError from Graphiti ingestion
    surfaces as a STEP_FAILURE (not swallowed). Documents the gap that
    `graphiti_ingest_result` has no per-chapter try/except around ingest."""
    result = materialize(
        [
            graphiti_source_chapters,
            graphiti_episode_requests,
            chapter_graph_payload,
            graphiti_ingest_result,
        ],
        resources={
            "graphiti_chapter_source": InMemoryGraphitiChapterSource(chapters=SAMPLE_ROWS),
            "graphiti_extractor": InMemoryGraphitiExtractor(
                canned_entities=CANNED_ENTITIES,
                canned_relationships=CANNED_RELATIONS,
                canned_raw=CANNED_RAW,
            ),
            "graphiti_episode_writer": CharZeroWriter(),
        },
        raise_on_error=False,
    )
    assert not result.success


class PartialCharZeroWriter(InMemoryGraphitiEpisodeWriter):
    """Fails ingestion for one chapter only; records calls to verify isolation."""

    fail_on_name: str = ""

    def ingest_episode(self, *, name, group, content, source_description=None):
        import json

        type(self).writes.append({
            "name": name, "group": group, "content": content,
            "source_description": source_description or self.source_description,
        })
        if name == self.fail_on_name:
            raise json.JSONDecodeError("Expecting value: line 1 column 1 (char 0)", "", 0)
        return f"ingested:{group}:{name}"

    def ingest_graph_payload(self, *, name, group, payload, source_description=None):
        import json

        type(self).writes.append({
            "name": name,
            "group": group,
            "payload": payload,
            "source_description": source_description or self.source_description,
            "kind": "graph_payload",
        })
        if name == self.fail_on_name:
            raise json.JSONDecodeError("Expecting value: line 1 column 1 (char 0)", "", 0)
        return f"ingested-graph:{group}:{name}"


def test_ingest_partial_char0_blocks_sibling_chapters():
    """Pin current behavior: one chapter's ingestion failure fails the whole
    step (siblings are NOT isolated). This is the gap vs chapter_graph_payload,
    which isolates per-chapter parse failures."""
    writer = PartialCharZeroWriter(fail_on_name="2")
    result = materialize(
        [
            graphiti_source_chapters,
            graphiti_episode_requests,
            chapter_graph_payload,
            graphiti_ingest_result,
        ],
        resources={
            "graphiti_chapter_source": InMemoryGraphitiChapterSource(chapters=MULTI_ROWS),
            "graphiti_extractor": InMemoryGraphitiExtractor(
                canned_entities=CANNED_ENTITIES,
                canned_relationships=CANNED_RELATIONS,
                canned_raw=CANNED_RAW,
            ),
            "graphiti_episode_writer": writer,
        },
        raise_on_error=False,
    )
    assert not result.success  # one chapter's char-0 kills the step


# --- thinking-disable param injection -------------------------------------


def test_live_extractor_injects_disable_thinking_extra_body(monkeypatch):
    """Verify LiveGraphitiExtractor passes thinking:{type:disabled} via extra_body
    when graphiti_llm_disable_thinking is enabled."""
    import asyncio

    from dagster_pipeline.graphiti_resources import LiveGraphitiExtractor

    captured: dict = {}

    class FakeMessage:
        content = '```json\n{"entity": [], "relation": []}\n```'

    class FakeChoice:
        message = FakeMessage()
        finish_reason = "stop"

    class FakeResponse:
        choices = [FakeChoice()]

    class FakeChatCompletions:
        async def create(self, **kwargs):
            captured["extra_body"] = kwargs.get("extra_body")
            return FakeResponse()

    class FakeClient:
        chat = type("Chat", (), {"completions": FakeChatCompletions()})()

    loop = asyncio.new_event_loop()
    extractor = LiveGraphitiExtractor()
    monkeypatch.setattr(extractor, "_client", FakeClient())
    monkeypatch.setattr(extractor, "_loop", loop)

    result = extractor.extract(
        novel_id=1, chapter_id=1, chapter_number=1, chapter_title="t",
        group_id="g", episode_name="1", content="正文", text_length=2,
    )
    loop.close()
    assert result.parse_error is None
    assert captured["extra_body"] == {"thinking": {"type": "disabled"}}


def test_live_extractor_omits_extra_body_when_disabled(monkeypatch):
    """When graphiti_llm_disable_thinking is off, no extra_body is sent."""
    import asyncio

    import dagster_pipeline.graphiti_resources as gr
    from dagster_pipeline.graphiti_resources import LiveGraphitiExtractor

    captured: dict = {}

    class FakeMessage:
        content = '```json\n{"entity": [], "relation": []}\n```'

    class FakeChoice:
        message = FakeMessage()
        finish_reason = "stop"

    class FakeResponse:
        choices = [FakeChoice()]

    class FakeChatCompletions:
        async def create(self, **kwargs):
            captured["extra_body"] = kwargs.get("extra_body")
            return FakeResponse()

    class FakeClient:
        chat = type("Chat", (), {"completions": FakeChatCompletions()})()

    monkeypatch.setattr(gr, "_disable_thinking_extra_body", lambda: {})
    loop = asyncio.new_event_loop()
    extractor = LiveGraphitiExtractor()
    monkeypatch.setattr(extractor, "_client", FakeClient())
    monkeypatch.setattr(extractor, "_loop", loop)
    extractor.extract(
        novel_id=1, chapter_id=1, chapter_number=1, chapter_title="t",
        group_id="g", episode_name="1", content="正文", text_length=2,
    )
    loop.close()
    assert captured["extra_body"] is None


def test_parse_response_empty_returns_parse_error():
    """Empty LLM content (char-0 root cause) yields parse_error, not an exception."""
    from dagster_pipeline.graphiti_resources import LiveGraphitiExtractor

    entities, relations, err = LiveGraphitiExtractor._parse_response("")
    assert entities == []
    assert relations == []
    assert err is not None
    assert "JSON parse error" in err


# --- Live extraction validation --------------------------------------------


@pytest.mark.network
def test_live_graphiti_extractor_extracts_real_entities(tmp_path):

    settings = reload_settings()
    required = {
        "graphiti_api_key": settings.graphiti_api_key,
        "graphiti_api_base_url": settings.graphiti_api_base_url,
    }
    missing = [key for key, value in required.items() if not value]
    if missing:
        pytest.skip(f"missing live Graphiti config: {', '.join(missing)}")

    resources = {
        "graphiti_chapter_source": InMemoryGraphitiChapterSource(
            chapters=[
                {
                    "novel_id": 99,
                    "chapter_id": 501,
                    "chapter_number": 3,
                    "title": "祖符初鸣",
                    "content": "林动在青阳镇觉醒祖符，并与雷冲发生正面冲突。",
                }
            ]
        ),
        "graphiti_chapter_summarizer": InMemoryGraphitiChapterSummarizer(),
        "graphiti_chapter_summary_store": InMemoryGraphitiChapterSummaryStore(),
        "graphiti_extractor": LiveGraphitiExtractor(),
        "graphiti_episode_writer": InMemoryGraphitiEpisodeWriter(),
    }
    result = materialize(
        [
            graphiti_source_chapters,
            chapter_summary_payload,
            graphiti_episode_requests,
            chapter_graph_payload,
            graphiti_ingest_result,
            graphiti_ingest_status,
        ],
        resources=resources,
    )
    assert result.success

    payloads = result.output_for_node("chapter_graph_payload")
    assert len(payloads) == 1
    assert payloads[0].parse_error is None
    assert len(payloads[0].entities) > 0
    assert len(payloads[0].relationships) > 0
    assert "林动" in str(payloads[0].entities)

    status = result.output_for_node("graphiti_ingest_status")
    assert status["extraction_ok"] == 1
    assert status["extraction_failed"] == 0


# --- Live validation -------------------------------------------------------


@pytest.mark.network
def test_live_graphiti_writer_ingests_extracted_payload():
    settings = reload_settings()
    writer_required = {
        "graphiti_neo4j_url": settings.graphiti_neo4j_url,
        "graphiti_neo4j_user": settings.graphiti_neo4j_user,
        "graphiti_neo4j_password": settings.graphiti_neo4j_password,
        "graphiti_api_key": settings.graphiti_api_key,
        "graphiti_api_base_url": settings.graphiti_api_base_url,
    }
    missing = [key for key, value in writer_required.items() if not value]
    if missing:
        pytest.skip(f"missing live Graphiti config from settings/.env: {', '.join(missing)}")

    resources = {
        "graphiti_chapter_source": InMemoryGraphitiChapterSource(
            chapters=[
                {
                    "novel_id": 99,
                    "chapter_id": 501,
                    "chapter_number": 3,
                    "title": "祖符初鸣",
                    "content": "林动在青阳镇觉醒祖符，并与雷冲发生正面冲突。",
                }
            ]
        ),
        "graphiti_chapter_summarizer": InMemoryGraphitiChapterSummarizer(),
        "graphiti_chapter_summary_store": InMemoryGraphitiChapterSummaryStore(),
        "graphiti_extractor": InMemoryGraphitiExtractor(
            canned_entities=CANNED_ENTITIES,
            canned_relationships=CANNED_RELATIONS,
            canned_raw=CANNED_RAW,
        ),
        "graphiti_episode_writer": LiveGraphitiEpisodeWriter(),
    }
    result = materialize(
        [
            graphiti_source_chapters,
            chapter_summary_payload,
            graphiti_episode_requests,
            chapter_graph_payload,
            graphiti_ingest_result,
            graphiti_ingest_status,
        ],
        resources=resources,
    )
    assert result.success
    ingest = result.output_for_node("graphiti_ingest_result")
    assert ingest["ingested_count"] == 1
    assert ingest["model_name"] == settings.graphiti_llm_model == "deepseek-v4-flash"


# === writer_context_asset — InMemory single-asset tests ======================


def test_writer_context_asset_materializes_successfully(monkeypatch):
    monkeypatch.setattr(
        GraphitiServiceResource, "setup_for_execution", lambda self, context: None,
    )
    monkeypatch.setattr(
        GraphitiServiceResource, "assemble",
        lambda self, *, novel_id, chapter_text, novel_code: {
            "entities": [{"name": "test_entity"}],
            "relationships": [{"type": "OWNS"}],
            "systems": [],
            "narrative_summary": "a summary",
            "debug": {"source": "graphiti-4step", "novel_id": novel_id},
        },
    )

    result = materialize(
        [writer_context_asset],
        resources={
            "graphiti_service": GraphitiServiceResource(),
            "writer_context_input": WriterContextInputResource(
                novel_id=1, chapter_text="test content",
            ),
        },
    )
    assert result.success
    output = result.output_for_node("writer_context_asset")
    assert len(output["entities"]) > 0
    assert len(output["relationships"]) > 0
    assert output["debug"]["source"] == "graphiti-4step"


def test_writer_context_asset_setup_runs_under_materialize(monkeypatch):
    """Regression: passing the ConfigurableResource instance directly (not wrapped
    in ResourceDefinition.hardcoded_resource) so Dagster invokes setup_for_execution.
    Before the fix, setup was skipped and assemble() raised
    "GraphitiServiceResource not initialized"."""
    from app.core.graphiti import GraphitiService

    initialized: list[bool] = []

    async def _fake_initialize(self):
        initialized.append(True)
        return self

    async def _fake_close(self):
        return None

    async def _fake_assemble(self, *, novel_id, chapter_guides, novel_code):
        return {
            "entities": [{"name": "x"}],
            "relationships": [],
            "narrative_summary": "",
            "debug": {"source": "graphiti-4step", "novel_id": novel_id},
        }

    monkeypatch.setattr(GraphitiService, "initialize", _fake_initialize)
    monkeypatch.setattr(GraphitiService, "close", _fake_close)
    monkeypatch.setattr(
        GraphitiService, "assemble_writer_context_async", _fake_assemble,
    )

    result = materialize(
        [writer_context_asset],
        resources={
            "graphiti_service": GraphitiServiceResource(),
            "writer_context_input": WriterContextInputResource(
                novel_id=1, chapter_text="t",
            ),
        },
    )
    assert result.success
    assert initialized, "setup_for_execution must run and call GraphitiService.initialize()"
    output = result.output_for_node("writer_context_asset")
    assert output["entities"] == [{"name": "x"}]


def test_writer_context_asset_failure_falls_back_to_empty_graph(monkeypatch):
    from app.core.graphiti import GraphitiServiceError

    monkeypatch.setattr(
        GraphitiServiceResource, "setup_for_execution", lambda self, context: None,
    )
    monkeypatch.setattr(
        GraphitiServiceResource, "assemble",
        lambda self, **kw: (_ for _ in ()).throw(GraphitiServiceError("boom")),
    )

    result = materialize(
        [writer_context_asset],
        resources={
            "graphiti_service": GraphitiServiceResource(),
            "writer_context_input": WriterContextInputResource(
                novel_id=1, chapter_text="test content",
            ),
        },
    )
    assert result.success
    output = result.output_for_node("writer_context_asset")
    assert output["entities"] == []
    assert output["relationships"] == []
    assert output["debug"]["source"] == "graphiti-error"
    assert output["debug"]["novel_id"] == 1


# === writer_context_asset — way 1: pure-logic unit tests =====================


def test_writer_context_asset_novel_code_uses_novel_prefix(monkeypatch):
    """assemble must receive novel_code="novel_<id>" — the production group contract (§2.6)."""
    captured: dict[str, Any] = {}

    monkeypatch.setattr(
        GraphitiServiceResource, "setup_for_execution", lambda self, context: None,
    )
    monkeypatch.setattr(
        GraphitiServiceResource, "assemble",
        lambda self, *, novel_id, chapter_text, novel_code: (
            captured.update(novel_code=novel_code),
            {"entities": [], "relationships": [], "narrative_summary": "",
             "debug": {"source": "graphiti-4step", "novel_id": novel_id}},
        )[1],
    )

    result = materialize(
        [writer_context_asset],
        resources={
            "graphiti_service": GraphitiServiceResource(),
            "writer_context_input": WriterContextInputResource(
                novel_id=42, chapter_text="any text",
            ),
        },
    )
    assert result.success
    assert captured["novel_code"] == "novel_42"


def test_writer_context_asset_contract_fields_passthrough(monkeypatch):
    """Full contract dict (narrative_summary + debug history/queries/search counts)
    is passed through verbatim — covers service.py assemble_writer_context_async shape."""
    monkeypatch.setattr(
        GraphitiServiceResource, "setup_for_execution", lambda self, context: None,
    )
    full_payload = {
        "entities": [{"name": "林动"}],
        "relationships": [{"type": "OWNS"}],
        "narrative_summary": "林动觉醒祖符的概要",
        "debug": {
            "source": "graphiti-4step",
            "novel_id": 7,
            "history_count": 3,
            "batch_queries": 2,
            "search_results": 5,
        },
    }
    monkeypatch.setattr(
        GraphitiServiceResource, "assemble", lambda self, **kw: full_payload,
    )

    result = materialize(
        [writer_context_asset],
        resources={
            "graphiti_service": GraphitiServiceResource(),
            "writer_context_input": WriterContextInputResource(
                novel_id=7, chapter_text="test content",
            ),
        },
    )
    assert result.success
    output = result.output_for_node("writer_context_asset")
    assert output["narrative_summary"] == "林动觉醒祖符的概要"
    assert output["debug"]["history_count"] == 3
    assert output["debug"]["batch_queries"] == 2
    assert output["debug"]["search_results"] == 5


# === writer_context_asset — way 3: live Graphiti 4-step real call ===========


@pytest.mark.network
def test_writer_context_asset_live_assemble_returns_real_context():
    """Real GraphitiServiceResource.assemble → 4-step pipeline against live provider.
    Verifies response structure & stable debug contract (not fragile copy)."""
    settings = reload_settings()
    required = {
        "graphiti_api_key": settings.graphiti_api_key,
        "graphiti_api_base_url": settings.graphiti_api_base_url,
    }
    missing = [key for key, value in required.items() if not value]
    if missing:
        pytest.skip(f"missing live Graphiti config: {', '.join(missing)}")

    result = materialize(
        [writer_context_asset],
        resources={
            "graphiti_service": GraphitiServiceResource(),
            "writer_context_input": WriterContextInputResource(
                novel_id=99, chapter_text="林动在青阳镇觉醒祖符，并与雷冲发生正面冲突。",
            ),
        },
    )
    assert result.success
    output = result.output_for_node("writer_context_asset")
    assert output["debug"]["source"] == "graphiti-4step"
    for field in ("history_count", "batch_queries", "search_results"):
        assert isinstance(output["debug"][field], int)
        assert output["debug"][field] >= 0


# === writer_context_asset — way 4: real lifecycle + DB-backed history =======
# Covers methodology §3.2 high-risk boundary (a)/(c): GraphitiServiceResource
# lifecycle (setup→assemble→teardown) and history_session_factory injection.
# Drives the resource's real lifecycle hooks directly (same pattern as the
# LiveGraphitiExtractor live tests at L625), since Dagster's resource assembly
# path loses either the setup hook (via hardcoded_resource) or the PrivateAttr
# (via plain ConfigurableResource registration) — a known production constraint.


@pytest.mark.network
def test_writer_context_asset_resource_lifecycle_reads_db_history(tmp_path):
    """Verifies GraphitiServiceResource setup/teardown + history_session_factory
    injection works, and DB-backed chapter summaries are actually read by step 1."""
    settings = reload_settings()
    required = {
        "graphiti_api_key": settings.graphiti_api_key,
        "graphiti_api_base_url": settings.graphiti_api_base_url,
    }
    missing = [key for key, value in required.items() if not value]
    if missing:
        pytest.skip(f"missing live Graphiti config: {', '.join(missing)}")

    # Seeded history DB — unique template-copy style (§2.5): isolated sqlite file.
    db_path = tmp_path / "writer_ctx_history.db"
    engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = TestingSessionLocal()
    novel = Novel(title="测试小说", author="tester", file_path=str(db_path), total_chapters=3)
    session.add(novel)
    session.commit()
    session.refresh(novel)
    novel_id = novel.id  # capture before close (detached instance cannot lazy-load)
    for n in range(1, 4):
        session.add(Chapter(
            novel_id=novel_id, chapter_number=n,
            title=f"第{n}章", content=f"第{n}章正文内容，涉及林动的情节。",
            summary=f"第{n}章概要：林动的关键情节。",  # step1 filter requires non-empty summary
        ))
    session.commit()
    session.close()

    graphiti_service = GraphitiServiceResource()
    graphiti_service._history_session_factory = make_session_factory(engine)

    class _Ctx:  # minimal stand-in for dagster InitResourceContext
        log = None

    graphiti_service.setup_for_execution(_Ctx())  # creates event loop, inits svc, wires factory
    try:
        output = graphiti_service.assemble(
            novel_id=novel_id,
            chapter_text="林动觉醒祖符后的后续情节走向。",
            novel_code=f"novel_{novel_id}",
        )
    finally:
        graphiti_service.teardown_after_execution(_Ctx())  # closes loop, must not raise

    assert output["debug"]["source"] == "graphiti-4step"
    # history_session_factory injected & read: count reflects the 3 seeded chapters.
    assert output["debug"]["history_count"] == 3
