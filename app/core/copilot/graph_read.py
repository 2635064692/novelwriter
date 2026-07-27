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
from uuid import UUID

from app.core.graphiti.lifecycle import get_graphiti_service, graph_group_id
from app.core.graphiti.service import GraphitiService, GraphitiServiceError
from app.models import WorldEntity, WorldRelationship

logger = logging.getLogger(__name__)

# Product dual top-k (not MCP literal max_nodes/facts=10). Overfetch before pack cap.
GRAPH_CHANNEL_CAP = 5
GRAPH_SEARCH_OVERFETCH = 2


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


def normalize_graph_uuid(value: object) -> str | None:
    """Return a canonical Graphiti UUID string, or None for malformed input."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    try:
        return str(UUID(text))
    except ValueError:
        return None


class CopilotGraphReadGateway:
    """有界只读图网关。所有读操作失败统一抛 CopilotGraphError，不降级 RDB（P3）。"""

    def __init__(self, novel_id: int, service: GraphitiService | None = None) -> None:
        self.novel_id = int(novel_id)
        self.group_id = graph_group_id(self.novel_id)
        self._service = service

    def _svc(self) -> GraphitiService:
        return self._service if self._service is not None else get_graphiti_service()

    async def list_entities(self, limit: int) -> list[GraphEntityView]:
        if limit <= 0:
            return []
        out: list[GraphEntityView] = []
        seen: set[str] = set()
        cursor: str | None = None
        while len(out) < limit:
            remaining = limit - len(out)
            page = await self._run(
                lambda svc, c=cursor, n=remaining: svc.list_graph_catalog(
                    self.group_id,
                    cursor=c,
                    page_size=min(50, n),
                )
            )
            for row in page.items:
                uuid = row.get("uuid") or ""
                if not uuid or uuid in seen:
                    continue
                seen.add(uuid)
                out.append(self._row_to_view(row))
                if len(out) >= limit:
                    break
            if not page.next_cursor:
                break
            if page.next_cursor == cursor:
                break
            cursor = page.next_cursor
        logger.debug(
            "graph_read source=graphiti entities group=%s count=%d",
            self.group_id,
            len(out),
        )
        return out[:limit]

    async def search_nodes(
        self,
        query: str,
        limit: int,
        *,
        entity_types: list[str] | None = None,
        center_uuid: str | None = None,
    ) -> list[GraphEntityView]:
        q = (query or "").strip()
        if not q:
            return []
        lim = max(1, min(int(limit), 50))
        sr = await self._run(
            lambda svc: svc.search(
                query=q,
                novel_code=self.group_id,
                num_results=lim,
                node_labels=entity_types,
                center_node_uuid=center_uuid,
                mode="node",
            )
        )
        entities, _ = self._search_result_to_views(sr)
        logger.debug(
            "graph_read source=graphiti mode=node center=%s group=%s count=%d",
            bool(center_uuid),
            self.group_id,
            len(entities),
        )
        return entities[:lim]

    async def search_facts(
        self,
        query: str,
        limit: int,
        *,
        edge_types: list[str] | None = None,
        center_uuid: str | None = None,
    ) -> list[GraphRelationshipView]:
        q = (query or "").strip()
        if not q:
            return []
        lim = max(1, min(int(limit), 50))
        sr = await self._run(
            lambda svc: svc.search(
                query=q,
                novel_code=self.group_id,
                num_results=lim,
                edge_types=edge_types,
                center_node_uuid=center_uuid,
                mode="edge",
            )
        )
        _, relationships = self._search_result_to_views(sr)
        logger.debug(
            "graph_read source=graphiti mode=edge center=%s group=%s count=%d",
            bool(center_uuid),
            self.group_id,
            len(relationships),
        )
        return relationships[:lim]

    async def search(
        self, query: str, limit: int
    ) -> tuple[list[GraphEntityView], list[GraphRelationshipView]]:
        """find world_rows：非空 dual node+edge；空 query 时 catalog 实体、关系空（compat）。"""
        q = (query or "").strip()
        if not q:
            entities = await self.list_entities(limit)
            return entities, []

        channel = min(int(limit), GRAPH_CHANNEL_CAP)
        fetch = min(50, max(1, channel * GRAPH_SEARCH_OVERFETCH))
        entities, relationships = await asyncio.gather(
            self.search_nodes(q, fetch),
            self.search_facts(q, fetch),
        )
        logger.debug(
            "graph_read source=graphiti mode=dual group=%s entities=%d relationships=%d",
            self.group_id,
            len(entities),
            len(relationships),
        )
        return list(entities), list(relationships)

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
        raw_type = row.get("entity_type")
        if isinstance(raw_type, str) and raw_type.strip():
            entity_type = raw_type.strip()
        else:
            entity_type = _entity_type_from_labels(list(row.get("labels") or []))
        return GraphEntityView(
            id=row.get("uuid") or "",
            name=row.get("name") or "",
            entity_type=entity_type,
            description=row.get("summary") or "",
            aliases=[],
            summary=row.get("summary") or "",
        )

    @staticmethod
    def _row_to_rel_view(row: dict) -> GraphRelationshipView:
        return GraphRelationshipView(
            id=row.get("uuid") or "",
            source_id=row.get("source_uuid") or row.get("source_node_uuid") or "",
            target_id=row.get("target_uuid") or row.get("target_node_uuid") or "",
            label=row.get("name") or "",
            description=row.get("fact") or "",
        )

    def _search_result_to_views(
        self, sr: object
    ) -> tuple[list[GraphEntityView], list[GraphRelationshipView]]:
        nodes = getattr(sr, "nodes", None) or []
        edges = getattr(sr, "edges", None) or []
        entities: list[GraphEntityView] = []
        seen_e: set[str] = set()
        for n in nodes:
            uid = getattr(n, "uuid", "") or ""
            if not uid or uid in seen_e:
                continue
            seen_e.add(uid)
            labels = list(getattr(n, "labels", None) or [])
            summary = getattr(n, "summary", None) or ""
            entities.append(
                GraphEntityView(
                    id=uid,
                    name=getattr(n, "name", "") or "",
                    entity_type=_entity_type_from_labels(labels),
                    description=summary,
                    aliases=[],
                    summary=summary,
                )
            )
        relationships: list[GraphRelationshipView] = []
        seen_r: set[str] = set()
        for e in edges:
            uid = getattr(e, "uuid", "") or ""
            key = uid or f"{getattr(e, 'source_node_uuid', '')}->{getattr(e, 'target_node_uuid', '')}:{getattr(e, 'name', '')}"
            if key in seen_r:
                continue
            seen_r.add(key)
            relationships.append(
                GraphRelationshipView(
                    id=uid or key,
                    source_id=getattr(e, "source_node_uuid", "") or "",
                    target_id=getattr(e, "target_node_uuid", "") or "",
                    label=getattr(e, "name", "") or "",
                    description=getattr(e, "fact", "") or "",
                )
            )
        return entities, relationships

    async def _run(self, fn):
        try:
            svc = self._svc()
            return await fn(svc)
        except CopilotGraphError:
            raise
        except GraphitiServiceError as e:
            raise CopilotGraphError(f"graph read failed: {e}") from e
        except Exception as e:
            raise CopilotGraphError(f"graph read error: {e}") from e

    async def _gather(self, *fns):
        try:
            svc = self._svc()
            return await asyncio.gather(*(fn(svc) for fn in fns))
        except CopilotGraphError:
            raise
        except GraphitiServiceError as e:
            raise CopilotGraphError(f"graph read failed: {e}") from e
        except Exception as e:
            raise CopilotGraphError(f"graph read error: {e}") from e
