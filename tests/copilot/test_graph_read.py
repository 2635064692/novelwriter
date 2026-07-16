# SPDX-FileCopyrightText: 2026 Isaac.X.Ω.Yuan
# SPDX-License-Identifier: AGPL-3.0-only

"""Copilot 图谱读路径回归（entity/relationship 主源切 Graphiti）。

覆盖：
  - GraphEntityView/RelationshipView → 瞬态 ORM 投影（.id=uuid，不入 session）
  - tool schema read.id = string
  - _tool_read legacy int → legacy_ref_unsupported（P1/P2）
  - suggestions entity/rel 卡片 actionable=false（P5）
  - CopilotGraphError 不被 one_shot_fallback 吞掉（P3）
"""

import pytest
from sqlalchemy import StaticPool, create_engine
from sqlalchemy.orm import sessionmaker

from app.core.copilot.graph_read import (
    CopilotGraphError,
    CopilotGraphReadGateway,
    GraphEntityView,
    GraphRelationshipView,
)
from app.core.copilot.research_tools import _TOOL_SCHEMAS, _is_legacy_rdb_id
from app.core.copilot.scope import ScopeSnapshot
from app.core.graphiti.service import GraphitiServiceError
from app.database import Base
from app.models import Novel, WorldEntity, WorldSystem

ENTITY_UUID = "550e8400-e29b-41d4-a716-446655440000"
RELATED_UUID = "550e8400-e29b-41d4-a716-446655440001"
RELATIONSHIP_UUID = "550e8400-e29b-41d4-a716-446655440002"
graph_engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
GraphTestingSessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=graph_engine,
)


@pytest.fixture
def graph_db():
    Base.metadata.create_all(bind=graph_engine)
    session = GraphTestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=graph_engine)


@pytest.fixture
def graph_novel(graph_db):
    novel = Novel(
        title="测试小说",
        author="测试",
        file_path="/tmp/graph-test.txt",
        total_chapters=0,
        language="zh",
    )
    graph_db.add(novel)
    graph_db.commit()
    graph_db.refresh(novel)
    return novel


@pytest.fixture
def graph_systems(graph_db, graph_novel):
    system = WorldSystem(
        novel_id=graph_novel.id,
        name="修行体系",
        display_type="hierarchy",
        description="宗门修行等级",
        constraints=[],
        status="confirmed",
        origin="manual",
    )
    graph_db.add(system)
    graph_db.commit()
    graph_db.refresh(system)
    return [system]


def _read_schema():
    return next(s for s in _TOOL_SCHEMAS if s["function"]["name"] == "read")


def test_read_tool_schema_id_is_string():
    id_field = (
        _read_schema()["function"]["parameters"]["properties"]["target_refs"]["items"]
        ["properties"]["id"]
    )
    assert id_field["type"] == "string"


@pytest.mark.parametrize(
    "value,expected",
    [
        (5, True),
        ("5", True),
        ("550e8400-e29b-41d4-a716-446655440000", False),
        ("abc-uuid", False),
        (True, False),  # bool 不是 legacy id
    ],
)
def test_is_legacy_rdb_id(value, expected):
    assert _is_legacy_rdb_id(value) is expected


def test_gateway_projection_yields_uuid_id_transient_entity():
    gw = CopilotGraphReadGateway(7)
    view = GraphEntityView(id="ent-uuid-1", name="张三", entity_type="Character", description="主角")
    entity = gw.project_entity(view)
    assert entity.id == "ent-uuid-1"
    assert entity.novel_id == 7
    assert entity.status == "confirmed"
    # 瞬态：未挂会话（不入 session、不 flush）
    import sqlalchemy
    assert sqlalchemy.inspect(entity).transient


def test_gateway_projection_relationship_uuid_endpoints():
    gw = CopilotGraphReadGateway(7)
    view = GraphRelationshipView(id="rel-uuid", source_id="src-uuid", target_id="tgt-uuid", label="knows")
    rel = gw.project_relationship(view)
    assert rel.id == "rel-uuid"
    assert rel.source_id == "src-uuid"
    assert rel.target_id == "tgt-uuid"


