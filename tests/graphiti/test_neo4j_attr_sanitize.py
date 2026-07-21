"""Unit tests for Neo4j attribute flatten / schema-envelope unwrap."""

from __future__ import annotations

import json

from app.core.graphiti.neo4j_attr_sanitize import (
    coerce_chapter_attrs,
    normalize_extraction_graph_payload,
    sanitize_graph_objects,
    sanitize_neo4j_props,
    unwrap_schema_envelope,
)


def test_unwrap_schema_envelope_promotes_properties_dict():
    raw = {
        "properties": {"role": "主角", "description": "云澈", "status": "活跃"},
        "title": "Character",
        "type": "object",
    }
    assert unwrap_schema_envelope(raw) == {
        "role": "主角",
        "description": "云澈",
        "status": "活跃",
    }


def test_unwrap_schema_envelope_parses_properties_json_string():
    nested = {"role": "主角", "level": "金丹"}
    raw = {
        "properties": json.dumps(nested, ensure_ascii=False),
        "title": "Character",
    }
    assert unwrap_schema_envelope(raw) == nested


def test_unwrap_leaves_flat_attrs_unchanged():
    flat = {"role": "主角", "description": "云澈"}
    assert unwrap_schema_envelope(flat) == flat


def test_unwrap_sibling_keys_override_nested_properties():
    raw = {
        "properties": {"role": "配角", "status": "旧"},
        "role": "主角",
        "title": "Character",
    }
    assert unwrap_schema_envelope(raw) == {"role": "主角", "status": "旧"}


def test_sanitize_flattens_schema_envelope_to_primitives():
    raw = {
        "properties": {"role": "主角", "description": "云澈", "status": "活跃"},
        "title": "Character",
        "type": "object",
    }
    out = sanitize_neo4j_props(raw)
    assert out == {"role": "主角", "description": "云澈", "status": "活跃"}
    assert "properties" not in out
    assert "title" not in out


def test_sanitize_json_dumps_remaining_nested_maps():
    out = sanitize_neo4j_props({"meta": {"a": 1}})
    assert out["meta"] == json.dumps({"a": 1}, ensure_ascii=False)


def test_sanitize_graph_objects_mutates_node_and_edge_attributes():
    class Obj:
        def __init__(self, attributes):
            self.attributes = attributes

    node = Obj({"properties": {"role": "主角"}, "title": "Character"})
    edge = Obj({"properties": {"chapter": "1"}, "type": "object"})
    sanitize_graph_objects([node], [edge])
    assert node.attributes == {"role": "主角"}
    assert edge.attributes == {"chapter": "1"}


def test_sanitize_drops_none_values():
    assert sanitize_neo4j_props({"role": "主角", "status": None}) == {"role": "主角"}


def test_sanitize_keeps_primitive_lists():
    assert sanitize_neo4j_props({"tags": ["a", "b", None]}) == {"tags": ["a", "b"]}


def test_coerce_chapter_attrs_stringifies_numbers():
    assert coerce_chapter_attrs({"chapter": 27, "status": "结束"}) == {
        "chapter": "27",
        "status": "结束",
    }
    assert coerce_chapter_attrs({"obtained_in_chapter": 1.0, "role": "x"})[
        "obtained_in_chapter"
    ] == "1"


def test_normalize_extraction_graph_payload_coerces_entity_chapter():
    payload = {
        "entity": [
            {
                "id": 13,
                "type": "Event",
                "content": {"name": "圣僧恨逐美猴王", "chapter": 27, "status": "结束"},
            }
        ],
        "relation": [
            {
                "type": "PARTICIPATED_IN",
                "from": 1,
                "to": 13,
                "content": {"role": "主角", "chapter": 27},
            }
        ],
    }
    out = normalize_extraction_graph_payload(payload)
    assert out["entity"][0]["content"]["chapter"] == "27"
    assert out["relation"][0]["content"]["chapter"] == "27"
    assert out["entity"][0]["content"]["name"] == "圣僧恨逐美猴王"
