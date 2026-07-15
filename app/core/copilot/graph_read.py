"""Copilot 只读图网关。

entity/relationship 读主源切换为 Graphiti（与 Atlas 同真相）。本模块把图谱
uuid 行投影为瞬态 WorldEntity/WorldRelationship ORM 实例，供 ScopeSnapshot 与
research_tools 复用下游 40+ 处属性访问逻辑——实例不入 session、不 flush，
``.id`` 持图谱 uuid 字符串（非 RDB int 主键）。
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field

from app.core.graphiti.lifecycle import get_graphiti_service, graph_group_id
from app.core.graphiti.service import GraphitiService, GraphitiServiceError
from app.models import WorldEntity, WorldRelationship

logger = logging.getLogger(__name__)


class CopilotGraphError(Exception):
    """Copilot 图读失败哨兵。供 run 编排层显式失败，禁止 one_shot_fallback 吞掉（P3）。"""


@dataclass(frozen=True)
class GraphEntityView:
    """Copilot 侧实体图投影。对外 id 恒为图谱 uuid。"""

    id: str
    name: str
    entity_type: str = "Other"
    description: str = ""
    aliases: list[str] = field(default_factory=list)
    summary: str = ""


@dataclass(frozen=True)
class GraphRelationshipView:
    """Copilot 侧关系图投影。source_id/target_id 均为图谱 uuid。"""

    id: str
    source_id: str
    target_id: str
    label: str = ""
    description: str = ""


def _entity_type_from_labels(labels: list[str]) -> str:
    return next((label for label in labels if label != "Entity"), "Other")


class CopilotGraphReadGateway:
    """有界只读图网关。所有读操作失败统一抛 CopilotGraphError，不降级 RDB（P3）。"""

    def __init__(self, novel_id: int, service: GraphitiService | None = None) -> None:
        self.novel_id = int(novel_id)
        self.group_id = graph_group_id(self.novel_id)
        self._service = service

    def _svc(self) -> GraphitiService:
        return self._service if self._service is not None else get_graphiti_service()

    async def list_entities(self, limit: int) -> list[GraphEntityView]:
        rows = await self._run(lambda svc: svc.list_graph_catalog(self.group_id, limit))
        views = [self._row_to_view(row) for row in rows]
        logger.debug("graph_read source=graphiti entities group=%s count=%d", self.group_id, len(views))
        return views

    async def list_relationships(self, limit: int) -> list[GraphRelationshipView]:
        rows = await self._run(lambda svc: svc.list_graph_edges_for_group(self.group_id, limit))
        views = [self._row_to_rel_view(row) for row in rows]
        logger.debug("graph_read source=graphiti relationships group=%s count=%d", self.group_id, len(views))
        return views

    async def get_entity(self, uuid: str) -> GraphEntityView | None:
        row = await self._run(lambda svc: svc.get_node_by_uuid(self.group_id, uuid))
        return self._row_to_view(row) if row else None

    async def get_relationship(self, uuid: str) -> GraphRelationshipView | None:
        row = await self._run(lambda svc: svc.get_edge_by_uuid(self.group_id, uuid))
        return self._row_to_rel_view(row) if row else None

    async def list_neighborhood(
        self, center_uuid: str, limit: int
    ) -> tuple[list[GraphEntityView], list[GraphRelationshipView]]:
        """P4 focus 剖面：中心 + 一跳节点 + 一跳 edges。"""
        node_rows, edge_rows = await self._gather(
            lambda svc: svc.list_graph_nodes(self.group_id, center_uuid, limit),
            lambda svc: svc.list_graph_edges(self.group_id, center_uuid, limit),
        )
        nodes = [self._row_to_view(r) for r in node_rows]
        edges = [self._row_to_rel_view(r) for r in edge_rows]
        return nodes, edges

    # -- projection: View -> 瞬态 ORM（不入 session、不 flush，.id=uuid）--

    def project_entity(self, view: GraphEntityView) -> WorldEntity:
        return WorldEntity(
            id=view.id,
            novel_id=self.novel_id,
            name=view.name,
            entity_type=view.entity_type,
            description=view.description,
            aliases=list(view.aliases),
            origin="worldgen",
            status="confirmed",
        )

    def project_relationship(self, view: GraphRelationshipView) -> WorldRelationship:
        return WorldRelationship(
            id=view.id,
            novel_id=self.novel_id,
            source_id=view.source_id,
            target_id=view.target_id,
            label=view.label,
            description=view.description,
            visibility="active",
            origin="worldgen",
            status="confirmed",
        )

    # -- internals --

    @staticmethod
    def _row_to_view(row: dict) -> GraphEntityView:
        return GraphEntityView(
            id=row.get("uuid") or "",
            name=row.get("name") or "",
            entity_type=_entity_type_from_labels(list(row.get("labels") or [])),
            description=row.get("summary") or "",
            aliases=[],
            summary=row.get("summary") or "",
        )

    @staticmethod
    def _row_to_rel_view(row: dict) -> GraphRelationshipView:
        return GraphRelationshipView(
            id=row.get("uuid") or "",
            source_id=row.get("source_uuid") or "",
            target_id=row.get("target_uuid") or "",
            label=row.get("name") or "",
            description=row.get("fact") or "",
        )

    async def _run(self, fn):
        svc = self._svc()
        try:
            return await fn(svc)
        except CopilotGraphError:
            raise
        except GraphitiServiceError as e:
            raise CopilotGraphError(f"graph read failed: {e}") from e
        except Exception as e:
            raise CopilotGraphError(f"graph read error: {e}") from e

    async def _gather(self, *fns):
        svc = self._svc()
        try:
            return await asyncio.gather(*(fn(svc) for fn in fns))
        except CopilotGraphError:
            raise
        except GraphitiServiceError as e:
            raise CopilotGraphError(f"graph read failed: {e}") from e
        except Exception as e:
            raise CopilotGraphError(f"graph read error: {e}") from e
