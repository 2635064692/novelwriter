"""API tests for GET /world/graph/* (Path U · bare arrays · uuid string)."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import StaticPool, create_engine
from sqlalchemy.orm import sessionmaker

from app.api import world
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


def _mock_svc(monkeypatch, *, nodes=None, edges=None, seed=None, catalog=None):
    svc = MagicMock()
    svc.list_graph_nodes = AsyncMock(return_value=nodes if nodes is not None else [])
    svc.list_graph_edges = AsyncMock(return_value=edges if edges is not None else [])
    svc.get_graph_seed = AsyncMock(return_value=seed)
    svc.list_graph_catalog = AsyncMock(return_value=catalog if catalog is not None else [])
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


def test_graph_catalog_schema(client, novel, monkeypatch):
    raw = [
        {
            "uuid": "c1",
            "name": "Alice",
            "labels": ["Entity", "Character"],
            "summary": "hero",
        }
    ]
    svc = _mock_svc(monkeypatch, catalog=raw)
    resp = client.get(f"/api/novels/{novel.id}/world/graph/catalog")
    assert resp.status_code == 200
    body = resp.json()
    assert isinstance(body, list)
    assert body[0]["id"] == "c1"
    assert body[0]["name"] == "Alice"
    assert body[0]["entity_type"] == "Character"
    assert "uuid_by_id" not in body[0]
    svc.list_graph_catalog.assert_awaited_once_with(f"novel_{novel.id}", 500)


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
