# SPDX-FileCopyrightText: 2026 Isaac.X.Ω.Yuan
# SPDX-License-Identifier: AGPL-3.0-only

"""Top-level Dagster Definitions for the PoC pipeline.

Load with ``dagster dev -m dagster_pipeline.definitions`` (see README.md).
Resources default to an empty in-memory chapter source; override via run
config or swap to ``SessionFactoryChapterSource`` against the live DB.
"""

from __future__ import annotations

from dagster import Definitions

from .assets import index_summary, raw_chapters, window_index
from .jobs import full_index_job, index_only_job, nightly_index_schedule
from .resources import InMemoryChapterSource, InMemoryIOManager

# Default resources: self-contained so `dagster dev` boots without a DB.
_DEFAULT_RESOURCES = {
    "chapter_source": InMemoryChapterSource(chapters=[]),
    "io_manager": InMemoryIOManager(store={}),
}

defs = Definitions(
    assets=[raw_chapters, window_index, index_summary],
    jobs=[full_index_job, index_only_job],
    schedules=[nightly_index_schedule],
    resources=_DEFAULT_RESOURCES,
)

__all__ = ["defs"]
