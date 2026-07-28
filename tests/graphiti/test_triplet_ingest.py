"""Dimension A: pure mapping/contract tests for triplet_ingest."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from graphiti_core.nodes import EntityNode

from app.core.graphiti.triplet_ingest import (
    TripletPayloadError,
    build_entity_nodes,
    build_triplet_inputs,
    parse_triplet_payload,
)


def _sample_payload() -> dict:
    return {
        "entity": [
            {
                "id": 1,
                "type": "Character",
                "content": {
                    "name": "云澈",
                    "description": "主角",
                    "role": "主角",
                },
            },
            {
                "id": 2,
                "type": "Event",
                "content": {
                    "name": "圣僧恨逐美猴王",
                    "chapter": 27,
                    "status": "结束",
                    "meta": {"a": 1},
                },
            },
            {
                "id": 99,
                "type": "Location",
                "content": {"name": "孤立地点"},
            },
        ],
        "relation": [
            {
                "type": "PARTICIPATED_IN",
                "from": 1,
                "to": 2,
                "content": {
                    "fact": "云澈参与圣僧恨逐美猴王",
                    "role": "主角",
                    "chapter": 27,
                },
            }
        ],
    }


def test_sample_payload_maps_labels_fact_endpoints():
    plan = parse_triplet_payload(_sample_payload())
    assert set(plan.entities_by_id) == {1, 2}
    assert 99 not in plan.entities_by_id
    assert plan.referenced_entity_ids == frozenset({1, 2})

    e1 = plan.entities_by_id[1]
    assert e1.name == "云澈"
    assert e1.entity_type == "Character"
    assert e1.summary == "主角"
    assert e1.attributes["role"] == "主角"

    e2 = plan.entities_by_id[2]
    assert e2.name == "圣僧恨逐美猴王"
    assert e2.attributes["chapter"] == "27"
    assert e2.attributes["status"] == "结束"
    assert isinstance(e2.attributes["meta"], str)

    assert len(plan.relations) == 1
    rel = plan.relations[0]
    assert rel.index == 0
    assert rel.relation_type == "PARTICIPATED_IN"
    assert rel.source_id == 1
    assert rel.target_id == 2
    assert rel.fact == "云澈参与圣僧恨逐美猴王"
    assert rel.attributes["chapter"] == "27"

    created = datetime(2026, 1, 1, tzinfo=timezone.utc)
    nodes = build_entity_nodes(plan, "bookA", {1: "uuid-1"}, created_at=created)
    assert nodes[1].uuid == "uuid-1"
    assert set(nodes[1].labels) == {"Entity", "Character"}
    assert set(nodes[2].labels) == {"Entity", "Event"}
    assert nodes[2].uuid  # auto-generated

    episode_uuid = "ep-uuid-1"
    triplets = build_triplet_inputs(
        plan, nodes, "bookA", episode_uuid, created
    )
    assert len(triplets) == 1
    t = triplets[0]
    assert t.relation_index == 0
    assert t.edge.name == "PARTICIPATED_IN"
    assert t.edge.fact == "云澈参与圣僧恨逐美猴王"
    assert t.edge.episodes == [episode_uuid]
    assert t.edge.source_node_uuid == nodes[1].uuid
    assert t.edge.target_node_uuid == nodes[2].uuid
    assert t.source_node.name == "云澈"
    assert t.target_node.name == "圣僧恨逐美猴王"


def test_chapter_int_sanitized_to_str_in_attributes():
    payload = {
        "entity": [
            {
                "id": 1,
                "type": "Event",
                "content": {"name": "ev", "chapter": 27, "obtained_in_chapter": 3.0},
            },
            {"id": 2, "type": "Character", "content": {"name": "c"}},
        ],
        "relation": [
            {
                "type": "PARTICIPATED_IN",
                "from": 2,
                "to": 1,
                "content": {"chapter": 28, "role": "x"},
            }
        ],
    }
    plan = parse_triplet_payload(payload)
    assert plan.entities_by_id[1].attributes["chapter"] == "27"
    assert plan.entities_by_id[1].attributes["obtained_in_chapter"] == "3"
    assert plan.relations[0].attributes["chapter"] == "28"


@pytest.mark.parametrize(
    "content,expected",
    [
        ({"fact": "F1", "description": "D1"}, "F1"),
        ({"description": "D2"}, "D2"),
        ({}, "云澈 PARTICIPATED_IN 事件甲"),
        ({"fact": "  ", "description": "  "}, "云澈 PARTICIPATED_IN 事件甲"),
    ],
)
def test_fact_three_layer_priority(content, expected):
    payload = {
        "entity": [
            {"id": 1, "type": "Character", "content": {"name": "云澈"}},
            {"id": 2, "type": "Event", "content": {"name": "事件甲"}},
        ],
        "relation": [
            {
                "type": "PARTICIPATED_IN",
                "from": 1,
                "to": 2,
                "content": content,
            }
        ],
    }
    plan = parse_triplet_payload(payload)
    assert plan.relations[0].fact == expected


def test_duplicate_consistent_id_folds():
    payload = {
        "entity": [
            {"id": 1, "type": "Character", "content": {"name": "云澈", "role": "主角"}},
            {"id": 1, "type": "Character", "content": {"name": "云澈", "role": "主角"}},
            {"id": 2, "type": "Event", "content": {"name": "ev"}},
        ],
        "relation": [
            {"type": "PARTICIPATED_IN", "from": 1, "to": 2, "content": {}}
        ],
    }
    plan = parse_triplet_payload(payload)
    assert set(plan.entities_by_id) == {1, 2}
    assert plan.entities_by_id[1].name == "云澈"


def test_conflicting_id_raises():
    payload = {
        "entity": [
            {"id": 1, "type": "Character", "content": {"name": "云澈"}},
            {"id": 1, "type": "Character", "content": {"name": "另一人"}},
        ],
        "relation": [],
    }
    with pytest.raises(TripletPayloadError, match="conflicting"):
        parse_triplet_payload(payload)


@pytest.mark.parametrize(
    "entity_item,match",
    [
        ({"id": "1", "type": "Character", "content": {"name": "a"}}, "id must be"),
        ({"id": True, "type": "Character", "content": {"name": "a"}}, "id must be"),
        ({"id": 1.5, "type": "Character", "content": {"name": "a"}}, "id must be"),
        ({"id": 1, "type": "Unknown", "content": {"name": "a"}}, "type must be"),
        ({"id": 1, "type": "Character", "content": {"name": ""}}, "non-empty"),
        ({"id": 1, "type": "Character", "content": {"name": "  "}}, "non-empty"),
        ({"id": 1, "type": "Character", "content": {}}, "non-empty"),
    ],
)
def test_invalid_entity_raises(entity_item, match):
    with pytest.raises(TripletPayloadError, match=match):
        parse_triplet_payload({"entity": [entity_item], "relation": []})


def test_unknown_relation_type_raises():
    payload = {
        "entity": [
            {"id": 1, "type": "Character", "content": {"name": "a"}},
            {"id": 2, "type": "Event", "content": {"name": "b"}},
        ],
        "relation": [{"type": "NOT_A_REL", "from": 1, "to": 2}],
    }
    with pytest.raises(TripletPayloadError, match="type must be"):
        parse_triplet_payload(payload)


def test_dangling_endpoints_raise():
    base_entities = [
        {"id": 1, "type": "Character", "content": {"name": "a"}},
        {"id": 2, "type": "Event", "content": {"name": "b"}},
    ]
    with pytest.raises(TripletPayloadError, match="from id 9"):
        parse_triplet_payload(
            {
                "entity": base_entities,
                "relation": [{"type": "PARTICIPATED_IN", "from": 9, "to": 2}],
            }
        )
    with pytest.raises(TripletPayloadError, match="to id 8"):
        parse_triplet_payload(
            {
                "entity": base_entities,
                "relation": [{"type": "PARTICIPATED_IN", "from": 1, "to": 8}],
            }
        )


def test_bool_relation_endpoint_id_raises():
    payload = {
        "entity": [
            {"id": 1, "type": "Character", "content": {"name": "a"}},
            {"id": 0, "type": "Event", "content": {"name": "b"}},
        ],
        "relation": [{"type": "PARTICIPATED_IN", "from": True, "to": 0}],
    }
    with pytest.raises(TripletPayloadError, match="id must be"):
        parse_triplet_payload(payload)


def test_isolated_entity_skipped_and_zero_relation_empty_plan():
    payload = {
        "entity": [
            {"id": 1, "type": "Character", "content": {"name": "孤立"}},
            {"id": 2, "type": "Location", "content": {"name": "也孤立"}},
        ],
        "relation": [],
    }
    plan = parse_triplet_payload(payload)
    assert plan.entities_by_id == {}
    assert plan.relations == ()
    assert plan.referenced_entity_ids == frozenset()


def test_missing_entity_relation_keys_treated_as_empty():
    plan = parse_triplet_payload({})
    assert plan.entities_by_id == {}
    assert plan.relations == ()


def test_summary_missing_becomes_empty_string():
    payload = {
        "entity": [
            {"id": 1, "type": "Character", "content": {"name": "云澈"}},
            {"id": 2, "type": "Event", "content": {"name": "ev", "description": None}},
        ],
        "relation": [
            {"type": "PARTICIPATED_IN", "from": 1, "to": 2, "content": {}}
        ],
    }
    plan = parse_triplet_payload(payload)
    assert plan.entities_by_id[1].summary == ""
    assert plan.entities_by_id[2].summary == ""


def test_build_triplet_inputs_independent_node_copy_preserves_uuid_embedding():
    payload = {
        "entity": [
            {"id": 1, "type": "Character", "content": {"name": "A"}},
            {"id": 2, "type": "Event", "content": {"name": "B"}},
            {"id": 3, "type": "Location", "content": {"name": "C"}},
        ],
        "relation": [
            {"type": "PARTICIPATED_IN", "from": 1, "to": 2, "content": {"fact": "r0"}},
            {"type": "LOCATED_AT", "from": 1, "to": 3, "content": {"fact": "r1"}},
        ],
    }
    plan = parse_triplet_payload(payload)
    created = datetime(2026, 2, 1, tzinfo=timezone.utc)
    nodes = build_entity_nodes(
        plan,
        "g",
        {1: "u-src", 2: "u-tgt2", 3: "u-tgt3"},
        created_at=created,
    )
    nodes[1].name_embedding = [0.1, 0.2]
    nodes[2].name_embedding = [0.3]
    nodes[3].name_embedding = [0.4]

    episode_uuid = "ep-xyz"
    triplets = build_triplet_inputs(plan, nodes, "g", episode_uuid, created)
    assert len(triplets) == 2

    t0, t1 = triplets
    assert t0.source_node is not nodes[1]
    assert t0.target_node is not nodes[2]
    assert t1.source_node is not nodes[1]
    assert t0.source_node is not t1.source_node

    assert t0.source_node.uuid == "u-src"
    assert t0.target_node.uuid == "u-tgt2"
    assert t0.source_node.name_embedding == [0.1, 0.2]
    assert t0.target_node.name_embedding == [0.3]

    t0.source_node.name = "mutated"
    t0.source_node.name_embedding = [9.9]
    assert nodes[1].name == "A"
    assert nodes[1].name_embedding == [0.1, 0.2]
    assert t1.source_node.name == "A"
    assert t1.source_node.name_embedding == [0.1, 0.2]

    for t in triplets:
        assert t.edge.episodes == [episode_uuid]
        assert t.edge.valid_at == created
        assert t.edge.created_at == created
        assert t.edge.group_id == "g"


def test_build_entity_nodes_only_referenced():
    payload = {
        "entity": [
            {"id": 1, "type": "Character", "content": {"name": "A", "description": "s"}},
            {"id": 2, "type": "Event", "content": {"name": "B"}},
            {"id": 3, "type": "Location", "content": {"name": "C"}},
        ],
        "relation": [
            {"type": "PARTICIPATED_IN", "from": 1, "to": 2, "content": {}}
        ],
    }
    plan = parse_triplet_payload(payload)
    created = datetime.now(timezone.utc)
    nodes = build_entity_nodes(plan, "g", {}, created_at=created)
    assert set(nodes) == {1, 2}
    assert isinstance(nodes[1], EntityNode)
    assert nodes[1].summary == "s"
    assert nodes[1].group_id == "g"


def test_non_dict_payload_raises():
    with pytest.raises(TripletPayloadError, match="dict"):
        parse_triplet_payload([])
