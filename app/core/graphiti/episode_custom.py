"""Plot-oriented add_episode_custom on top of official graphiti-core.

Compatible with graphiti-core 0.29.x public extraction/bulk APIs.
Re-verify on upgrade: extract_nodes, extract_edges, resolve_extracted_edges,
add_nodes_and_edges_bulk, extract_attributes_from_nodes.

Preserves fork plot semantics vs standard add_episode:
- previous_episodes always empty (no cross-episode context)
- no graph search / LLM node dedupe (identity resolve)
- name_embedding prefers attributes.vector_representation
"""

from __future__ import annotations

import logging
from datetime import datetime
from time import time
from typing import Any

from pydantic import BaseModel

from graphiti_core.edges import EntityEdge
from graphiti_core.embedder.client import EmbedderClient
from graphiti_core.graphiti import AddEpisodeResults, Graphiti
from graphiti_core.helpers import semaphore_gather, validate_excluded_entity_types, validate_group_id
from graphiti_core.nodes import EntityNode, EpisodeType, EpisodicNode
from graphiti_core.utils.bulk_utils import add_nodes_and_edges_bulk, resolve_edge_pointers
from graphiti_core.utils.datetime_utils import utc_now
from graphiti_core.utils.maintenance.community_operations import update_community
from graphiti_core.utils.maintenance.edge_operations import (
    build_episodic_edges,
    extract_edges,
    resolve_extracted_edges,
)
from graphiti_core.utils.maintenance.node_operations import (
    extract_attributes_from_nodes,
    extract_nodes,
)
from graphiti_core.utils.ontology_utils.entity_types_utils import validate_entity_types

logger = logging.getLogger(__name__)


def resolve_extracted_nodes_simple(
    extracted_nodes: list[EntityNode],
) -> tuple[list[EntityNode], dict[str, str], list[tuple[EntityNode, EntityNode]]]:
    """Identity resolve: no search, no LLM dedupe (fork plot semantics)."""
    return list(extracted_nodes), {}, []


async def create_vector_representation_embeddings(
    embedder: EmbedderClient,
    nodes: list[EntityNode],
) -> None:
    """Embed attributes.vector_representation when present, else node.name."""
    filtered = [node for node in nodes if node.name]
    if not filtered:
        return
    texts: list[str] = []
    for node in filtered:
        attrs = node.attributes or {}
        text = attrs.get("vector_representation") if isinstance(attrs, dict) else None
        texts.append(text if isinstance(text, str) and text.strip() else node.name)
    embeddings = await embedder.create_batch(texts)
    for node, embedding in zip(filtered, embeddings, strict=True):
        node.name_embedding = embedding


async def extract_attributes_from_nodes_custom(
    clients: Any,
    nodes: list[EntityNode],
    episode: EpisodicNode,
    entity_types: dict[str, type[BaseModel]] | None = None,
    edges: list[EntityEdge] | None = None,
) -> list[EntityNode]:
    """Official attribute/summary extraction, then plot embedding text source."""
    updated = await extract_attributes_from_nodes(
        clients,
        nodes,
        episode,
        previous_episodes=[],
        entity_types=entity_types,
        edges=edges,
    )
    await create_vector_representation_embeddings(clients.embedder, updated)
    return updated


async def add_episode_custom(
    graphiti: Graphiti,
    *,
    name: str,
    episode_body: str,
    source_description: str,
    reference_time: datetime,
    source: EpisodeType = EpisodeType.message,
    group_id: str = "",
    uuid: str | None = None,
    update_communities: bool = False,
    entity_types: dict[str, type[BaseModel]] | None = None,
    excluded_entity_types: list[str] | None = None,
    edge_types: dict[str, type[BaseModel]] | None = None,
    edge_type_map: dict[tuple[str, str], list[str]] | None = None,
    custom_extraction_instructions: str | None = None,
) -> AddEpisodeResults:
    """Plot ingest pipeline rebuilt on official 0.29.x primitives."""
    start = time()
    now = utc_now()

    validate_entity_types(entity_types)
    validate_excluded_entity_types(excluded_entity_types, entity_types)
    if group_id:
        validate_group_id(group_id)
    else:
        group_id = ""

    previous_episodes: list[EpisodicNode] = []

    episode = (
        await EpisodicNode.get_by_uuid(graphiti.driver, uuid)
        if uuid is not None
        else EpisodicNode(
            name=name,
            group_id=group_id,
            labels=[],
            source=source,
            content=episode_body,
            source_description=source_description,
            created_at=now,
            valid_at=reference_time,
        )
    )

    edge_type_map_default = (
        {("Entity", "Entity"): list(edge_types.keys())}
        if edge_types is not None
        else {("Entity", "Entity"): []}
    )
    effective_edge_type_map = edge_type_map or edge_type_map_default

    extracted_nodes, node_episode_index_map = await extract_nodes(
        graphiti.clients,
        episode,
        previous_episodes,
        entity_types,
        excluded_entity_types,
        custom_extraction_instructions,
    )

    extracted_edges = await extract_edges(
        graphiti.clients,
        episode,
        extracted_nodes,
        previous_episodes,
        effective_edge_type_map,
        group_id,
        edge_types,
        custom_extraction_instructions,
    )

    nodes, uuid_map, _node_duplicates = resolve_extracted_nodes_simple(extracted_nodes)
    edges = resolve_edge_pointers(extracted_edges, uuid_map)

    resolved_edges, invalidated_edges, new_edges = await resolve_extracted_edges(
        graphiti.clients,
        edges,
        episode,
        nodes,
        edge_types or {},
        effective_edge_type_map,
    )
    entity_edges = resolved_edges + invalidated_edges

    hydrated_nodes = await extract_attributes_from_nodes_custom(
        graphiti.clients,
        nodes,
        episode,
        entity_types=entity_types,
        edges=new_edges,
    )

    episodic_edges = build_episodic_edges(
        hydrated_nodes,
        episode.uuid,
        now,
        node_episode_index_map,
    )
    episode.entity_edges = [edge.uuid for edge in entity_edges]
    if not graphiti.store_raw_episode_content:
        episode.content = ""

    await add_nodes_and_edges_bulk(
        graphiti.driver,
        [episode],
        episodic_edges,
        hydrated_nodes,
        entity_edges,
        graphiti.embedder,
    )

    communities: list[Any] = []
    community_edges: list[Any] = []
    if update_communities:
        results = await semaphore_gather(
            *[
                update_community(
                    graphiti.driver, graphiti.llm_client, graphiti.embedder, node
                )
                for node in hydrated_nodes
            ],
            max_coroutines=graphiti.max_coroutines,
        )
        for item in results:
            if isinstance(item, tuple) and len(item) == 2:
                communities.extend(item[0] or [])
                community_edges.extend(item[1] or [])

    logger.info("Completed add_episode_custom in %.1f ms", (time() - start) * 1000)
    return AddEpisodeResults(
        episode=episode,
        episodic_edges=episodic_edges,
        nodes=hydrated_nodes,
        edges=entity_edges,
        communities=communities,
        community_edges=community_edges,
    )
