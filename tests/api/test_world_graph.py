"""API tests for GET /world/graph/{nodes,edges,seed} (Path A + Wire1)."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import StaticPool, create_engine
from sqlalchemy.orm import sessionmaker

from app.api import world
from app.api.world import _pseudo_id
from app.core.auth import get_current_user_or_default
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


def _mock_svc(monkeypatch, *, nodes=None, edges=None, seed=None):
    svc = MagicMock()
    svc.list_graph_nodes = AsyncMock(return_value=nodes if nodes is not None else [])
    svc.list_graph_edges = AsyncMock(return_value=edges if edges is not None else [])
    svc.get_graph_seed = AsyncMock(return_value=seed)
    monkeypatch.setattr(world, "get_graphiti_service", lambda: svc)
    return svc


def test_pseudo_id_deterministic():
    a = _pseudo_id("test-uuid")
    b = _pseudo_id("test-uuid")
    assert a == b == 1460980166
    assert a > 0
    assert _pseudo_id("other") != a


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


def test_graph_nodes_schema_and_limit_50(client, novel, monkeypatch):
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
    assert set(body.keys()) == {"items", "uuid_by_id"}
    assert len(body["items"]) == 2
    item0 = body["items"][0]
    assert item0["id"] == _pseudo_id("center-uuid")
    assert item0["name"] == "Alice"
    assert item0["entity_type"] == "Character"
    assert item0["description"] == "hero"
    assert item0["origin"] == "worldgen"
    assert item0["status"] == "confirmed"
    assert item0["aliases"] == []
    assert "uuid" not in item0
    assert body["uuid_by_id"][str(item0["id"])] == "center-uuid"
    svc.list_graph_nodes.assert_awaited_once_with(
        f"novel_{novel.id}", "center-uuid", 50
    )


def test_graph_edges_schema(client, novel, monkeypatch):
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
    assert set(body.keys()) == {"items", "uuid_by_id"}
    rel = body["items"][0]
    assert rel["id"] == _pseudo_id("edge-1")
    assert rel["source_id"] == _pseudo_id("center-uuid")
    assert rel["target_id"] == _pseudo_id("peer-uuid")
    assert rel["label"] == "knows"
    assert rel["description"] == "Alice knows Bob"
    assert rel["visibility"] == "active"
    assert "uuid" not in rel
    assert body["uuid_by_id"][str(rel["id"])] == "edge-1"
    svc.list_graph_edges.assert_awaited_once_with(
        f"novel_{novel.id}", "center-uuid", 50
    )


def test_graph_seed_empty(client, novel, monkeypatch):
    _mock_svc(monkeypatch, seed=None)
    resp = client.get(f"/api/novels/{novel.id}/world/graph/seed")
    assert resp.status_code == 200
    assert resp.json() == {"item": None, "uuid": None}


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
    assert body["uuid"] == "seed-uuid"
    assert body["item"]["id"] == _pseudo_id("seed-uuid")
    assert body["item"]["name"] == "Seed"
    assert body["item"]["entity_type"] == "Character"
    svc.get_graph_seed.assert_awaited_once_with(f"novel_{novel.id}")
