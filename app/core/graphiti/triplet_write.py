"""IO orchestration for chapter pre-extracted graph ingest via add_triplet.

Owns: exact entity lookup, Episodic provenance shell, concurrent add_triplet,
provenance attach (MENTIONS / entity_edges / episodes), and shared-edge-safe
chapter delete. Receives an initialized Graphiti client; does not enlarge
GraphitiService.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from graphiti_core.helpers import semaphore_gather
from graphiti_core.nodes import EntityNode, EpisodeType, EpisodicNode

from app.core.graphiti.service import GraphitiServiceError
from app.core.graphiti.triplet_ingest import (
    ExtractedEntitySpec,
    TripletInput,
    TripletPayloadError,
    build_entity_nodes,
    build_triplet_inputs,
    parse_triplet_payload,
)

logger = logging.getLogger(__name__)

_LOOKUP_QUERY = """
UNWIND $rows AS row
MATCH (n:Entity {group_id: $group_id})
WHERE n.name = row.name
RETURN row.name AS name,
       row.entity_type AS entity_type,
       n.uuid AS uuid,
       labels(n) AS labels,
       n.created_at AS created_at
"""

_FIND_EPISODES_QUERY = """
MATCH (a:Episodic {name: $chapter_name, group_id: $novel_code})
RETURN a.uuid AS uuid, a.valid_at AS valid_at
"""

_ATTACH_PROVENANCE_QUERY = """
MATCH (ep:Episodic {uuid: $episode_uuid, group_id: $group_id})
MATCH ()-[re:RELATES_TO {uuid: $edge_uuid}]->()
MATCH (src:Entity {uuid: $source_uuid})
MATCH (tgt:Entity {uuid: $target_uuid})
WITH ep, re, src, tgt, [x IN coalesce(re.episodes, []) WHERE x IS NOT NULL] AS cand_eps
UNWIND (CASE WHEN size(cand_eps) = 0 THEN [null] ELSE cand_eps END) AS cand
OPTIONAL MATCH (real_ep:Episodic {uuid: cand})
WITH ep, re, src, tgt,
  [u IN collect(DISTINCT real_ep.uuid) WHERE u IS NOT NULL] AS real_eps
WITH ep, re, src, tgt,
  CASE WHEN $episode_uuid IN real_eps THEN real_eps ELSE real_eps + $episode_uuid END AS new_eps
SET re.episodes = new_eps
SET ep.entity_edges = CASE
  WHEN $edge_uuid IN coalesce(ep.entity_edges, []) THEN ep.entity_edges
  ELSE coalesce(ep.entity_edges, []) + $edge_uuid
END
MERGE (ep)-[m1:MENTIONS]->(src)
ON CREATE SET m1.uuid = $m1_uuid, m1.group_id = $group_id, m1.created_at = $created_at
MERGE (ep)-[m2:MENTIONS]->(tgt)
ON CREATE SET m2.uuid = $m2_uuid, m2.group_id = $group_id, m2.created_at = $created_at
"""

_LOAD_EPISODE_FOR_REMOVE_QUERY = """
MATCH (ep:Episodic {uuid: $episode_uuid})
WHERE $group_id IS NULL OR ep.group_id = $group_id
OPTIONAL MATCH (ep)-[:MENTIONS]->(ent:Entity)
RETURN ep.entity_edges AS entity_edges,
       collect(DISTINCT ent.uuid) AS mentioned_uuids
"""

_READ_EDGE_EPISODES_QUERY = """
MATCH ()-[re:RELATES_TO {uuid: $edge_uuid}]->()
RETURN coalesce(re.episodes, []) AS episodes
"""

_DELETE_EDGE_QUERY = """
MATCH ()-[re:RELATES_TO {uuid: $edge_uuid}]->()
DELETE re
"""

_SET_EDGE_EPISODES_QUERY = """
MATCH ()-[re:RELATES_TO {uuid: $edge_uuid}]->()
SET re.episodes = $remaining
"""

_DETACH_DELETE_EPISODE_QUERY = """
MATCH (ep:Episodic {uuid: $episode_uuid})
DETACH DELETE ep
"""

_DELETE_ORPHAN_ENTITIES_QUERY = """
UNWIND $entity_uuids AS entity_uuid
MATCH (n:Entity {uuid: entity_uuid})
WHERE NOT (()-[:MENTIONS]->(n))
  AND NOT ((n)-[:RELATES_TO]-())
