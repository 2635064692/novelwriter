# SPDX-FileCopyrightText: 2026 Isaac.X.Ω.Yuan
# SPDX-License-Identifier: AGPL-3.0-only

"""IO managers for durable Dagster asset outputs.

The Graphiti DB IO manager stores asset outputs in the application database so
later runs can materialize only a suffix of the asset chain and load upstream
values without requiring a checkpoint row.
"""

from __future__ import annotations

from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from typing import Any, Callable

from dagster import IOManager, IOManagerDefinition
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.core.derived_assets import DERIVED_ASSET_KIND_GRAPHITI
from app.core.graphiti.checkpoints import (
    CHECKPOINT_STATUS_COMPLETED,
    CHECKPOINT_STATUS_FAILED,
    GRAPHITI_CHECKPOINT_SCHEMA_VERSION,
    stable_json_hash,
)
from app.config import get_settings
from app.models import PipelineAssetCheckpoint, PipelineAssetOutput
from dagster_pipeline.graphiti_partitions import decode_graphiti_partition_key
from dagster_pipeline.graphiti_resources import GraphitiChapterInput, GraphitiExtractionResult
from dagster_pipeline.resources import build_in_memory_io_manager

GRAPHITI_OUTPUT_SCHEMA_VERSION = "graphiti-json-v1"
GRAPHITI_OUTPUT_SERIALIZER = "json:v1"


class MissingPipelineAssetOutput(RuntimeError):
    """Raised when a resumed asset cannot load a required upstream output."""


def _utcnow_naive() -> datetime:
    return datetime.now(timezone.utc).astimezone(timezone.utc).replace(tzinfo=None)


def _dataclass_to_dict(value: Any) -> dict[str, Any]:
    if not is_dataclass(value):
        raise TypeError(f"Expected dataclass output, got {type(value)!r}")
    return asdict(value)


def serialize_graphiti_output(asset_key: str, obj: Any) -> Any:
    """Convert Graphiti asset outputs to JSON-compatible payloads."""
    if asset_key == "graphiti_source_chapters":
        return [_dataclass_to_dict(item) for item in obj]
    if asset_key == "chapter_graph_payload":
        return [_dataclass_to_dict(item) for item in obj]
    return obj


def deserialize_graphiti_output(asset_key: str, payload: Any) -> Any:
    """Restore Graphiti asset outputs from JSON-compatible payloads."""
    if asset_key == "graphiti_source_chapters":
        return [GraphitiChapterInput(**item) for item in payload]
    if asset_key == "chapter_graph_payload":
        return [GraphitiExtractionResult(**item) for item in payload]
    return payload


def graphiti_output_checkpoint_status(asset_key: str, obj: Any) -> str:
    """Return whether an output should be reusable as a completed checkpoint."""
    if asset_key == "chapter_graph_payload" and any(
        getattr(item, "parse_error", None) for item in obj
    ):
        return CHECKPOINT_STATUS_FAILED
    return CHECKPOINT_STATUS_COMPLETED


def graphiti_output_error(asset_key: str, obj: Any) -> str | None:
    if asset_key != "chapter_graph_payload":
        return None
    for item in obj:
        parse_error = getattr(item, "parse_error", None)
        if parse_error:
            return str(parse_error)
    return None


def _safe_context_attr(owner: Any, name: str) -> Any:
    if owner is None:
        return None
    try:
        return getattr(owner, name, None)
    except Exception:
        # Dagster raises when partition/version properties are accessed for an
        # unpartitioned step. Compatibility executions must use the fallback.
        return None


def _context_partition_key(context, *, fallback: str) -> str:
    value = _safe_context_attr(context, "partition_key")
    if value:
        return str(value)
    upstream = _safe_context_attr(context, "upstream_output")
    value = _safe_context_attr(upstream, "partition_key")
    return str(value) if value else fallback


def _context_data_version(context, *, fallback: str) -> str:
    for owner in (context, _safe_context_attr(context, "upstream_output")):
        if owner is None:
            continue
        value = _safe_context_attr(owner, "version") or _safe_context_attr(
            owner, "data_version"
        )
        if value:
            return str(getattr(value, "value", value))
    return fallback


