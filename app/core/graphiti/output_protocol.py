"""Stable Graphiti asset/output protocol shared by runtime and state projection."""

from __future__ import annotations

import hashlib
import json

GRAPHITI_SOURCE_CHAPTERS = "graphiti_source_chapters"
CHAPTER_SUMMARY_PAYLOAD = "chapter_summary_payload"
GRAPHITI_EPISODE_REQUESTS = "graphiti_episode_requests"
CHAPTER_GRAPH_PAYLOAD = "chapter_graph_payload"
GRAPHITI_INGEST_RESULT = "graphiti_ingest_result"
GRAPHITI_INGEST_STATUS = "graphiti_ingest_status"

GRAPHITI_INGEST_ASSET_KEYS: tuple[str, ...] = (
    GRAPHITI_SOURCE_CHAPTERS,
    CHAPTER_SUMMARY_PAYLOAD,
    GRAPHITI_EPISODE_REQUESTS,
    CHAPTER_GRAPH_PAYLOAD,
    GRAPHITI_INGEST_RESULT,
    GRAPHITI_INGEST_STATUS,
)

GRAPHITI_OUTPUT_PROTOCOL_VERSION = "graphiti-output-v2"


def stable_json_hash(payload: object) -> str:
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


__all__ = [
    "CHAPTER_GRAPH_PAYLOAD",
    "CHAPTER_SUMMARY_PAYLOAD",
    "GRAPHITI_EPISODE_REQUESTS",
    "GRAPHITI_INGEST_ASSET_KEYS",
    "GRAPHITI_INGEST_RESULT",
    "GRAPHITI_INGEST_STATUS",
    "GRAPHITI_OUTPUT_PROTOCOL_VERSION",
    "GRAPHITI_SOURCE_CHAPTERS",
    "stable_json_hash",
]