DETACH DELETE n
"""


@dataclass(frozen=True, slots=True)
class TripletWriteResult:
    relation_index: int
    relation_type: str
    edge_uuid: str
    source_uuid: str
    target_uuid: str


@dataclass(frozen=True, slots=True)
class TripletIngestResult:
    group_id: str
    episode_name: str
    episode_uuid: str | None
    reference_time: datetime
    relation_count: int
    entity_count: int
    writes: tuple[TripletWriteResult, ...] = ()


def _driver_database(graphiti: Any) -> str:
    driver = graphiti.driver
    return getattr(driver, "_database", None) or "neo4j"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _to_aware_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if hasattr(value, "to_native"):
        value = value.to_native()
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    return None


def _normalize_entity_specs(
    entity_specs: list[ExtractedEntitySpec] | dict[int, ExtractedEntitySpec],
) -> list[ExtractedEntitySpec]:
    if isinstance(entity_specs, dict):
        return list(entity_specs.values())
    return list(entity_specs)


def _select_candidate(
    *,
    name: str,
    entity_type: str,
    candidates: list[dict[str, Any]],
) -> str | None:
    if not candidates:
        return None
    if len(candidates) == 1:
        return candidates[0]["uuid"]
    typed = [c for c in candidates if entity_type in (c.get("labels") or [])]
    if len(typed) == 1:
        return typed[0]["uuid"]
    logger.warning(
        "ambiguous entity lookup name=%r entity_type=%r candidates=%d",
        name,
        entity_type,
        len(candidates),
    )
    return None


async def lookup_existing_entity_uuids(
    graphiti: Any,
    group_id: str,
    entity_specs: list[ExtractedEntitySpec] | dict[int, ExtractedEntitySpec],
) -> dict[int, str]:
    """Batch exact name(+type) lookup → local_id → uuid (miss/ambiguous omitted)."""
    specs = _normalize_entity_specs(entity_specs)
    if not specs:
        return {}

    key_to_local_ids: dict[tuple[str, str], list[int]] = {}
    for spec in specs:
        key = (spec.name, spec.entity_type)
        key_to_local_ids.setdefault(key, []).append(spec.local_id)

    rows = [
        {"name": name, "entity_type": entity_type}
        for name, entity_type in key_to_local_ids
    ]

    try:
        driver = graphiti.driver
        async with driver.session(database=_driver_database(graphiti)) as session:
            result = await session.run(
                _LOOKUP_QUERY,
                group_id=group_id,
                rows=rows,
            )
            records = [record async for record in result]
    except Exception as e:
        raise GraphitiServiceError(f"lookup_existing_entity_uuids failed: {e}") from e

    candidates_by_key: dict[tuple[str, str], list[dict[str, Any]]] = {
        key: [] for key in key_to_local_ids
    }
    seen_uuid_by_key: dict[tuple[str, str], set[str]] = {
        key: set() for key in key_to_local_ids
    }
    for record in records:
        name = record["name"]
        entity_type = record["entity_type"]
        uuid = record["uuid"]
        if not uuid:
            continue
        key = (name, entity_type)
        if key not in candidates_by_key:
            continue
        uuid_str = str(uuid)
        if uuid_str in seen_uuid_by_key[key]:
            continue
        seen_uuid_by_key[key].add(uuid_str)
        candidates_by_key[key].append(
            {
                "uuid": uuid_str,
                "labels": list(record["labels"] or []),
                "created_at": record["created_at"],
            }
        )

    out: dict[int, str] = {}
    for key, local_ids in key_to_local_ids.items():
        name, entity_type = key
        selected = _select_candidate(
            name=name,
            entity_type=entity_type,
            candidates=candidates_by_key[key],
        )
        if selected is None:
            continue
        for local_id in local_ids:
            out[local_id] = selected
    return out


async def _create_triplet_episode_shell(
    graphiti: Any,
    *,
    name: str,
    group_id: str,
    reference_time: datetime,
    source_description: str | None = None,
) -> EpisodicNode:
    """Create and persist a chapter provenance Episodic shell (no LLM extraction)."""
    now = _utc_now()
    episode = EpisodicNode(
        name=name,
        group_id=group_id,
        labels=[],
        source=EpisodeType.json,
        source_description=source_description or "pre-extracted chapter graph",
        content="",
        created_at=now,
        valid_at=reference_time,
        entity_edges=[],
    )
    try:
        await episode.save(graphiti.driver)
    except Exception as e:
        raise GraphitiServiceError(
            f"_create_triplet_episode_shell failed name={name!r} group={group_id!r}: {e}"
        ) from e
    return episode


async def _attach_triplet_provenance(
    graphiti: Any,
    shell: EpisodicNode,
    primary_edge: Any,
) -> None:
    """Idempotently attach shell↔edge episodes/entity_edges and MENTIONS endpoints."""
    edge_uuid = str(getattr(primary_edge, "uuid"))
    source_uuid = str(getattr(primary_edge, "source_node_uuid"))
    target_uuid = str(getattr(primary_edge, "target_node_uuid"))
    episode_uuid = str(shell.uuid)
    group_id = shell.group_id
    created_at = _utc_now()
    params = {
        "episode_uuid": episode_uuid,
        "group_id": group_id,
        "edge_uuid": edge_uuid,
        "source_uuid": source_uuid,
        "target_uuid": target_uuid,
        "m1_uuid": str(uuid4()),
        "m2_uuid": str(uuid4()),
        "created_at": created_at,
    }
    try:
        driver = graphiti.driver
        async with driver.session(database=_driver_database(graphiti)) as session:
            await session.run(_ATTACH_PROVENANCE_QUERY, **params)
    except Exception as e:
        raise GraphitiServiceError(
            f"_attach_triplet_provenance failed episode={episode_uuid} edge={edge_uuid}: {e}"
        ) from e

    if edge_uuid not in (shell.entity_edges or []):
        shell.entity_edges = list(shell.entity_edges or []) + [edge_uuid]


async def _remove_triplet_episode(
    graphiti: Any,
    episode_uuid: str,
    *,
    group_id: str | None = None,
) -> None:
    """Safe-delete one episode: remaining-episodes edge rule, then orphan entities."""
    try:
        driver = graphiti.driver
        async with driver.session(database=_driver_database(graphiti)) as session:
            load_result = await session.run(
                _LOAD_EPISODE_FOR_REMOVE_QUERY,
                episode_uuid=episode_uuid,
                group_id=group_id,
            )
            records = [record async for record in load_result]
            if not records:
                return
            row = records[0]
            entity_edges = [str(u) for u in (row.get("entity_edges") or []) if u]
            mentioned_uuids = [
                str(u) for u in (row.get("mentioned_uuids") or []) if u
            ]

            for edge_uuid in entity_edges:
                edge_result = await session.run(
                    _READ_EDGE_EPISODES_QUERY,
                    edge_uuid=edge_uuid,
                )
                edge_rows = [record async for record in edge_result]
                if not edge_rows:
                    continue
                episodes = [
                    str(x) for x in (edge_rows[0].get("episodes") or []) if x
                ]
                remaining = [x for x in episodes if x != episode_uuid]
                if not remaining:
                    await session.run(_DELETE_EDGE_QUERY, edge_uuid=edge_uuid)
                else:
                    await session.run(
                        _SET_EDGE_EPISODES_QUERY,
                        edge_uuid=edge_uuid,
                        remaining=remaining,
                    )

            await session.run(
                _DETACH_DELETE_EPISODE_QUERY,
                episode_uuid=episode_uuid,
            )

            if mentioned_uuids:
                await session.run(
                    _DELETE_ORPHAN_ENTITIES_QUERY,
                    entity_uuids=mentioned_uuids,
                )
    except Exception as e:
        raise GraphitiServiceError(
            f"_remove_triplet_episode failed episode={episode_uuid}: {e}"
        ) from e


async def remove_exist_triplet_episode(
    graphiti: Any,
    group: str,
    name: str,
) -> datetime:
    """Idempotent safe delete of chapter shell; returns stable reference_time."""
    try:
        driver = graphiti.driver
        async with driver.session(database=_driver_database(graphiti)) as session:
            result = await session.run(
                _FIND_EPISODES_QUERY,
                chapter_name=name,
                novel_code=group,
            )
            records = [record async for record in result]
    except Exception as e:
        raise GraphitiServiceError(
            f"remove_exist_triplet_episode lookup failed group={group!r} name={name!r}: {e}"
        ) from e

    if not records:
        return _utc_now()

    reference_time: datetime | None = None
    episode_uuids: list[str] = []
    for record in records:
        uuid = record.get("uuid")
        if not uuid:
            continue
        episode_uuids.append(str(uuid))
        if reference_time is None:
            reference_time = _to_aware_datetime(record.get("valid_at"))

    for episode_uuid in episode_uuids:
        await _remove_triplet_episode(graphiti, episode_uuid, group_id=group)

    return reference_time or _utc_now()


async def _prewarm_entity_embeddings(
    graphiti: Any,
    nodes_by_id: dict[int, EntityNode],
) -> None:
    """Generate name embeddings once per unique entity node (missing only)."""
    missing = [
        node for node in nodes_by_id.values() if node.name_embedding is None
    ]
    if not missing:
        return
    await semaphore_gather(
        *(node.generate_name_embedding(graphiti.embedder) for node in missing),
        max_coroutines=graphiti.max_coroutines,
    )


async def _write_and_attach_triplet(
    graphiti: Any,
    shell: EpisodicNode,
    triplet: TripletInput,
) -> TripletWriteResult:
    """Write one triplet via add_triplet, then attach shell provenance."""
    result = await graphiti.add_triplet(
        triplet.source_node,
        triplet.edge,
        triplet.target_node,
    )
    edges = getattr(result, "edges", None) or []
    if not edges:
        raise GraphitiServiceError(
            f"add_triplet returned no edges relation_index={triplet.relation_index} "
            f"type={triplet.edge.name!r}"
        )
    primary = edges[0]
    await _attach_triplet_provenance(graphiti, shell, primary)
    return TripletWriteResult(
        relation_index=triplet.relation_index,
        relation_type=triplet.edge.name,
        edge_uuid=str(primary.uuid),
        source_uuid=str(primary.source_node_uuid),
        target_uuid=str(primary.target_node_uuid),
    )


async def add_extracted_triplets(
    graphiti: Any,
    *,
    name: str,
    group: str,
    payload: dict[str, Any],
    source_description: str | None = None,
) -> TripletIngestResult:
    """Chapter pre-extract ingest entry: validate → delete → shell → triplets."""
    try:
        plan = parse_triplet_payload(payload)
    except TripletPayloadError as e:
        raise GraphitiServiceError(
            f"invalid triplet payload name={name!r} group={group!r}: {e}"
        ) from e

    reference_time = await remove_exist_triplet_episode(graphiti, group, name)

    if not plan.relations:
        return TripletIngestResult(
            group_id=group,
            episode_name=name,
            episode_uuid=None,
            reference_time=reference_time,
            relation_count=0,
            entity_count=0,
            writes=(),
        )

    shell = await _create_triplet_episode_shell(
        graphiti,
        name=name,
        group_id=group,
        reference_time=reference_time,
        source_description=source_description,
    )
    uuid_map = await lookup_existing_entity_uuids(
        graphiti, group, plan.entities_by_id
    )
    nodes = build_entity_nodes(
        plan, group, uuid_map, created_at=reference_time
    )
    await _prewarm_entity_embeddings(graphiti, nodes)
    triplets = build_triplet_inputs(
        plan, nodes, group, str(shell.uuid), reference_time
    )

    async def _safe_write(
        triplet: TripletInput,
    ) -> TripletWriteResult | tuple[TripletInput, Exception]:
        try:
            return await _write_and_attach_triplet(graphiti, shell, triplet)
        except Exception as exc:
            return (triplet, exc)

    raw_results = await semaphore_gather(
        *(_safe_write(t) for t in triplets),
        max_coroutines=graphiti.max_coroutines,
    )

    writes: list[TripletWriteResult] = []
    failures: list[str] = []
    for item in raw_results:
        if isinstance(item, TripletWriteResult):
            writes.append(item)
            continue
        triplet, exc = item
        src = getattr(triplet.source_node, "name", "?")
        tgt = getattr(triplet.target_node, "name", "?")
        failures.append(
            f"relation_index={triplet.relation_index} "
            f"type={triplet.edge.name!r} "
            f"endpoints=({src!r}->{tgt!r}): {exc}"
        )

    if failures:
        detail = "; ".join(failures)
        raise GraphitiServiceError(
            f"add_extracted_triplets partial failure name={name!r} group={group!r} "
            f"succeeded={len(writes)} failed={len(failures)}: {detail}"
        )

    writes.sort(key=lambda w: w.relation_index)
    return TripletIngestResult(
        group_id=group,
        episode_name=name,
        episode_uuid=str(shell.uuid),
        reference_time=reference_time,
        relation_count=len(writes),
        entity_count=len(nodes),
        writes=tuple(writes),
    )