def _context_run_tag(context, key: str) -> str | None:
    tags = _safe_context_attr(context, "run_tags") or {}
    value = tags.get(key) if isinstance(tags, dict) else None
    return str(value) if value else None


def _legacy_partition_key(novel_id: int, chapter_number: int) -> str:
    return f"novel/{int(novel_id)}/chapter/{int(chapter_number)}"


def prune_graphiti_asset_outputs(
    db: Session,
    *,
    novel_id: int,
    chapter_number: int,
    dagster_asset_key: str,
    keep_latest: int,
    asset_kind: str = DERIVED_ASSET_KIND_GRAPHITI,
) -> int:
    """Keep the newest durable versions without consulting checkpoint output ids."""

    keep_latest = max(int(keep_latest or 0), 1)
    outputs = (
        db.query(PipelineAssetOutput)
        .filter(
            PipelineAssetOutput.novel_id == int(novel_id),
            PipelineAssetOutput.asset_kind == asset_kind,
            PipelineAssetOutput.chapter_number == int(chapter_number),
            PipelineAssetOutput.dagster_asset_key == dagster_asset_key,
        )
        .order_by(desc(PipelineAssetOutput.created_at), desc(PipelineAssetOutput.id))
        .all()
    )
    delete_ids = [output.id for output in outputs[keep_latest:]]
    if not delete_ids:
        return 0
    return (
        db.query(PipelineAssetOutput)
        .filter(PipelineAssetOutput.id.in_(delete_ids))
        .delete(synchronize_session=False)
    )


def load_graphiti_output(
    session_factory: Callable[[], Session],
    *,
    novel_id: int,
    chapter_number: int,
    asset_key: str,
    input_fingerprint: str,
    partition_key: str | None = None,
    data_version: str | None = None,
    asset_kind: str = DERIVED_ASSET_KIND_GRAPHITI,
) -> Any:
    """Load a Graphiti output using the new key, then the legacy fingerprint."""
    db = session_factory()
    try:
        resolved_partition = partition_key or _legacy_partition_key(
            novel_id, chapter_number
        )
        resolved_version = data_version or input_fingerprint
        output = (
            db.query(PipelineAssetOutput)
            .filter(
                PipelineAssetOutput.asset_kind == asset_kind,
                PipelineAssetOutput.dagster_asset_key == asset_key,
                PipelineAssetOutput.partition_key == resolved_partition,
                PipelineAssetOutput.data_version == resolved_version,
            )
            .first()
        )
        if output is None:
            output = (
                db.query(PipelineAssetOutput)
                .filter(
                    PipelineAssetOutput.novel_id == int(novel_id),
                    PipelineAssetOutput.asset_kind == asset_kind,
                    PipelineAssetOutput.chapter_number == int(chapter_number),
                    PipelineAssetOutput.dagster_asset_key == asset_key,
                    PipelineAssetOutput.input_fingerprint == input_fingerprint,
                )
                .first()
            )
        if output is None:
            raise MissingPipelineAssetOutput(f"Missing durable output for {asset_key}")
        return deserialize_graphiti_output(asset_key, output.payload_json)
    finally:
        db.close()


