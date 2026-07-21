# SPDX-FileCopyrightText: 2026 Isaac.X.Ω.Yuan
# SPDX-License-Identifier: AGPL-3.0-only

"""Durable Graphiti ingest queue gate (halt after hard failure).

When an ingest run fails after op-level retries are exhausted, the sensor
refuses to submit further RunRequests until the gate is cleared (manual retry
or explicit clear). State is stored under ``DAGSTER_HOME`` so it survives
process restarts.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any


GATE_FILENAME = "graphiti_ingest_queue_gate.json"


def _gate_path(dagster_home: str | None = None) -> Path:
    home = dagster_home or os.environ.get("DAGSTER_HOME") or ""
    if not home:
        # Fall back to cwd-relative path only for tests without DAGSTER_HOME.
        home = str(Path.cwd() / ".dagster_home")
    path = Path(home).expanduser().resolve()
    path.mkdir(parents=True, exist_ok=True)
    return path / GATE_FILENAME


def read_gate(dagster_home: str | None = None) -> dict[str, Any] | None:
    path = _gate_path(dagster_home)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict) or not data.get("blocked"):
        return None
    return data


def is_blocked(dagster_home: str | None = None) -> bool:
    return read_gate(dagster_home) is not None


def block_after_failure(
    *,
    run_id: str,
    novel_id: int | None = None,
    chapter_number: int | None = None,
    partition_key: str | None = None,
    message: str | None = None,
    dagster_home: str | None = None,
) -> dict[str, Any]:
    payload = {
        "blocked": True,
        "run_id": str(run_id),
        "novel_id": int(novel_id) if novel_id is not None else None,
        "chapter_number": int(chapter_number) if chapter_number is not None else None,
        "partition_key": partition_key,
        "message": message
        or "Graphiti ingest failed after automatic retries; queue halted for manual retry",
        "blocked_at": time.time(),
    }
    path = _gate_path(dagster_home)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload


def clear_gate(dagster_home: str | None = None) -> bool:
    path = _gate_path(dagster_home)
    if not path.is_file():
        return False
    try:
        path.unlink()
        return True
    except OSError:
        return False


def skip_reason_message(gate: dict[str, Any] | None = None) -> str:
    g = gate if gate is not None else read_gate()
    if not g:
        return "Graphiti ingest queue is open"
    parts = [
        "Graphiti ingest queue halted after hard failure",
        f"run_id={g.get('run_id')}",
    ]
    if g.get("novel_id") is not None:
        parts.append(f"novel_id={g['novel_id']}")
    if g.get("chapter_number") is not None:
        parts.append(f"chapter={g['chapter_number']}")
    parts.append("clear gate via manual retry / clear_graphiti_ingest_gate")
    return "; ".join(parts)


__all__ = [
    "GATE_FILENAME",
    "block_after_failure",
    "clear_gate",
    "is_blocked",
    "read_gate",
    "skip_reason_message",
]
