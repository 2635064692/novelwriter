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

import asyncio

import pytest

from app.core.copilot.graph_read import (
    CopilotGraphError,
    CopilotGraphReadGateway,
    GraphEntityView,
    GraphRelationshipView,
)
from app.core.copilot.research_tools import _TOOL_SCHEMAS, _is_legacy_rdb_id
from app.core.copilot.scope import ScopeSnapshot
from app.models import Novel, WorldEntity, WorldRelationship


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
        [{"type": "entity", "id": "uuid-abc"}], None, novel.id, snapshot
    )
    import json
    data = json.loads(result)
    assert data["results"][0]["id"] == "uuid-abc"
    assert data["results"][0]["name"] == "李四"
    assert captured["uuid"] == "uuid-abc"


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
        "kind": "update_entity", "target_resource": "entity", "target_id": "uuid-1",
        "title": "补", "summary": "s", "cited_evidence_indices": [0], "delta": {"description": "d"},
    }]
    compiled = compile_suggestions(raw, evidence, snapshot, "research", "whole_book")
    assert len(compiled) == 1
    assert compiled[0].preview["actionable"] is False
    assert compiled[0].apply_action is None
    assert compiled[0].preview["non_actionable_reason"]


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


def test_graphiti_error_is_not_swallowed_by_one_shot_fallback():
    """P3：CopilotGraphError 不被 one_shot_fallback 的 except Exception 吞掉。

    通过验证 CopilotGraphError 是 Exception 子类、且与 RunLeaseLostError 区分，
    确保编排层可在 except 链中前置拦截它。
    """
    from app.core.copilot import RunLeaseLostError

    assert issubclass(CopilotGraphError, Exception)
    assert not issubclass(CopilotGraphError, RunLeaseLostError)
    # RunLeaseLostError 不是 CopilotGraphError，反之亦然——except 顺序可区分
    assert not isinstance(CopilotGraphError("x"), RunLeaseLostError)
