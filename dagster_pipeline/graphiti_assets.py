# SPDX-FileCopyrightText: 2026 Isaac.X.Ω.Yuan
# SPDX-License-Identifier: AGPL-3.0-only

"""Software-defined assets for the Graphiti chapter-ingest workflow.

Lineage:

    graphiti_source_chapters
        -> graphiti_episode_requests
        -> chapter_graph_payload    (LLM entity/relation extraction + raw archive)
        -> graphiti_ingest_result   (Graphiti persistence, skips parse failures)
        -> graphiti_ingest_status   (workflow-level status projection)

Extraction and ingestion are independent assets so raw LLM output is preserved
for diagnostics before entering Graphiti. Parse errors are isolated per chapter
and do not block sibling chapters.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import timedelta
from typing import Any

from dagster import DataVersion, FreshnessPolicy, MaterializeResult, asset

from app.config import get_settings
from app.core.graphiti.change_events import canonical_source_trigger_version

from .graphiti_partitions import GRAPHITI_CHAPTER_PARTITIONS, decode_graphiti_partition_key

from .graphiti_resources import (
    GraphitiChapterInput,
    GraphitiChapterSource,
    GraphitiEpisodeWriter,
    GraphitiExtractionResult,
    GraphitiExtractor,
    GraphitiServiceResource,
    WriterContextInputResource,
)
from .graphiti_summary_resources import (
    ChapterSummaryResult,
    GraphitiChapterSummaryStore,
    GraphitiChapterSummarizer,
)


def _graph_group_id(novel_id: int) -> str:
    return f"novel_{int(novel_id)}"


@asset(group_name="graphiti_ingest", partitions_def=GRAPHITI_CHAPTER_PARTITIONS)
def graphiti_source_chapters(
    context,
    graphiti_chapter_source: GraphitiChapterSource,
) -> MaterializeResult:
    """Load chapters targeted by the Graphiti ingest workflow."""
    if not context.has_partition_key:
        chapters = graphiti_chapter_source.load()
        context.log.info("Loaded %d chapter(s) for legacy Graphiti ingest", len(chapters))
        return MaterializeResult(value=chapters)

    partition = decode_graphiti_partition_key(context.partition_key)
    chapters = graphiti_chapter_source.load(
        novel_id=partition.novel_id, chapter_number=partition.chapter_number
    )
    if len(chapters) != 1:
        raise RuntimeError(
            f"Partition {context.partition_key} must resolve exactly one non-empty chapter"
        )
    chapter = chapters[0]
    version = canonical_source_trigger_version(
        novel_id=chapter.novel_id,
        chapter_id=chapter.chapter_id,
        chapter_number=chapter.chapter_number,
        title=chapter.title,
        content=chapter.content,
    )
    expected_version = (
        getattr(getattr(context, "run", None), "tags", {}) or {}
    ).get(
        "graphiti/source_trigger_version"
    )
    if expected_version and expected_version != version:
        raise RuntimeError(
            "Stale Graphiti change event: "
            f"expected source version {expected_version}, current version is {version}"
        )
    context.log.info("Loaded %d chapter(s) for Graphiti ingest", len(chapters))
    return MaterializeResult(
        value=chapters,
        data_version=DataVersion(version),
        metadata={"source_trigger_version": version, "partition_key": context.partition_key},
    )


@asset(group_name="chapter_summary", partitions_def=GRAPHITI_CHAPTER_PARTITIONS)
def chapter_summary_payload(
    context,
    graphiti_source_chapters: list[GraphitiChapterInput],
    graphiti_chapter_summarizer: GraphitiChapterSummarizer,
    graphiti_chapter_summary_store: GraphitiChapterSummaryStore,
) -> dict[str, Any]:
    """Generate Dify-style chapter recap cards and persist them to SQL."""
    summaries: list[ChapterSummaryResult] = []
    for chapter in graphiti_source_chapters:
        context.log.info(
            "Summarizing chapter %s for novel=%d",
            chapter.chapter_number,
            chapter.novel_id,
        )
        summary = graphiti_chapter_summarizer.summarize(chapter)
        if summary.parse_error:
            context.log.error(
                "Chapter summary failed for chapter %s: %s",
                chapter.chapter_number,
                summary.parse_error,
            )
        summaries.append(summary)

    stored_count = graphiti_chapter_summary_store.save_many(summaries)
    failed = [s for s in summaries if s.parse_error]
    if failed:
        failed_chapters = ", ".join(str(s.chapter_number) for s in failed)
        raise RuntimeError(f"Chapter summary failed for chapter(s): {failed_chapters}")

    payload = {
        "summarized_count": len(summaries),
        "stored_count": stored_count,
        "failed_count": len(failed),
        "model_name": graphiti_chapter_summarizer.model_name(),
        "prompt_node_id": "1751013956619",
        "chapters": [asdict(s) for s in summaries],
    }
    context.log.info(
        "Chapter summaries: summarized=%d stored=%d",
        payload["summarized_count"],
        payload["stored_count"],
    )
    return payload


@asset(group_name="graphiti_ingest", partitions_def=GRAPHITI_CHAPTER_PARTITIONS)
def graphiti_episode_requests(
    context,
    graphiti_source_chapters: list[GraphitiChapterInput],
) -> list[dict[str, Any]]:
    """Normalize chapters into Graphiti episode-ingest requests."""
    requests: list[dict[str, Any]] = []
    for chapter in graphiti_source_chapters:
        episode_body = chapter.content.strip()
        if chapter.title.strip():
            episode_body = f"{chapter.title.strip()}\n{episode_body}".strip()
        requests.append(
            {
                "novel_id": chapter.novel_id,
                "chapter_id": chapter.chapter_id,
                "chapter_number": chapter.chapter_number,
                "chapter_title": chapter.title,
                "group_id": _graph_group_id(chapter.novel_id),
                "episode_name": str(chapter.chapter_number),
                "content": episode_body,
                "text_length": len(episode_body),
            }
        )
    context.log.info("Prepared %d Graphiti episode request(s)", len(requests))
    return requests


@asset(group_name="graphiti_ingest", partitions_def=GRAPHITI_CHAPTER_PARTITIONS)
def chapter_graph_payload(
    context,
    graphiti_episode_requests: list[dict[str, Any]],
    graphiti_extractor: GraphitiExtractor,
) -> list[GraphitiExtractionResult]:
    """Run LLM entity/relationship extraction and archive raw output.

    Parsing failures are captured per chapter in ``parse_error`` — downstream
    assets skip Graphiti ingestion for failed chapters instead of writing
    garbage.
    """
    results: list[GraphitiExtractionResult] = []
    model = graphiti_extractor.model_name()
    for request in graphiti_episode_requests:
        context.log.info(
            "Extracting: chapter %s (novel=%d len=%d model=%s)",
            request["chapter_number"],
            request["novel_id"],
            request["text_length"],
            model,
        )
        extraction = graphiti_extractor.extract(**request)
        if extraction.parse_error:
            context.log.error(
                "Parse error for chapter %s: %s",
                request["chapter_number"],
                extraction.parse_error,
            )
        else:
            context.log.info(
                "Extracted %d entities, %d relations for chapter %s",
                len(extraction.entities),
                len(extraction.relationships),
                request["chapter_number"],
            )
        results.append(extraction)

    ok = sum(1 for r in results if r.parse_error is None)
    failed = sum(1 for r in results if r.parse_error is not None)
    context.log.info(
        "Extraction complete: ok=%d failed=%d model=%s", ok, failed, model,
    )
    return results


def _extraction_to_graph_payload(
    result: GraphitiExtractionResult,
) -> dict[str, Any]:
    from app.core.graphiti.neo4j_attr_sanitize import normalize_extraction_graph_payload

    return normalize_extraction_graph_payload(
        {
            "entity": result.entities,
            "relation": result.relationships,
        }
    )


@asset(group_name="graphiti_ingest", partitions_def=GRAPHITI_CHAPTER_PARTITIONS)
def graphiti_ingest_result(
    context,
    chapter_graph_payload: list[GraphitiExtractionResult],
    graphiti_episode_writer: GraphitiEpisodeWriter,
) -> dict[str, Any]:
    """Ingest extraction results into Graphiti; skipped for parse failures."""
    ingested: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []

    for result in chapter_graph_payload:
        entry = {
            "chapter_id": result.chapter_id,
            "chapter_number": result.chapter_number,
            "group_id": result.group_id,
            "episode_name": result.episode_name,
        }
        if result.parse_error:
            entry["skipped_reason"] = result.parse_error
            skipped.append(entry)
            continue

        payload = _extraction_to_graph_payload(result)
        message = graphiti_episode_writer.ingest_graph_payload(
            name=result.episode_name,
            group=result.group_id,
            payload=payload,
        )
        entry["message"] = message
        ingested.append(entry)

    summary = {
        "ingested_count": len(ingested),
        "skipped_count": len(skipped),
        "total_count": len(chapter_graph_payload),
        "model_name": graphiti_episode_writer.model_name(),
        "groups": sorted({item["group_id"] for item in ingested}),
        "episode_names": [item["episode_name"] for item in ingested],
        "chapter_numbers": [item["chapter_number"] for item in ingested],
        "ingested": ingested,
        "skipped": skipped,
    }
    context.log.info(
        "Graphiti ingest: ingested=%d skipped=%d",
        summary["ingested_count"],
        summary["skipped_count"],
    )
    return summary


@asset(
    group_name="graphiti_ingest",
    partitions_def=GRAPHITI_CHAPTER_PARTITIONS,
    freshness_policy=FreshnessPolicy.time_window(
        fail_window=timedelta(
            minutes=max(get_settings().graphiti_freshness_max_lag_minutes, 1)
        )
    ),
)
def graphiti_ingest_status(
    context,
    chapter_graph_payload: list[GraphitiExtractionResult],
    chapter_summary_payload: dict[str, Any],
    graphiti_ingest_result: dict[str, Any],
) -> dict[str, Any]:
    """Project a compact workflow-status view for downstream consumers."""
    ok = sum(1 for r in chapter_graph_payload if r.parse_error is None)
    failed = sum(1 for r in chapter_graph_payload if r.parse_error is not None)

    ingest_ok = graphiti_ingest_result["ingested_count"]
    ingest_failed = graphiti_ingest_result["skipped_count"]

    status_value = "success"
    if ingest_failed > 0 and ingest_ok == 0:
        status_value = "failed"
    elif ingest_failed > 0:
        status_value = "partial"

    status = {
        "status": status_value,
        "extraction_ok": ok,
        "extraction_failed": failed,
        "ingested_count": ingest_ok,
        "skipped_count": ingest_failed,
        "model_name": graphiti_ingest_result["model_name"],
        "groups": graphiti_ingest_result["groups"],
        "episode_names": graphiti_ingest_result["episode_names"],
        "summary_count": int(chapter_summary_payload.get("stored_count") or 0),
        "summary_model_name": chapter_summary_payload.get("model_name", ""),
    }
    context.log.info("Graphiti ingest status: %s", status_value)
    return status


@asset(group_name="graphiti_delete", partitions_def=GRAPHITI_CHAPTER_PARTITIONS)
def graphiti_delete_result(
    context,
    graphiti_episode_writer: GraphitiEpisodeWriter,
) -> dict[str, Any]:
    """Delete chapter episode by group+name (R7 remove_exist_triplet_episode).

    Same delete primitive used before latest-chapter re-ingest: episode_name is
    the chapter_number string and group_id is novel_{id}.
    """
    if not context.has_partition_key:
        raise RuntimeError("graphiti_delete_result requires a chapter partition key")
    partition = decode_graphiti_partition_key(context.partition_key)
    group_id = _graph_group_id(partition.novel_id)
    episode_name = str(partition.chapter_number)
    message = graphiti_episode_writer.delete_episode(name=episode_name, group=group_id)
    result = {
        "status": "deleted",
        "novel_id": partition.novel_id,
        "chapter_number": partition.chapter_number,
        "group_id": group_id,
        "episode_name": episode_name,
        "message": message,
        "partition_key": context.partition_key,
    }
    context.log.info(
        "Graphiti delete: group=%s episode=%s message=%s",
        group_id,
        episode_name,
        message,
    )
    return result


@asset(group_name="writer_context")
def writer_context_asset(
    context,
    graphiti_service: GraphitiServiceResource,
    writer_context_input: WriterContextInputResource,
) -> dict[str, Any]:
    """Assemble continuation writer context via Graphiti 4-step pipeline.

    Pipeline: history → batch queries (3.2.2) → KG search → refine (3.6.1).
    Falls back to empty entities/relationships on error.
    """
    ctx_input = writer_context_input.load()
    novel_code = f"novel_{int(ctx_input.novel_id)}"
    context.log.info(
        "writer_context_asset: novel=%s query_len=%d",
        ctx_input.novel_id,
        len(ctx_input.chapter_text),
    )
    try:
        result = graphiti_service.assemble(
            novel_id=ctx_input.novel_id,
            chapter_text=ctx_input.chapter_text,
            novel_code=novel_code,
        )
        context.log.info(
            "writer_context_asset: entities=%d relationships=%d",
            len(result.get("entities", [])),
            len(result.get("relationships", [])),
        )
        return result
    except Exception:
        context.log.exception("writer_context_asset failed for novel %s", ctx_input.novel_id)
        return {
            "entities": [],
            "relationships": [],
            "systems": [],
            "narrative_summary": "",
            "debug": {"source": "graphiti-error", "novel_id": ctx_input.novel_id},
        }


__all__ = [
    "graphiti_source_chapters",
    "chapter_summary_payload",
    "graphiti_episode_requests",
    "chapter_graph_payload",
    "graphiti_ingest_result",
    "graphiti_ingest_status",
    "graphiti_delete_result",
    "writer_context_asset",
]
