# SPDX-FileCopyrightText: 2026 Isaac.X.Ω.Yuan
# SPDX-License-Identifier: AGPL-3.0-only

"""HTTP CrossEncoderClient for SiliconFlow / OneAPI-style POST /v1/rerank."""

from __future__ import annotations

import logging
from typing import Any

import httpx
from graphiti_core.cross_encoder.client import CrossEncoderClient

logger = logging.getLogger(__name__)


class HttpRerankerClient(CrossEncoderClient):
    """Rerank via OpenAPI-compatible ``POST {base}/rerank`` (SiliconFlow schema).

    Request::
        {"model", "query", "documents": [...], "top_n"?, "return_documents"?}

    Response::
        {"results": [{"index": int, "relevance_score": float, ...}, ...]}
    """

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str = "BAAI/bge-reranker-v2-m3",
        timeout: float = 30.0,
    ) -> None:
        self.base_url = (base_url or "").rstrip("/")
        self.api_key = api_key or ""
        self.model = model
        self.timeout = timeout
        if not self.base_url:
            raise ValueError("HttpRerankerClient requires base_url")
        if not self.api_key:
            raise ValueError("HttpRerankerClient requires api_key")

    def _endpoint(self) -> str:
        # base may be https://host/v1 or https://host/v1/
        if self.base_url.endswith("/rerank"):
            return self.base_url
        return f"{self.base_url}/rerank"

    async def rank(self, query: str, passages: list[str]) -> list[tuple[str, float]]:
        if not passages:
            return []

        payload: dict[str, Any] = {
            "model": self.model,
            "query": query,
            "documents": list(passages),
            "top_n": len(passages),
            "return_documents": False,
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(self._endpoint(), json=payload, headers=headers)
            if response.status_code >= 400:
                logger.error(
                    "rerank HTTP %s: %s",
                    response.status_code,
                    (response.text or "")[:300],
                )
                response.raise_for_status()
            data = response.json()

        results = data.get("results") or []
        scored: list[tuple[str, float]] = []
        for item in results:
            try:
                idx = int(item["index"])
                score = float(item.get("relevance_score", item.get("score", 0.0)))
            except (KeyError, TypeError, ValueError):
                continue
            if 0 <= idx < len(passages):
                scored.append((passages[idx], score))

        # Fallback: if API returned nothing usable, preserve original order with 0 scores
        if not scored:
            logger.warning("rerank returned no usable scores; keeping input order")
            return [(p, 0.0) for p in passages]

        scored.sort(key=lambda x: x[1], reverse=True)
        # Append any passages missing from API response (stable tail)
        seen = {p for p, _ in scored}
        for p in passages:
            if p not in seen:
                scored.append((p, 0.0))
        return scored
