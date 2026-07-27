"""Copilot Graphiti 读路径远端真调 + API 级验收（plan §7.3 / §7.4）。

默认 CI 因 `-m 'not network'` 跳过。手动：

    set -a && source .env && set +a
    # 可选覆盖种子（默认探测 novel_* 中实体数最多的 group）
    # export COPILOT_GRAPH_LIVE_NOVEL_ID=1
    # export COPILOT_GRAPH_LIVE_ENTITY_UUID=...
    uv run --no-sync pytest tests/copilot/test_graph_read_live.py -m network -v

约定：
  - 只读生产 group ``novel_{id}``（与 Atlas 同真相）
  - 禁止写生产图；写隔离 group 本文件不使用
  - 6 yes：图谱停机用 close()/未初始化路径模拟，不强制真停容器
"""

from __future__ import annotations

import os
from unittest.mock import AsyncMock, MagicMock

import pytest
import pytest_asyncio
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import StaticPool, create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app.models import Novel, User

pytestmark = pytest.mark.network

ENTITY_UUID_DEFAULT = "9cdd3673-f6f8-402d-b8c9-8e97b506856c"
REL_UUID_DEFAULT = "ed6f27b2-413a-4365-be41-2a8f93b6c93d"


def _have_neo4j() -> bool:
    return bool(
        os.getenv("GRAPHITI_NEO4J_URL")
        and os.getenv("GRAPHITI_NEO4J_USER")
        and os.getenv("GRAPHITI_NEO4J_PASSWORD")
    )


def _reload_settings():
    from app.config import reload_settings

    return reload_settings()


@pytest_asyncio.fixture
async def live_svc():
    if not _have_neo4j():
        pytest.skip("需 GRAPHITI_NEO4J_URL/USER/PASSWORD")
    _reload_settings()
    from app.core.graphiti.service import GraphitiService

    svc = GraphitiService()
    await svc.initialize()
    yield svc
    await svc.close()


@pytest_asyncio.fixture
async def live_seed(live_svc):
    """解析只读种子：优先 env，否则选 novel_* 中 catalog 最大的 group。"""
    forced_id = os.getenv("COPILOT_GRAPH_LIVE_NOVEL_ID")
    if forced_id and forced_id.isdigit():
        novel_id = int(forced_id)
        group_id = f"novel_{novel_id}"
        catalog_page = await live_svc.list_graph_catalog(group_id, page_size=50)
        catalog = catalog_page.items
        if not catalog:
            pytest.skip(f"group {group_id} 无 Entity，换 COPILOT_GRAPH_LIVE_NOVEL_ID 或先入图")
    else:
        db = getattr(live_svc.graphiti.driver, "_database", None) or "neo4j"

        q = """
        MATCH (n:Entity)
        WHERE n.group_id STARTS WITH 'novel_'
        RETURN n.group_id AS group_id, count(*) AS c
        ORDER BY c DESC
        LIMIT 5
        """
        async with live_svc.graphiti.driver.session(database=db) as session:
            rows = await (await session.run(q)).data()
        if not rows:
            pytest.skip("Neo4j 无 novel_* Entity 数据")
        group_id = rows[0]["group_id"]
        novel_id = int(str(group_id).removeprefix("novel_"))
        catalog_page = await live_svc.list_graph_catalog(group_id, page_size=50)
        catalog = catalog_page.items

    entity_uuid = os.getenv("COPILOT_GRAPH_LIVE_ENTITY_UUID") or catalog[0]["uuid"]
    node = await live_svc.get_node_by_uuid(group_id, entity_uuid)
    if not node:
        entity_uuid = catalog[0]["uuid"]
        node = catalog[0]

    edges = await live_svc.list_graph_edges(group_id, entity_uuid, 20)
    rel_uuid = os.getenv("COPILOT_GRAPH_LIVE_REL_UUID")
    if not rel_uuid and edges:
        rel_uuid = edges[0]["uuid"]

    return {
        "novel_id": novel_id,
        "group_id": group_id,
        "entity_uuid": entity_uuid,
        "entity_name": node.get("name") or catalog[0].get("name") or "",
        "rel_uuid": rel_uuid,
        "catalog": catalog,
        "edges": edges,
    }


