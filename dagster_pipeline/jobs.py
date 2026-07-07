# SPDX-FileCopyrightText: 2026 Isaac.X.Ω.Yuan
# SPDX-License-Identifier: AGPL-3.0-only

"""Jobs and schedules for the PoC pipeline."""

from __future__ import annotations

from dagster import AssetSelection, ScheduleDefinition, define_asset_job

from .assets import index_summary, raw_chapters, window_index

_ALL_ASSETS = [raw_chapters, window_index, index_summary]

# Full lineage run: raw_chapters -> window_index -> index_summary.
full_index_job = define_asset_job(
    name="full_index_job",
    selection=AssetSelection.assets(*_ALL_ASSETS),
)

# Partial run targeting only the indexing kernel, excluding the summary sink.
index_only_job = define_asset_job(
    name="index_only_job",
    selection=AssetSelection.assets(raw_chapters, window_index),
)

# Demonstrate declarative scheduling; the PoC does not run a daemon, but the
# schedule is registered so `dagster dev` surfaces it and tests can assert it.
nightly_index_schedule = ScheduleDefinition(
    name="nightly_index_schedule",
    job=full_index_job,
    cron_schedule="17 2 * * *",
)

__all__ = ["full_index_job", "index_only_job", "nightly_index_schedule"]
