# SPDX-FileCopyrightText: 2026 Isaac.X.Ω.Yuan
# SPDX-License-Identifier: AGPL-3.0-only

"""Dagster resources for the Graphiti chapter-ingest workflow.

This module keeps the Graphiti workflow self-contained inside ``dagster_pipeline``:
chapter loading is abstracted behind a resource seam, LLM extraction is wrapped
in a synchronous Dagster-friendly resource, and Graphiti ingestion is decoupled
from extraction so raw payloads are preserved for diagnostics.
"""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field
from typing import Any, Callable, ClassVar

from dagster import ConfigurableResource
from pydantic import PrivateAttr
from sqlalchemy.orm import sessionmaker

from app.config import get_settings, reload_settings
from app.core.ai_client import ai_client, build_thinking_extra_body
from app.core.graphiti import GraphitiService
from app.core.graphiti.triplet_write import (
    add_extracted_triplets,
    remove_exist_triplet_episode,
)


@dataclass(slots=True, frozen=True)
class GraphitiChapterInput:
    novel_id: int
    chapter_id: int
    chapter_number: int
    title: str
    content: str


class GraphitiChapterSource(ConfigurableResource):
    """Base chapter source for the Graphiti ingest workflow."""

    def load(
        self, *, novel_id: int | None = None, chapter_number: int | None = None
    ) -> list[GraphitiChapterInput]:
        raise NotImplementedError


class InMemoryGraphitiChapterSource(GraphitiChapterSource):
    """Self-contained graphiti chapter source used by unit tests and examples."""

    chapters: list[dict[str, Any]]

    def load(
        self, *, novel_id: int | None = None, chapter_number: int | None = None
    ) -> list[GraphitiChapterInput]:
        loaded: list[GraphitiChapterInput] = []
        target_chapter_number = chapter_number
        for index, row in enumerate(self.chapters, start=1):
            content = str((row or {}).get("content") or "")
            if not content.strip():
                continue
            chapter_id = int((row or {}).get("chapter_id") or index)
            row_chapter_number = int((row or {}).get("chapter_number") or chapter_id)
            item = GraphitiChapterInput(
                novel_id=int((row or {}).get("novel_id") or 1),
                chapter_id=chapter_id,
                chapter_number=row_chapter_number,
                title=str((row or {}).get("title") or ""),
                content=content,
            )
            if novel_id is not None and item.novel_id != int(novel_id):
                continue
            if (
                target_chapter_number is not None
                and item.chapter_number != int(target_chapter_number)
            ):
                continue
            loaded.append(
                item
            )
        return loaded


class SessionFactoryGraphitiChapterSource(GraphitiChapterSource):
    """DB-backed chapter source for the Graphiti ingest workflow."""

    novel_id: int
    chapter_number: int | None = None
    chapter_id: int | None = None
    _session_factory: Any = PrivateAttr(default=None)

    def setup_for_execution(self, context) -> None:  # noqa: ARG002
        if self._session_factory is None:
            from app.database import SessionLocal

            self._session_factory = SessionLocal

    def load(
        self, *, novel_id: int | None = None, chapter_number: int | None = None
    ) -> list[GraphitiChapterInput]:
        from app.models import Chapter

        if self._session_factory is None:
            self.setup_for_execution(None)
        db = self._session_factory()
        try:
            query = (
                db.query(
                    Chapter.id,
                    Chapter.novel_id,
                    Chapter.chapter_number,
                    Chapter.title,
                    Chapter.content,
                )
                .filter(Chapter.novel_id == int(novel_id or self.novel_id))
                .order_by(Chapter.chapter_number.asc())
            )
            target_chapter = chapter_number if chapter_number is not None else self.chapter_number
            if target_chapter is not None:
                query = query.filter(Chapter.chapter_number == int(target_chapter))
            if self.chapter_id is not None:
                query = query.filter(Chapter.id == self.chapter_id)

            rows = query.all()
            return [
                GraphitiChapterInput(
                    novel_id=int(novel_id),
                    chapter_id=int(chapter_id),
                    chapter_number=int(chapter_number),
                    title=title or "",
                    content=content or "",
                )
                for chapter_id, novel_id, chapter_number, title, content in rows
                if (content or "").strip()
            ]
        finally:
            db.close()


