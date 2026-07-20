"""§0.6 entity/relationship write gate regression (W1–W6)."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import StaticPool, create_engine
from sqlalchemy.orm import sessionmaker

import app.config as config_mod
from app.config import Settings
from app.core.copilot.apply import apply_suggestions
from app.database import Base, get_db
from app.models import (
    CopilotRun,
    CopilotSession,
    Novel,
    User,
    WorldEntity,
    WorldEntityAttribute,
    WorldRelationship,
    WorldSystem,
)

engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

GATE_CODE = "world_entity_rel_writes_disabled"

WRITE_CASES: list[tuple[str, str, dict | None]] = [
    ("POST", "/entities", {"name": "门闩实体", "entity_type": "Character"}),
    ("PUT", "/entities/{entity_id}", {"name": "改名实体"}),
    ("DELETE", "/entities/{entity_id}", None),
    ("POST", "/entities/confirm", {"ids": [0]}),
    ("POST", "/entities/reject", {"ids": [0]}),
    ("POST", "/entities/{entity_id}/attributes", {"key": "k", "surface": "v"}),
    ("PUT", "/entities/{entity_id}/attributes/{attribute_id}", {"surface": "v2"}),
    ("DELETE", "/entities/{entity_id}/attributes/{attribute_id}", None),
    ("PATCH", "/entities/{entity_id}/attributes/reorder", {"order": [0]}),
    ("POST", "/relationships", {"source_id": 0, "target_id": 0, "label": "盟友"}),
    ("PUT", "/relationships/{relationship_id}", {"label": "仇敌"}),
    ("DELETE", "/relationships/{relationship_id}", None),
    ("POST", "/relationships/confirm", {"ids": [0]}),
    ("POST", "/relationships/reject", {"ids": [0]}),
]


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
    row = Novel(title="门闩测试", author="t", file_path="/tmp/gate.txt", total_chapters=1)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


@pytest.fixture
def seeded(db, novel):
    a = WorldEntity(
        novel_id=novel.id,
        name="甲",
        entity_type="Character",
        description="",
        aliases=[],
        origin="manual",
        status="draft",
    )
    b = WorldEntity(
        novel_id=novel.id,
        name="乙",
        entity_type="Character",
        description="",
        aliases=[],
        origin="manual",
        status="confirmed",
    )
    db.add_all([a, b])
    db.flush()
    attr = WorldEntityAttribute(
        entity_id=a.id,
        key="修为",
        surface="筑基",
        origin="manual",
        visibility="active",
    )
    rel = WorldRelationship(
        novel_id=novel.id,
        source_id=a.id,
        target_id=b.id,
        label="师徒",
        description="",
        visibility="active",
        origin="manual",
        status="draft",
    )
    system = WorldSystem(
        novel_id=novel.id,
        name="功法体系",
        display_type="list",
        description="",
        data={"items": []},
        constraints=[],
        visibility="active",
        origin="manual",
        status="confirmed",
    )
    db.add_all([attr, rel, system])
    db.commit()
    for row in (a, b, attr, rel, system):
        db.refresh(row)
    return {"entity_a": a, "entity_b": b, "attr": attr, "rel": rel, "system": system}


@pytest.fixture
def client(db):
    from app.api import world
    from app.core.auth import get_current_user, get_current_user_or_default

    test_app = FastAPI()
    test_app.include_router(world.router)

    def override_get_db():
        try:
            yield db
        finally:
            pass

    fake = User(id=1, username="t", hashed_password="x", role="admin", is_active=True)
    test_app.dependency_overrides[get_db] = override_get_db
    test_app.dependency_overrides[get_current_user] = lambda: fake
    test_app.dependency_overrides[get_current_user_or_default] = lambda: fake

    with TestClient(test_app) as c:
        yield c
    test_app.dependency_overrides.clear()


def _set_writes_enabled(enabled: bool):
    prev = config_mod._settings_instance
    config_mod._settings_instance = Settings(
        deploy_mode="selfhost",
        world_entity_rel_writes_enabled=enabled,
        _env_file=None,
    )
    return prev


def _path(template: str, novel_id: int, seeded: dict) -> str:
    return (
        f"/api/novels/{novel_id}/world"
        + template.format(
            entity_id=seeded["entity_a"].id,
            attribute_id=seeded["attr"].id,
            relationship_id=seeded["rel"].id,
        )
    )


def _body(method: str, template: str, body: dict | None, seeded: dict) -> dict | None:
    if body is None:
        return None
    payload = dict(body)
    if template == "/entities/confirm" or template == "/entities/reject":
        payload["ids"] = [seeded["entity_a"].id]
    elif template == "/relationships/confirm" or template == "/relationships/reject":
        payload["ids"] = [seeded["rel"].id]
    elif template == "/relationships":
        payload["source_id"] = seeded["entity_a"].id
        payload["target_id"] = seeded["entity_b"].id
    elif template.endswith("/attributes/reorder"):
        payload["order"] = [seeded["attr"].id]
    return payload


def _request(client: TestClient, method: str, url: str, body: dict | None):
    if method == "POST":
        return client.post(url, json=body)
    if method == "PUT":
        return client.put(url, json=body)
    if method == "PATCH":
        return client.patch(url, json=body)
    if method == "DELETE":
        return client.delete(url)
    raise AssertionError(method)


def _assert_gate_detail(resp):
    assert resp.status_code == 403
    detail = resp.json()["detail"]
    if isinstance(detail, dict):
        assert detail.get("code") == GATE_CODE
    else:
        assert GATE_CODE in str(detail)


class TestWorldEntityRelWriteGate:
    def test_w1_write_paths_forbidden_no_db_change(self, client, novel, seeded, db):
        prev = _set_writes_enabled(False)
        try:
            before = {
                "entities": db.query(WorldEntity).count(),
                "attrs": db.query(WorldEntityAttribute).count(),
                "rels": db.query(WorldRelationship).count(),
                "entity_name": seeded["entity_a"].name,
                "attr_surface": seeded["attr"].surface,
                "rel_label": seeded["rel"].label,
                "entity_status": seeded["entity_a"].status,
                "rel_status": seeded["rel"].status,
            }
            for method, template, body in WRITE_CASES:
                url = _path(template, novel.id, seeded)
                payload = _body(method, template, body, seeded)
                resp = _request(client, method, url, payload)
                _assert_gate_detail(resp)

            db.expire_all()
            assert db.query(WorldEntity).count() == before["entities"]
            assert db.query(WorldEntityAttribute).count() == before["attrs"]
            assert db.query(WorldRelationship).count() == before["rels"]
            entity = db.get(WorldEntity, seeded["entity_a"].id)
            attr = db.get(WorldEntityAttribute, seeded["attr"].id)
            rel = db.get(WorldRelationship, seeded["rel"].id)
            assert entity is not None and entity.name == before["entity_name"]
            assert entity.status == before["entity_status"]
            assert attr is not None and attr.surface == before["attr_surface"]
            assert rel is not None and rel.label == before["rel_label"]
            assert rel.status == before["rel_status"]
        finally:
            config_mod._settings_instance = prev

    def test_w2_get_paths_open(self, client, novel, seeded, monkeypatch):
        prev = _set_writes_enabled(False)
        try:
            assert client.get(f"/api/novels/{novel.id}/world/entities").status_code == 200
            assert client.get(
                f"/api/novels/{novel.id}/world/entities/{seeded['entity_a'].id}"
            ).status_code == 200
            assert client.get(f"/api/novels/{novel.id}/world/relationships").status_code == 200
            assert client.get(f"/api/novels/{novel.id}/world/systems").status_code == 200

            from app.api import world

            svc = MagicMock()
            svc.list_graph_nodes = AsyncMock(return_value=[])
            svc.list_graph_edges = AsyncMock(return_value=[])
            svc.get_graph_seed = AsyncMock(return_value=None)
            monkeypatch.setattr(world, "get_graphiti_service", lambda: svc)

            assert (
                client.get(
                    f"/api/novels/{novel.id}/world/graph/nodes",
                    params={"center_uuid": "center-uuid"},
                ).status_code
                == 200
            )
            assert (
                client.get(
                    f"/api/novels/{novel.id}/world/graph/edges",
                    params={"center_uuid": "center-uuid"},
                ).status_code
                == 200
            )
            assert client.get(f"/api/novels/{novel.id}/world/graph/seed").status_code == 200
        finally:
            config_mod._settings_instance = prev

    def test_w3_apply_entity_rel_types_fail(self, db, novel, seeded):
        prev = _set_writes_enabled(False)
        try:
            session = CopilotSession(
                session_id="gate-sess-w3",
                novel_id=novel.id,
                user_id=1,
                mode="research",
                scope="whole_book",
                interaction_locale="zh",
                signature="sig-w3",
                display_title="gate",
            )
            db.add(session)
            db.commit()
            db.refresh(session)

            suggestions = [
                {
                    "suggestion_id": "sg_create_entity",
                    "kind": "create_entity",
                    "title": "创建",
                    "summary": "s",
                    "evidence_ids": [],
                    "target": {"resource": "entity", "label": "丙", "tab": "entities"},
                    "preview": {
                        "target_label": "丙",
                        "summary": "s",
                        "field_deltas": [],
                        "evidence_quotes": [],
                        "actionable": True,
                    },
                    "apply": {
                        "type": "create_entity",
                        "data": {"name": "丙", "entity_type": "Character"},
                    },
                    "status": "pending",
                },
                {
                    "suggestion_id": "sg_update_entity",
                    "kind": "update_entity",
                    "title": "更新",
                    "summary": "s",
                    "evidence_ids": [],
                    "target": {
                        "resource": "entity",
                        "resource_id": seeded["entity_a"].id,
                        "label": "甲",
                        "tab": "entities",
                    },
                    "preview": {
                        "target_label": "甲",
                        "summary": "s",
                        "field_deltas": [],
                        "evidence_quotes": [],
                        "actionable": True,
                    },
                    "apply": {
                        "type": "update_entity",
                        "entity_id": seeded["entity_a"].id,
                        "data": {"description": "blocked"},
                    },
                    "status": "pending",
                },
                {
                    "suggestion_id": "sg_create_rel",
                    "kind": "create_relationship",
                    "title": "关系",
                    "summary": "s",
                    "evidence_ids": [],
                    "target": {"resource": "relationship", "label": "同盟", "tab": "relationships"},
                    "preview": {
                        "target_label": "同盟",
                        "summary": "s",
                        "field_deltas": [],
                        "evidence_quotes": [],
                        "actionable": True,
                    },
                    "apply": {
                        "type": "create_relationship",
                        "data": {
                            "source_id": seeded["entity_a"].id,
                            "target_id": seeded["entity_b"].id,
                            "label": "同盟",
                        },
                    },
                    "status": "pending",
                },
                {
                    "suggestion_id": "sg_update_rel",
                    "kind": "update_relationship",
                    "title": "改关系",
                    "summary": "s",
                    "evidence_ids": [],
                    "target": {
                        "resource": "relationship",
                        "resource_id": seeded["rel"].id,
                        "label": "师徒",
                        "tab": "relationships",
                    },
                    "preview": {
                        "target_label": "师徒",
                        "summary": "s",
                        "field_deltas": [],
                        "evidence_quotes": [],
                        "actionable": True,
                    },
                    "apply": {
                        "type": "update_relationship",
                        "relationship_id": seeded["rel"].id,
                        "data": {"label": "仇敌"},
                    },
                    "status": "pending",
                },
            ]
            run = CopilotRun(
                run_id="gate-run-w3",
                copilot_session_id=session.id,
                novel_id=novel.id,
                user_id=1,
                status="completed",
                prompt="x",
                answer="y",
                evidence_json=[],
                suggestions_json=suggestions,
            )
            db.add(run)
            db.commit()
            db.refresh(run)

            entity_count = db.query(WorldEntity).count()
            rel_count = db.query(WorldRelationship).count()
            results = apply_suggestions(
                db,
                run,
                [s["suggestion_id"] for s in suggestions],
            )
            assert len(results) == 4
            for r in results:
                assert r.success is False
                assert r.error_code == GATE_CODE
            db.refresh(run)
            statuses = {s["suggestion_id"]: s.get("status") for s in (run.suggestions_json or [])}
            for sid in statuses:
                assert statuses[sid] != "applied"
            assert db.query(WorldEntity).count() == entity_count
            assert db.query(WorldRelationship).count() == rel_count
            assert db.get(WorldEntity, seeded["entity_a"].id).description in ("", None)
            assert db.get(WorldRelationship, seeded["rel"].id).label == "师徒"
        finally:
            config_mod._settings_instance = prev

    def test_w4_apply_system_succeeds(self, db, novel, seeded):
        prev = _set_writes_enabled(False)
        try:
            session = CopilotSession(
                session_id="gate-sess-w4",
                novel_id=novel.id,
                user_id=1,
                mode="research",
                scope="whole_book",
                interaction_locale="zh",
                signature="sig-w4",
                display_title="gate",
            )
            db.add(session)
            db.commit()
            db.refresh(session)
            run = CopilotRun(
                run_id="gate-run-w4",
                copilot_session_id=session.id,
                novel_id=novel.id,
                user_id=1,
                status="completed",
                prompt="x",
                answer="y",
                evidence_json=[],
                suggestions_json=[
                    {
                        "suggestion_id": "sg_create_system",
                        "kind": "create_system",
                        "title": "系统",
                        "summary": "s",
                        "evidence_ids": [],
                        "target": {"resource": "system", "label": "新体系", "tab": "systems"},
                        "preview": {
                            "target_label": "新体系",
                            "summary": "s",
                            "field_deltas": [],
                            "evidence_quotes": [],
                            "actionable": True,
                        },
                        "apply": {
                            "type": "create_system",
                            "data": {
                                "name": "新体系",
                                "display_type": "list",
                                "data": {"items": []},
                            },
                        },
                        "status": "pending",
                    }
                ],
            )
            db.add(run)
            db.commit()
            db.refresh(run)

            results = apply_suggestions(db, run, ["sg_create_system"])
            assert len(results) == 1
            assert results[0].success is True
            created = (
                db.query(WorldSystem)
                .filter(WorldSystem.novel_id == novel.id, WorldSystem.name == "新体系")
                .first()
            )
            assert created is not None
            db.refresh(run)
            assert run.suggestions_json[0]["status"] == "applied"
        finally:
            config_mod._settings_instance = prev

    def test_w5_writes_restore_when_enabled(self, client, novel, seeded, db):
        prev = _set_writes_enabled(True)
        try:
            resp = client.post(
                f"/api/novels/{novel.id}/world/entities",
                json={"name": "恢复写实体", "entity_type": "Character"},
            )
            assert resp.status_code == 201, resp.text
            eid = resp.json()["id"]
            assert db.get(WorldEntity, eid) is not None

            rel_resp = client.post(
                f"/api/novels/{novel.id}/world/relationships",
                json={
                    "source_id": seeded["entity_a"].id,
                    "target_id": seeded["entity_b"].id,
                    "label": "恢复关系",
                },
            )
            assert rel_resp.status_code == 201, rel_resp.text

            session = CopilotSession(
                session_id="gate-sess-w5",
                novel_id=novel.id,
                user_id=1,
                mode="research",
                scope="whole_book",
                interaction_locale="zh",
                signature="sig-w5",
                display_title="gate",
            )
            db.add(session)
            db.commit()
            db.refresh(session)
            run = CopilotRun(
                run_id="gate-run-w5",
                copilot_session_id=session.id,
                novel_id=novel.id,
                user_id=1,
                status="completed",
                prompt="x",
                answer="y",
                evidence_json=[],
                suggestions_json=[
                    {
                        "suggestion_id": "sg_create_entity_w5",
                        "kind": "create_entity",
                        "title": "创建",
                        "summary": "s",
                        "evidence_ids": [],
                        "target": {"resource": "entity", "label": "丁", "tab": "entities"},
                        "preview": {
                            "target_label": "丁",
                            "summary": "s",
                            "field_deltas": [],
                            "evidence_quotes": [],
                            "actionable": True,
                        },
                        "apply": {
                            "type": "create_entity",
                            "data": {"name": "丁", "entity_type": "Character"},
                        },
                        "status": "pending",
                    }
                ],
            )
            db.add(run)
            db.commit()
            db.refresh(run)
            results = apply_suggestions(db, run, ["sg_create_entity_w5"])
            assert results[0].success is True
            assert (
                db.query(WorldEntity)
                .filter(WorldEntity.novel_id == novel.id, WorldEntity.name == "丁")
                .first()
                is not None
            )
        finally:
            config_mod._settings_instance = prev

    def test_w6_systems_and_bootstrap_generate_not_gated(self, client, novel, db):
        prev = _set_writes_enabled(False)
        try:
            sys_resp = client.post(
                f"/api/novels/{novel.id}/world/systems",
                json={
                    "name": "未门闩体系",
                    "display_type": "list",
                    "data": {"items": []},
                },
            )
            assert sys_resp.status_code == 201, sys_resp.text
            assert (
                db.query(WorldSystem)
                .filter(WorldSystem.novel_id == novel.id, WorldSystem.name == "未门闩体系")
                .first()
                is not None
            )

            # bootstrap/generate remain callable (not entity/rel write handlers);
            # may return non-403 (validation/async/business). Prove gate code is absent.
            boot = client.post(f"/api/novels/{novel.id}/world/bootstrap", json={})
            assert boot.status_code != 403
            detail = boot.json().get("detail") if boot.headers.get("content-type", "").startswith("application/json") else None
            if isinstance(detail, dict):
                assert detail.get("code") != GATE_CODE

            gen = client.post(
                f"/api/novels/{novel.id}/world/generate",
                json={"text": "这是一段足够长的世界观设定文本用于验证门闩未扩展"},
            )
            assert gen.status_code != 403
            if gen.headers.get("content-type", "").startswith("application/json"):
                gdetail = gen.json().get("detail")
                if isinstance(gdetail, dict):
                    assert gdetail.get("code") != GATE_CODE
        finally:
            config_mod._settings_instance = prev