# ---------------------------------------------------------------------------
# §7.3 远端真调（只读 novel_{id}）
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_live_gateway_catalog_and_get_uuid(live_svc, live_seed):
    from app.core.copilot.graph_read import CopilotGraphReadGateway, normalize_graph_uuid

    gw = CopilotGraphReadGateway(live_seed["novel_id"], service=live_svc)
    entities = await gw.list_entities(50)
    assert entities, "生产 group 应有 catalog 实体"
    assert all(normalize_graph_uuid(e.id) for e in entities)

    got = await gw.get_entity(live_seed["entity_uuid"])
    assert got is not None
    assert got.id == live_seed["entity_uuid"]
    assert got.name == live_seed["entity_name"]


@pytest.mark.asyncio
async def test_live_gateway_search_and_neighborhood(live_svc, live_seed):
    from app.core.copilot.graph_read import CopilotGraphReadGateway, normalize_graph_uuid

    gw = CopilotGraphReadGateway(live_seed["novel_id"], service=live_svc)
    q = live_seed["entity_name"] or "实体"
    ent_views, rel_views = await gw.search(q, 10)
    assert ent_views or rel_views, "hybrid search 应对有图 group 返回命中"
    for v in ent_views:
        assert normalize_graph_uuid(v.id)

    nodes, edges = await gw.list_neighborhood(live_seed["entity_uuid"], 20)
    assert any(n.id == live_seed["entity_uuid"] for n in nodes)
    if live_seed["edges"]:
        assert edges, "中心有边时一跳 edges 不应为空"
        if live_seed["rel_uuid"]:
            rel = await gw.get_relationship(live_seed["rel_uuid"])
            assert rel is not None
            assert normalize_graph_uuid(rel.id) or rel.id == live_seed["rel_uuid"]


@pytest.mark.asyncio
async def test_live_tool_find_and_read_uuid(live_svc, live_seed, monkeypatch):
    """find/read 工具走真实 Gateway（注入 live service）。"""
    import json

    from app.core.copilot import research_tools
    from app.core.copilot.graph_read import CopilotGraphReadGateway, normalize_graph_uuid
    from app.core.copilot.scope import ScopeSnapshot
    from app.core.copilot.workspace import Workspace

    novel_id = live_seed["novel_id"]
    novel = Novel(
        id=novel_id,
        title="live",
        author="t",
        file_path="/tmp/live.txt",
        total_chapters=0,
        language="zh",
    )

    def _gw_factory(nid, service=None):
        return CopilotGraphReadGateway(nid, service=live_svc)

    monkeypatch.setattr(research_tools, "CopilotGraphReadGateway", _gw_factory)

    snapshot = ScopeSnapshot(
        novel=novel,
        novel_language="zh",
        entities=[],
        entities_by_id={},
        relationships=[],
        systems=[],
        attributes_by_entity={},
        draft_entities=[],
        draft_relationships=[],
        draft_systems=[],
    )
    workspace = Workspace()
    find_raw = await research_tools._tool_find(
        live_seed["entity_name"] or "虎",
        "world_rows",
        None,
        novel_id,
        novel,
        snapshot,
        workspace,
        "zh",
    )
    find_data = json.loads(find_raw)
    assert find_data["total_found"] > 0
    uuid_refs = [
        ref["id"]
        for pack in workspace.evidence_packs.values()
        for ref in pack.source_refs
        if ref.get("type") == "entity" and normalize_graph_uuid(ref.get("id"))
    ]
    assert uuid_refs, "find world_rows 的 source_refs 应为图谱 uuid"

    read_raw = await research_tools._tool_read(
        [{"type": "entity", "id": live_seed["entity_uuid"]}],
        None,
        novel_id,
        snapshot,
    )
    read_data = json.loads(read_raw)
    assert read_data["results"], "read 真 uuid 应命中"
    assert read_data["results"][0]["id"] == live_seed["entity_uuid"]
    assert normalize_graph_uuid(read_data["results"][0]["id"])

    legacy = json.loads(
        await research_tools._tool_read(
            [{"type": "entity", "id": 12345}],
            None,
            novel_id,
            snapshot,
        )
    )
    assert legacy["results"][0]["error"] == "legacy_ref_unsupported"


# ---------------------------------------------------------------------------
# §7.4 API 级：与图谱 HTTP 同 uuid；apply 门闩；停机失败可见
# ---------------------------------------------------------------------------


@pytest.fixture
def api_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