def _bare_snapshot(novel, entities=None, relationships=None):
    ents = entities or []
    return ScopeSnapshot(
        novel=novel,
        novel_language="zh",
        entities=ents,
        entities_by_id={e.id: e for e in ents},
        relationships=relationships or [],
        systems=[],
        attributes_by_entity={},
        draft_entities=[],
        draft_relationships=[],
        draft_systems=[],
    )


async def test_tool_read_legacy_int_entity_rejected():
    novel = Novel(id=1, title="t", language="zh")
    snapshot = _bare_snapshot(novel)
    from app.core.copilot.research_tools import _tool_read
    result = await _tool_read([{"type": "entity", "id": 99}], None, novel.id, snapshot)
    import json
    data = json.loads(result)
    assert data["results"][0]["error"] == "legacy_ref_unsupported"


async def test_tool_read_uuid_entity_uses_gateway(monkeypatch):
    """uuid entity 走 gateway；mock gateway 返回 view 后投影。"""
    novel = Novel(id=1, title="t", language="zh")
    snapshot = _bare_snapshot(novel)
    from app.core.copilot import research_tools

    captured = {}

    class FakeGateway:
        def __init__(self, novel_id):
            pass

        async def get_entity(self, uuid):
            captured["uuid"] = uuid
            return GraphEntityView(id=uuid, name="李四", entity_type="Character", description="反派")

        def project_entity(self, view):
            return CopilotGraphReadGateway(1).project_entity(view)

        async def get_relationship(self, uuid):
            return None

        def project_relationship(self, view):
            return None

    monkeypatch.setattr(research_tools, "CopilotGraphReadGateway", FakeGateway)
    result = await research_tools._tool_read(
        [{"type": "entity", "id": ENTITY_UUID}], None, novel.id, snapshot
    )
    import json
    data = json.loads(result)
    assert data["results"][0]["id"] == ENTITY_UUID
    assert data["results"][0]["name"] == "李四"
    assert captured["uuid"] == ENTITY_UUID


@pytest.mark.parametrize("ref_id", ["abc-uuid", "", None, {}, True])
async def test_tool_read_malformed_graph_id_returns_invalid_ref(ref_id):
    novel = Novel(id=1, title="t", language="zh")
    snapshot = _bare_snapshot(novel)
    from app.core.copilot.research_tools import _tool_read

    result = await _tool_read([{"type": "entity", "id": ref_id}], None, novel.id, snapshot)
    import json

    data = json.loads(result)
    assert data["results"][0]["error"] == "invalid_ref"


def test_suggestion_entity_card_non_actionable():
    """P5：entity/relationship 卡片恒 non-actionable。"""
    from app.core.copilot.suggestions import compile_suggestions
    from app.core.copilot import EvidenceItem

    novel = Novel(id=1, title="t", language="zh")
    snapshot = _bare_snapshot(novel)
    evidence = [
        EvidenceItem(
            evidence_id="ev_0", source_type="chapter_excerpt", source_ref={"chapter_id": 1},
            title="c", excerpt="x", why_relevant="y",
        )
    ]
    raw = [{
        "kind": "update_entity", "target_resource": "entity", "target_id": ENTITY_UUID,
        "title": "补", "summary": "s", "cited_evidence_indices": [0], "delta": {"description": "d"},
    }]
    compiled = compile_suggestions(raw, evidence, snapshot, "research", "whole_book")
    assert len(compiled) == 1
    assert compiled[0].preview["actionable"] is False
    assert compiled[0].apply_action is None
    assert compiled[0].preview["non_actionable_reason"]
    assert compiled[0].target["resource_id"] == ENTITY_UUID
    assert compiled[0].target["entity_id"] == ENTITY_UUID
    from app.schemas import CopilotSuggestionTargetResponse

    response_target = CopilotSuggestionTargetResponse.model_validate(compiled[0].target)
    assert response_target.resource_id == ENTITY_UUID


def test_suggestion_relationship_card_non_actionable():
    from app.core.copilot.suggestions import compile_suggestions

    novel = Novel(id=1, title="t", language="zh")
    snapshot = _bare_snapshot(novel)
    raw = [{
        "kind": "create_relationship", "target_resource": "relationship",
        "title": "n", "summary": "s", "delta": {"label": "knows"},
    }]
    compiled = compile_suggestions(raw, [], snapshot, "research", "whole_book")
    assert compiled[0].preview["actionable"] is False