class GraphitiEpisodeWriter(ConfigurableResource):
    """Base writer resource for Graphiti episode ingestion."""

    source_description: str = "章节内容文本提取"

    def ingest_episode(
        self,
        *,
        name: str,
        group: str,
        content: str,
        source_description: str | None = None,
    ) -> str:
        raise NotImplementedError

    def ingest_graph_payload(
        self,
        *,
        name: str,
        group: str,
        payload: dict[str, Any],
        source_description: str | None = None,
    ) -> str:
        raise NotImplementedError

    def delete_episode(self, *, name: str, group: str) -> str:
        """Remove episodes for group+name (same R7 delete as pre-ingest)."""
        raise NotImplementedError

    def model_name(self) -> str:
        raise NotImplementedError


class InMemoryGraphitiEpisodeWriter(GraphitiEpisodeWriter):
    """Test writer that records requested ingests without external services."""

    writes: ClassVar[list[dict[str, Any]]] = []
    deletes: ClassVar[list[dict[str, Any]]] = []

    def ingest_episode(
        self,
        *,
        name: str,
        group: str,
        content: str,
        source_description: str | None = None,
    ) -> str:
        payload = {
            "name": name,
            "group": group,
            "content": content,
            "source_description": source_description or self.source_description,
        }
        type(self).writes.append(payload)
        return f"ingested:{group}:{name}"

    def ingest_graph_payload(
        self,
        *,
        name: str,
        group: str,
        payload: dict[str, Any],
        source_description: str | None = None,
    ) -> str:
        type(self).writes.append(
            {
                "name": name,
                "group": group,
                "payload": payload,
                "source_description": source_description or self.source_description,
                "kind": "graph_payload",
            }
        )
        return f"ingested-graph:{group}:{name}"

    def delete_episode(self, *, name: str, group: str) -> str:
        type(self).deletes.append({"name": name, "group": group})
        return f"deleted:{group}:{name}"

    def model_name(self) -> str:
        return "in-memory"


class LiveGraphitiEpisodeWriter(GraphitiEpisodeWriter):
    """Dagster-friendly synchronous wrapper around ``GraphitiService``."""

    _service: GraphitiService | None = PrivateAttr(default=None)
    _model_name: str = PrivateAttr(default="")
    _loop: asyncio.AbstractEventLoop | None = PrivateAttr(default=None)

    def setup_for_execution(self, context) -> None:  # noqa: ARG002 - Dagster hook signature
        settings = reload_settings()
        self._model_name = settings.graphiti_llm_model
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        service = GraphitiService()
        self._loop.run_until_complete(service.initialize())
        self._service = service

    def teardown_after_execution(self, context) -> None:  # noqa: ARG002 - Dagster hook signature
        try:
            if self._service is not None and self._loop is not None:
                self._loop.run_until_complete(self._service.close())
        finally:
            self._service = None
            if self._loop is not None:
                self._loop.close()
                self._loop = None
            asyncio.set_event_loop(None)

    def ingest_episode(
        self,
        *,
        name: str,
        group: str,
        content: str,
        source_description: str | None = None,
    ) -> str:
        if self._service is None:
            raise RuntimeError("Graphiti service not initialized")
        if self._loop is None:
            raise RuntimeError("Graphiti event loop not initialized")
        return self._loop.run_until_complete(
            self._service.add_episode(
                name=name,
                group=group,
                content=content,
                source_description=source_description or self.source_description,
            )
        )

    def ingest_graph_payload(
        self,
        *,
        name: str,
        group: str,
        payload: dict[str, Any],
        source_description: str | None = None,
    ) -> str:
        if self._service is None:
            raise RuntimeError("Graphiti service not initialized")
        if self._loop is None:
            raise RuntimeError("Graphiti event loop not initialized")
        result = self._loop.run_until_complete(
            add_extracted_triplets(
                self._service.graphiti,
                name=name,
                group=group,
                payload=payload,
                source_description=source_description or self.source_description,
            )
        )
        return (
            f"ingested triplets group={group} name={name} "
            f"relations={result.relation_count} entities={result.entity_count}"
        )

    def delete_episode(self, *, name: str, group: str) -> str:
        """Safe chapter delete via remove_exist_triplet_episode (not remove_exist_episode)."""
        if self._service is None:
            raise RuntimeError("Graphiti service not initialized")
        if self._loop is None:
            raise RuntimeError("Graphiti event loop not initialized")
        self._loop.run_until_complete(
            remove_exist_triplet_episode(self._service.graphiti, group, name)
        )
        return f"deleted:{group}:{name}"

    def model_name(self) -> str:
        if self._model_name:
            return self._model_name
        return get_settings().graphiti_llm_model


