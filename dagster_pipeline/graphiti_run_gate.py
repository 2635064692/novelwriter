# SPDX-FileCopyrightText: 2026 Isaac.X.Ω.Yuan
# SPDX-License-Identifier: AGPL-3.0-only

"""Per-novel durable Graphiti queue gate (halt after hard failure).

Schema v2 stores independent blocks per novel under ``DAGSTER_HOME`` so one
novel's hard failure does not stop other novels' automatic Graphiti runs.
Corrupt JSON is treated as open (fail-open) to avoid permanent lockout.
"""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

GATE_FILENAME = "graphiti_ingest_queue_gate.json"
GATE_SCHEMA_VERSION = 2


def _gate_path(dagster_home: str | None = None) -> Path:
    home = dagster_home or os.environ.get("DAGSTER_HOME") or ""
    if not home:
        home = str(Path.cwd() / ".dagster_home")
    path = Path(home).expanduser().resolve()
    path.mkdir(parents=True, exist_ok=True)
    return path / GATE_FILENAME


def _empty_state() -> dict[str, Any]:
    return {"schema_version": GATE_SCHEMA_VERSION, "blocked_novels": {}}


def _read_state(dagster_home: str | None = None) -> dict[str, Any]:
    path = _gate_path(dagster_home)
    if not path.is_file():
        return _empty_state()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Graphiti gate file unreadable (fail-open): %s", exc)
        return _empty_state()
    if not isinstance(data, dict):
        logger.warning("Graphiti gate file not a dict (fail-open)")
        return _empty_state()

    # v1 global block → treat as open multi-novel (legacy no longer blocks all)
    if data.get("schema_version") != GATE_SCHEMA_VERSION:
        blocked = data.get("blocked_novels")
        if not isinstance(blocked, dict):
            return _empty_state()
        return {"schema_version": GATE_SCHEMA_VERSION, "blocked_novels": dict(blocked)}

    blocked = data.get("blocked_novels")
    if not isinstance(blocked, dict):
        return _empty_state()
    return {"schema_version": GATE_SCHEMA_VERSION, "blocked_novels": dict(blocked)}


def _write_state(state: dict[str, Any], dagster_home: str | None = None) -> None:
    path = _gate_path(dagster_home)
    payload = {
        "schema_version": GATE_SCHEMA_VERSION,
        "blocked_novels": state.get("blocked_novels") or {},
    }
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def get_novel_gate(
    novel_id: int,
    *,
    dagster_home: str | None = None,
) -> dict[str, Any] | None:
    state = _read_state(dagster_home)
    entry = state["blocked_novels"].get(str(int(novel_id)))
    if not isinstance(entry, dict):
        return None
    if not entry.get("blocked", True):
        return None
    return dict(entry)


def is_novel_blocked(
    novel_id: int,
    *,
    dagster_home: str | None = None,
) -> bool:
    return get_novel_gate(novel_id, dagster_home=dagster_home) is not None


def block_novel(
    novel_id: int,
    *,
    run_id: str,
    job_kind: str | None = None,
    chapter_number: int | None = None,
    partition_key: str | None = None,
    message: str | None = None,
    dagster_home: str | None = None,
) -> dict[str, Any]:
    nid = int(novel_id)
    meta = {
        "blocked": True,
        "run_id": str(run_id),
        "job_kind": job_kind,
        "chapter_number": int(chapter_number) if chapter_number is not None else None,
        "partition_key": partition_key,
        "message": message
        or (
            "Graphiti job failed after automatic retries; "
            f"novel {nid} automatic queue halted for manual retry"
        ),
        "blocked_at": time.time(),
    }
    state = _read_state(dagster_home)
    state["blocked_novels"][str(nid)] = meta
    _write_state(state, dagster_home)
    return meta


def clear_novel_gate(
    novel_id: int,
    *,
    dagster_home: str | None = None,
) -> bool:
    state = _read_state(dagster_home)
    key = str(int(novel_id))
    if key not in state["blocked_novels"]:
        return False
    del state["blocked_novels"][key]
    if state["blocked_novels"]:
        _write_state(state, dagster_home)
    else:
        path = _gate_path(dagster_home)
        try:
            path.unlink(missing_ok=True)
        except OSError:
            _write_state(state, dagster_home)
    return True


def skip_reason_for_novel(
    novel_id: int,
    *,
    dagster_home: str | None = None,
) -> str:
    gate = get_novel_gate(novel_id, dagster_home=dagster_home)
    if not gate:
        return f"Graphiti queue open for novel_id={int(novel_id)}"
    parts = [
        f"Graphiti queue halted for novel_id={int(novel_id)} after hard failure",
        f"run_id={gate.get('run_id')}",
    ]
    if gate.get("job_kind"):
        parts.append(f"job_kind={gate['job_kind']}")
    if gate.get("chapter_number") is not None:
        parts.append(f"chapter={gate['chapter_number']}")
    parts.append("clear via manual retry / clear_novel_gate")
    return "; ".join(parts)


__all__ = [
    "GATE_FILENAME",
    "GATE_SCHEMA_VERSION",
    "block_novel",
    "clear_novel_gate",
    "get_novel_gate",
    "is_novel_blocked",
    "skip_reason_for_novel",
]