@pytest.mark.parametrize("method_name", ["list_entities", "list_neighborhood"])
async def test_gateway_service_acquisition_failure_is_copilot_graph_error(
    monkeypatch,
    method_name,
):
    import app.core.copilot.graph_read as graph_read

    def fail_service():
        raise GraphitiServiceError("graphiti disabled")

    monkeypatch.setattr(graph_read, "get_graphiti_service", fail_service)
    gateway = CopilotGraphReadGateway(1)

    with pytest.raises(CopilotGraphError):
        if method_name == "list_entities":
            await gateway.list_entities(10)
        else:
            await gateway.list_neighborhood(ENTITY_UUID, 10)


async def test_find_world_rows_uses_gateway_search(monkeypatch):
    """find world_rows 必须 await Gateway.search，不扫 RDB WorldEntity。"""
    from app.core.copilot import research_tools
    from app.core.copilot.workspace import Workspace

    novel = Novel(id=1, title="t", language="zh")
    snapshot = _bare_snapshot(novel)
    called: dict = {}

    class FakeGateway:
        def __init__(self, novel_id):
            called["novel_id"] = novel_id

        async def search(self, query, limit):
            called["query"] = query
            called["limit"] = limit
            return (
                [GraphEntityView(id="u1", name="张三", entity_type="Character", description="d")],
                [GraphRelationshipView(id="r1", source_id="u1", target_id="u2", label="knows")],
            )

        async def get_entity(self, uuid):
            if uuid == "u2":
                return GraphEntityView(id="u2", name="李四", entity_type="Character")
            return None

        def project_entity(self, view):
            return CopilotGraphReadGateway(1).project_entity(view)

        def project_relationship(self, view):
            return CopilotGraphReadGateway(1).project_relationship(view)

    monkeypatch.setattr(research_tools, "CopilotGraphReadGateway", FakeGateway)
    workspace = Workspace()
    raw = await research_tools._tool_find(
        "张三", "world_rows", None, 1, novel, snapshot, workspace, "zh"
    )
    import json
    data = json.loads(raw)
    assert called["query"] == "张三"
    assert data["total_found"] >= 1
    assert any(
        ref.get("id") == "u1"
        for pack in workspace.evidence_packs.values()
        for ref in pack.source_refs
        if ref.get("type") == "entity"
    )


async def test_gateway_search_empty_query_catalog_only():
    class Svc:
        async def list_graph_catalog(self, group_id, limit):
            return [{"uuid": ENTITY_UUID, "name": "甲", "labels": ["Entity", "Character"], "summary": ""}]

    gw = CopilotGraphReadGateway(1, service=Svc())  # type: ignore[arg-type]
    ents, rels = await gw.search("", 10)
    assert len(ents) == 1
    assert rels == []


async def test_gateway_search_dual_calls_node_and_edge_modes():
    modes: list[str] = []

    class Svc:
        async def search(self, **kwargs):
            modes.append(kwargs.get("mode", ""))
            return type("SR", (), {"nodes": [], "edges": []})()

    gw = CopilotGraphReadGateway(1, service=Svc())  # type: ignore[arg-type]
    await gw.search("虎啸", 12)
    assert modes.count("node") == 1
    assert modes.count("edge") == 1


async def test_gateway_dual_failure_raises_copilot_graph_error():
    class Svc:
        async def search(self, **kwargs):
            raise GraphitiServiceError("down")

    gw = CopilotGraphReadGateway(1, service=Svc())  # type: ignore[arg-type]
    with pytest.raises(CopilotGraphError):
        await gw.search("q", 5)