# ---------------------------------------------------------------------------
# Extractor resources — LLM entity/relationship extraction
# ---------------------------------------------------------------------------


@dataclass(slots=True, frozen=True)
class GraphitiExtractionResult:
    novel_id: int
    chapter_id: int
    chapter_number: int
    chapter_title: str
    group_id: str
    episode_name: str
    text_length: int
    entities: list[dict[str, Any]] = field(default_factory=list)
    relationships: list[dict[str, Any]] = field(default_factory=list)
    raw_response: str = ""
    parse_error: str | None = None


class GraphitiExtractor(ConfigurableResource):
    """Base extractor for entity/relationship extraction from chapter text."""

    def extract(
        self,
        *,
        novel_id: int,
        chapter_id: int,
        chapter_number: int,
        chapter_title: str,
        group_id: str,
        episode_name: str,
        content: str,
    ) -> GraphitiExtractionResult:
        raise NotImplementedError

    def model_name(self) -> str:
        raise NotImplementedError


class InMemoryGraphitiExtractor(GraphitiExtractor):
    """Test extractor that returns canned entity/relation data."""

    canned_entities: list[dict[str, Any]] = []
    canned_relationships: list[dict[str, Any]] = []
    canned_raw: str = ""

    def extract(self, **kwargs: Any) -> GraphitiExtractionResult:
        return GraphitiExtractionResult(
            novel_id=kwargs["novel_id"],
            chapter_id=kwargs["chapter_id"],
            chapter_number=kwargs["chapter_number"],
            chapter_title=kwargs["chapter_title"],
            group_id=kwargs["group_id"],
            episode_name=kwargs["episode_name"],
            text_length=kwargs.get("text_length", 0),
            entities=list(self.canned_entities),
            relationships=list(self.canned_relationships),
            raw_response=self.canned_raw,
        )

    def model_name(self) -> str:
        return "in-memory"


_JSON_BLOCK_RE = re.compile(r"```json\s*(.*?)\s*```", re.DOTALL)


def _disable_thinking_extra_body() -> dict[str, Any]:
    """Build extra_body to disable reasoning for thinking-capable models.

    Returns {"thinking":{"type":"disabled"}} when graphiti_llm_disable_thinking is on.
    Empty dict otherwise. Sent via OpenAI SDK extra_body to remain compatible with
    non-thinking models (extra_body fields are passed through untouched).
    """
    return build_thinking_extra_body(
        False if get_settings().graphiti_llm_disable_thinking else None
    ) or {}


