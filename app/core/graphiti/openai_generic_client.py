"""OpenAIGenericClient shim for upstream graphiti-core (no native extra_body)."""

from __future__ import annotations

from typing import Any

from graphiti_core.llm_client.openai_generic_client import OpenAIGenericClient as _UpstreamOpenAIGenericClient


class _CompletionsProxy:
    def __init__(self, inner: Any, extra_body: dict[str, Any] | None) -> None:
        self._inner = inner
        self._extra_body = extra_body

    async def create(self, *args: Any, **kwargs: Any) -> Any:
        if self._extra_body:
            merged = dict(kwargs.get("extra_body") or {})
            merged.update(self._extra_body)
            kwargs["extra_body"] = merged
        return await self._inner.create(*args, **kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


class _ClientProxy:
    """Thin AsyncOpenAI proxy that injects extra_body into chat.completions.create."""

    def __init__(self, client: Any, extra_body: dict[str, Any] | None) -> None:
        self._client = client
        self.chat = type("ChatNS", (), {})()
        self.chat.completions = _CompletionsProxy(client.chat.completions, extra_body)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._client, name)


class OpenAIGenericClient(_UpstreamOpenAIGenericClient):
    """Upstream client + optional extra_body (thinking disable for local gateways).

    Defaults structured_output_mode to json_object: many OpenAI-compatible
    gateways (DeepSeek / Console Go) reject native json_schema response_format.
    """

    def __init__(
        self,
        config: Any = None,
        cache: bool = False,
        client: Any = None,
        extra_body: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        if client is not None and extra_body:
            client = _ClientProxy(client, extra_body)
        kwargs.setdefault("structured_output_mode", "json_object")
        super().__init__(config=config, cache=cache, client=client, **kwargs)
        self._extra_body = extra_body