async def test_find_recall_guard_drops_unrelated_without_forced_keepalive(monkeypatch):
    from app.core.copilot import research_tools
    from app.core.copilot.workspace import Workspace

    novel = Novel(id=1, title="t", language="zh")
    snapshot = _bare_snapshot(novel)

    class FakeGateway:
        def __init__(self, novel_id):
            pass

        async def search(self, query, limit):
            return (
                [
                    GraphEntityView(id="hit", name="虎啸", entity_type="Character", description="主角"),
                    GraphEntityView(id="noise", name="无关技能", entity_type="Skill", description="旁支"),
                    GraphEntityView(id="noise2", name="另一旁支", entity_type="Other", description="x"),
                    GraphEntityView(id="noise3", name="再旁支", entity_type="Other", description="y"),
                ],
                [],
            )

        async def get_entity(self, uuid):
            return None

        def project_entity(self, view):
            return CopilotGraphReadGateway(1).project_entity(view)

        def project_relationship(self, view):
            return CopilotGraphReadGateway(1).project_relationship(view)

    monkeypatch.setattr(research_tools, "CopilotGraphReadGateway", FakeGateway)
    workspace = Workspace()
    await research_tools._tool_find(
        "虎啸", "world_rows", None, 1, novel, snapshot, workspace, "zh"
    )
    ent_ids = [
        ref.get("id")
        for pack in workspace.evidence_packs.values()
        for ref in pack.source_refs
        if ref.get("type") == "entity"
    ]
    assert "hit" in ent_ids
    # fallback allows up to 2 non-lexical; total entity packs ≤ 5; noise3 may drop
    assert len([i for i in ent_ids if i != "hit"]) <= 2


async def test_find_hydrates_edge_endpoint_for_lexical(monkeypatch):
    from app.core.copilot import research_tools
    from app.core.copilot.workspace import Workspace

    novel = Novel(id=1, title="t", language="zh")
    snapshot = _bare_snapshot(novel)

    class FakeGateway:
        def __init__(self, novel_id):
            pass

        async def search(self, query, limit):
            return (
                [],
                [
                    GraphRelationshipView(
                        id="r1",
                        source_id="e1",
                        target_id="e2",
                        label="友",
                        description="无关事实",
                    )
                ],
            )

        async def get_entity(self, uuid):
            if uuid == "e1":
                return GraphEntityView(id="e1", name="虎啸")
            if uuid == "e2":
                return GraphEntityView(id="e2", name="白虎岭")
            return None

        def project_entity(self, view):
            return CopilotGraphReadGateway(1).project_entity(view)

        def project_relationship(self, view):
            return CopilotGraphReadGateway(1).project_relationship(view)

    monkeypatch.setattr(research_tools, "CopilotGraphReadGateway", FakeGateway)
    workspace = Workspace()
    await research_tools._tool_find(
        "虎啸", "world_rows", None, 1, novel, snapshot, workspace, "zh"
    )
    rel_packs = [
        p
        for p in workspace.evidence_packs.values()
        if any(r.get("type") == "relationship" for r in p.source_refs)
    ]
    assert rel_packs
    assert "虎啸" in rel_packs[0].preview_excerpt


async def test_execute_copilot_run_does_not_one_shot_graph_error(
    graph_db,
    graph_novel,
    monkeypatch,
):
    """P3：真实编排分支遇 CopilotGraphError 时 run 失败且不调用 one-shot。"""
    import app.core.copilot as copilot_pkg
    import app.database as database

    session, _ = copilot_pkg.open_or_reuse_session(
        graph_db, graph_novel.id, 1, "research", "whole_book", None, "zh", ""
    )
    run = copilot_pkg.create_run(graph_db, session, 1, "测试图失败")
    one_shot_called = False

    async def fake_load(*args, **kwargs):
        return _bare_snapshot(graph_novel)

    async def fail_tool_loop(*args, **kwargs):
        raise CopilotGraphError("graph unavailable")

    async def fake_one_shot(*args, **kwargs):
        nonlocal one_shot_called
        one_shot_called = True
        return {"answer": "unexpected", "suggestions": []}, []

    monkeypatch.setattr(copilot_pkg, "load_scope_snapshot", fake_load)
    monkeypatch.setattr(copilot_pkg, "_run_tool_loop", fail_tool_loop)
    monkeypatch.setattr(copilot_pkg, "_run_one_shot", fake_one_shot)
    monkeypatch.setattr(database, "SessionLocal", lambda: graph_db)
    monkeypatch.setattr(graph_db, "close", lambda: None)

    await copilot_pkg.execute_copilot_run(run.run_id, graph_novel.id, 1, None)

    graph_db.refresh(run)
    assert run.status == "error"
    assert one_shot_called is False