_EXTRACTION_SYSTEM_PROMPT = """\
你是一位专业的信息提取专家，从小说章节文本中提取知识图谱。

## 实体类型 (Entity Types)
- Character: 人物角色 (属性: role, description, status, level, data_stats)
- Event: 事件 (属性: chapter, status)
- Faction: 组织/势力 (属性: type, alignment, description)
- Skill: 技能/能力 (属性: type, number_counter, description, status)
- Item: 物品 (属性: type, description, number_counter, status)
- Location: 地点 (属性: type, description)
- Concept: 概念/规则 (属性: type, description)

## 关系网络 (允许的关系类型)
- Character -OWNS-> Item / Skill
- Character -MEMBER_OF-> Faction
- Character -PARTICIPATED_IN-> Event
- Character -IS_RELATED_TO-> Character
- Character -LOCATED_AT-> Location
- Character -AFFECTED_BY-> Concept
- Event -CAUSED-> Event
- Event -LOCATED_AT-> Location
- Event -AFFECTED_BY-> Concept
- Event -PART_OF-> Concept
- Location -PART_OF-> Location
- Faction -LOCATED_AT-> Location
- Faction -IS_RELATED_TO-> Faction

## 规则
1. 从正文中识别所有潜在的实体和关系
2. **只保留被关系引用过的实体**，剔除孤立节点（杜绝无关系的实体）
3. 为最终实体分配从1开始的唯一整数id
4. 章节相关属性使用提供的章节编号；**必须是字符串**（如 `"27"`），禁止 JSON 数字
5. 属性信息缺失时可省略该键

## 输出格式
仅输出一个 ```json 代码块：
{"entity": [{"id": 1, "type": "Character", "content": {"name": "...", ...}}, ...],
 "relation": [{"type": "OWNS", "from": 1, "to": 2, "content": {...}}, ...]}

不要输出任何解释或额外文本，只输出 JSON 代码块。"""


