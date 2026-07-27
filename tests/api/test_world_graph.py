"""API tests for GET /world/graph/* (catalog envelope + neighborhood arrays)."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import StaticPool, create_engine
from sqlalchemy.orm import sessionmaker

from app.api import world
from app.core.auth import get_current_user_or_default
from app.core.graphiti.service import (
    GraphCatalogCursorError,
    GraphCatalogPageResult,
    GraphitiServiceError,
)
from app.database import Base, get_db
from app.models import Novel, User

engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


@pytest.fixture(scope="function")
def db():
    Base.metadata.create_all(bind=engine)
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture
def novel(db):
    n = Novel(title="t", author="a", file_path="/tmp/t.txt", total_chapters=1)
    db.add(n)
    db.commit()
    db.refresh(n)
    return n


@pytest.fixture
def client(db):
    test_app = FastAPI()
    test_app.include_router(world.router)

    def override_get_db():
        try:
            yield db
        finally:
            pass

    fake_user = User(
        id=1,
        username="testuser",
        hashed_password="x",
        role="admin",
        is_active=True,
        generation_quota=999,
        feedback_submitted=False,
    )
    test_app.dependency_overrides[get_db] = override_get_db
    test_app.dependency_overrides[get_current_user_or_default] = lambda: fake_user

    with TestClient(test_app) as c:
        yield c
    test_app.dependency_overrides.clear()


def _page(items=None, next_cursor=None, has_more=False):
    return GraphCatalogPageResult(
        items=list(items or []),
        next_cursor=next_cursor,
        has_more=has_more,
    )


def _mock_svc(
    monkeypatch,
    *,
    nodes=None,
    edges=None,
    seed=None,
    catalog=None,
    entity=None,
    catalog_error=None,
    entity_error=None,
):
    svc = MagicMock()
    svc.list_graph_nodes = AsyncMock(return_value=nodes if nodes is not None else [])
    svc.list_graph_edges = AsyncMock(return_value=edges if edges is not None else [])
    svc.get_graph_seed = AsyncMock(return_value=seed)
    if catalog_error is not None:
        svc.list_graph_catalog = AsyncMock(side_effect=catalog_error)
    elif isinstance(catalog, GraphCatalogPageResult):
        svc.list_graph_catalog = AsyncMock(return_value=catalog)
    else:
        svc.list_graph_catalog = AsyncMock(return_value=_page(catalog or []))
    if entity_error is not None:
        svc.get_node_by_uuid = AsyncMock(side_effect=entity_error)
    else:
        svc.get_node_by_uuid = AsyncMock(return_value=entity)
    monkeypatch.setattr(world, "get_graphiti_service", lambda: svc)
    return svc


def test_graph_nodes_missing_center_uuid_422(client, novel):
    resp = client.get(f"/api/novels/{novel.id}/world/graph/nodes")
    assert resp.status_code == 422


def test_graph_edges_missing_center_uuid_422(client, novel):
    resp = client.get(f"/api/novels/{novel.id}/world/graph/edges")
    assert resp.status_code == 422


def test_graph_nodes_novel_not_found_404(client, monkeypatch):
    _mock_svc(monkeypatch)
    resp = client.get("/api/novels/999999/world/graph/nodes", params={"center_uuid": "u1"})
    assert resp.status_code == 404


def test_graph_seed_novel_not_found_404(client, monkeypatch):
    _mock_svc(monkeypatch)
    resp = client.get("/api/novels/999999/world/graph/seed")
    assert resp.status_code == 404


def test_graph_catalog_envelope(client, novel, monkeypatch):
    raw = [
        {
            "uuid": "c1",
            "name": "Alice",
            "labels": ["Entity", "Character"],
            "entity_type": "Character",
            "summary": "hero",
            "episode_sort_key": 10,
        }
    ]
    svc = _mock_svc(monkeypatch, catalog=_page(raw, next_cursor="cur1", has_more=True))
    resp = client.get(f"/api/novels/{novel.id}/world/graph/catalog")
    assert resp.status_code == 200
    body = resp.json()
    assert isinstance(body, dict)
    assert set(body) >= {"items", "next_cursor", "has_more"}
    assert body["has_more"] is True
    assert body["next_cursor"] == "cur1"
    assert len(body["items"]) == 1
    assert body["items"][0]["id"] == "c1"
    assert body["items"][0]["name"] == "Alice"
    assert body["items"][0]["entity_type"] == "Character"
    assert "uuid_by_id" not in body["items"][0]
    svc.list_graph_catalog.assert_awaited_once_with(
        f"novel_{novel.id}",
        cursor=None,
        q=None,
        entity_type=None,
        page_size=50,
    )


def test_graph_catalog_empty_envelope(client, novel, monkeypatch):
    _mock_svc(monkeypatch, catalog=_page([]))
    resp = client.get(f"/api/novels/{novel.id}/world/graph/catalog")
    assert resp.status_code == 200
    body = resp.json()
    assert body == {"items": [], "next_cursor": None, "has_more": False}


def test_graph_catalog_passes_filters(client, novel, monkeypatch):
    svc = _mock_svc(monkeypatch, catalog=_page([]))
    resp = client.get(
        f"/api/novels/{novel.id}/world/graph/catalog",
        params={"q": "alice", "entity_type": "Character", "cursor": "tok"},
    )
    assert resp.status_code == 200
    svc.list_graph_catalog.assert_awaited_once_with(
        f"novel_{novel.id}",
        cursor="tok",
        q="alice",
        entity_type="Character",
        page_size=50,
    )


def test_graph_catalog_client_limit_ignored(client, novel, monkeypatch):
    svc = _mock_svc(monkeypatch, catalog=_page([]))
    resp = client.get(
        f"/api/novels/{novel.id}/world/graph/catalog",
        params={"limit": 500},
    )
    assert resp.status_code == 200
    kwargs = svc.list_graph_catalog.await_args.kwargs
    assert kwargs["page_size"] == 50


def test_graph_catalog_invalid_cursor_422(client, novel, monkeypatch):
    _mock_svc(monkeypatch, catalog_error=GraphCatalogCursorError("stale"))
    resp = client.get(
        f"/api/novels/{novel.id}/world/graph/catalog",
        params={"cursor": "bad"},
    )
    assert resp.status_code == 422
    detail = resp.json()["detail"]
    assert detail["code"] == "invalid_graph_catalog_cursor"


def test_graph_catalog_service_error_503(client, novel, monkeypatch):
    _mock_svc(monkeypatch, catalog_error=GraphitiServiceError("down"))
    resp = client.get(f"/api/novels/{novel.id}/world/graph/catalog")
    assert resp.status_code == 503
    assert resp.json()["detail"]["code"] == "graph_unavailable"


def test_graph_catalog_novel_not_found_404(client, monkeypatch):
    svc = _mock_svc(monkeypatch)
    resp = client.get("/api/novels/999999/world/graph/catalog")
    assert resp.status_code == 404
    svc.list_graph_catalog.assert_not_awaited()


def test_graph_entity_point_read_200(client, novel, monkeypatch):
    entity = {
        "uuid": "11111111-1111-1111-1111-111111111111",
        "name": "Alice",
        "labels": ["Entity", "Character"],
        "entity_type": "Character",
        "summary": "hero",
    }
    svc = _mock_svc(monkeypatch, entity=entity)
    resp = client.get(
        f"/api/novels/{novel.id}/world/graph/entities/{entity['uuid']}"
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == entity["uuid"]
    assert body["entity_type"] == "Character"
    svc.get_node_by_uuid.assert_awaited_once_with(
        f"novel_{novel.id}", entity["uuid"]
    )
    svc.list_graph_catalog.assert_not_awaited()


def test_graph_entity_not_found_404(client, novel, monkeypatch):
    _mock_svc(monkeypatch, entity=None)
    uid = "11111111-1111-1111-1111-111111111111"
    resp = client.get(f"/api/novels/{novel.id}/world/graph/entities/{uid}")
    assert resp.status_code == 404
    assert resp.json()["detail"]["code"] == "graph_entity_not_found"


def test_graph_entity_service_error_503(client, novel, monkeypatch):
    _mock_svc(monkeypatch, entity_error=GraphitiServiceError("down"))
    uid = "11111111-1111-1111-1111-111111111111"
    resp = client.get(f"/api/novels/{novel.id}/world/graph/entities/{uid}")
    assert resp.status_code == 503
    assert resp.json()["detail"]["code"] == "graph_unavailable"


def test_graph_entity_cross_group_not_found_404(client, novel, monkeypatch):
    """get_node_by_uuid 按 group 过滤；跨 novel/group 返回 None → 404（非 403）。"""
    svc = _mock_svc(monkeypatch, entity=None)
    uid = "11111111-1111-1111-1111-111111111111"
    resp = client.get(f"/api/novels/{novel.id}/world/graph/entities/{uid}")
    assert resp.status_code == 404
    assert resp.json()["detail"]["code"] == "graph_entity_not_found"
    svc.get_node_by_uuid.assert_awaited_once_with(f"novel_{novel.id}", uid)


def test_graph_entity_invalid_uuid_422(client, novel, monkeypatch):
    svc = _mock_svc(monkeypatch, entity=None)
    resp = client.get(f"/api/novels/{novel.id}/world/graph/entities/not-a-uuid")
    assert resp.status_code == 422
    svc.get_node_by_uuid.assert_not_awaited()


def test_graph_entity_prefers_raw_entity_type(client, novel, monkeypatch):
    entity = {
        "uuid": "11111111-1111-1111-1111-111111111111",
        "name": "X",
        "labels": ["Entity", "Faction", "Character"],
        "entity_type": "Faction",
        "summary": "",
    }
    _mock_svc(monkeypatch, entity=entity)
    resp = client.get(
        f"/api/novels/{novel.id}/world/graph/entities/{entity['uuid']}"
    )
    assert resp.status_code == 200
    assert resp.json()["entity_type"] == "Faction"


def test_graph_entity_derives_type_from_known_labels(client, novel, monkeypatch):
    """无 entity_type 时按 KNOWN_ENTITY_TYPES 顺序从 labels 推导，非 labels 序。"""
    entity = {
        "uuid": "11111111-1111-1111-1111-111111111111",
        "name": "X",
        "labels": ["Entity", "Faction", "Character"],
        "summary": "",
    }
    _mock_svc(monkeypatch, entity=entity)
    resp = client.get(
        f"/api/novels/{novel.id}/world/graph/entities/{entity['uuid']}"
    )
    assert resp.status_code == 200
    # Character 在 KNOWN_ENTITY_TYPES 中先于 Faction
    assert resp.json()["entity_type"] == "Character"


def test_graph_entity_unknown_labels_other(client, novel, monkeypatch):
    entity = {
        "uuid": "11111111-1111-1111-1111-111111111111",
        "name": "X",
        "labels": ["Entity", "UnknownLabel"],
        "summary": "",
    }
    _mock_svc(monkeypatch, entity=entity)
    resp = client.get(
        f"/api/novels/{novel.id}/world/graph/entities/{entity['uuid']}"
    )
    assert resp.status_code == 200
    assert resp.json()["entity_type"] == "Other"


def test_graph_nodes_bare_array_string_ids(client, novel, monkeypatch):
    raw_nodes = [
        {
            "uuid": "center-uuid",
            "name": "Alice",
            "labels": ["Entity", "Character"],
            "summary": "hero",
        },
        {
            "uuid": "peer-uuid",
            "name": "Bob",
            "labels": ["Entity", "Faction"],
            "summary": "guild",
        },
    ]
    svc = _mock_svc(monkeypatch, nodes=raw_nodes)
    resp = client.get(
        f"/api/novels/{novel.id}/world/graph/nodes",
        params={"center_uuid": "center-uuid"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert isinstance(body, list)
    assert len(body) == 2
    item0 = body[0]
    assert item0["id"] == "center-uuid"
    assert item0["name"] == "Alice"
    assert item0["entity_type"] == "Character"
    assert item0["description"] == "hero"
    assert item0["origin"] == "worldgen"
    assert item0["status"] == "confirmed"
    assert item0["aliases"] == []
    assert "uuid_by_id" not in item0
    svc.list_graph_nodes.assert_awaited_once_with(
        f"novel_{novel.id}", "center-uuid", 50
    )


def test_graph_edges_bare_array_string_ids(client, novel, monkeypatch):
    raw_edges = [
        {
            "uuid": "edge-1",
            "name": "knows",
            "fact": "Alice knows Bob",
            "source_uuid": "center-uuid",
            "target_uuid": "peer-uuid",
        }
    ]
    svc = _mock_svc(monkeypatch, edges=raw_edges)
    resp = client.get(
        f"/api/novels/{novel.id}/world/graph/edges",
        params={"center_uuid": "center-uuid"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert isinstance(body, list)
    rel = body[0]
    assert rel["id"] == "edge-1"
    assert rel["source_id"] == "center-uuid"
    assert rel["target_id"] == "peer-uuid"
    assert rel["label"] == "knows"
    assert rel["description"] == "Alice knows Bob"
    assert rel["visibility"] == "active"
    assert "uuid_by_id" not in rel
    svc.list_graph_edges.assert_awaited_once_with(
        f"novel_{novel.id}", "center-uuid", 50
    )


def test_graph_seed_empty(client, novel, monkeypatch):
    _mock_svc(monkeypatch, seed=None)
    resp = client.get(f"/api/novels/{novel.id}/world/graph/seed")
    assert resp.status_code == 200
    assert resp.json() is None


def test_graph_seed_with_entity(client, novel, monkeypatch):
    seed = {
        "uuid": "seed-uuid",
        "name": "Seed",
        "labels": ["Entity", "Character"],
        "summary": "s",
    }
    svc = _mock_svc(monkeypatch, seed=seed)
    resp = client.get(f"/api/novels/{novel.id}/world/graph/seed")
    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == "seed-uuid"
    assert body["name"] == "Seed"
    assert body["entity_type"] == "Character"
    assert "item" not in body
    assert "uuid_by_id" not in body
    svc.get_graph_seed.assert_awaited_once_with(f"novel_{novel.id}")
