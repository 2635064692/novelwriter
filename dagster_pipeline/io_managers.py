# SPDX-FileCopyrightText: 2026 Isaac.X.Ω.Yuan
# SPDX-License-Identifier: AGPL-3.0-only

"""IO managers for durable Dagster asset outputs.

The Graphiti DB IO manager stores asset outputs in the application database so
later runs can materialize only a suffix of the asset chain and load upstream
values from checkpoints.
"""

from __future__ import annotations

from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from typing import Any, Callable

from dagster import IOManager, IOManagerDefinition
from sqlalchemy.orm import Session

from app.core.derived_assets import DERIVED_ASSET_KIND_GRAPHITI
from app.core.graphiti.checkpoints import (
    CHECKPOINT_STATUS_COMPLETED,
    CHECKPOINT_STATUS_FAILED,
    GRAPHITI_CHECKPOINT_SCHEMA_VERSION,
    prune_graphiti_asset_outputs,
    stable_json_hash,
)
from app.config import get_settings
from app.models import PipelineAssetCheckpoint, PipelineAssetOutput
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


def _input_upstream_run_id(context) -> str | None:
    upstream = getattr(context, "upstream_output", None)
    return getattr(upstream, "run_id", None)


def load_graphiti_output(
    session_factory: Callable[[], Session],
    *,
    novel_id: int,
    chapter_number: int,
    asset_key: str,
    input_fingerprint: str,
    asset_kind: str = DERIVED_ASSET_KIND_GRAPHITI,
) -> Any:
    """Load a completed Graphiti asset output outside Dagster's InputContext."""
    db = session_factory()
    try:
        checkpoint = (
            db.query(PipelineAssetCheckpoint)
            .filter(
                PipelineAssetCheckpoint.novel_id == int(novel_id),
                PipelineAssetCheckpoint.asset_kind == asset_kind,
                PipelineAssetCheckpoint.chapter_number == int(chapter_number),
                PipelineAssetCheckpoint.dagster_asset_key == asset_key,
                PipelineAssetCheckpoint.input_fingerprint == input_fingerprint,
                PipelineAssetCheckpoint.status == CHECKPOINT_STATUS_COMPLETED,
            )
            .first()
        )
        if checkpoint is None or checkpoint.output_id is None:
            raise MissingPipelineAssetOutput(f"Missing completed checkpoint for {asset_key}")
        output = (
            db.query(PipelineAssetOutput)
            .filter(PipelineAssetOutput.id == checkpoint.output_id)
            .first()
        )
        if output is None:
            raise MissingPipelineAssetOutput(
                f"Checkpoint {checkpoint.id} points to missing output {checkpoint.output_id}"
            )
        return deserialize_graphiti_output(asset_key, output.payload_json)
    finally:
        db.close()


