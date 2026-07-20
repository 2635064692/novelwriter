from __future__ import annotations

import pytest
from hypothesis import given, strategies as st

from dagster_pipeline.graphiti_partitions import (
    GraphitiPartition,
    decode_graphiti_partition_key,
    encode_graphiti_partition_key,
)


@given(st.integers(min_value=1), st.integers(min_value=1))
def test_partition_codec_round_trip(novel_id, chapter_number):
    assert decode_graphiti_partition_key(
        encode_graphiti_partition_key(novel_id, chapter_number)
    ) == GraphitiPartition(novel_id, chapter_number)


def test_same_chapter_number_in_different_novels_does_not_collide():
    assert encode_graphiti_partition_key(1, 3) != encode_graphiti_partition_key(2, 3)


@pytest.mark.parametrize("key", ["", "1:2", "v2:1:2", "v1:0:2", "v1:a:2", "v1:1:2:3"])
def test_partition_codec_rejects_invalid_keys(key):
    with pytest.raises(ValueError):
        decode_graphiti_partition_key(key)
