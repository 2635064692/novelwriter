from app.core.graphiti.output_protocol import (
    GRAPHITI_INGEST_ASSET_KEYS,
    GRAPHITI_OUTPUT_PROTOCOL_VERSION,
    stable_json_hash,
)


def test_graphiti_output_protocol_has_stable_asset_order_and_hash():
    assert len(GRAPHITI_INGEST_ASSET_KEYS) == 6
    assert GRAPHITI_INGEST_ASSET_KEYS[-1] == "graphiti_ingest_status"
    assert GRAPHITI_OUTPUT_PROTOCOL_VERSION == "graphiti-output-v2"
    assert stable_json_hash({"b": 2, "a": 1}) == stable_json_hash({"a": 1, "b": 2})