class LiveGraphitiExtractor(GraphitiExtractor):
    """LLM-backed extractor using the same OpenAI-compatible config as Graphiti."""

    _model_name: str = PrivateAttr(default="")
    _client: Any | None = PrivateAttr(default=None)
    _loop: asyncio.AbstractEventLoop | None = PrivateAttr(default=None)

    def setup_for_execution(self, context) -> None:  # noqa: ARG002
        settings = reload_settings()
        self._model_name = settings.graphiti_llm_model
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._client = ai_client.create_openai_client(
            api_key=settings.graphiti_api_key,
            base_url=settings.graphiti_api_base_url,
        )

    def teardown_after_execution(self, context) -> None:  # noqa: ARG002
        try:
            if self._client is not None and self._loop is not None:
                self._loop.run_until_complete(self._client.close())
        finally:
            self._client = None
            if self._loop is not None:
                self._loop.close()
                self._loop = None
            asyncio.set_event_loop(None)

    def model_name(self) -> str:
        if self._model_name:
            return self._model_name
        return get_settings().graphiti_llm_model

    def extract(self, **kwargs: Any) -> GraphitiExtractionResult:
        if self._client is None or self._loop is None:
            raise RuntimeError("LiveGraphitiExtractor not initialized")
        return self._loop.run_until_complete(self._extract_async(**kwargs))

    async def _extract_async(self, **kwargs: Any) -> GraphitiExtractionResult:
        chapter_title = kwargs["chapter_title"]
        chapter_number = kwargs["chapter_number"]
        content = kwargs["content"]

        user_prompt = f"## 章节信息\n章节编号: {chapter_number}\n章节标题: {chapter_title}\n\n## 正文\n{content}"

        response = await ai_client.create_chat_completion(
            client=self._client,
            messages=[
                {"role": "system", "content": _EXTRACTION_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            base_url=get_settings().graphiti_api_base_url,
            api_key=get_settings().graphiti_api_key,
            model=self._model_name,
            temperature=0.3,
            extra_body=_disable_thinking_extra_body(),
            record_usage=False,
            enforce_ai_gate=False,
        )

        raw = response.choices[0].message.content or ""
        entities, relationships, parse_error = self._parse_response(raw)

        return GraphitiExtractionResult(
            novel_id=kwargs["novel_id"],
            chapter_id=kwargs["chapter_id"],
            chapter_number=kwargs["chapter_number"],
            chapter_title=kwargs["chapter_title"],
            group_id=kwargs["group_id"],
            episode_name=kwargs["episode_name"],
            text_length=kwargs.get("text_length", 0),
            entities=entities,
            relationships=relationships,
            raw_response=raw,
            parse_error=parse_error,
        )

    @staticmethod
    def _parse_response(raw: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str | None]:
        """Extract entities and relationships from LLM response.

        Mirrors Dify "结果获取" node: strip ``</think>`` prefix, extract last
        `` ```json `` block, fall back to raw text.
        """
        # Strip reasoning-model prefix (e.g. deepseek-r1 </think>)
        if "</think>" in raw:
            raw = raw.split("</think>", 1)[1].strip()

        # Extract last ```json block
        match: re.Match[str] | None = None
        for match in _JSON_BLOCK_RE.finditer(raw):
            pass  # keep the last match

        json_text = match.group(1).strip() if match else raw.strip()

        try:
            parsed = json.loads(json_text)
            entities = parsed.get("entity", [])
            relationships = parsed.get("relation", [])
            return entities, relationships, None
        except (json.JSONDecodeError, TypeError) as exc:
            return [], [], f"JSON parse error: {exc}"


def make_session_factory(engine):
    """Build a ``session_factory`` from a SQLAlchemy engine."""
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


# ---------------------------------------------------------------------------
# Writer-context resources — continuation context retrieval (placeholder)
# ---------------------------------------------------------------------------


@dataclass(slots=True, frozen=True)
class WriterContextInput:
    novel_id: int
    chapter_text: str


class WriterContextInputResource(ConfigurableResource):
    """Carries the continuation query (recent chapter text) into the writer-context asset."""

    novel_id: int
    chapter_text: str

    def load(self) -> WriterContextInput:
        return WriterContextInput(
            novel_id=int(self.novel_id),
            chapter_text=str(self.chapter_text or ""),
        )


class GraphitiServiceResource(ConfigurableResource):
    """Dagster resource wrapping GraphitiService lifecycle for the writer-context asset.

    Provides synchronous access to the 4-step assemble_writer_context_async pipeline
    via an internal event loop (same pattern as LiveGraphitiEpisodeWriter).
    """

    _svc: GraphitiService = PrivateAttr(default_factory=GraphitiService)
    _loop: asyncio.AbstractEventLoop | None = PrivateAttr(default=None)
    _history_session_factory: Callable[[], Any] | None = PrivateAttr(default=None)

    def setup_for_execution(self, context) -> None:  # noqa: ARG002
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        # Dagster re-instantiates ConfigurableResource from serialized config
        # before execution, so PrivateAttr values set externally are lost here.
        # Fall back to the shared app session factory (same business DB) so the
        # history step stays functional under materialize().
        factory = self._history_session_factory
        if factory is None:
            from app.database import SessionLocal

            factory = SessionLocal
        self._svc.set_history_session_factory(factory)
        self._loop.run_until_complete(self._svc.initialize())

    def teardown_after_execution(self, context) -> None:  # noqa: ARG002
        try:
            if self._loop is not None:
                self._loop.run_until_complete(self._svc.close())
        finally:
            if self._loop is not None:
                self._loop.close()
                self._loop = None
            asyncio.set_event_loop(None)

    def assemble(self, *, novel_id: int, chapter_text: str, novel_code: str) -> dict[str, Any]:
        if self._loop is None:
            raise RuntimeError("GraphitiServiceResource not initialized")
        return self._loop.run_until_complete(
            self._svc.assemble_writer_context_async(
                novel_id=novel_id,
                chapter_guides=chapter_text,
                novel_code=novel_code,
            )
        )


__all__ = [
    "GraphitiChapterInput",
    "GraphitiChapterSource",
    "InMemoryGraphitiChapterSource",
    "SessionFactoryGraphitiChapterSource",
    "GraphitiEpisodeWriter",
    "InMemoryGraphitiEpisodeWriter",
    "LiveGraphitiEpisodeWriter",
    "GraphitiExtractionResult",
    "GraphitiExtractor",
    "InMemoryGraphitiExtractor",
    "LiveGraphitiExtractor",
    "GraphitiServiceResource",
    "make_session_factory",
    "WriterContextInput",
    "WriterContextInputResource",
]