class FakeScopeGateway:
    catalog_calls = 0
    neighborhood_calls = 0

    def __init__(self, novel_id):
        self._gateway = CopilotGraphReadGateway(novel_id, service=object())

    async def list_entities(self, limit):
        type(self).catalog_calls += 1
        return [GraphEntityView(id=ENTITY_UUID, name="张三", entity_type="Character")]

    async def list_neighborhood(self, center_uuid, limit):
        type(self).neighborhood_calls += 1
        return (
            [
                GraphEntityView(id=center_uuid, name="张三", entity_type="Character"),
                GraphEntityView(id=RELATED_UUID, name="李四", entity_type="Character"),
            ],
            [
                GraphRelationshipView(
                    id=RELATIONSHIP_UUID,
                    source_id=center_uuid,
                    target_id=RELATED_UUID,
                    label="认识",
                )
            ],
        )

    def project_entity(self, view):
        return self._gateway.project_entity(view)

    def project_relationship(self, view):
        return self._gateway.project_relationship(view)


async def test_numeric_focus_degrades_to_catalog_and_keeps_systems(
    graph_db,
    graph_novel,
    graph_systems,
    monkeypatch,
):
    import app.core.copilot.scope as scope

    FakeScopeGateway.catalog_calls = 0
    FakeScopeGateway.neighborhood_calls = 0
    monkeypatch.setattr(scope, "CopilotGraphReadGateway", FakeScopeGateway)

    snapshot = await scope.load_scope_snapshot(
        graph_db,
        graph_novel,
        "current_entity",
        "current_entity",
        {"entity_id": 123},
    )

    assert snapshot.profile == "broad_exploration"
    assert snapshot.focus_variant == "whole_book"
    assert snapshot.focus_entity_id is None
    assert [entity.id for entity in snapshot.entities] == [ENTITY_UUID]
    assert snapshot.systems
    assert FakeScopeGateway.catalog_calls == 1
    assert FakeScopeGateway.neighborhood_calls == 0


async def test_uuid_focus_loads_one_hop_systems_and_uuid_evidence(
    graph_db,
    graph_novel,
    graph_systems,
    monkeypatch,
):
    import app.core.copilot.scope as scope

    FakeScopeGateway.catalog_calls = 0
    FakeScopeGateway.neighborhood_calls = 0
    monkeypatch.setattr(scope, "CopilotGraphReadGateway", FakeScopeGateway)

    snapshot = await scope.load_scope_snapshot(
        graph_db,
        graph_novel,
        "current_entity",
        "current_entity",
        {"entity_uuid": ENTITY_UUID, "entity_id": 123},
    )
    evidence = scope.gather_evidence(
        graph_db,
        graph_novel,
        snapshot,
        {"entity_uuid": ENTITY_UUID, "entity_id": 123},
    )

    assert snapshot.profile == "focused_research"
    assert snapshot.focus_entity_id == ENTITY_UUID
    assert snapshot.systems
    assert FakeScopeGateway.catalog_calls == 0
    assert FakeScopeGateway.neighborhood_calls == 1
    entity_evidence = next(item for item in evidence if item.source_type == "world_entity")
    relationship_evidence = next(
        item for item in evidence if item.source_type == "world_relationship"
    )
    assert entity_evidence.source_refs == [{"type": "entity", "id": ENTITY_UUID}]
    assert relationship_evidence.source_refs == [
        {"type": "relationship", "id": RELATIONSHIP_UUID}
    ]


def test_window_index_candidate_names_from_snapshot_entities():
    """window 名表来自 snapshot.entities（catalog 投影），无则退回 query。"""
    novel = Novel(id=1, title="t", language="zh")
    entity = WorldEntity(
        id="uuid-win",
        novel_id=1,
        name="窗口角色",
        entity_type="Character",
        description="",
        aliases=[],
        status="confirmed",
        origin="worldgen",
    )
    snapshot = _bare_snapshot(novel, entities=[entity])
    # 无 fresh window index → 空 packs，但候选构建路径不依赖 RDB
    packs = __import__(
        "app.core.copilot.research_tools", fromlist=["_find_from_window_index"]
    )._find_from_window_index("窗口", None, 1, novel, snapshot)
    assert packs == []
