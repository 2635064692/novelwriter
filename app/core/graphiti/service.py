"""Graphiti 图谱服务（迁移自 llm_novel，去除 ThreadPoolManager/Dify/DTW）。

保留入图契约：同 group+name 先删后写（R7 硬约束）。
Graphiti 客户端由 initialize() 显式产出并挂到 self._graphiti。
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any

from graphiti_core import Graphiti
from graphiti_core.cross_encoder import OpenAIRerankerClient
from graphiti_core.embedder import OpenAIEmbedder, OpenAIEmbedderConfig
from graphiti_core.helpers import DEFAULT_DATABASE
from graphiti_core.llm_client import LLMConfig
from graphiti_core.llm_client.openai_generic_client import OpenAIGenericClient
from graphiti_core.nodes import EpisodeType
from graphiti_core.search.search_config_recipes import COMBINED_HYBRID_SEARCH_RRF
from graphiti_core.search.search_filters import SearchFilters
from openai import AsyncOpenAI

from app.config import get_settings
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

    @property
    def graphiti(self) -> Graphiti:
        if self._graphiti is None:
            raise GraphitiServiceError("服务未初始化，请先调用 initialize() 方法")
        return self._graphiti

    async def initialize(self) -> Graphiti:
        """构建 Graphiti 客户端（OpenAIGenericClient + bge-m3 embedder + Reranker）。"""
        try:
            settings = get_settings()
            openai_client = AsyncOpenAI(
                api_key=settings.graphiti_api_key,
                base_url=settings.graphiti_api_base_url,
            )
            llm_config = LLMConfig(
                small_model=settings.graphiti_llm_small_model,
                model=settings.graphiti_llm_model,
            )
            graphiti = Graphiti(
                settings.graphiti_neo4j_url,
                settings.graphiti_neo4j_user,
                settings.graphiti_neo4j_password,
                llm_client=OpenAIGenericClient(config=llm_config, client=openai_client),
                embedder=OpenAIEmbedder(
                    config=OpenAIEmbedderConfig(embedding_model=settings.graphiti_embedder_model),
                    client=openai_client,
                ),
                cross_encoder=OpenAIRerankerClient(config=llm_config, client=openai_client),
            )
            self._graphiti = graphiti
            logger.info("Graphiti 服务初始化成功")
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
        num_results: int = 1,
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

            config = COMBINED_HYBRID_SEARCH_RRF
            config.limit = 10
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
        """先删后写：回查同 group+name 的旧 episode，存在则删除并返回其 valid_at，
        不存在则返回当前时间（R7 硬约束）。"""
        episodes = await self.search_chapter_in_graph(novel_code=group, chapter_name=name)
        if episodes and len(episodes) > 0:
            episode = episodes[0]["a"]
            episode_time = episode["valid_at"]
            await self.remove_episode(episode["uuid"])
            return episode_time.to_native()
        return datetime.now()