class GraphitiDBIOManager(IOManager):
    """Persist Graphiti outputs by partition and canonical source version."""

    def __init__(
        self,
        *,
        session_factory: Callable[[], Session],
        novel_id: int | None = None,
        chapter_number: int | None = None,
        input_fingerprint: str | None = None,
        partition_key: str | None = None,
        data_version: str | None = None,
        asset_kind: str = DERIVED_ASSET_KIND_GRAPHITI,
        write_legacy_checkpoint: bool = True,
    ) -> None:
        self._session_factory = session_factory
        self._novel_id = int(novel_id) if novel_id is not None else None
        self._chapter_number = (
            int(chapter_number) if chapter_number is not None else None
        )
        self._input_fingerprint = input_fingerprint
        self._partition_key = partition_key or (
            _legacy_partition_key(novel_id, chapter_number)
            if novel_id is not None and chapter_number is not None
            else None
        )
        self._data_version = data_version or input_fingerprint
        self._asset_kind = asset_kind
        self._write_legacy_checkpoint = write_legacy_checkpoint

    def _scope(self, context) -> tuple[int, int, str, str]:
        partition_key = _context_partition_key(
            context,
            fallback=self._partition_key or "",
        )
        if partition_key.startswith("v1:"):
            partition = decode_graphiti_partition_key(partition_key)
            novel_id = partition.novel_id
            chapter_number = partition.chapter_number
        elif self._novel_id is not None and self._chapter_number is not None:
            novel_id = self._novel_id
            chapter_number = self._chapter_number
        else:
            raise RuntimeError("Graphiti DB IOManager requires a chapter partition")

        source_version = (
            _context_run_tag(context, "graphiti/source_trigger_version")
            or self._data_version
            or self._input_fingerprint
            or _context_data_version(context, fallback="")
        )
        if not source_version:
            raise RuntimeError("Graphiti DB IOManager requires a source trigger version")
        return novel_id, chapter_number, partition_key, source_version

    def handle_output(self, context, obj: Any) -> None:
        asset_key = context.asset_key.to_user_string()
        payload = serialize_graphiti_output(asset_key, obj)
        payload_hash = stable_json_hash(payload)
        run_id = getattr(context, "run_id", None)
        novel_id, chapter_number, partition_key, data_version = self._scope(context)
        input_fingerprint = self._input_fingerprint or data_version

        db = self._session_factory()
        try:
            output = self._load_or_create_output(
                db,
                asset_key,
                novel_id=novel_id,
                chapter_number=chapter_number,
                input_fingerprint=input_fingerprint,
                partition_key=partition_key,
                data_version=data_version,
            )
            output.payload_json = payload
            output.payload_blob = None
            output.serializer = GRAPHITI_OUTPUT_SERIALIZER
            output.schema_version = GRAPHITI_OUTPUT_SCHEMA_VERSION
            output.payload_hash = payload_hash
            output.dagster_run_id = run_id
            output.output_metadata = {
                "checkpoint_schema": GRAPHITI_CHECKPOINT_SCHEMA_VERSION,
                "partition_key": partition_key,
                "data_version": data_version,
            }
            db.flush()

            if self._write_legacy_checkpoint:
                checkpoint = self._load_or_create_checkpoint(
                    db,
                    asset_key,
                    novel_id=novel_id,
                    chapter_number=chapter_number,
                    input_fingerprint=input_fingerprint,
                )
                checkpoint.status = graphiti_output_checkpoint_status(asset_key, obj)
                checkpoint.output_id = output.id
                checkpoint.dagster_run_id = run_id
                checkpoint.error = graphiti_output_error(asset_key, obj)
                checkpoint.details = {
                    "payload_hash": payload_hash,
                    "serializer": GRAPHITI_OUTPUT_SERIALIZER,
                    "schema_version": GRAPHITI_OUTPUT_SCHEMA_VERSION,
                }
                checkpoint.finished_at = _utcnow_naive()
            prune_graphiti_asset_outputs(
                db,
                novel_id=novel_id,
                chapter_number=chapter_number,
                dagster_asset_key=asset_key,
                keep_latest=get_settings().pipeline_asset_output_retention_versions,
                asset_kind=self._asset_kind,
            )
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def load_input(self, context) -> Any:
        asset_key = context.upstream_output.asset_key.to_user_string()
        novel_id, chapter_number, partition_key, data_version = self._scope(context)
        input_fingerprint = self._input_fingerprint or data_version

        db = self._session_factory()
        try:
            output = (
                db.query(PipelineAssetOutput)
                .filter(
                    PipelineAssetOutput.asset_kind == self._asset_kind,
                    PipelineAssetOutput.dagster_asset_key == asset_key,
                    PipelineAssetOutput.partition_key == partition_key,
                    PipelineAssetOutput.data_version == data_version,
                )
                .first()
            )
            if output is None:
                output = (
                    db.query(PipelineAssetOutput)
                    .filter(
                        PipelineAssetOutput.novel_id == novel_id,
                        PipelineAssetOutput.asset_kind == self._asset_kind,
                        PipelineAssetOutput.chapter_number == chapter_number,
                        PipelineAssetOutput.dagster_asset_key == asset_key,
                        PipelineAssetOutput.input_fingerprint == input_fingerprint,
                    )
                    .first()
                )
            if output is None:
                raise MissingPipelineAssetOutput(
                    f"Missing durable output for {asset_key} "
                    f"(partition={partition_key}, data_version={data_version})"
                )
            return deserialize_graphiti_output(asset_key, output.payload_json)
        finally:
            db.close()

    def _load_or_create_output(
        self,
        db: Session,
        asset_key: str,
        *,
        novel_id: int,
        chapter_number: int,
        input_fingerprint: str,
        partition_key: str,
        data_version: str,
    ) -> PipelineAssetOutput:
        output = (
            db.query(PipelineAssetOutput)
            .filter(
                PipelineAssetOutput.asset_kind == self._asset_kind,
                PipelineAssetOutput.dagster_asset_key == asset_key,
                PipelineAssetOutput.partition_key == partition_key,
                PipelineAssetOutput.data_version == data_version,
            )
            .first()
        )
        if output is None:
            output = (
                db.query(PipelineAssetOutput)
                .filter(
                    PipelineAssetOutput.novel_id == novel_id,
                    PipelineAssetOutput.asset_kind == self._asset_kind,
                    PipelineAssetOutput.chapter_number == chapter_number,
                    PipelineAssetOutput.dagster_asset_key == asset_key,
                    PipelineAssetOutput.input_fingerprint == input_fingerprint,
                )
                .first()
            )
        if output is not None:
            output.partition_key = partition_key
            output.data_version = data_version
            return output
        output = PipelineAssetOutput(
            novel_id=novel_id,
            asset_kind=self._asset_kind,
            chapter_number=chapter_number,
            dagster_asset_key=asset_key,
            input_fingerprint=input_fingerprint,
            partition_key=partition_key,
            data_version=data_version,
            payload_hash="",
        )
        db.add(output)
        return output

    def _load_or_create_checkpoint(
        self,
        db: Session,
        asset_key: str,
        *,
        novel_id: int,
        chapter_number: int,
        input_fingerprint: str,
    ) -> PipelineAssetCheckpoint:
        checkpoint = (
            db.query(PipelineAssetCheckpoint)
            .filter(
                PipelineAssetCheckpoint.novel_id == novel_id,
                PipelineAssetCheckpoint.asset_kind == self._asset_kind,
                PipelineAssetCheckpoint.chapter_number == chapter_number,
                PipelineAssetCheckpoint.dagster_asset_key == asset_key,
            )
            .first()
        )
        if checkpoint is not None:
            checkpoint.input_fingerprint = input_fingerprint
            return checkpoint
        checkpoint = PipelineAssetCheckpoint(
            novel_id=novel_id,
            asset_kind=self._asset_kind,
            chapter_number=chapter_number,
            dagster_asset_key=asset_key,
            input_fingerprint=input_fingerprint,
        )
        db.add(checkpoint)
        return checkpoint


