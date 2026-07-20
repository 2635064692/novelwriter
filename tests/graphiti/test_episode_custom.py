"""Unit tests for plot add_episode_custom helpers (official graphiti-core port)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.graphiti.episode_custom import (
    create_vector_representation_embeddings,
    resolve_extracted_nodes_simple,
)
from graphiti_core.nodes import EntityNode


def test_resolve_extracted_nodes_simple_is_identity():
    n1 = EntityNode(name="A", group_id="g", labels=["Character"])
    n2 = EntityNode(name="B", group_id="g", labels=["Location"])
    nodes, uuid_map, dups = resolve_extracted_nodes_simple([n1, n2])
    assert nodes == [n1, n2]
    assert uuid_map == {}
    assert dups == []


@pytest.mark.asyncio
async def test_vector_representation_embeddings_prefer_attr():
    embedder = MagicMock()
    embedder.create_batch = AsyncMock(return_value=[[0.1], [0.2]])
    n1 = EntityNode(name="name-only", group_id="g", labels=["Entity"])
    n1.attributes = {"vector_representation": "泛化描述文本"}
    n2 = EntityNode(name="fallback-name", group_id="g", labels=["Entity"])
    n2.attributes = {}
    await create_vector_representation_embeddings(embedder, [n1, n2])
    embedder.create_batch.assert_awaited_once_with(["泛化描述文本", "fallback-name"])
    assert n1.name_embedding == [0.1]
    assert n2.name_embedding == [0.2]


@pytest.mark.asyncio
async def test_add_episode_custom_pipeline_order_and_no_history():
    from app.core.graphiti.episode_custom import add_episode_custom
    from datetime import datetime, timezone

    graphiti = MagicMock()
    graphiti.driver = MagicMock()
    graphiti.clients = MagicMock()
    graphiti.embedder = MagicMock()
    graphiti.llm_client = MagicMock()
    graphiti.store_raw_episode_content = True
    graphiti.max_coroutines = 1

    node = EntityNode(name="DriveX", group_id="hot_plot", labels=["Drive", "Entity"])
    node.attributes = {"vector_representation": "drive-vec"}

    extract_nodes = AsyncMock(return_value=([node], {node.uuid: [0]}))
    extract_edges = AsyncMock(return_value=[])
    resolve_edges = AsyncMock(return_value=([], [], []))
    extract_attrs = AsyncMock(return_value=[node])
    bulk = AsyncMock()
    embed_vec = AsyncMock()

    with (
        patch("app.core.graphiti.episode_custom.extract_nodes", extract_nodes),
        patch("app.core.graphiti.episode_custom.extract_edges", extract_edges),
        patch("app.core.graphiti.episode_custom.resolve_extracted_edges", resolve_edges),
        patch(
            "app.core.graphiti.episode_custom.extract_attributes_from_nodes",
            extract_attrs,
        ),
        patch(
            "app.core.graphiti.episode_custom.create_vector_representation_embeddings",
            embed_vec,
        ),
        patch("app.core.graphiti.episode_custom.add_nodes_and_edges_bulk", bulk),
        patch(
            "app.core.graphiti.episode_custom.build_episodic_edges",
            return_value=[],
        ),
    ):
        result = await add_episode_custom(
            graphiti,
            name="plot|1",
            episode_body='{"x":1}',
            source_description="plot",
            reference_time=datetime.now(timezone.utc),
            group_id="hot_plot",
            entity_types=None,
        )

    # no history context
    assert extract_nodes.await_args.args[2] == []
    assert extract_edges.await_args.args[3] == []
    assert extract_attrs.await_args.kwargs.get("previous_episodes") == [] or (
        len(extract_attrs.await_args.args) >= 4 and extract_attrs.await_args.args[3] == []
    )
    # simple resolve → uuid_map empty, edge pointers called with empty map via resolve path
    extract_edges.assert_awaited_once()
    embed_vec.assert_awaited_once()
    bulk.assert_awaited_once()
    assert result.nodes == [node]
    assert result.episode.name == "plot|1"
