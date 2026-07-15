"""Copilot 测试共享 fixture。

entity/relationship 读主源已切 Graphiti 图谱（生产）。为让状态机/降级/Appendix B
回归测试聚焦 loop 语义而非真实图读，提供 fake async loader：从 RDB 读真实 fixture
实体构造 ScopeSnapshot，复刻旧装载行为（含 profile/focus 派生），使既有断言无需改动。
"""

from __future__ import annotations

import pytest

from app.core.copilot.scope import (
    MAX_SCOPE_ENTITIES,
    MAX_SCOPE_RELATIONSHIPS,
    MAX_SCOPE_SYSTEMS,
    ScopeSnapshot,
    _load_attributes_for_entities,
    derive_focus_variant,
    derive_runtime_profile,
)
from app.models import WorldEntity, WorldRelationship, WorldSystem


def _build_snapshot_from_rdb(db, novel, mode, scope, context) -> ScopeSnapshot:
    profile = derive_runtime_profile(mode, scope, context)
    focus_variant = derive_focus_variant(mode, scope, context)
    novel_id = novel.id

    if profile == "draft_governance":
        entities = (
            db.query(WorldEntity)
            .filter(WorldEntity.novel_id == novel_id, WorldEntity.status == "draft")
            .limit(MAX_SCOPE_ENTITIES)
            .all()
        )
        relationships = (
            db.query(WorldRelationship)
            .filter(WorldRelationship.novel_id == novel_id, WorldRelationship.status == "draft")
            .limit(MAX_SCOPE_RELATIONSHIPS)
            .all()
        )
        systems = (
            db.query(WorldSystem)
            .filter(WorldSystem.novel_id == novel_id, WorldSystem.status == "draft")
            .limit(MAX_SCOPE_SYSTEMS)
            .all()
        )
        focus_entity_id = None
    else:
        entities = (
            db.query(WorldEntity)
            .filter(WorldEntity.novel_id == novel_id)
            .limit(MAX_SCOPE_ENTITIES)
            .all()
        )
        relationships = (
            db.query(WorldRelationship)
            .filter(WorldRelationship.novel_id == novel_id)
            .limit(MAX_SCOPE_RELATIONSHIPS)
            .all()
        )
        systems = (
            db.query(WorldSystem)
            .filter(WorldSystem.novel_id == novel_id)
            .limit(MAX_SCOPE_SYSTEMS)
            .all()
        )
        focus_entity_id = None

    entities_by_id = {entity.id: entity for entity in entities}
    attributes_by_entity = _load_attributes_for_entities(db, [entity.id for entity in entities])
    return ScopeSnapshot(
        novel=novel,
        novel_language=novel.language or "zh",
        entities=entities,
        entities_by_id=entities_by_id,
        relationships=relationships,
        systems=systems,
        attributes_by_entity=attributes_by_entity,
        draft_entities=[e for e in entities if e.status == "draft"],
        draft_relationships=[r for r in relationships if r.status == "draft"],
        draft_systems=[s for s in systems if s.status == "draft"],
        profile=profile,
        focus_variant=focus_variant,
        focus_entity_id=focus_entity_id,
    )


@pytest.fixture(autouse=True)
def _fake_graph_loader(monkeypatch):
    """用 RDB-backed async loader 替换图谱装载，避免测试依赖真实 Graphiti。"""

    async def _fake_load(db, novel, mode, scope, context):
        return _build_snapshot_from_rdb(db, novel, mode, scope, context)

    import app.core.copilot as copilot_pkg

    monkeypatch.setattr(copilot_pkg, "load_scope_snapshot", _fake_load)
    yield
