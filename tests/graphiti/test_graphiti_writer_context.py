"""GraphitiService 4-step writer-context pipeline 单测：mock LLM + Neo4j。

覆盖：
- _parse_json_response（JSON 解析）
- _search_nodes_to_dicts / _search_edges_to_dicts（SearchResults 转换）
- _collect_entities / _collect_relationships（去重聚合）
- _batch_search（遍历 queries 调 search，跳过 LLM 精炼）
- assemble_writer_context_async（4-step 全流程 mock）
"""

from __future__ import annotations

import json
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


# ── _parse_json_response ─────────────────────────────────────


class TestParseJsonResponse:
    def test_parses_plain_json_array(self):
        from app.core.graphiti.service import _parse_json_response

        result = _parse_json_response('[{"a": 1}, {"b": 2}]')
        assert result == [{"a": 1}, {"b": 2}]

    def test_parses_json_with_fences(self):
        from app.core.graphiti.service import _parse_json_response

        raw = '```json\n[{"key": "val"}]\n```'
        result = _parse_json_response(raw)
        assert result == [{"key": "val"}]

    def test_parses_json_object_with_list_value(self):
        from app.core.graphiti.service import _parse_json_response

        raw = '{"tasks": [{"id": 1}]}'
        result = _parse_json_response(raw)
        assert result == [{"id": 1}]

    def test_returns_empty_on_invalid(self):
        from app.core.graphiti.service import _parse_json_response

        assert _parse_json_response("not json") == []


# ── _search_nodes_to_dicts / _search_edges_to_dicts ──────────


def test_search_nodes_to_dicts():
    from app.core.graphiti.service import _search_nodes_to_dicts

    n1 = MagicMock()
    n1.uuid = "u1"
    n1.name = "Alice"
    n1.labels = ["Character"]
    n2 = MagicMock()
    n2.uuid = "u2"
    n2.name = "Frostmourne"
    n2.labels = ["Item"]
    sr = MagicMock()
    sr.nodes = [n1, n2]

    nodes = _search_nodes_to_dicts(sr)
    assert len(nodes) == 2
    assert nodes[0] == {"uuid": "u1", "name": "Alice", "labels": ["Character"]}


def test_search_edges_to_dicts():
    from app.core.graphiti.service import _search_edges_to_dicts

    e = MagicMock()
    e.source_node_uuid = "u1"
    e.target_node_uuid = "u2"
    e.name = "OWNS"
    e.fact = "Alice owns Frostmourne"
    e.valid_at = "2026-01-01"
    sr = MagicMock()
    sr.edges = [e]

    edges = _search_edges_to_dicts(sr)
    assert len(edges) == 1
    assert edges[0] == {
        "source_node_uuid": "u1",
        "target_node_uuid": "u2",
        "name": "OWNS",
        "fact": "Alice owns Frostmourne",
        "valid_at": "2026-01-01",
    }


def test_search_nodes_to_dicts_empty():
    from app.core.graphiti.service import _search_nodes_to_dicts

    sr = MagicMock()
    sr.nodes = None
    assert _search_nodes_to_dicts(sr) == []


# ── _collect_entities / _collect_relationships ───────────────


def test_collect_entities_dedup():
    from app.core.graphiti.service import _collect_entities

    results = [
        {"nodes": [{"uuid": "u1", "name": "A"}, {"uuid": "u2", "name": "B"}]},
        {"nodes": [{"uuid": "u1", "name": "A"}, {"uuid": "u3", "name": "C"}]},
    ]
    entities = _collect_entities(results)
    uuids = [e["uuid"] for e in entities]
    assert uuids == ["u1", "u2", "u3"]


def test_collect_relationships_flattens():
    from app.core.graphiti.service import _collect_relationships

    results = [
        {"relationships": [{"name": "OWNS", "fact": "f1"}]},
        {"relationships": [{"name": "IS_RELATED_TO", "fact": "f2"}]},
    ]
    rels = _collect_relationships(results)
    assert len(rels) == 2
    assert rels[0]["name"] == "OWNS"


# ── _batch_search (Step 3) ───────────────────────────────────


@pytest.mark.asyncio
async def test_batch_search_calls_search_for_each_query():
    from app.core.graphiti.service import GraphitiService

    svc = GraphitiService()
    svc._graphiti = MagicMock()
    svc.search = AsyncMock()  # type: ignore[method-assign]

    fake_sr = MagicMock()
    fake_sr.nodes = []
    fake_sr.edges = []
    svc.search.return_value = fake_sr

    queries = [
        {"query_text": "Q1", "node_labels": ["Character"], "edge_types": ["OWNS"], "top_k": 3},
        {"query_text": "Q2", "node_labels": ["Location"], "edge_types": None},
    ]
    results = await svc._batch_search(queries, "novel_1")
    assert len(results) == 2
    assert svc.search.call_count == 2
    # top_k=3 is floored to 10 so edge endpoint nodes are less often truncated
    assert svc.search.await_args_list[0].kwargs["num_results"] == 10
    assert svc.search.await_args_list[1].kwargs["num_results"] == 10
    assert results[0]["query_text"] == "Q1"
    assert results[1]["nodes"] == []