class GraphitiDBIOManager(IOManager):
    """Persist Graphiti asset outputs to the application DB."""

    def __init__(
        self,
        *,
        session_factory: Callable[[], Session],
        novel_id: int,
        chapter_number: int,
        input_fingerprint: str,
        asset_kind: str = DERIVED_ASSET_KIND_GRAPHITI,
    ) -> None:
        self._session_factory = session_factory
        self._novel_id = int(novel_id)
        self._chapter_number = int(chapter_number)
        self._input_fingerprint = input_fingerprint
        self._asset_kind = asset_kind

    def handle_output(self, context, obj: Any) -> None:
        asset_key = context.asset_key.to_user_string()
        payload = serialize_graphiti_output(asset_key, obj)
        payload_hash = stable_json_hash(payload)
        run_id = getattr(context, "run_id", None)

        db = self._session_factory()
        try:
            output = self._load_or_create_output(db, asset_key)
            output.payload_json = payload
            output.payload_blob = None
            output.serializer = GRAPHITI_OUTPUT_SERIALIZER
            output.schema_version = GRAPHITI_OUTPUT_SCHEMA_VERSION
            output.payload_hash = payload_hash
            output.dagster_run_id = run_id
            output.output_metadata = {"checkpoint_schema": GRAPHITI_CHECKPOINT_SCHEMA_VERSION}
            db.flush()

            checkpoint = self._load_or_create_checkpoint(db, asset_key)
            checkpoint.status = graphiti_output_checkpoint_status(asset_key, obj)
            checkpoint.input_fingerprint = self._input_fingerprint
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
                novel_id=self._novel_id,
                chapter_number=self._chapter_number,
                dagster_asset_key=asset_key,
                keep_latest=get_settings().pipeline_asset_output_retention_versions,
            )
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def load_input(self, context) -> Any:
        upstream = context.upstream_output
        asset_key = upstream.asset_key.to_user_string()

        db = self._session_factory()
        try:
            checkpoint = (
                db.query(PipelineAssetCheckpoint)
                .filter(
                    PipelineAssetCheckpoint.novel_id == self._novel_id,
                    PipelineAssetCheckpoint.asset_kind == self._asset_kind,
                    PipelineAssetCheckpoint.chapter_number == self._chapter_number,
                    PipelineAssetCheckpoint.dagster_asset_key == asset_key,
                    PipelineAssetCheckpoint.input_fingerprint == self._input_fingerprint,
                )
                .first()
            )
            if checkpoint is None or checkpoint.output_id is None:
                raise MissingPipelineAssetOutput(
                    f"Missing completed checkpoint for {asset_key} "
                    f"(novel={self._novel_id}, chapter={self._chapter_number})"
                )

            output = (
                db.query(PipelineAssetOutput)
                .filter(PipelineAssetOutput.id == checkpoint.output_id)
                .first()
            )
            if output is None:
                raise MissingPipelineAssetOutput(
                    f"Checkpoint {checkpoint.id} points to missing output {checkpoint.output_id}"
                )
            if checkpoint.status != CHECKPOINT_STATUS_COMPLETED and (
                output.dagster_run_id != _input_upstream_run_id(context)
            ):
                raise MissingPipelineAssetOutput(
                    f"Checkpoint for {asset_key} is not reusable: {checkpoint.status}"
                )
            return deserialize_graphiti_output(asset_key, output.payload_json)
        finally:
            db.close()

    def _load_or_create_output(
        self,
        db: Session,
        asset_key: str,
    ) -> PipelineAssetOutput:
        output = (
            db.query(PipelineAssetOutput)
            .filter(
                PipelineAssetOutput.novel_id == self._novel_id,
                PipelineAssetOutput.asset_kind == self._asset_kind,
                PipelineAssetOutput.chapter_number == self._chapter_number,
                PipelineAssetOutput.dagster_asset_key == asset_key,
                PipelineAssetOutput.input_fingerprint == self._input_fingerprint,
            )
            .first()
        )
        if output is not None:
            return output
        output = PipelineAssetOutput(
            novel_id=self._novel_id,
            asset_kind=self._asset_kind,
            chapter_number=self._chapter_number,
            dagster_asset_key=asset_key,
            input_fingerprint=self._input_fingerprint,
            payload_hash="",
        )
        db.add(output)
        return output

    def _load_or_create_checkpoint(
        self,
        db: Session,
        asset_key: str,
    ) -> PipelineAssetCheckpoint:
        checkpoint = (
            db.query(PipelineAssetCheckpoint)
            .filter(
                PipelineAssetCheckpoint.novel_id == self._novel_id,
                PipelineAssetCheckpoint.asset_kind == self._asset_kind,
                PipelineAssetCheckpoint.chapter_number == self._chapter_number,
                PipelineAssetCheckpoint.dagster_asset_key == asset_key,
            )
            .first()
        )
        if checkpoint is not None:
            return checkpoint
        checkpoint = PipelineAssetCheckpoint(
            novel_id=self._novel_id,
            asset_kind=self._asset_kind,
            chapter_number=self._chapter_number,
            dagster_asset_key=asset_key,
            input_fingerprint=self._input_fingerprint,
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
        asset_kind=asset_kind,
    )
    return IOManagerDefinition.hardcoded_io_manager(manager)


__all__ = [
    "GRAPHITI_OUTPUT_SCHEMA_VERSION",
    "GRAPHITI_OUTPUT_SERIALIZER",
    "GraphitiDBIOManager",
    "MissingPipelineAssetOutput",
    "build_graphiti_io_manager",
    "deserialize_graphiti_output",
    "load_graphiti_output",
    "serialize_graphiti_output",
]