def build_graphiti_io_manager(
    *,
    session_factory: Callable[[], Session],
    novel_id: int,
    chapter_number: int | None,
    resume_context: dict[str, Any] | None,
    asset_kind: str = DERIVED_ASSET_KIND_GRAPHITI,
):
    """Build the runtime IOManager for Graphiti workflows."""
    if resume_context is None or chapter_number is None:
        return build_in_memory_io_manager(reset=True)

    manager = GraphitiDBIOManager(
        session_factory=session_factory,
        novel_id=novel_id,
        chapter_number=chapter_number,
        input_fingerprint=resume_context["fingerprint"],
        partition_key=resume_context.get("partition_key"),
        data_version=resume_context.get("data_version"),
        asset_kind=asset_kind,
    )
    return IOManagerDefinition.hardcoded_io_manager(manager)


def build_partitioned_graphiti_io_manager():
    """Build the code-server IOManager from partition and sensor run tags."""
    from app.database import SessionLocal

    return IOManagerDefinition.hardcoded_io_manager(
        GraphitiDBIOManager(
            session_factory=SessionLocal,
            write_legacy_checkpoint=False,
        )
    )


__all__ = [
    "GRAPHITI_OUTPUT_SCHEMA_VERSION",
    "GRAPHITI_OUTPUT_SERIALIZER",
    "GraphitiDBIOManager",
    "MissingPipelineAssetOutput",
    "build_graphiti_io_manager",
    "build_partitioned_graphiti_io_manager",
    "deserialize_graphiti_output",
    "load_graphiti_output",
    "prune_graphiti_asset_outputs",
    "serialize_graphiti_output",
]
