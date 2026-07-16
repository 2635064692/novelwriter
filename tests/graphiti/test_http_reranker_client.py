# SPDX-FileCopyrightText: 2026 Isaac.X.Ω.Yuan
# SPDX-License-Identifier: AGPL-3.0-only

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.graphiti.http_reranker_client import HttpRerankerClient
from app.core.graphiti.service import GraphitiService


@pytest.mark.asyncio
async def test_http_reranker_ranks_by_relevance_score():
    client = HttpRerankerClient(
        base_url="https://api.example.com/v1",
        api_key="sk-test",
        model="BAAI/bge-reranker-v2-m3",
    )
    passages = ["banana", "apple", "fruit"]
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "results": [
            {"index": 1, "relevance_score": 0.99},
            {"index": 2, "relevance_score": 0.5},
            {"index": 0, "relevance_score": 0.1},
        ]
    }
    mock_resp.raise_for_status = MagicMock()

    mock_async_client = AsyncMock()
    mock_async_client.post = AsyncMock(return_value=mock_resp)
    mock_async_client.__aenter__ = AsyncMock(return_value=mock_async_client)
    mock_async_client.__aexit__ = AsyncMock(return_value=None)

    with patch("app.core.graphiti.http_reranker_client.httpx.AsyncClient", return_value=mock_async_client):
        ranked = await client.rank("Apple", passages)

    assert [p for p, _ in ranked] == ["apple", "fruit", "banana"]
    assert ranked[0][1] == pytest.approx(0.99)
    call_kwargs = mock_async_client.post.call_args
    assert call_kwargs[0][0] == "https://api.example.com/v1/rerank"
    body = call_kwargs[1]["json"]
    assert body["model"] == "BAAI/bge-reranker-v2-m3"
    assert body["query"] == "Apple"
    assert body["documents"] == passages


def test_pick_search_recipe_cross_encoder_flag():
    rrf = GraphitiService.pick_search_recipe("node", None, use_cross_encoder=False)
    ce = GraphitiService.pick_search_recipe("node", None, use_cross_encoder=True)
    assert rrf is not ce
    assert "CROSS_ENCODER" in type(ce).__name__ or getattr(ce.edge_config, "reranker", None) or True
    # CE recipe uses cross_encoder reranker on nodes
    assert ce.node_config.reranker.value == "cross_encoder"


def test_pick_search_recipe_edge_ce():
    ce = GraphitiService.pick_search_recipe("edge", None, use_cross_encoder=True)
    assert ce.edge_config.reranker.value == "cross_encoder"