@pytest.mark.asyncio
async def test_batch_search_skips_empty_query_text():
    from app.core.graphiti.service import GraphitiService

    svc = GraphitiService()
    svc._graphiti = MagicMock()
    svc.search = AsyncMock()  # type: ignore[method-assign]

    queries = [{"query_text": "", "node_labels": ["Character"]}]
    results = await svc._batch_search(queries, "novel_1")
    assert len(results) == 0
    svc.search.assert_not_called()


@pytest.mark.asyncio
async def test_batch_search_catches_search_error():
    from app.core.graphiti.service import GraphitiService, GraphitiServiceError

    svc = GraphitiService()
    svc._graphiti = MagicMock()
    svc.search = AsyncMock()  # type: ignore[method-assign]
    svc.search.side_effect = GraphitiServiceError("boom")

    queries = [{"query_text": "Q", "node_labels": ["Item"]}]
    results = await svc._batch_search(queries, "novel_1")
    assert len(results) == 1
    assert results[0]["nodes"] == []


@pytest.mark.asyncio
async def test_batch_search_hydrates_missing_edge_nodes(monkeypatch):
    from app.core.graphiti.service import GraphitiService

    svc = GraphitiService()
    svc._graphiti = MagicMock()
    svc.search = AsyncMock()  # type: ignore[method-assign]

    n = MagicMock()
    n.uuid = "src"
    n.name = "孙悟空"
    n.labels = ["Character"]
    e = MagicMock(spec=["source_node_uuid", "target_node_uuid", "name", "fact", "valid_at"])
    e.source_node_uuid = "src"
    e.target_node_uuid = "missing-event"
    e.name = "PARTICIPATED_IN"
    e.fact = "孙悟空被驱逐出取经队伍"
    e.valid_at = "2020-01-01"
    sr = MagicMock()
    sr.nodes = [n]
    sr.edges = [e]
    svc.search.return_value = sr

    hydrated = MagicMock()
    hydrated.uuid = "missing-event"
    hydrated.name = "孙悟空被逐"
    hydrated.labels = ["Event"]

    async def _fake_get_by_uuids(_driver, uuids):
        assert uuids == ["missing-event"]
        return [hydrated]

    monkeypatch.setattr(
        "graphiti_core.nodes.EntityNode.get_by_uuids",
        _fake_get_by_uuids,
    )

    results = await svc._batch_search(
        [{"query_text": "孙悟空是否已离队", "top_k": 5}],
        "novel_1",
    )
    assert len(results) == 1
    uuids = {node["uuid"] for node in results[0]["nodes"]}
    assert uuids == {"src", "missing-event"}
    assert results[0]["relationships"][0]["fact"] == "孙悟空被驱逐出取经队伍"


# ── assemble_writer_context_async (4-step full pipeline) ─────


@pytest.mark.asyncio
async def test_assemble_writer_context_async_full_pipeline():
    from app.core.graphiti.service import GraphitiService

    svc = GraphitiService()

    # Mock Step 1: graph history (memory-server get_history_record)
    history_payload = {
        "nodes": {"Character": [{"id": "C1", "name": "Alice", "summary": "hero"}]},
        "relationships": {
            "Character-Character": [
                {
                    "source": "C1",
                    "target": "C2",
                    "chapter": "ch1",
                    "name": "IS_RELATED_TO",
                    "fact": "Alice is friend of Bob",
                }
            ]
        },
    }
    svc.get_history_record = AsyncMock(  # type: ignore[method-assign]
        return_value=json.dumps(history_payload, ensure_ascii=False)
    )

    # Mock Step 2: batch queries
    svc._generate_batch_queries = AsyncMock()  # type: ignore[method-assign]
    svc._generate_batch_queries.return_value = [
        {"query_text": "A是谁？", "node_labels": ["Character"], "edge_types": None, "top_k": 3},
    ]

    # Mock Step 3: search (returns raw SearchResults-like dicts)
    svc._batch_search = AsyncMock()  # type: ignore[method-assign]
    svc._batch_search.return_value = [
        {
            "query_text": "A是谁？",
            "verification_focus": "check",
            "nodes": [
                {"uuid": "n1", "name": "Alice", "labels": ["Character"]},
                {"uuid": "n2", "name": "Bob", "labels": ["Character"]},
            ],
            "relationships": [
                {
                    "source_node_uuid": "n1", "target_node_uuid": "n2",
                    "name": "IS_RELATED_TO",
                    "fact": "Alice is friend of Bob",
                    "valid_at": "2026-01-01",
                },
            ],
        },
    ]

    # Mock Step 4: refine
    svc._refine_results = AsyncMock()  # type: ignore[method-assign]
    svc._refine_results.return_value = "```markdown\n精炼摘要内容\n```"

    result = await svc.assemble_writer_context_async(1, "新章节内容", "novel_1")

    assert len(result["entities"]) == 2
    assert result["entities"][0]["name"] == "Alice"
    assert len(result["relationships"]) == 1
    assert result["relationships"][0]["name"] == "IS_RELATED_TO"
    assert "精炼摘要内容" in result["narrative_summary"]
    assert result["debug"]["source"] == "graphiti-4step"
    assert result["debug"]["history_count"] == 1
    assert result["debug"]["batch_queries"] == 1
    svc.get_history_record.assert_awaited_once_with([], "novel_1", 10, None)


