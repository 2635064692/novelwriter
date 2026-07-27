"""Graphiti 图谱服务（迁移自 llm_novel，去除 ThreadPoolManager/Dify/DTW）。

保留入图契约：同 group+name 先删后写（R7 硬约束）。
Graphiti 客户端由 initialize() 显式产出并挂到 self._graphiti。
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Callable, Literal

from graphiti_core import Graphiti
from graphiti_core.cross_encoder import OpenAIRerankerClient
from graphiti_core.embedder import OpenAIEmbedder, OpenAIEmbedderConfig
from graphiti_core.llm_client import LLMConfig
from graphiti_core.nodes import EpisodeType
from graphiti_core.search.search_config_recipes import (
    COMBINED_HYBRID_SEARCH_CROSS_ENCODER,
    COMBINED_HYBRID_SEARCH_RRF,
    EDGE_HYBRID_SEARCH_CROSS_ENCODER,
    EDGE_HYBRID_SEARCH_NODE_DISTANCE,
    EDGE_HYBRID_SEARCH_RRF,
    NODE_HYBRID_SEARCH_CROSS_ENCODER,
    NODE_HYBRID_SEARCH_NODE_DISTANCE,
    NODE_HYBRID_SEARCH_RRF,
)
from graphiti_core.search.search_filters import SearchFilters

SearchMode = Literal["node", "edge", "combined"]

from app.config import get_settings
from app.core.ai_client import ai_client, build_thinking_extra_body
from app.core.graphiti.graph_model import (
    EDGE_TYPES,
    ENTITY_MODELS,
    PLOT_EDGE_TYPES,
    PLOT_ENTITY_MODELS,
)
from app.core.graphiti.neo4j_attr_sanitize import install_neo4j_attr_sanitize_patches
from app.core.graphiti.openai_generic_client import OpenAIGenericClient

logger = logging.getLogger(__name__)

KNOWN_ENTITY_TYPES: list[str] = list(ENTITY_MODELS.keys())
_CATALOG_PAGE_SIZE_MAX = 50


class GraphitiServiceError(Exception):
    pass


class GraphCatalogCursorError(Exception):
    pass


@dataclass(frozen=True)
class GraphCatalogCursor:
    episode_sort_key: int
    entity_uuid: str


@dataclass(frozen=True)
class GraphCatalogPageResult:
    items: list[dict[str, Any]]
    next_cursor: str | None
    has_more: bool


def _catalog_filter_fingerprint(q: str | None, entity_type: str | None) -> str:
    raw = f"{q or ''}|{entity_type or ''}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _encode_catalog_cursor(
    group_id: str,
    filter_fingerprint: str,
    episode_sort_key: int,
    entity_uuid: str,
) -> str:
    payload = {
        "v": 1,
        "g": group_id,
        "f": filter_fingerprint,
        "e": int(episode_sort_key),
        "u": entity_uuid,
    }
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _decode_catalog_cursor(
    token: str,
    expected_group_id: str,
    expected_fingerprint: str,
) -> GraphCatalogCursor:
    try:
        padded = token + "=" * (-len(token) % 4)
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
        data = json.loads(raw.decode("utf-8"))
    except Exception as e:
        raise GraphCatalogCursorError("malformed catalog cursor") from e
    if not isinstance(data, dict):
        raise GraphCatalogCursorError("malformed catalog cursor")
    if data.get("v") != 1:
        raise GraphCatalogCursorError("unsupported catalog cursor version")
    if data.get("g") != expected_group_id:
        raise GraphCatalogCursorError("catalog cursor group mismatch")
    if data.get("f") != expected_fingerprint:
        raise GraphCatalogCursorError("catalog cursor filter mismatch")
    try:
        episode_sort_key = int(data["e"])
        entity_uuid = str(data["u"])
    except (KeyError, TypeError, ValueError) as e:
        raise GraphCatalogCursorError("malformed catalog cursor fields") from e
    if not entity_uuid:
        raise GraphCatalogCursorError("malformed catalog cursor fields")
    return GraphCatalogCursor(episode_sort_key=episode_sort_key, entity_uuid=entity_uuid)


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

    def _driver_database(self) -> str:
        """Neo4j database name from driver (upstream dropped helpers.DEFAULT_DATABASE)."""
        driver = self.graphiti.driver
        return getattr(driver, "_database", None) or "neo4j"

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
            cross_encoder = self._build_cross_encoder(settings, llm_config, openai_client)
            install_neo4j_attr_sanitize_patches()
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
                cross_encoder=cross_encoder,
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
            from app.core.graphiti.episode_custom import add_episode_custom

            await add_episode_custom(
                self.graphiti,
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

    @staticmethod
    def _http_reranker_enabled(settings: Any) -> bool:
        model = getattr(settings, "graphiti_reranker_model", None)
        return isinstance(model, str) and bool(model.strip())

    @staticmethod
    def _build_cross_encoder(settings: Any, llm_config: LLMConfig, openai_client: Any):
        """HTTP bge-reranker when GRAPHITI_RERANKER_MODEL set (shares embedder base/key)."""
        def _as_str(value: Any) -> str:
            return value.strip() if isinstance(value, str) else ""

        model = _as_str(getattr(settings, "graphiti_reranker_model", None))
        if model:
            base = _as_str(getattr(settings, "graphiti_embedder_api_base_url", None)) or _as_str(
                getattr(settings, "graphiti_api_base_url", None)
            )
            key = _as_str(getattr(settings, "graphiti_embedder_api_key", None)) or _as_str(
                getattr(settings, "graphiti_api_key", None)
            )
            if base and key:
                from app.core.graphiti.http_reranker_client import HttpRerankerClient

                logger.info(
                    "Graphiti cross_encoder=HttpRerankerClient model=%s base=%s",
                    model,
                    base,
                )
                return HttpRerankerClient(base_url=base, api_key=key, model=model)
            logger.warning(
                "GRAPHITI_RERANKER_MODEL set but embedder/api base+key missing; "
                "fallback OpenAIRerankerClient"
            )
        logger.info("Graphiti cross_encoder=OpenAIRerankerClient (LLM logprob)")
        return OpenAIRerankerClient(config=llm_config, client=openai_client)

    @staticmethod
    def pick_search_recipe(
        mode: SearchMode,
        center_node_uuid: str | None,
        *,
        use_cross_encoder: bool | None = None,
    ):
        """RRF/distance by default; CE recipes when GRAPHITI_RERANKER_MODEL is set."""
        if use_cross_encoder is None:
            use_cross_encoder = GraphitiService._http_reranker_enabled(get_settings())
        has_center = bool(center_node_uuid and str(center_node_uuid).strip())
        if use_cross_encoder:
            if mode == "node":
                return NODE_HYBRID_SEARCH_CROSS_ENCODER
            if mode == "edge":
                return EDGE_HYBRID_SEARCH_CROSS_ENCODER
            if mode == "combined":
                return COMBINED_HYBRID_SEARCH_CROSS_ENCODER
            raise ValueError(f"invalid search mode: {mode!r}")
        if mode == "node":
            return (
                NODE_HYBRID_SEARCH_NODE_DISTANCE
                if has_center
                else NODE_HYBRID_SEARCH_RRF
            )
        if mode == "edge":
            return (
                EDGE_HYBRID_SEARCH_NODE_DISTANCE
                if has_center
                else EDGE_HYBRID_SEARCH_RRF
            )
        if mode == "combined":
            return COMBINED_HYBRID_SEARCH_RRF
        raise ValueError(f"invalid search mode: {mode!r}")

    @staticmethod
    def _search_limit_for(mode: SearchMode, num_results: int) -> int:
        n = int(num_results)
        if mode in ("node", "edge"):
            return max(1, min(n, 50))
        # combined: soft floor for batch/writer-context endpoint survival
        return max(10, min(max(n, 10), 50))

    async def search(
        self,
        query: str,
        novel_code: str,
        num_results: int = 10,
        center_node_uuid: str | None = None,
        edge_types: list[str] | None = None,
        node_labels: list[str] | None = None,
        *,
        mode: SearchMode = "combined",
    ):
        """Hybrid search. Default mode=combined (compat). node/edge align Graphiti MCP recipes."""
        try:
            if mode not in ("node", "edge", "combined"):
                raise ValueError(f"invalid search mode: {mode!r}")
            search_filter = SearchFilters()
            if node_labels:
                search_filter.node_labels = node_labels
            if edge_types:
                search_filter.edge_types = edge_types

            recipe = self.pick_search_recipe(mode, center_node_uuid)
            config = recipe.model_copy(deep=True)
            config.limit = self._search_limit_for(mode, num_results)
            return await self.graphiti.search_(
                query=query,
                group_ids=[novel_code],
                config=config,
                search_filter=search_filter,
                center_node_uuid=center_node_uuid,
            )
        except ValueError:
            raise
        except Exception as e:
            raise GraphitiServiceError(f"搜索失败: {e}") from e

    async def search_chapter_in_graph(self, novel_code: str, chapter_name: str):
        """按 name + group_id 回查 Episodic 节点（入图幂等 / 漂移回查共用）。"""
        episodic_query = "MATCH (a {name: $chapter_name, group_id: $novel_code}) return a"
        driver = self.graphiti.driver
        params = {"chapter_name": chapter_name, "novel_code": novel_code}
        async with driver.session(database=self._driver_database()) as session:
            episodic_result = await session.run(episodic_query, **params)
            return await episodic_result.data()

    async def list_graph_catalog(
        self,
        group_id: str,
        *,
        cursor: str | None = None,
        q: str | None = None,
        entity_type: str | None = None,
        page_size: int = 50,
    ) -> GraphCatalogPageResult:
        """Entity catalog with keyset pagination by episode chapter desc + uuid asc."""
        try:
            n = max(1, min(int(page_size), _CATALOG_PAGE_SIZE_MAX))
        except (TypeError, ValueError):
            n = _CATALOG_PAGE_SIZE_MAX

        q_norm = (q or "").strip() or None
        type_norm = (entity_type or "").strip() or None
        fingerprint = _catalog_filter_fingerprint(q_norm, type_norm)
        cur = (
            _decode_catalog_cursor(cursor, group_id, fingerprint)
            if cursor
            else None
        )

        query = """
        MATCH (n:Entity {group_id: $group_id})
        WHERE n.uuid IS NOT NULL AND n.uuid <> ''
          AND ($q IS NULL OR toLower(coalesce(n.name, '')) CONTAINS $q_normalized)
        WITH n,
             coalesce(
               head([t IN $known_entity_types WHERE t IN labels(n)]),
               'Other'
             ) AS entity_type
        WHERE $entity_type IS NULL OR entity_type = $entity_type
        OPTIONAL MATCH (episode:Episodic {group_id: $group_id})-[:MENTIONS]->(n)
        WITH n, entity_type,
             max(
               CASE
                 WHEN toString(episode.name) =~ '^[0-9]+$'
                 THEN toInteger(toString(episode.name))
                 ELSE null
               END
             ) AS latest_ep
        WITH n, entity_type, coalesce(latest_ep, -1) AS episode_sort_key
        WHERE $cursor_episode IS NULL
           OR episode_sort_key < $cursor_episode
           OR (episode_sort_key = $cursor_episode AND n.uuid > $cursor_uuid)
        RETURN n.uuid AS uuid,
               coalesce(n.name, '') AS name,
               labels(n) AS labels,
               entity_type,
               coalesce(n.summary, '') AS summary,
               episode_sort_key
        ORDER BY episode_sort_key DESC, uuid ASC
        LIMIT $fetch_limit
        """
        params = {
            "group_id": group_id,
            "q": q_norm,
            "q_normalized": (q_norm or "").lower() if q_norm else None,
            "entity_type": type_norm,
            "known_entity_types": KNOWN_ENTITY_TYPES,
            "cursor_episode": cur.episode_sort_key if cur else None,
            "cursor_uuid": cur.entity_uuid if cur else None,
            "fetch_limit": n + 1,
        }
        driver = self.graphiti.driver
        try:
            async with driver.session(database=self._driver_database()) as session:
                result = await session.run(query, **params)
                rows = await result.data()
        except GraphCatalogCursorError:
            raise
        except Exception as e:
            raise GraphitiServiceError(f"list_graph_catalog failed: {e}") from e

        mapped: list[dict[str, Any]] = []
        for row in rows:
            uuid = row.get("uuid") or ""
            if not uuid:
                continue
            try:
                episode_sort_key = int(row.get("episode_sort_key", -1))
            except (TypeError, ValueError):
                episode_sort_key = -1
            mapped.append(
                {
                    "uuid": uuid,
                    "name": row.get("name") or "",
                    "labels": list(row.get("labels") or []),
                    "entity_type": row.get("entity_type") or "Other",
                    "summary": row.get("summary") or "",
                    "episode_sort_key": episode_sort_key,
                }
            )

        has_more = len(mapped) > n
        items = mapped[:n]
        next_cursor = None
        if has_more and items:
            last = items[-1]
            next_cursor = _encode_catalog_cursor(
                group_id,
                fingerprint,
                last["episode_sort_key"],
                last["uuid"],
            )
        return GraphCatalogPageResult(
            items=items,
            next_cursor=next_cursor,
            has_more=has_more,
        )

    async def list_graph_nodes(
        self,
        group_id: str,
        center_uuid: str,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """One-hop Entity neighborhood around center (includes isolated center)."""
        query = """
        MATCH (center:Entity {uuid: $center_uuid, group_id: $group_id})
        OPTIONAL MATCH (center)-[:RELATES_TO]-(neighbor:Entity)
        WHERE neighbor.group_id = $group_id
        WITH center, collect(DISTINCT neighbor) AS neighbors
        WITH [center] + neighbors AS nodes
        UNWIND nodes AS n
        WITH DISTINCT n
        RETURN n.uuid AS uuid, n.name AS name, labels(n) AS labels, n.summary AS summary
        LIMIT $limit
        """
        driver = self.graphiti.driver
        params = {
            "group_id": group_id,
            "center_uuid": center_uuid,
            "limit": int(limit),
        }
        try:
            async with driver.session(database=self._driver_database()) as session:
                result = await session.run(query, **params)
                rows = await result.data()
            return [
                {
                    "uuid": row.get("uuid") or "",
                    "name": row.get("name") or "",
                    "labels": list(row.get("labels") or []),
                    "summary": row.get("summary") or "",
                }
                for row in rows
                if row.get("uuid")
            ]
        except Exception as e:
            raise GraphitiServiceError(f"list_graph_nodes failed: {e}") from e

    async def list_graph_edges(
        self,
        group_id: str,
        center_uuid: str,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """One-hop RELATES_TO edges incident to center (both directions)."""
        query = """
        MATCH (center:Entity {uuid: $center_uuid, group_id: $group_id})
              -[r:RELATES_TO]-
              (other:Entity)
        WHERE other.group_id = $group_id
        WITH DISTINCT r
        RETURN r.uuid AS uuid,
               r.name AS name,
               r.fact AS fact,
               startNode(r).uuid AS source_uuid,
               endNode(r).uuid AS target_uuid
        LIMIT $limit
        """
        driver = self.graphiti.driver
        params = {
            "group_id": group_id,
            "center_uuid": center_uuid,
            "limit": int(limit),
        }
        try:
            async with driver.session(database=self._driver_database()) as session:
                result = await session.run(query, **params)
                rows = await result.data()
            return [
                {
                    "uuid": row.get("uuid") or "",
                    "name": row.get("name") or "",
                    "fact": row.get("fact") or "",
                    "source_uuid": row.get("source_uuid") or "",
                    "target_uuid": row.get("target_uuid") or "",
                }
                for row in rows
                if row.get("uuid")
            ]
        except Exception as e:
            raise GraphitiServiceError(f"list_graph_edges failed: {e}") from e

    async def get_node_by_uuid(
        self,
        group_id: str,
        uuid: str,
    ) -> dict[str, Any] | None:
        """单点 Entity 读 by uuid。缺失返回 None（非错误）。"""
        query = """
        MATCH (n:Entity {uuid: $uuid, group_id: $group_id})
        RETURN n.uuid AS uuid, n.name AS name, labels(n) AS labels, n.summary AS summary
        LIMIT 1
        """
        driver = self.graphiti.driver
        params = {"group_id": group_id, "uuid": uuid}
        try:
            async with driver.session(database=self._driver_database()) as session:
                result = await session.run(query, **params)
                rows = await result.data()
        except Exception as e:
            raise GraphitiServiceError(f"get_node_by_uuid failed: {e}") from e
        if not rows:
            return None
        row = rows[0]
        if not row.get("uuid"):
            return None
        return {
            "uuid": row.get("uuid") or "",
            "name": row.get("name") or "",
            "labels": list(row.get("labels") or []),
            "summary": row.get("summary") or "",
        }

    async def get_edge_by_uuid(
        self,
        group_id: str,
        uuid: str,
    ) -> dict[str, Any] | None:
        """单点 RELATES_TO 读 by uuid。缺失返回 None（非错误）。"""
        query = """
        MATCH (n:Entity {group_id: $group_id})-[r:RELATES_TO]-(m:Entity)
        WHERE r.uuid = $uuid AND m.group_id = $group_id
        RETURN r.uuid AS uuid,
               r.name AS name,
               r.fact AS fact,
               startNode(r).uuid AS source_uuid,
               endNode(r).uuid AS target_uuid
        LIMIT 1
        """
        driver = self.graphiti.driver
        params = {"group_id": group_id, "uuid": uuid}
        try:
            async with driver.session(database=self._driver_database()) as session:
                result = await session.run(query, **params)
                rows = await result.data()
        except Exception as e:
            raise GraphitiServiceError(f"get_edge_by_uuid failed: {e}") from e
        if not rows:
            return None
        row = rows[0]
        if not row.get("uuid"):
            return None
        return {
            "uuid": row.get("uuid") or "",
            "name": row.get("name") or "",
            "fact": row.get("fact") or "",
            "source_uuid": row.get("source_uuid") or "",
            "target_uuid": row.get("target_uuid") or "",
        }

    async def get_graph_seed(self, group_id: str) -> dict[str, Any] | None:
        """Most recently created Entity in group, or None if empty."""
        query = """
        MATCH (n:Entity {group_id: $group_id})
        RETURN n.uuid AS uuid, n.name AS name, labels(n) AS labels, n.summary AS summary
        ORDER BY n.created_at DESC
        LIMIT 1
        """
        driver = self.graphiti.driver
        try:
            async with driver.session(database=self._driver_database()) as session:
                result = await session.run(query, group_id=group_id)
                rows = await result.data()
            if not rows:
                return None
            row = rows[0]
            uuid = row.get("uuid") or ""
            if not uuid:
                return None
            return {
                "uuid": uuid,
                "name": row.get("name") or "",
                "labels": list(row.get("labels") or []),
                "summary": row.get("summary") or "",
            }
        except Exception as e:
            raise GraphitiServiceError(f"get_graph_seed failed: {e}") from e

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
        from app.core.chapter_summary_history import load_recent_chapter_summaries_via_factory

        return await asyncio.to_thread(
            load_recent_chapter_summaries_via_factory,
            self._history_session_factory,
            novel_id,
            limit,
        )

    async def get_pre_chapter_time(
        self, novel_code: str, chapter_name: str
    ) -> tuple[datetime, datetime]:
        """Episode valid_at 之前的时间窗（对齐 memory-server _get_pre_chapter_time）。"""
        start_time = datetime.fromtimestamp(0)
        episodes = await self.search_chapter_in_graph(novel_code, chapter_name)
        if episodes:
            episode = episodes[0]["a"]
            episode_time = episode["valid_at"]
            native = episode_time.to_native() if hasattr(episode_time, "to_native") else episode_time
            end_time = native - timedelta(seconds=1)
        else:
            end_time = datetime.now()
        return start_time, end_time

    async def execute_graph_query(
        self,
        novel_code: str,
        date_range: tuple[datetime, datetime] | None = None,
        entities: list[str] | None = None,
        limit: int = 10,
    ) -> dict[str, Any]:
        """按 Episodic 时间窗拉取关联 Entity 节点与 RELATES_TO 边。

        移植自 memory-server GraphitiService.execute_graph_query。
        """
        valid_entity_types = ["Character", "Event", "Faction", "Skill", "Item"]
        if entities:
            filtered = [e for e in entities if e in valid_entity_types]
            entities = filtered or None

        combined_result: dict[str, Any] = {
            "nodes": {},
            "relationships": {
                "Character-Character": [],
                "Character-Event": [],
                "Character-Faction": [],
                "Character-Skill": [],
                "Character-Item": [],
            },
        }
        processed_nodes: dict[str, bool] = {}
        node_counters = {t: 0 for t in valid_entity_types}
        uuid_to_id_map: dict[str, str] = {}
        uuid_to_type_map: dict[str, str] = {}
        processed_relationships = {
            key: set() for key in combined_result["relationships"]
        }

        episodic_query = """
        MATCH (e:Episodic)
        WHERE e.group_id = $group_id
        """
        params: dict[str, Any] = {"group_id": novel_code}
        if date_range and len(date_range) == 2:
            start_date, end_date = date_range
            episodic_query += """
            AND datetime(e.valid_at) >= datetime($start_date)
            AND datetime(e.valid_at) <= datetime($end_date)
            """
            params["start_date"] = start_date.isoformat()
            params["end_date"] = end_date.isoformat()
        episodic_query += (
            " RETURN e.uuid as uuid, e.name as name, e.valid_at as valid_at"
            f" ORDER BY e.valid_at DESC LIMIT {int(limit)}"
        )

        try:
            driver = self.graphiti.driver
            async with driver.session(database=self._driver_database()) as session:
                episodic_result = await session.run(episodic_query, **params)
                episodic_nodes = await episodic_result.data()
                if not episodic_nodes:
                    return combined_result

                entity_filter = ""
                if entities:
                    parts = [f"b1:{e} OR b2:{e}" for e in entities]
                    entity_filter = f" AND ({' OR '.join(parts)})"

                for node in episodic_nodes:
                    uuid = node["uuid"]
                    chapter_name = node["name"]
                    relationship_query = f"""
                    MATCH (a {{uuid: $uuid}})-[r1]-(b1:Entity),
                          (a)-[r3]-(b2),
                          (b1:Entity)-[r2:RELATES_TO]-(b2:Entity)
                    WHERE b1 <> b2
                    AND (b1:Character OR b1:Event OR b1:Faction OR b1:Skill OR b1:Item)
                    AND (b2:Character OR b2:Event OR b2:Faction OR b2:Skill OR b2:Item){entity_filter}
                    RETURN b1, b2, r2.fact as fact, r2.name as name
                    """
                    relationship_result = await session.run(
                        relationship_query, uuid=uuid
                    )
                    records = await relationship_result.data()
                    if not records:
                        continue

                    for record in records:
                        for node_key in ("b1", "b2"):
                            ent = record[node_key]
                            node_uuid = ent["uuid"]
                            if node_uuid in processed_nodes:
                                continue
                            node_type = None
                            for label in ent.get("labels", []) or []:
                                if label in node_counters:
                                    node_type = label
                                    break
                            if not node_type:
                                node_type = "Character"
                            if entities and node_type not in entities:
                                continue
                            node_counters[node_type] += 1
                            node_id = f"{node_type[0]}{node_counters[node_type]}"
                            combined_result["nodes"].setdefault(node_type, [])
                            node_data: dict[str, Any] = {
                                "id": node_id,
                                "name": ent["name"],
                                "summary": ent.get("summary", ""),
                            }
                            model_class = ENTITY_MODELS.get(node_type)
                            if model_class is not None:
                                for field in model_class.model_fields.keys():
                                    if field in ent and ent[field] is not None:
                                        node_data[field] = ent[field]
                            combined_result["nodes"][node_type].append(node_data)
                            processed_nodes[node_uuid] = True
                            uuid_to_id_map[node_uuid] = node_id
                            uuid_to_type_map[node_uuid] = node_type

                    for record in records:
                        source_uuid = record["b1"]["uuid"]
                        target_uuid = record["b2"]["uuid"]
                        if (
                            source_uuid not in uuid_to_id_map
                            or target_uuid not in uuid_to_id_map
                        ):
                            continue
                        source_id = uuid_to_id_map[source_uuid]
                        target_id = uuid_to_id_map[target_uuid]
                        source_type = uuid_to_type_map[source_uuid]
                        target_type = uuid_to_type_map[target_uuid]
                        relation_category = _relation_category(source_type, target_type)
                        if not relation_category:
                            continue
                        relation_key = tuple(sorted([source_id, target_id]))
                        if relation_key in processed_relationships[relation_category]:
                            continue
                        combined_result["relationships"][relation_category].append({
                            "source": source_id,
                            "target": target_id,
                            "chapter": chapter_name,
                            "name": record["name"],
                            "fact": record["fact"],
                        })
                        processed_relationships[relation_category].add(relation_key)

                for rel_type in list(combined_result["relationships"].keys()):
                    if not combined_result["relationships"][rel_type]:
                        del combined_result["relationships"][rel_type]
                for node_type in list(combined_result["nodes"].keys()):
                    if not combined_result["nodes"][node_type]:
                        del combined_result["nodes"][node_type]
                return combined_result
        except Exception as e:
            raise GraphitiServiceError(f"执行图查询失败: {e}") from e

    async def get_history_record(
        self,
        entities: list[str] | None,
        novel_code: str,
        limit: int,
        date_range: tuple[datetime, datetime] | None = None,
    ) -> str:
        """对齐 memory-server SceneService.get_history_record。"""
        if limit == 0:
            return ""
        results = await self.execute_graph_query(
            novel_code=novel_code,
            limit=limit,
            entities=entities or None,
            date_range=date_range,
        )
        return json.dumps(results, ensure_ascii=False, default=str)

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
                # top_k is a soft target; combined mode floors limit so edge endpoints survive.
                top_k = int(q.get("top_k") or 10)
                sr = await self.search(
                    query=query_text,
                    novel_code=novel_code,
                    num_results=max(top_k, 10),
                    node_labels=q.get("node_labels"),
                    edge_types=q.get("edge_types"),
                    mode="combined",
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
        self,
        novel_id: int,
        chapter_guides: str,
        novel_code: str,
        *,
        chapter_name: str | None = None,
    ) -> dict[str, Any]:
        """4-step writer-context pipeline: history → batch queries → search → refine."""
        import json as _json

        # Step 1 — SQL chapters.summary history (not Graphiti episodic graph)
        _ = chapter_name  # reserved for future pre-chapter filtering on SQL path
        history = await self.query_history_records(novel_code, limit=10)
        history_text = _json.dumps(history, ensure_ascii=False, default=str)
        history_count = len(history)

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
                "history_count": history_count,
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


def _relation_category(source_type: str, target_type: str) -> str | None:
    pairs = {
        frozenset({"Character"}): "Character-Character",
        frozenset({"Character", "Event"}): "Character-Event",
        frozenset({"Character", "Faction"}): "Character-Faction",
        frozenset({"Character", "Skill"}): "Character-Skill",
        frozenset({"Character", "Item"}): "Character-Item",
    }
    return pairs.get(frozenset({source_type, target_type}))


def _novel_id_from_code(novel_code: str) -> int | None:
    prefix = "novel_"
    value = str(novel_code or "").strip()
    if not value.startswith(prefix):
        return None
    try:
        return int(value[len(prefix):])
    except (TypeError, ValueError):
        return None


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
