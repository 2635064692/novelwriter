"""Pure validation and mapping for pre-extracted entity/relation JSON → Graphiti objects."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from graphiti_core.edges import EntityEdge
from graphiti_core.nodes import EntityNode

from app.core.graphiti.graph_model import EDGE_TYPES, ENTITY_MODELS
from app.core.graphiti.neo4j_attr_sanitize import sanitize_neo4j_props


class TripletPayloadError(ValueError):
    """Raised when pre-extracted triplet payload fails validation."""


@dataclass(frozen=True, slots=True)
class ExtractedEntitySpec:
    local_id: int
    entity_type: str
    name: str
    summary: str
    attributes: dict[str, Any]


@dataclass(frozen=True, slots=True)
class ExtractedRelationSpec:
    index: int
    relation_type: str
    source_id: int
    target_id: int
    fact: str
    attributes: dict[str, Any]


@dataclass(frozen=True, slots=True)
class TripletIngestPlan:
    entities_by_id: dict[int, ExtractedEntitySpec]
    relations: tuple[ExtractedRelationSpec, ...]
    referenced_entity_ids: frozenset[int]


@dataclass(frozen=True, slots=True)
class TripletInput:
    relation_index: int
    source_node: EntityNode
    edge: EntityEdge
    target_node: EntityNode


def _require_local_id(value: Any, *, ctx: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TripletPayloadError(f"{ctx}: id must be a non-bool integer, got {value!r}")
    return value


def _nonempty_text(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text or None


def _entity_content_dict(raw: Any, *, ctx: str) -> dict[str, Any]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise TripletPayloadError(f"{ctx}: content must be an object")
    return raw


def _parse_entity(item: Any, *, index: int) -> ExtractedEntitySpec:
    ctx = f"entity[{index}]"
    if not isinstance(item, dict):
        raise TripletPayloadError(f"{ctx}: must be an object")

    local_id = _require_local_id(item.get("id"), ctx=ctx)
    entity_type = item.get("type")
    if not isinstance(entity_type, str) or entity_type not in ENTITY_MODELS:
        raise TripletPayloadError(
            f"{ctx}: type must be one of {sorted(ENTITY_MODELS)}, got {entity_type!r}"
        )

    content = _entity_content_dict(item.get("content"), ctx=ctx)
    name = _nonempty_text(content.get("name"))
    if name is None:
        raise TripletPayloadError(f"{ctx}: content.name must be a non-empty string")

    attrs_src = {k: v for k, v in content.items() if k != "name"}
    attributes = sanitize_neo4j_props(attrs_src)
    summary = _nonempty_text(content.get("description")) or ""
    return ExtractedEntitySpec(
        local_id=local_id,
        entity_type=entity_type,
        name=name,
        summary=summary,
        attributes=attributes,
    )


def _specs_equal(a: ExtractedEntitySpec, b: ExtractedEntitySpec) -> bool:
    return (
        a.local_id == b.local_id
        and a.entity_type == b.entity_type
        and a.name == b.name
        and a.summary == b.summary
        and a.attributes == b.attributes
    )


def _relation_content_dict(raw: Any, *, ctx: str) -> dict[str, Any]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise TripletPayloadError(f"{ctx}: content must be an object")
    return raw


def _derive_fact(
    content: dict[str, Any],
    *,
    relation_type: str,
    source_name: str,
    target_name: str,
) -> str:
    for key in ("fact", "description"):
        text = _nonempty_text(content.get(key))
        if text is not None:
            return text
    return f"{source_name} {relation_type} {target_name}"


def parse_triplet_payload(payload: Any) -> TripletIngestPlan:
    if not isinstance(payload, dict):
        raise TripletPayloadError("payload must be a dict")

    raw_entities = payload.get("entity")
    raw_relations = payload.get("relation")
    if raw_entities is None:
        raw_entities = []
    if raw_relations is None:
        raw_relations = []
    if not isinstance(raw_entities, list):
        raise TripletPayloadError("entity must be a list")
    if not isinstance(raw_relations, list):
        raise TripletPayloadError("relation must be a list")

    entities_by_id: dict[int, ExtractedEntitySpec] = {}
    for index, item in enumerate(raw_entities):
        spec = _parse_entity(item, index=index)
        existing = entities_by_id.get(spec.local_id)
        if existing is None:
            entities_by_id[spec.local_id] = spec
        elif not _specs_equal(existing, spec):
            raise TripletPayloadError(
                f"entity id {spec.local_id}: conflicting definitions"
            )

    relations: list[ExtractedRelationSpec] = []
    referenced: set[int] = set()
    for index, item in enumerate(raw_relations):
        ctx = f"relation[{index}]"
        if not isinstance(item, dict):
            raise TripletPayloadError(f"{ctx}: must be an object")

        relation_type = item.get("type")
        if not isinstance(relation_type, str) or relation_type not in EDGE_TYPES:
            raise TripletPayloadError(
                f"{ctx}: type must be one of {sorted(EDGE_TYPES)}, got {relation_type!r}"
            )

        source_id = _require_local_id(item.get("from"), ctx=f"{ctx}.from")
        target_id = _require_local_id(item.get("to"), ctx=f"{ctx}.to")
        if source_id not in entities_by_id:
            raise TripletPayloadError(f"{ctx}: from id {source_id} not found in entity")
        if target_id not in entities_by_id:
            raise TripletPayloadError(f"{ctx}: to id {target_id} not found in entity")

        content = _relation_content_dict(item.get("content"), ctx=ctx)
        attributes = sanitize_neo4j_props(content)
        source = entities_by_id[source_id]
        target = entities_by_id[target_id]
        fact = _derive_fact(
            content,
            relation_type=relation_type,
            source_name=source.name,
            target_name=target.name,
        )
        relations.append(
            ExtractedRelationSpec(
                index=index,
                relation_type=relation_type,
                source_id=source_id,
                target_id=target_id,
                fact=fact,
                attributes=attributes,
            )
        )
        referenced.add(source_id)
        referenced.add(target_id)

    filtered = {eid: entities_by_id[eid] for eid in referenced}
    return TripletIngestPlan(
        entities_by_id=filtered,
        relations=tuple(relations),
        referenced_entity_ids=frozenset(referenced),
    )


def build_entity_nodes(
    plan: TripletIngestPlan,
    group_id: str,
    uuid_by_local_id: dict[int, str],
    created_at: datetime,
) -> dict[int, EntityNode]:
    nodes: dict[int, EntityNode] = {}
    for local_id in plan.referenced_entity_ids:
        spec = plan.entities_by_id[local_id]
        kwargs: dict[str, Any] = {
            "name": spec.name,
            "group_id": group_id,
            "labels": ["Entity", spec.entity_type],
            "summary": spec.summary,
            "attributes": dict(spec.attributes),
            "created_at": created_at,
        }
        uuid = uuid_by_local_id.get(local_id)
        if uuid is not None:
            kwargs["uuid"] = uuid
        nodes[local_id] = EntityNode(**kwargs)
    return nodes


def build_triplet_inputs(
    plan: TripletIngestPlan,
    nodes_by_id: dict[int, EntityNode],
    group_id: str,
    episode_uuid: str,
    reference_time: datetime,
) -> list[TripletInput]:
    out: list[TripletInput] = []
    for rel in plan.relations:
        source = nodes_by_id[rel.source_id].model_copy(deep=True)
        target = nodes_by_id[rel.target_id].model_copy(deep=True)
        edge = EntityEdge(
            name=rel.relation_type,
            fact=rel.fact,
            group_id=group_id,
            source_node_uuid=source.uuid,
            target_node_uuid=target.uuid,
            created_at=reference_time,
            valid_at=reference_time,
            attributes=dict(rel.attributes),
            episodes=[episode_uuid],
        )
        out.append(
            TripletInput(
                relation_index=rel.index,
                source_node=source,
                edge=edge,
                target_node=target,
            )
        )
    return out
