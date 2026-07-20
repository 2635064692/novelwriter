# SPDX-FileCopyrightText: 2026 Isaac.X.Ω.Yuan
# SPDX-License-Identifier: AGPL-3.0-only

"""Shared Dagster IOManager helpers for active Graphiti workflows."""

from __future__ import annotations

from typing import Any, Mapping

from dagster import ConfigurableIOManager


class InMemoryIOManager(ConfigurableIOManager):
    """IOManager that retains materialized outputs in a class-level dict.

    Stand-in for a real IOManager (filesystem/S3/DB): demonstrates the
    compute/persistence split without external infra. Because Dagster may
    re-instantiate pythonic resources from serialized config between setup
    and execution, outputs are written to a class-level ``store`` so they
    survive re-instantiation. Tests read ``InMemoryIOManager.store`` after
    ``materialize`` (clearing it first to isolate runs).
    """

    store: dict[str, Any] = {}

    def handle_output(self, context, obj) -> None:
        type(self).store[context.asset_key.to_user_string()] = obj

    def load_input(self, context) -> Any:
        upstream = context.upstream_output
        return type(self).store[upstream.asset_key.to_user_string()]


def build_in_memory_io_manager(*, reset: bool = False) -> InMemoryIOManager:
    """Create the shared in-memory IOManager used by non-persistent workflows."""
    if reset:
        InMemoryIOManager.store = {}
    return InMemoryIOManager(store={})


def bind_io_manager(
    resources: Mapping[str, Any],
    *,
    io_manager: Any | None = None,
    reset_in_memory: bool = False,
) -> dict[str, Any]:
    """Return a Dagster resource dict with a consistent ``io_manager`` binding."""
    bound = dict(resources)
    bound["io_manager"] = io_manager or build_in_memory_io_manager(reset=reset_in_memory)
    return bound
__all__ = [
    "InMemoryIOManager",
    "build_in_memory_io_manager",
    "bind_io_manager",
]
