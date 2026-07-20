"""Copilot 测试共享 fixture。

entity/relationship 读主源已切 Graphiti 图谱（生产）。为让状态机/Appendix B 回归测试
聚焦 loop 语义而非真实图读，提供 fake async loader。图读契约测试模块不安装该替身，
直接覆盖生产 scope/gateway 路径。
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
        # 生产：draft entity/rel 恒空；systems 仍 RDB draft
        entities = []
        relationships = []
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
        # P4 whole_book：关系空；focus 剖面保留边
        if profile == "broad_exploration":
            relationships = []
        else:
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
        raw_focus = (context or {}).get("entity_uuid") or (context or {}).get("entity_id")
        focus_entity_id = raw_focus if isinstance(raw_focus, str) and raw_focus.strip() else None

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
        draft_entities=[],
        draft_relationships=[],
        draft_systems=[s for s in systems if s.status == "draft"],
        profile=profile,
        focus_variant=focus_variant,
        focus_entity_id=focus_entity_id,
    )


class _RdbBackedGateway:
    """测试替身：catalog/search 从 RDB WorldEntity 投影，模拟 Graphiti 读语义。"""

    def __init__(self, novel_id: int, db=None):
        self.novel_id = int(novel_id)
        self._db = db

    def _session(self):
        if self._db is not None:
            return self._db
        from app.database import SessionLocal

        return SessionLocal()

    async def list_entities(self, limit: int):
        from app.core.copilot.graph_read import GraphEntityView

        db = self._session()
        close = self._db is None
        try:
            rows = (
                db.query(WorldEntity)
                .filter(WorldEntity.novel_id == self.novel_id)
                .limit(limit)
                .all()
            )
            return [
                GraphEntityView(
                    id=str(e.id),
                    name=e.name or "",
                    entity_type=e.entity_type or "Other",
                    description=e.description or "",
                    aliases=list(e.aliases or []),
                )
                for e in rows
            ]
        finally:
            if close:
                db.close()

    async def search(self, query: str, limit: int):
        from app.core.copilot.graph_read import GraphEntityView, GraphRelationshipView

        q = (query or "").strip()
        db = self._session()
        close = self._db is None
        try:
            entities = (
                db.query(WorldEntity)
                .filter(WorldEntity.novel_id == self.novel_id)
                .limit(200)
                .all()
            )
            matched = []
            for e in entities:
                hay = "\n".join([e.name or "", *(e.aliases or []), e.description or ""])
                if not q or any(term and term in hay for term in q.replace("，", " ").split()):
                    matched.append(
                        GraphEntityView(
                            id=str(e.id),
                            name=e.name or "",
                            entity_type=e.entity_type or "Other",
                            description=e.description or "",
                            aliases=list(e.aliases or []),
                        )
                    )
            rels = (
                db.query(WorldRelationship)
                .filter(WorldRelationship.novel_id == self.novel_id)
                .limit(limit)
                .all()
            )
            rel_views = [
                GraphRelationshipView(
                    id=str(r.id),
                    source_id=str(r.source_id),
                    target_id=str(r.target_id),
                    label=r.label or "",
                    description=r.description or "",
                )
                for r in rels
            ] if q else []
            return matched[:limit], rel_views[:limit]
        finally:
            if close:
                db.close()

    async def get_entity(self, uuid: str):
        from app.core.copilot.graph_read import GraphEntityView

        db = self._session()
        close = self._db is None
        try:
            if str(uuid).isdigit():
                e = db.query(WorldEntity).filter(
                    WorldEntity.id == int(uuid), WorldEntity.novel_id == self.novel_id
                ).first()
            else:
                e = None
            if not e:
                return None
            return GraphEntityView(
                id=str(e.id),
                name=e.name or "",
                entity_type=e.entity_type or "Other",
                description=e.description or "",
                aliases=list(e.aliases or []),
            )
        finally:
            if close:
                db.close()

    async def get_relationship(self, uuid: str):
        return None

    async def list_neighborhood(self, center_uuid: str, limit: int):
        entities = await self.list_entities(limit)
        return entities, []

    def project_entity(self, view):
        from app.core.copilot.graph_read import CopilotGraphReadGateway

        return CopilotGraphReadGateway(self.novel_id).project_entity(view)

    def project_relationship(self, view):
        from app.core.copilot.graph_read import CopilotGraphReadGateway

        return CopilotGraphReadGateway(self.novel_id).project_relationship(view)


@pytest.fixture(autouse=True)
def _fake_graph_loader(monkeypatch, request):
    """Appendix B 等 loop 测试使用 RDB-backed 替身；图读契约测试走生产装载器。"""

    if request.node.path.name == "test_graph_read.py":
        yield
        return

    async def _fake_load(db, novel, mode, scope, context):
        return _build_snapshot_from_rdb(db, novel, mode, scope, context)

    def _gateway_factory(novel_id, service=None):
        # 绑定当前测试的 in-memory session，避免 SessionLocal 打到空库
        db = request.getfixturevalue("db") if "db" in request.fixturenames else None
        return _RdbBackedGateway(novel_id, db=db)

    import app.core.copilot as copilot_pkg
    import app.core.copilot.research_tools as research_tools_mod

    monkeypatch.setattr(copilot_pkg, "load_scope_snapshot", _fake_load)
    monkeypatch.setattr(research_tools_mod, "CopilotGraphReadGateway", _gateway_factory)
    yield
