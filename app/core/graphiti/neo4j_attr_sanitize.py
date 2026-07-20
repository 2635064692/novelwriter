"""Flatten LLM attribute values to Neo4j-safe primitives.

Upstream graphiti-core merges entity/edge attributes onto Neo4j properties.
Neo4j rejects nested maps; json_object extraction often returns them.

When structured_output_mode=json_object, the full Pydantic model_json_schema()
is injected into the prompt. Models frequently echo the schema envelope
``{"properties": {...}, "title": "...", "type": "object"}`` instead of a flat
attribute object. Unwrap that envelope before sanitizing so keys land as
top-level Neo4j properties.
"""

from __future__ import annotations

import json
from typing import Any

# Keys that appear only in JSON Schema envelopes, never as business attrs.
_SCHEMA_META_KEYS = frozenset({"title", "type", "$defs", "definitions", "$schema", "required", "additionalProperties"})


def unwrap_schema_envelope(attrs: dict[str, Any] | None) -> dict[str, Any]:
    """Promote nested ``properties`` dict when LLM echoed a JSON Schema shell.

    Rules (deterministic, idempotent):
    - If ``properties`` is a dict: merge it as base, then overlay sibling
      non-meta keys (siblings win on conflict).
    - Drop pure schema meta keys (title/type/$defs/...).
    - If ``properties`` is a JSON string of an object, parse then same rule.
    - Leave already-flat dicts unchanged (except dropping meta keys only when
      a properties envelope was present).
    """
    if not attrs:
        return {}

    props = attrs.get("properties")
    if isinstance(props, str):
        try:
            parsed = json.loads(props)
        except (json.JSONDecodeError, TypeError):
            parsed = None
        if isinstance(parsed, dict):
            props = parsed
        else:
            props = None

    if not isinstance(props, dict):
        return dict(attrs)

    merged: dict[str, Any] = dict(props)
    for key, value in attrs.items():
        if key == "properties" or key in _SCHEMA_META_KEYS:
            continue
        merged[key] = value
    return merged


def sanitize_neo4j_props(attrs: dict[str, Any] | None) -> dict[str, Any]:
    flat = unwrap_schema_envelope(attrs)
    out: dict[str, Any] = {}
    for key, value in flat.items():
        if value is None:
            continue
        if isinstance(value, (str, int, float, bool)):
            out[key] = value
        elif isinstance(value, list):
            if all(isinstance(item, (str, int, float, bool)) or item is None for item in value):
                out[key] = [item for item in value if item is not None]
            else:
                out[key] = json.dumps(value, ensure_ascii=False, default=str)
        else:
            out[key] = json.dumps(value, ensure_ascii=False, default=str)
    return out


def sanitize_graph_objects(nodes: list[Any] | None = None, edges: list[Any] | None = None) -> None:
    for node in nodes or []:
        attrs = getattr(node, "attributes", None)
        if isinstance(attrs, dict):
            node.attributes = sanitize_neo4j_props(attrs)
    for edge in edges or []:
        attrs = getattr(edge, "attributes", None)
        if isinstance(attrs, dict):
            edge.attributes = sanitize_neo4j_props(attrs)


_PATCHED = False


def install_neo4j_attr_sanitize_patches() -> None:
    """Idempotently wrap bulk + node/edge save paths used by add_episode."""
    global _PATCHED
    if _PATCHED:
        return

    from graphiti_core.edges import EntityEdge
    from graphiti_core.nodes import EntityNode
    from graphiti_core.utils import bulk_utils

    orig_bulk_tx = bulk_utils.add_nodes_and_edges_bulk_tx

    async def bulk_tx(
        tx,
        episodic_nodes,
        episodic_edges,
        entity_nodes,
        entity_edges,
        embedder,
        driver,
    ):
        sanitize_graph_objects(entity_nodes, entity_edges)
        return await orig_bulk_tx(
            tx,
            episodic_nodes,
            episodic_edges,
            entity_nodes,
            entity_edges,
            embedder,
            driver,
        )

    bulk_utils.add_nodes_and_edges_bulk_tx = bulk_tx  # type: ignore[assignment]

    orig_node_save = EntityNode.save

    async def node_save(self, driver, *args, **kwargs):
        if isinstance(self.attributes, dict):
            self.attributes = sanitize_neo4j_props(self.attributes)
        return await orig_node_save(self, driver, *args, **kwargs)

    EntityNode.save = node_save  # type: ignore[method-assign]

    orig_edge_save = EntityEdge.save

    async def edge_save(self, driver, *args, **kwargs):
        if isinstance(getattr(self, "attributes", None), dict):
            self.attributes = sanitize_neo4j_props(self.attributes)
        return await orig_edge_save(self, driver, *args, **kwargs)

    EntityEdge.save = edge_save  # type: ignore[method-assign]

    _PATCHED = True
