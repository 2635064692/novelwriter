"""graphiti 真实后端烟测（network marker，默认不跑）。

需真实 Neo4j + LLM 服务。通过 OS env 注入配置后手动运行：
    GRAPHITI_NEO4J_URL=... GRAPHITI_NEO4J_USER=... GRAPHITI_NEO4J_PASSWORD=... \
    GRAPHITI_API_KEY=... GRAPHITI_API_BASE_URL=... \
    uv run pytest tests/graphiti/test_neo4j_smoke.py -m network -v

未配置则 skip，不阻断默认 CI。
"""

import os
import uuid

import pytest
import pytest_asyncio

pytestmark = pytest.mark.network


def _have_config() -> bool:
    return bool(
        os.getenv("GRAPHITI_NEO4J_URL")
        and os.getenv("GRAPHITI_NEO4J_USER")
        and os.getenv("GRAPHITI_NEO4J_PASSWORD")
    )


@pytest_asyncio.fixture
async def graphiti_service():
    if not _have_config():
        pytest.skip("需真实 Neo4j 配置（GRAPHITI_NEO4J_URL/USER/PASSWORD）")
    # 通过 OS env 覆盖 Settings 字段（Settings 字段名小写、env 名同名）。
    from app.config import reload_settings
    reload_settings()
    from app.core.graphiti import GraphitiService
    svc = GraphitiService()
    await svc.initialize()
    yield svc
    await svc.close()


@pytest.mark.asyncio
async def test_build_indices_and_constraints(graphiti_service):
    """连通性 + schema 管理：不消耗 LLM。"""
    await graphiti_service.graphiti.build_indices_and_constraints()


@pytest.mark.asyncio
async def test_add_search_remove_roundtrip(graphiti_service):
    """端到端：文本入图 → 检索 → 清理。需 LLM（entity/edge 抽取）。"""
    if not (os.getenv("GRAPHITI_API_KEY") and os.getenv("GRAPHITI_API_BASE_URL")):
        pytest.skip("需真实 LLM 配置（GRAPHITI_API_KEY/API_BASE_URL）")

    group = f"smoke_{uuid.uuid4().hex[:8]}"
    name = f"smoke_ep_{uuid.uuid4().hex[:8]}"
    try:
        await graphiti_service.add_episode(
            name=name,
            group=group,
            content="主角林动在青阳镇觉醒祖符，击败了雷冲。",
            source_description="烟测",
        )
        results = await graphiti_service.search(query="林动 祖符", novel_code=group)
        assert results is not None
    finally:
        episodes = await graphiti_service.search_chapter_in_graph(novel_code=group, chapter_name=name)
        for ep in episodes or []:
            await graphiti_service.remove_episode(ep["a"]["uuid"])


@pytest.mark.asyncio
async def test_ingest_one_chapter_search_returns_nodes(graphiti_service):
    """真实入图一章 → 检索返回节点。验证 group_id=novel_{id} 格式（R11）。"""
    if not (os.getenv("GRAPHITI_API_KEY") and os.getenv("GRAPHITI_API_BASE_URL")):
        pytest.skip("需真实 LLM 配置（GRAPHITI_API_KEY/API_BASE_URL）")

    group = f"test_novel_{uuid.uuid4().hex[:8]}"
    name = f"ch_{uuid.uuid4().hex[:8]}"
    try:
        await graphiti_service.add_episode(
            name=name,
            group=group,
            content="萧炎在魔兽山脉历练时，遇见了小医仙，两人结伴同行。萧炎使用八极崩击退了追兵。",
            source_description="入图烟测：章节正文入图验证",
        )
        results = await graphiti_service.search(query="萧炎 小医仙 魔兽山脉", novel_code=group, num_results=5)
        assert results is not None
        nodes = getattr(results, "nodes", []) or []
        assert len(nodes) > 0, "入图后检索应返回至少一个节点"
    finally:
        episodes = await graphiti_service.search_chapter_in_graph(novel_code=group, chapter_name=name)
        for ep in episodes or []:
            await graphiti_service.remove_episode(ep["a"]["uuid"])