def _ensure_novel(api_db, novel_id: int) -> Novel:
    existing = api_db.get(Novel, novel_id)
    if existing:
        return existing
    n = Novel(
        id=novel_id,
        title=f"live-novel-{novel_id}",
        author="live",
        file_path=f"/tmp/live-{novel_id}.txt",
        total_chapters=0,
        language="zh",
    )
    api_db.add(n)
    api_db.commit()
    api_db.refresh(n)
    return n


def _build_world_app(api_db):
    from app.api import world
    from app.core.auth import get_current_user_or_default

    app = FastAPI()
    app.include_router(world.router)

    def _db():
        try:
            yield api_db
        finally:
            pass

    user = User(
        id=1,
        username="live",
        hashed_password="x",
        role="admin",
        is_active=True,
        generation_quota=999,
        feedback_submitted=False,
    )
    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user_or_default] = lambda: user
    return app


@pytest.mark.asyncio
async def test_live_api_catalog_matches_gateway_uuids(live_svc, live_seed, api_db, monkeypatch):
    """Atlas graph HTTP catalog 与 Copilot gateway 同 uuid（同真相）。

    使用 httpx ASGITransport，与 live_svc 同 event loop，避免 Neo4j driver 跨 loop。
    """
    from httpx import ASGITransport, AsyncClient

    from app.api import world
    from app.core.copilot.graph_read import CopilotGraphReadGateway

    novel_id = live_seed["novel_id"]
    _ensure_novel(api_db, novel_id)
    monkeypatch.setattr(world, "get_graphiti_service", lambda: live_svc)
    app = _build_world_app(api_db)

    gw = CopilotGraphReadGateway(novel_id, service=live_svc)
    # 与 HTTP catalog 单页（page_size=50）对齐，勿用 list_entities(500) 对单页做全集相等
    gw_ids = {e.id for e in await gw.list_entities(50)}

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        resp = await ac.get(f"/api/novels/{novel_id}/world/graph/catalog")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert isinstance(body, dict)
        assert set(body) >= {"items", "next_cursor", "has_more"}
        api_ids = {row["id"] for row in body["items"]}
        assert api_ids, "图谱 HTTP catalog 应非空"
        assert all(isinstance(i, str) for i in api_ids)
        assert live_seed["entity_uuid"] in api_ids
        assert live_seed["entity_uuid"] in gw_ids
        assert api_ids == gw_ids

        nodes = await ac.get(
            f"/api/novels/{novel_id}/world/graph/nodes",
            params={"center_uuid": live_seed["entity_uuid"]},
        )
        assert nodes.status_code == 200
        assert any(n["id"] == live_seed["entity_uuid"] for n in nodes.json())


@pytest.mark.asyncio
async def test_live_api_entity_write_still_gated(api_db, live_seed):
    """§7.4 entity 写门闩：默认关闭时创建实体应 403。"""
    from app.config import get_settings

    novel_id = live_seed["novel_id"]
    _ensure_novel(api_db, novel_id)
    settings = get_settings()
    if settings.world_entity_rel_writes_enabled:
        pytest.skip("写门闩已打开，跳过 403 断言")

    app = _build_world_app(api_db)
    with TestClient(app) as client:
        resp = client.post(
            f"/api/novels/{novel_id}/world/entities",
            json={
                "name": "live-should-block",
                "entity_type": "Other",
                "description": "gate",
                "aliases": [],
            },
        )
    assert resp.status_code == 403
    body = resp.json()
    detail = body.get("detail") or body
    assert "disabled" in str(detail).lower() or "world_entity_rel_writes_disabled" in str(detail)


@pytest.mark.asyncio
async def test_live_api_graph_down_fails_visibly(api_db, live_seed, monkeypatch):
    """§7.4 图谱不可用：不返回 200 空/脏 catalog（失败可见）。"""
    from app.api import world
    from app.core.graphiti.service import GraphitiServiceError

    novel_id = live_seed["novel_id"]
    _ensure_novel(api_db, novel_id)

    def _down():
        raise GraphitiServiceError("graphiti 未启用或连接已关闭")

    monkeypatch.setattr(world, "get_graphiti_service", _down)
    app = _build_world_app(api_db)
    with TestClient(app, raise_server_exceptions=False) as client:
        resp = client.get(f"/api/novels/{novel_id}/world/graph/catalog")
    assert resp.status_code == 503, resp.text
    assert resp.json()["detail"]["code"] == "graph_unavailable"