@pytest.mark.asyncio
async def test_assemble_writer_context_empty_history():
    from app.core.graphiti.service import GraphitiService

    svc = GraphitiService()
    svc.get_history_record = AsyncMock(  # type: ignore[method-assign]
        return_value=json.dumps({"nodes": {}, "relationships": {}})
    )
    svc._generate_batch_queries = AsyncMock()  # type: ignore[method-assign]
    svc._generate_batch_queries.return_value = [
        {"query_text": "Q", "node_labels": [], "edge_types": None},
    ]
    svc._batch_search = AsyncMock()  # type: ignore[method-assign]
    svc._batch_search.return_value = [
        {"query_text": "Q", "nodes": [], "edges": []},
    ]
    svc._refine_results = AsyncMock()  # type: ignore[method-assign]
    svc._refine_results.return_value = "无历史数据"

    result = await svc.assemble_writer_context_async(1, "新章节", "novel_1")
    assert result["entities"] == []
    assert result["relationships"] == []
    assert result["debug"]["history_count"] == 0


# ── get_history_record / execute_graph_query (Step 1) ────────


@pytest.mark.asyncio
async def test_get_history_record_limit_zero():
    from app.core.graphiti.service import GraphitiService

    svc = GraphitiService()
    svc.execute_graph_query = AsyncMock()  # type: ignore[method-assign]
    out = await svc.get_history_record([], "novel_1", 0, None)
    assert out == ""
    svc.execute_graph_query.assert_not_called()


@pytest.mark.asyncio
async def test_get_history_record_serializes_graph_query():
    from app.core.graphiti.service import GraphitiService

    svc = GraphitiService()
    payload = {
        "nodes": {"Character": [{"id": "C1", "name": "孙悟空"}]},
        "relationships": {},
    }
    svc.execute_graph_query = AsyncMock(return_value=payload)  # type: ignore[method-assign]
    out = await svc.get_history_record([], "novel_1", 10, None)
    assert json.loads(out) == payload
    svc.execute_graph_query.assert_awaited_once_with(
        novel_code="novel_1",
        limit=10,
        entities=None,
        date_range=None,
    )


@pytest.mark.asyncio
async def test_assemble_writer_context_with_chapter_name_uses_date_range():
    from app.core.graphiti.service import GraphitiService

    svc = GraphitiService()
    date_range = (datetime(1970, 1, 1), datetime(2026, 1, 1))
    svc.get_pre_chapter_time = AsyncMock(return_value=date_range)  # type: ignore[method-assign]
    svc.get_history_record = AsyncMock(  # type: ignore[method-assign]
        return_value=json.dumps({"nodes": {}, "relationships": {}})
    )
    svc._generate_batch_queries = AsyncMock(return_value=[])  # type: ignore[method-assign]
    svc._batch_search = AsyncMock(return_value=[])  # type: ignore[method-assign]
    svc._refine_results = AsyncMock(return_value="")  # type: ignore[method-assign]

    await svc.assemble_writer_context_async(
        1, "guides", "novel_1", chapter_name="第10章"
    )
    svc.get_pre_chapter_time.assert_awaited_once_with("novel_1", "第10章")
    svc.get_history_record.assert_awaited_once_with([], "novel_1", 10, date_range)


# ── _generate_batch_queries / _refine_results (LLM call) ─────


@pytest.mark.asyncio
async def test_generate_batch_queries():
    from app.core.graphiti.service import GraphitiService

    svc = GraphitiService()
    fake_choice = MagicMock()
    fake_choice.message.content = json.dumps([{"query_text": "test Q?", "node_labels": ["Character"]}])
    fake_settings = MagicMock(
        graphiti_api_base_url="http://graphiti.test/v1",
        graphiti_api_key="sk-test",
        graphiti_llm_model="deepseek-v4-flash",
        graphiti_llm_disable_thinking=False,
    )
    mock_create = AsyncMock(return_value=MagicMock(choices=[fake_choice]))

    with patch(
        "app.core.graphiti.service.ai_client.create_chat_completion",
        new=mock_create,
    ), patch(
        "app.core.graphiti.service.get_settings",
        return_value=fake_settings,
    ):
        result = await svc._generate_batch_queries("history", "new chapter", "novel_1")
    assert len(result) == 1
    assert result[0]["query_text"] == "test Q?"
    assert mock_create.await_args.kwargs["thinking"] is False


@pytest.mark.asyncio
async def test_refine_results():
    from app.core.graphiti.service import GraphitiService

    svc = GraphitiService()
    fake_choice = MagicMock()
    fake_choice.message.content = "精炼后的 markdown 文本"

    with patch(
        "app.core.graphiti.service.ai_client.create_chat_completion",
        new=AsyncMock(return_value=MagicMock(choices=[fake_choice])),
    ):
        result = await svc._refine_results("history text", "search text")
    assert "精炼后的 markdown 文本" in result
