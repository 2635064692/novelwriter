"""Partition identity for chapter-scoped Graphiti assets."""

from __future__ import annotations

from dataclasses import dataclass

from dagster import DynamicPartitionsDefinition

GRAPHITI_PARTITIONS_NAME = "graphiti_chapters"
GRAPHITI_CHAPTER_PARTITIONS = DynamicPartitionsDefinition(name=GRAPHITI_PARTITIONS_NAME)


@dataclass(frozen=True, slots=True)
class GraphitiPartition:
    novel_id: int
    chapter_number: int


def encode_graphiti_partition_key(novel_id: int, chapter_number: int) -> str:
    if int(novel_id) <= 0 or int(chapter_number) <= 0:
        raise ValueError("novel_id and chapter_number must be positive")
    return f"v1:{int(novel_id)}:{int(chapter_number)}"


def decode_graphiti_partition_key(partition_key: str) -> GraphitiPartition:
    parts = partition_key.split(":")
    if len(parts) != 3 or parts[0] != "v1":
        raise ValueError(f"Invalid Graphiti partition key: {partition_key!r}")
    try:
        partition = GraphitiPartition(novel_id=int(parts[1]), chapter_number=int(parts[2]))
    except ValueError as exc:
        raise ValueError(f"Invalid Graphiti partition key: {partition_key!r}") from exc
    if partition.novel_id <= 0 or partition.chapter_number <= 0:
        raise ValueError(f"Invalid Graphiti partition key: {partition_key!r}")
    return partition


__all__ = [
    "GRAPHITI_CHAPTER_PARTITIONS",
    "GRAPHITI_PARTITIONS_NAME",
    "GraphitiPartition",
    "decode_graphiti_partition_key",
    "encode_graphiti_partition_key",
]
