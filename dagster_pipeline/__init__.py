# SPDX-FileCopyrightText: 2026 Isaac.X.Ω.Yuan
# SPDX-License-Identifier: AGPL-3.0-only

"""Dagster pipelines for in-repo orchestration experiments.

Contains two tracks:

- window-index PoC for the Graphiti/Dagster selection review
- Graphiti chapter-ingest workflow assets used for in-process Dagster validation

The package remains deliberately decoupled from `app/`: not imported by the
FastAPI runtime, not included in the `app*` setuptools package find. See
README.md for run instructions.
"""
