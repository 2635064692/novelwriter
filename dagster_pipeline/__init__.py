# SPDX-FileCopyrightText: 2026 Isaac.X.Ω.Yuan
# SPDX-License-Identifier: AGPL-3.0-only

"""Dagster PoC pipeline.

Evaluation scaffold for the Graphiti/Dagster selection review
(`docs/design-docs/graphiti-dagster-evaluation.md`). Deliberately decoupled
from `app/`: not imported by the FastAPI runtime, not included in the
`app*` setuptools package find. It reuses the indexing pure functions as
the asset computation kernel while exercising Dagster's SDA/resource/job
concepts. See README.md for run instructions.
"""
