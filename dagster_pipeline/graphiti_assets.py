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

from typing import Any

from dagster import asset

from .graphiti_resources import (
    GraphitiChapterInput,
    GraphitiChapterSource,
    GraphitiEpisodeWriter,
    GraphitiExtractionResult,
    GraphitiExtractor,
    GraphitiServiceResource,
    WriterContextInputResource,
)


def _graph_group_id(novel_id: int) -> str:
    return f"novel_{int(novel_id)}"


@asset(group_name="graphiti_ingest")
def graphiti_source_chapters(
    context,
    graphiti_chapter_source: GraphitiChapterSource,
) -> list[GraphitiChapterInput]:
    """Load chapters targeted by the Graphiti ingest workflow."""
    chapters = graphiti_chapter_source.load()
    context.log.info("Loaded %d chapter(s) for Graphiti ingest", len(chapters))
    return chapters


@asset(group_name="graphiti_ingest")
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


@asset(group_name="graphiti_ingest")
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


def _extraction_to_episode_content(
    result: GraphitiExtractionResult,
) -> dict[str, Any]:
    return {
        "entity": result.entities,
        "relation": result.relationships,
    }


@asset(group_name="graphiti_ingest")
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

        payload = _extraction_to_episode_content(result)
        message = graphiti_episode_writer.ingest_episode(
            name=result.episode_name,
            group=result.group_id,
            content=payload,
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


@asset(group_name="graphiti_ingest")
def graphiti_ingest_status(
    context,
    chapter_graph_payload: list[GraphitiExtractionResult],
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
    }
    context.log.info("Graphiti ingest status: %s", status_value)
    return status


@asset(group_name="graphiti_ingest")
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
    "graphiti_episode_requests",
    "chapter_graph_payload",
    "graphiti_ingest_result",
    "graphiti_ingest_status",
    "writer_context_asset",
]
