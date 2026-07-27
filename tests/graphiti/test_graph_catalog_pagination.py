"""Unit tests for graph catalog keyset pagination + cursor codec."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.graphiti.service import (
    GraphCatalogCursorError,
    GraphCatalogPageResult,
    GraphitiService,
    GraphitiServiceError,
    _catalog_filter_fingerprint,
    _decode_catalog_cursor,
    _encode_catalog_cursor,
)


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


# ---------------------------------------------------------------------------
# Cursor codec
# ---------------------------------------------------------------------------


def test_encode_catalog_cursor_urlsafe():
    token = _encode_catalog_cursor("novel_1", "fp1", 10, "u1")
    assert isinstance(token, str)
    assert "+" not in token
    assert "/" not in token
    assert "=" not in token


def test_catalog_cursor_roundtrip():
    fp = _catalog_filter_fingerprint("alice", "Character")
    token = _encode_catalog_cursor("novel_1", fp, 10, "u1")
    cur = _decode_catalog_cursor(token, "novel_1", fp)
    assert cur.episode_sort_key == 10
    assert cur.entity_uuid == "u1"


def test_decode_missing_field():
    token = _encode_catalog_cursor("novel_1", "fp", 1, "u1")
    # forge payload without u
    import base64
    import json

    raw = json.dumps({"v": 1, "g": "novel_1", "f": "fp", "e": 1}, separators=(",", ":")).encode()
    bad = base64.urlsafe_b64encode(raw).rstrip(b"=").decode()
    with pytest.raises(GraphCatalogCursorError):
        _decode_catalog_cursor(bad, "novel_1", "fp")
    _ = token


def test_decode_unsupported_version():
    import base64
    import json

    raw = json.dumps(
        {"v": 2, "g": "novel_1", "f": "fp", "e": 1, "u": "u1"}, separators=(",", ":")
    ).encode()
    token = base64.urlsafe_b64encode(raw).rstrip(b"=").decode()
    with pytest.raises(GraphCatalogCursorError):
        _decode_catalog_cursor(token, "novel_1", "fp")


@pytest.mark.parametrize("token", ["%%%", "not-json", "e30", "abc"])
def test_decode_malformed(token):
    with pytest.raises(GraphCatalogCursorError):
        _decode_catalog_cursor(token, "novel_1", "fp")


def test_decode_group_mismatch():
    fp = _catalog_filter_fingerprint(None, None)
    token = _encode_catalog_cursor("novel_1", fp, 1, "u1")
    with pytest.raises(GraphCatalogCursorError):
        _decode_catalog_cursor(token, "novel_2", fp)


def test_decode_q_fingerprint_mismatch():
    fp_a = _catalog_filter_fingerprint("alice", None)
    fp_b = _catalog_filter_fingerprint("bob", None)
    token = _encode_catalog_cursor("novel_1", fp_a, 1, "u1")
    with pytest.raises(GraphCatalogCursorError):
        _decode_catalog_cursor(token, "novel_1", fp_b)


def test_decode_entity_type_fingerprint_mismatch():
    fp_a = _catalog_filter_fingerprint(None, "Character")
    fp_b = _catalog_filter_fingerprint(None, "Faction")
    token = _encode_catalog_cursor("novel_1", fp_a, 1, "u1")
    with pytest.raises(GraphCatalogCursorError):
        _decode_catalog_cursor(token, "novel_1", fp_b)


def test_filter_fingerprint_changes_with_q_or_type():
    base = _catalog_filter_fingerprint(None, None)
    assert _catalog_filter_fingerprint("alice", None) != base
    assert _catalog_filter_fingerprint(None, "Character") != base
    assert _catalog_filter_fingerprint("alice", "Character") != _catalog_filter_fingerprint(
        "alice", "Faction"
    )


# ---------------------------------------------------------------------------
# list_graph_catalog
# ---------------------------------------------------------------------------


def _row(uuid: str, name: str = "n", entity_type: str = "Character", ep: int = 1, **extra):
    return {
        "uuid": uuid,
        "name": name,
        "labels": ["Entity", entity_type],
        "entity_type": entity_type,
        "summary": extra.get("summary", ""),
        "episode_sort_key": ep,
    }


@pytest.mark.asyncio
async def test_list_graph_catalog_empty():
    svc, _ = _service_with_driver_rows([])
    page = await svc.list_graph_catalog("novel_empty")
    assert isinstance(page, GraphCatalogPageResult)
    assert page.items == []
    assert page.has_more is False
    assert page.next_cursor is None


@pytest.mark.asyncio
async def test_list_graph_catalog_less_than_page():
    rows = [_row("a", ep=10), _row("b", ep=9)]
    svc, session = _service_with_driver_rows(rows)
    page = await svc.list_graph_catalog("novel_1", page_size=50)
    assert len(page.items) == 2
    assert page.has_more is False
    assert page.next_cursor is None
    assert session.run.await_args.kwargs["fetch_limit"] == 51


@pytest.mark.asyncio
async def test_list_graph_catalog_exactly_50():
    rows = [_row(f"u{i:03d}", ep=100 - i) for i in range(50)]
    svc, _ = _service_with_driver_rows(rows)
    page = await svc.list_graph_catalog("novel_1", page_size=50)
    assert len(page.items) == 50
    assert page.has_more is False
    assert page.next_cursor is None


@pytest.mark.asyncio
async def test_list_graph_catalog_51_has_more():
    rows = [_row(f"u{i:03d}", ep=100 - i) for i in range(51)]
    svc, _ = _service_with_driver_rows(rows)
    page = await svc.list_graph_catalog("novel_1", page_size=50)
    assert len(page.items) == 50
    assert page.has_more is True
    assert page.next_cursor is not None
    cur = _decode_catalog_cursor(
        page.next_cursor,
        "novel_1",
        _catalog_filter_fingerprint(None, None),
    )
    assert cur.entity_uuid == "u049"
    assert cur.episode_sort_key == 100 - 49


@pytest.mark.asyncio
async def test_list_graph_catalog_page_size_hard_cap():
    rows = [_row(f"u{i:03d}", ep=i) for i in range(51)]
    svc, session = _service_with_driver_rows(rows)
    page = await svc.list_graph_catalog("novel_1", page_size=500)
    assert len(page.items) == 50
    assert session.run.await_args.kwargs["fetch_limit"] == 51


@pytest.mark.asyncio
async def test_list_graph_catalog_page_size_clamp_low():
    rows = [_row("a", ep=1), _row("b", ep=0), _row("c", ep=-1)]
    svc, session = _service_with_driver_rows(rows)
    page = await svc.list_graph_catalog("novel_1", page_size=0)
    assert session.run.await_args.kwargs["fetch_limit"] == 2
    assert len(page.items) == 1


@pytest.mark.asyncio
async def test_list_graph_catalog_cypher_keyset_and_order():
    svc, session = _service_with_driver_rows([])
    await svc.list_graph_catalog("novel_1", q="Alice", entity_type="Character", page_size=10)
    query = session.run.await_args.args[0]
    kwargs = session.run.await_args.kwargs
    assert "MENTIONS" in query
    assert "episode_sort_key" in query
    assert "ORDER BY episode_sort_key DESC, uuid ASC" in query
    assert kwargs["group_id"] == "novel_1"
    assert kwargs["q"] == "Alice"
    assert kwargs["q_normalized"] == "alice"
    assert kwargs["entity_type"] == "Character"
    assert kwargs["fetch_limit"] == 11
    assert "Character" in kwargs["known_entity_types"]
    assert "Location" in kwargs["known_entity_types"]


@pytest.mark.asyncio
async def test_list_graph_catalog_cursor_passed_to_cypher():
    fp = _catalog_filter_fingerprint(None, None)
    token = _encode_catalog_cursor("novel_1", fp, 10, "u-mid")
    svc, session = _service_with_driver_rows([])
    await svc.list_graph_catalog("novel_1", cursor=token)
    kwargs = session.run.await_args.kwargs
    assert kwargs["cursor_episode"] == 10
    assert kwargs["cursor_uuid"] == "u-mid"


@pytest.mark.asyncio
async def test_list_graph_catalog_invalid_cursor_raises():
    svc, _ = _service_with_driver_rows([])
    with pytest.raises(GraphCatalogCursorError):
        await svc.list_graph_catalog("novel_1", cursor="%%%bad")


@pytest.mark.asyncio
async def test_list_graph_catalog_stale_filter_cursor_raises():
    token = _encode_catalog_cursor(
        "novel_1",
        _catalog_filter_fingerprint("alice", None),
        1,
        "u1",
    )
    svc, _ = _service_with_driver_rows([])
    with pytest.raises(GraphCatalogCursorError):
        await svc.list_graph_catalog("novel_1", cursor=token, q="bob")


@pytest.mark.asyncio
async def test_list_graph_catalog_maps_episode_sort_key():
    rows = [
        _row("a", name="Alice", ep=10),
        _row("b", name="Bob", ep=9),
        _row("c", name="Castle", entity_type="Location", ep=-1),
    ]
    svc, _ = _service_with_driver_rows(rows)
    page = await svc.list_graph_catalog("novel_1")
    assert [r["episode_sort_key"] for r in page.items] == [10, 9, -1]
    assert page.items[0]["entity_type"] == "Character"
    assert page.items[2]["entity_type"] == "Location"


@pytest.mark.asyncio
async def test_list_graph_catalog_skips_empty_uuid():
    rows = [
        _row("", name="bad", ep=5),
        _row("ok", name="Good", ep=4),
    ]
    # empty uuid still returned by mock; service filters
    rows[0]["uuid"] = ""
    svc, _ = _service_with_driver_rows(rows)
    page = await svc.list_graph_catalog("novel_1")
    assert len(page.items) == 1
    assert page.items[0]["uuid"] == "ok"


@pytest.mark.asyncio
async def test_list_graph_catalog_driver_error_wrapped():
    svc = GraphitiService()
    svc._graphiti = MagicMock()
    session = MagicMock()
    session.run = AsyncMock(side_effect=RuntimeError("neo boom"))
    svc.graphiti.driver.session.return_value.__aenter__ = AsyncMock(return_value=session)
    svc.graphiti.driver.session.return_value.__aexit__ = AsyncMock(return_value=None)
    with pytest.raises(GraphitiServiceError, match="list_graph_catalog failed"):
        await svc.list_graph_catalog("novel_1")


@pytest.mark.asyncio
async def test_list_graph_catalog_two_page_traversal():
    page1_rows = [_row(f"u{i:03d}", ep=200 - i) for i in range(51)]
    page2_rows = [_row(f"u{i:03d}", ep=200 - i) for i in range(50, 60)]

    svc = GraphitiService()
    svc._graphiti = MagicMock()
    session = MagicMock()
    result1 = MagicMock()
    result1.data = AsyncMock(return_value=page1_rows)
    result2 = MagicMock()
    result2.data = AsyncMock(return_value=page2_rows)
    session.run = AsyncMock(side_effect=[result1, result2])
    svc.graphiti.driver.session.return_value.__aenter__ = AsyncMock(return_value=session)
    svc.graphiti.driver.session.return_value.__aexit__ = AsyncMock(return_value=None)

    p1 = await svc.list_graph_catalog("novel_1", page_size=50)
    assert p1.has_more is True
    p2 = await svc.list_graph_catalog("novel_1", cursor=p1.next_cursor, page_size=50)
    ids1 = {r["uuid"] for r in p1.items}
    ids2 = {r["uuid"] for r in p2.items}
    assert ids1.isdisjoint(ids2)
    assert p2.has_more is False


@pytest.mark.asyncio
async def test_list_graph_catalog_default_page_size_fetch_limit():
    """TC-BE-016: default page_size → Cypher fetch_limit = 51."""
    svc, session = _service_with_driver_rows([])
    await svc.list_graph_catalog("novel_1")
    assert session.run.await_args.kwargs["fetch_limit"] == 51


@pytest.mark.asyncio
async def test_list_graph_catalog_cypher_chapter_and_filter_semantics():
    """TC-BE-021/023/025/029/032: Cypher encodes chapter max, numeric-only, name-only q, exact type."""
    svc, session = _service_with_driver_rows([])
    await svc.list_graph_catalog("novel_1", q=" dragon ", entity_type="Character")
    query = session.run.await_args.args[0]
    kwargs = session.run.await_args.kwargs
    assert "max(" in query
    assert "^[0-9]+$" in query
    assert "coalesce(latest_ep, -1)" in query
    # q matches name only (not summary)
    assert "toLower(coalesce(n.name, '')) CONTAINS $q_normalized" in query
    assert "n.summary" not in query.split("RETURN", 1)[0]
    assert kwargs["q"] == "dragon"
    assert kwargs["q_normalized"] == "dragon"
    assert kwargs["entity_type"] == "Character"
    assert "WHERE $entity_type IS NULL OR entity_type = $entity_type" in query
