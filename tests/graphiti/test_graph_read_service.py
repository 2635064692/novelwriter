"""Graph read service unit tests (mock Neo4j driver).

Covers list_graph_nodes / list_graph_edges / get_graph_seed:
center+neighbors, isolated center, LIMIT 50, labels/summary mapping, seed, empty graph.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.graphiti.service import GraphitiService, GraphitiServiceError


def _service_with_driver_rows(rows: list[dict]) -> tuple[GraphitiService, MagicMock]:
    svc = GraphitiService()
    svc._graphiti = MagicMock()
    session = MagicMock()
    result = MagicMock()
    result.data = AsyncMock(return_value=rows)
    session.run = AsyncMock(return_value=result)
    svc.graphiti.driver.session.return_value.__aenter__ = AsyncMock(return_value=session)
    svc.graphiti.driver.session.return_value.__aexit__ = AsyncMock(return_value=None)
    return svc, session


@pytest.mark.asyncio
async def test_list_graph_catalog_returns_entities():
    rows = [
        {
            "uuid": "a",
            "name": "A",
            "labels": ["Entity", "Character"],
            "entity_type": "Character",
            "summary": "s",
            "episode_sort_key": 10,
        },
        {
            "uuid": "b",
            "name": "B",
            "labels": ["Entity"],
            "entity_type": "Other",
            "summary": "",
            "episode_sort_key": -1,
        },
    ]
    svc, session = _service_with_driver_rows(rows)
    out = await svc.list_graph_catalog("novel_1", page_size=50)
    assert len(out.items) == 2
    assert out.items[0]["uuid"] == "a"
    assert out.has_more is False
    kwargs = session.run.await_args.kwargs
    assert kwargs["group_id"] == "novel_1"
    assert kwargs["fetch_limit"] == 51
    query = session.run.await_args.args[0]
    assert "MATCH (n:Entity {group_id: $group_id})" in query
    assert "MENTIONS" in query
    assert "center_uuid" not in query


@pytest.mark.asyncio
async def test_list_graph_catalog_empty():
    svc, _ = _service_with_driver_rows([])
    page = await svc.list_graph_catalog("novel_empty")
    assert page.items == []
    assert page.has_more is False
    assert page.next_cursor is None


@pytest.mark.asyncio
async def test_list_graph_nodes_center_and_neighbors():
    rows = [
        {"uuid": "c1", "name": "Center", "labels": ["Entity", "Character"], "summary": "s0"},
        {"uuid": "n1", "name": "Peer", "labels": ["Entity", "Faction"], "summary": "s1"},
    ]
    svc, session = _service_with_driver_rows(rows)
    out = await svc.list_graph_nodes("novel_1", "c1", limit=50)
    assert len(out) == 2
    assert out[0]["uuid"] == "c1"
    assert out[0]["labels"] == ["Entity", "Character"]
    assert out[1]["name"] == "Peer"
    kwargs = session.run.await_args.kwargs
    assert kwargs["group_id"] == "novel_1"
    assert kwargs["center_uuid"] == "c1"
    assert kwargs["limit"] == 50
    query = session.run.await_args.args[0]
    assert "OPTIONAL MATCH" in query
    assert "LIMIT $limit" in query


@pytest.mark.asyncio
async def test_list_graph_nodes_isolated_center():
    rows = [{"uuid": "solo", "name": "Only", "labels": ["Entity"], "summary": ""}]
    svc, _ = _service_with_driver_rows(rows)
    out = await svc.list_graph_nodes("novel_2", "solo")
    assert out == [
        {"uuid": "solo", "name": "Only", "labels": ["Entity"], "summary": ""}
    ]


@pytest.mark.asyncio
async def test_list_graph_nodes_limit_50_param():
    rows = [
        {
            "uuid": f"u{i}",
            "name": f"n{i}",
            "labels": ["Entity", "Character"],
            "summary": "",
        }
        for i in range(50)
    ]
    svc, session = _service_with_driver_rows(rows)
    out = await svc.list_graph_nodes("novel_1", "c", limit=50)
    assert len(out) == 50
    assert session.run.await_args.kwargs["limit"] == 50


@pytest.mark.asyncio
async def test_list_graph_nodes_skips_empty_uuid():
    rows = [
        {"uuid": "", "name": "bad", "labels": [], "summary": ""},
        {"uuid": "ok", "name": "Good", "labels": ["Entity", "Item"], "summary": "x"},
    ]
    svc, _ = _service_with_driver_rows(rows)
    out = await svc.list_graph_nodes("novel_1", "ok")
    assert len(out) == 1
    assert out[0]["uuid"] == "ok"
    assert "Item" in out[0]["labels"]


@pytest.mark.asyncio
async def test_list_graph_edges_direction_fields():
    rows = [
        {
            "uuid": "e1",
            "name": "knows",
            "fact": "A knows B",
            "source_uuid": "a",
            "target_uuid": "b",
        }
    ]
    svc, session = _service_with_driver_rows(rows)
    out = await svc.list_graph_edges("novel_9", "a", limit=50)
    assert out == [
        {
            "uuid": "e1",
            "name": "knows",
            "fact": "A knows B",
            "source_uuid": "a",
            "target_uuid": "b",
        }
    ]
    query = session.run.await_args.args[0]
    assert "RELATES_TO" in query
    assert "startNode(r)" in query
    assert session.run.await_args.kwargs["limit"] == 50


@pytest.mark.asyncio
async def test_list_graph_edges_empty():
    svc, _ = _service_with_driver_rows([])
    out = await svc.list_graph_edges("novel_1", "missing")
    assert out == []


@pytest.mark.asyncio
async def test_get_graph_seed_returns_latest():
    rows = [
        {
            "uuid": "seed-1",
            "name": "Latest",
            "labels": ["Entity", "Character"],
            "summary": "recent",
        }
    ]
    svc, session = _service_with_driver_rows(rows)
    out = await svc.get_graph_seed("novel_3")
    assert out is not None
    assert out["uuid"] == "seed-1"
    assert out["name"] == "Latest"
    query = session.run.await_args.args[0]
    assert "ORDER BY n.created_at DESC" in query
    assert session.run.await_args.kwargs["group_id"] == "novel_3"


@pytest.mark.asyncio
async def test_get_graph_seed_empty_returns_none():
    svc, _ = _service_with_driver_rows([])
    assert await svc.get_graph_seed("novel_empty") is None


@pytest.mark.asyncio
async def test_get_graph_seed_blank_uuid_returns_none():
    svc, _ = _service_with_driver_rows(
        [{"uuid": "", "name": "x", "labels": [], "summary": ""}]
    )
    assert await svc.get_graph_seed("novel_1") is None


@pytest.mark.asyncio
async def test_list_graph_nodes_raises_service_error():
    svc = GraphitiService()
    svc._graphiti = MagicMock()
    session = MagicMock()
    session.run = AsyncMock(side_effect=RuntimeError("neo boom"))
    svc.graphiti.driver.session.return_value.__aenter__ = AsyncMock(return_value=session)
    svc.graphiti.driver.session.return_value.__aexit__ = AsyncMock(return_value=None)
    with pytest.raises(GraphitiServiceError, match="list_graph_nodes failed"):
        await svc.list_graph_nodes("novel_1", "c")
