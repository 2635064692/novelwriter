"""Dagster runtime: lazy persistent DagsterInstance singleton.

Provides the shared persistent instance for background jobs (materialize)
and the viewer API (run history / event queries). Schema is auto-managed
by Dagster (SQLite at ``$DAGSTER_HOME/history/``), fully isolated from
the application alembic migrations.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from dagster import DagsterInstance

logger = logging.getLogger(__name__)

_DAGSTER_HOME_DEFAULT = "./.dagster_home"
DAGSTER_TAG_WORKFLOW = "novwr/workflow"
DAGSTER_TAG_NOVEL_ID = "novwr/novel_id"
DAGSTER_TAG_CHAPTER_NUMBER = "novwr/chapter_number"
DAGSTER_TAG_ASSET_KIND = "novwr/asset_kind"
_instance: DagsterInstance | None = None
_instance_lock: bool = False  # single-threaded; guard reentrant calls


def _resolve_dagster_home() -> str:
    # Prefer Settings (env file) over raw os.environ
    home = ""
    try:
        from app.config import get_settings

        home = get_settings().dagster_home
    except Exception:
        pass
    if not home:
        home = os.environ.get("DAGSTER_HOME", "").strip()
    if not home:
        home = str(Path(_DAGSTER_HOME_DEFAULT).resolve())
    path = Path(home).resolve()
    path.mkdir(parents=True, exist_ok=True)
    return str(path)


def get_dagster_instance() -> DagsterInstance:
    """Return the process-level lazy singleton DagsterInstance.

    First call creates the home directory and triggers Dagster's auto-migration
    (SQLite ``runs.db`` + ``index.db`` under ``$DAGSTER_HOME/history/``).
    Subsequent calls return the cached instance.

    Must not be called concurrently from multiple threads during the first
    invocation; the callers (background-task threadpool) are serialized by
    the derived-asset job claim loop.
    """
    global _instance, _instance_lock
    if _instance is not None:
        return _instance
    if _instance_lock:
        raise RuntimeError("Reentrant get_dagster_instance call detected")
    _instance_lock = True
    try:
        home = _resolve_dagster_home()
        os.environ.setdefault("DAGSTER_HOME", home)
        _instance = DagsterInstance.get()
        logger.info("DagsterInstance ready at %s", home)
        return _instance
    finally:
        _instance_lock = False


def get_definitions():
    """Return the unified Definitions for asset-graph resolution by the viewer API.

    Delegates to ``dagster_pipeline.all_defs.get_definitions()``.
    """
    from dagster_pipeline.all_defs import get_definitions as _get_defs

    return _get_defs()


def build_dagster_run_tags(
    *,
    workflow_key: str,
    novel_id: int | None = None,
    chapter_number: int | None = None,
    asset_kind: str | None = None,
) -> dict[str, str]:
    """Build normalized tags for Dagster runs shown in the pipeline viewer."""
    tags = {DAGSTER_TAG_WORKFLOW: workflow_key}
    if novel_id is not None:
        tags[DAGSTER_TAG_NOVEL_ID] = str(int(novel_id))
    if chapter_number is not None:
        tags[DAGSTER_TAG_CHAPTER_NUMBER] = str(int(chapter_number))
    if asset_kind:
        tags[DAGSTER_TAG_ASSET_KIND] = str(asset_kind)
    return tags
