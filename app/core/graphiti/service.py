"""Graphiti 图谱服务（迁移自 llm_novel，去除 ThreadPoolManager/Dify/DTW）。

保留入图契约：同 group+name 先删后写（R7 硬约束）。
Graphiti 客户端由 initialize() 显式产出并挂到 self._graphiti。
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime
from typing import Any, Callable

from graphiti_core import Graphiti
from graphiti_core.cross_encoder import OpenAIRerankerClient
from graphiti_core.embedder import OpenAIEmbedder, OpenAIEmbedderConfig
from graphiti_core.helpers import DEFAULT_DATABASE
from graphiti_core.llm_client import LLMConfig
from graphiti_core.llm_client.openai_generic_client import OpenAIGenericClient
from graphiti_core.nodes import EpisodeType
from graphiti_core.search.search_config_recipes import COMBINED_HYBRID_SEARCH_RRF
from graphiti_core.search.search_filters import SearchFilters

from app.config import get_settings
from app.core.ai_client import ai_client, build_thinking_extra_body
from app.core.graphiti.graph_model import (
    EDGE_TYPES,
    ENTITY_MODELS,
    PLOT_EDGE_TYPES,
    PLOT_ENTITY_MODELS,
)

logger = logging.getLogger(__name__)


class GraphitiServiceError(Exception):
    pass


class GraphitiService:
    """Graphiti 图数据库服务：数据添加 / 查询 / 先删后写幂等契约。"""

    def __init__(self) -> None:
        self._graphiti: Graphiti | None = None
        self._history_session_factory: Callable[[], Any] | None = None

    @property
    def graphiti(self) -> Graphiti:
        if self._graphiti is None:
            raise GraphitiServiceError("服务未初始化，请先调用 initialize() 方法")
        return self._graphiti

    async def initialize(self) -> Graphiti:
        """构建 Graphiti 客户端（OpenAIGenericClient + bge-m3 embedder + Reranker）。

        chat/embedding 走独立网关：opencode zen/go 提供 chat（支持关思考），但无
        embedding 端点；embedding 由 graphiti_embedder_api_base_url 指定的网关承担。
        """
        try:
            settings = get_settings()
            openai_client = ai_client.create_openai_client(
                api_key=settings.graphiti_api_key,
                base_url=settings.graphiti_api_base_url,
            )
            llm_config = LLMConfig(
                small_model=settings.graphiti_llm_small_model,
                model=settings.graphiti_llm_model,
            )
            disable_thinking_extra = self._llm_extra_body()
            embedder_client = (
                ai_client.create_openai_client(
                    api_key=settings.graphiti_embedder_api_key or settings.graphiti_api_key,
                    base_url=settings.graphiti_embedder_api_base_url or settings.graphiti_api_base_url,
                )
                if settings.graphiti_embedder_api_base_url else openai_client
            )
            graphiti = Graphiti(
                settings.graphiti_neo4j_url,
                settings.graphiti_neo4j_user,
                settings.graphiti_neo4j_password,
                llm_client=OpenAIGenericClient(
                    config=llm_config,
                    client=openai_client,
                    extra_body=disable_thinking_extra,
                ),
                embedder=OpenAIEmbedder(
                    config=OpenAIEmbedderConfig(embedding_model=settings.graphiti_embedder_model),
                    client=embedder_client,
                ),
                cross_encoder=OpenAIRerankerClient(config=llm_config, client=openai_client),
            )
            # Graphiti episode ingest/search requires Neo4j fulltext indexes such as
            # node_name_and_summary. Create them idempotently on every init so empty
            # or reset databases do not fail at add_episode time.
            await graphiti.build_indices_and_constraints()
            self._graphiti = graphiti
            logger.info("Graphiti 服务初始化成功（索引已确保）")
            return graphiti
        except Exception as e:
            logger.error("Graphiti 服务初始化失败: %s", e)
            raise GraphitiServiceError(f"初始化失败: {e}") from e

    async def close(self) -> None:
        if self._graphiti is not None:
            try:
                await self._graphiti.close()
            except Exception as e:
                logger.error("关闭连接时出错: %s", e)
            finally:
                self._graphiti = None

    def set_history_session_factory(self, session_factory: Callable[[], Any] | None) -> None:
        """Configure SQL history lookup for writer-context assembly."""
        self._history_session_factory = session_factory

    async def add_episode_with_plot(
        self,
        name: str,
        content: str | dict[str, Any],
        group: str = "hot_plot",
        episode_type: EpisodeType = EpisodeType.text,
        source_description: str = "爆款剧情拆书解构",
    ) -> str:
        """Plot 图入图：先删同 group+name 的旧 episode，再以 PLOT 模型写入（R7）。"""
        try:
            episode_body: str | dict[str, Any] = content
            if isinstance(content, dict):
                episode_type = EpisodeType.json
                episode_body = json.dumps(content, ensure_ascii=False, default=str)
            reference_time = await self.remove_exist_episode(group, name)
            await self.graphiti.add_episode_custom(
                name=name,
                episode_body=episode_body,
                group_id=group,
                source=episode_type,
                source_description=source_description,
                reference_time=reference_time,
                entity_types=PLOT_ENTITY_MODELS,
                edge_types=PLOT_EDGE_TYPES,
            )
            return f"成功添加爆款拆书内容: {name}"
        except Exception as e:
            raise GraphitiServiceError(f"添加剧集失败: {e}") from e

    async def add_episode(
        self,
        name: str,
        group: str,
        content: str | dict[str, Any],
        episode_type: EpisodeType = EpisodeType.text,
        source_description: str = "章节内容文本提取",
    ) -> str:
        """通用图入图：先删同 group+name 的旧 episode，再以通用模型写入（R7）。"""
        try:
            episode_body: str | dict[str, Any] = content
            if isinstance(content, dict):
                episode_type = EpisodeType.json
                episode_body = json.dumps(content, ensure_ascii=False, default=str)
            reference_time = await self.remove_exist_episode(group, name)
            await self.graphiti.add_episode(
                name=name,
                episode_body=episode_body,
                group_id=group,
                source=episode_type,
                source_description=source_description,
                reference_time=reference_time,
                entity_types=ENTITY_MODELS,
                edge_types=EDGE_TYPES,
            )
            return f"成功添加剧集: {name}"
        except Exception as e:
            raise GraphitiServiceError(f"添加剧集失败: {e}") from e

    async def search(
        self,
        query: str,
        novel_code: str,
        num_results: int = 10,
        center_node_uuid: str | None = None,
        edge_types: list[str] | None = None,
        node_labels: list[str] | None = None,
    ):
        try:
            search_filter = SearchFilters()
            if node_labels:
                search_filter.node_labels = node_labels
            if edge_types:
                search_filter.edge_types = edge_types

            config = COMBINED_HYBRID_SEARCH_RRF.model_copy()
            # Hybrid search applies limit independently to edges and nodes.
            # Keep a floor so edge endpoints are less often truncated out of nodes.
            config.limit = max(int(num_results), 10)
            return await self.graphiti.search_(
                query=query,
                group_ids=[novel_code],
                config=config,
                search_filter=search_filter,
                center_node_uuid=center_node_uuid,
            )
        except Exception as e:
            raise GraphitiServiceError(f"搜索失败: {e}") from e

    async def search_chapter_in_graph(self, novel_code: str, chapter_name: str):
        """按 name + group_id 回查 Episodic 节点（入图幂等 / 漂移回查共用）。"""
        episodic_query = "MATCH (a {name: $chapter_name, group_id: $novel_code}) return a"
        driver = self.graphiti.driver
        params = {"chapter_name": chapter_name, "novel_code": novel_code}
        async with driver.session(database=DEFAULT_DATABASE) as session:
            episodic_result = await session.run(episodic_query, **params)
            return await episodic_result.data()

    async def remove_episode(self, episode_uuid: str) -> None:
        await self.graphiti.remove_episode(episode_uuid=episode_uuid)

    async def remove_exist_episode(self, group: str, name: str):
        """Delete all old episodes for group+name and return a stable reference time."""
        episodes = await self.search_chapter_in_graph(novel_code=group, chapter_name=name)
        if episodes:
            first_time = None
            for item in episodes:
                episode = item["a"]
                if first_time is None:
                    first_time = episode["valid_at"]
                await self.remove_episode(episode["uuid"])
            if first_time is not None:
                return first_time.to_native()
        return datetime.now()

    # ── writer-context 4-step pipeline ──────────────────────────────

    async def query_history_records(
        self, novel_code: str, *, limit: int = 20
    ) -> list[dict[str, Any]]:
        """Step 1: 查询历史章节概要记录（SQL chapters.summary 字段）。"""
        if self._history_session_factory is None:
            logger.warning("Chapter summary history session factory is not configured")
            return []

        novel_id = _novel_id_from_code(novel_code)
        if novel_id is None:
            logger.warning("Cannot parse novel id from novel_code=%s", novel_code)
            return []
        return await asyncio.to_thread(
            _load_chapter_summary_history,
            self._history_session_factory,
            novel_id,
            limit,
        )

    async def _generate_batch_queries(
        self,
        history_text: str,
        chapter_guides: str,
        novel_code: str,
    ) -> list[dict[str, Any]]:
        """Step 2: LLM 生成 batch query（prompt 3.2.2 f219aabd）。"""
        from app.core.graphiti.prompts import (
            BATCH_QUERY_SYSTEM_PROMPT,
            BATCH_QUERY_USER_PROMPT,
        )

        user_prompt = (
            BATCH_QUERY_USER_PROMPT
            .replace("{novel_code}", novel_code)
            .replace("{history_text}", history_text)
            .replace("{chapter_text}", chapter_guides)
        )
        response = await ai_client.create_chat_completion(
            messages=[
                {"role": "system", "content": BATCH_QUERY_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.7,
            max_tokens=8192,
            **self._llm_request_kwargs(disable_thinking=True),
        )
        raw = response.choices[0].message.content or ""
        return _parse_json_response(raw)

    async def _batch_search(
        self, queries: list[dict[str, Any]], novel_code: str
    ) -> list[dict[str, Any]]:
        """Step 3: 批量 KG 检索（原始结果，跳过 LLM 精炼）。"""
        results: list[dict[str, Any]] = []
        for q in queries:
            query_text = str(q.get("query_text", "") or "")
            if not query_text:
                continue
            try:
                # top_k is a soft target; search() floors limit so edge endpoints survive.
                top_k = int(q.get("top_k") or 10)
                sr = await self.search(
                    query=query_text,
                    novel_code=novel_code,
                    num_results=max(top_k, 10),
                    node_labels=q.get("node_labels"),
                    edge_types=q.get("edge_types"),
                )
                nodes = _search_nodes_to_dicts(sr)
                relationships = _search_edges_to_dicts(sr)
                nodes = await self._hydrate_missing_edge_nodes(nodes, relationships)
                results.append({
                    "query_text": query_text,
                    "verification_focus": q.get("verification_focus", ""),
                    "nodes": nodes,
                    "relationships": relationships,
                })
            except GraphitiServiceError:
                results.append({
                    "query_text": query_text,
                    "verification_focus": q.get("verification_focus", ""),
                    "nodes": [],
                    "relationships": [],
                })
        return results

    async def _hydrate_missing_edge_nodes(
        self,
        nodes: list[dict[str, Any]],
        relationships: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Fetch EntityNodes referenced by edges but absent from search node hits."""
        from graphiti_core.nodes import EntityNode

        known = {n.get("uuid") for n in nodes if n.get("uuid")}
        missing: list[str] = []
        for rel in relationships:
            for key in ("source_node_uuid", "target_node_uuid"):
                uid = rel.get(key) or ""
                if uid and uid not in known:
                    missing.append(uid)
                    known.add(uid)
        if not missing:
            return nodes
        try:
            fetched = await EntityNode.get_by_uuids(self.graphiti.driver, missing)
        except Exception as e:
            logger.warning("Failed to hydrate edge endpoint nodes: %s", e)
            return nodes
        out = list(nodes)
        for n in fetched or []:
            out.append({
                "uuid": getattr(n, "uuid", ""),
                "name": getattr(n, "name", ""),
                "labels": getattr(n, "labels", []) or [],
            })
        return out

    async def _refine_results(
        self, history_text: str, search_results_text: str
    ) -> str:
        """Step 4: LLM 精炼检索结果（prompt 3.6.1 c5df8e23）。"""
        from app.core.graphiti.prompts import (
            REFINE_SYSTEM_PROMPT,
            REFINE_USER_PROMPT,
        )

        user_prompt = REFINE_USER_PROMPT.format(
            history_text=history_text,
            search_results_text=search_results_text,
        )
        response = await ai_client.create_chat_completion(
            messages=[
                {"role": "system", "content": REFINE_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.7,
            max_tokens=8192,
            **self._llm_request_kwargs(),
        )
        return response.choices[0].message.content or ""

    async def assemble_writer_context_async(
        self, novel_id: int, chapter_guides: str, novel_code: str
    ) -> dict[str, Any]:
        """4-step writer-context pipeline: history → batch queries → search → refine."""
        import json as _json

        # Step 1
        history = await self.query_history_records(novel_code)
        history_text = _json.dumps(history, ensure_ascii=False, default=str)

        # Step 2
        batch_queries = await self._generate_batch_queries(
            history_text, chapter_guides, novel_code
        )

        # Step 3
        search_results = await self._batch_search(batch_queries, novel_code)
        search_text = _json.dumps(search_results, ensure_ascii=False, default=str)

        # Step 4
        refined = await self._refine_results(history_text, search_text)

        return {
            "entities": _collect_entities(search_results),
            "relationships": _collect_relationships(search_results),
            "narrative_summary": refined,
            "debug": {
                "source": "graphiti-4step",
                "novel_id": novel_id,
                "history_count": len(history),
                "batch_queries": len(batch_queries),
                "search_results": len(search_results),
            },
        }

    def _llm_model(self) -> str:
        return get_settings().graphiti_llm_model

    @staticmethod
    def _llm_request_kwargs(*, disable_thinking: bool = False) -> dict[str, Any]:
        settings = get_settings()
        thinking = (
            False
            if disable_thinking or settings.graphiti_llm_disable_thinking
            else None
        )
        return {
            "base_url": settings.graphiti_api_base_url,
            "api_key": settings.graphiti_api_key,
            "model": settings.graphiti_llm_model,
            "thinking": thinking,
            "record_usage": False,
            "enforce_ai_gate": False,
        }

    @staticmethod
    def _llm_extra_body() -> dict[str, Any] | None:
        """extra_body for direct LLM calls; disables thinking when configured.

        Mirrors the extra_body injected into OpenAIGenericClient so the 4-step
        pipeline (batch queries / refine) stays consistent with Graphiti's
        internal extraction calls.
        """
        thinking = False if get_settings().graphiti_llm_disable_thinking else None
        return build_thinking_extra_body(thinking)


# ── module-level helpers ────────────────────────────────────


def _novel_id_from_code(novel_code: str) -> int | None:
    prefix = "novel_"
    value = str(novel_code or "").strip()
    if not value.startswith(prefix):
        return None
    try:
        return int(value[len(prefix):])
    except (TypeError, ValueError):
        return None


def _load_chapter_summary_history(
    session_factory: Callable[[], Any],
    novel_id: int,
    limit: int,
) -> list[dict[str, Any]]:
    from app.models import Chapter

    db = session_factory()
    try:
        rows = (
            db.query(
                Chapter.id,
                Chapter.chapter_number,
                Chapter.title,
                Chapter.summary,
                Chapter.updated_at,
            )
            .filter(Chapter.novel_id == int(novel_id))
            .filter(Chapter.summary.is_not(None))
            .filter(Chapter.summary != "")
            .order_by(Chapter.chapter_number.desc())
            .limit(int(limit))
            .all()
        )
        return [
            {
                "content": summary_markdown or "",
                "name": str(chapter_number),
                "chapter_number": int(chapter_number),
                "chapter_title": chapter_title or "",
                "valid_at": updated_at.isoformat() if updated_at else None,
                "uuid": f"chapter:{summary_id}:summary",
                "source": "chapters.summary",
            }
            for summary_id, chapter_number, chapter_title, summary_markdown, updated_at in rows
        ]
    finally:
        db.close()


def _parse_json_response(raw: str) -> list[dict[str, Any]]:
    """Parse LLM JSON response (handles ```json fences)."""
    text = raw.strip()
    if text.startswith("```"):
        # drop opening fence line
        lines = text.split("\n")
        if lines[0].startswith("```"):
            lines = lines[1:]
        # drop closing fence
        for i in range(len(lines) - 1, -1, -1):
            if lines[i].strip() == "```":
                lines = lines[:i]
                break
        text = "\n".join(lines)
    try:
        result = json.loads(text)
    except json.JSONDecodeError:
        logger.warning("Failed to parse LLM JSON response")
        return []
    if isinstance(result, dict):
        for v in result.values():
            if isinstance(v, list):
                return v
        return []
    if isinstance(result, list):
        return result
    return []


def _search_nodes_to_dicts(sr: Any) -> list[dict[str, Any]]:
    """Extract node info from SearchResults."""
    nodes = getattr(sr, "nodes", None) or []
    return [
        {"uuid": getattr(n, "uuid", ""), "name": getattr(n, "name", ""),
         "labels": getattr(n, "labels", [])}
        for n in nodes
    ]


def _search_edges_to_dicts(sr: Any) -> list[dict[str, Any]]:
    """Extract edge info from SearchResults.

    Output: {source_node_uuid, target_node_uuid, name, fact, valid_at}
    Matches graphiti EntityEdge scalar fields.
    """
    edges = getattr(sr, "edges", None) or []
    out: list[dict[str, Any]] = []
    for e in edges:
        valid_at = getattr(e, "valid_at", None)
        out.append({
            "source_node_uuid": getattr(e, "source_node_uuid", ""),
            "target_node_uuid": getattr(e, "target_node_uuid", ""),
            "name": getattr(e, "name", ""),
            "fact": getattr(e, "fact", "") or "",
            "valid_at": "" if valid_at is None else str(valid_at),
        })
    return out


def _collect_entities(search_results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collect unique entities from batch search results."""
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for r in search_results:
        for n in r.get("nodes") or []:
            uid = n.get("uuid", "")
            if uid and uid not in seen:
                seen.add(uid)
                out.append(n)
    return out


def _collect_relationships(search_results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collect relationships from batch search results."""
    return [r for sr in search_results for r in (sr.get("relationships") or [])]
