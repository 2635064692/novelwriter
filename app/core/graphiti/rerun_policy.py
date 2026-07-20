"""Graphiti chapter re-run gate (server authority).

Does not write to the database. Callers must evaluate before
``record_manual_retry``.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.core.graphiti.asset_state import graphiti_native_state_summary

_RERUN_ALLOW_STATUSES = frozenset({"failed", "missing", "stale"})
_IN_FLIGHT_STATUSES = frozenset({"queued", "running"})

REASON_MESSAGES: dict[str, str] = {
    "UNSUPPORTED": "仅支持 Graphiti 章节入图重跑",
    "RERUN_IN_FLIGHT": "该章节已有排队中或运行中的入图任务，请稍后再试",
    "RERUN_NOT_ALLOWED": "全部资产已完成且无失败，不允许重跑",
    "CHAPTER_DELETED": "章节已删除，不可重跑",
}


def evaluate_graphiti_rerun(
    db: Session,
    *,
    novel_id: int,
    chapter_number: int | None,
    instance: Any = None,
    asset_kind: str | None = "graphiti",
) -> dict[str, Any]:
    """Return whether a Graphiti chapter re-run is allowed.

    Shape: ``{allowed, reason_code?, reason_message?, checkpoint_summary?}``.
    """
    if asset_kind not in (None, "", "graphiti"):
        return _deny("UNSUPPORTED")
    if chapter_number is None:
        return _deny("UNSUPPORTED")

    try:
        chapter_number = int(chapter_number)
        novel_id = int(novel_id)
    except (TypeError, ValueError):
        return _deny("UNSUPPORTED")

    if chapter_number < 1 or novel_id < 1:
        return _deny("UNSUPPORTED")

    summary = graphiti_native_state_summary(
        db,
        novel_id=novel_id,
        chapter_number=chapter_number,
        instance=instance,
    )

    if summary.get("deleted"):
        return _deny("CHAPTER_DELETED", checkpoint_summary=summary)

    statuses = [
        str(item.get("status") or "")
        for item in summary.get("checkpoints") or []
    ]
    if any(s in _IN_FLIGHT_STATUSES for s in statuses):
        return _deny("RERUN_IN_FLIGHT", checkpoint_summary=summary)

    if any(s in _RERUN_ALLOW_STATUSES for s in statuses):
        return {
            "allowed": True,
            "reason_code": None,
            "reason_message": None,
            "checkpoint_summary": summary,
        }

    if statuses and all(s == "completed" for s in statuses):
        return _deny("RERUN_NOT_ALLOWED", checkpoint_summary=summary)

    # Empty / unknown statuses: treat as missing work → allow.
    if not statuses or any(s not in {"completed", "deleted"} for s in statuses):
        return {
            "allowed": True,
            "reason_code": None,
            "reason_message": None,
            "checkpoint_summary": summary,
        }

    return _deny("RERUN_NOT_ALLOWED", checkpoint_summary=summary)


def build_run_graph_nodes(
    checkpoint_summary: dict[str, Any] | None,
    *,
    parent_edges: list[tuple[str, str]] | None = None,
) -> dict[str, Any]:
    """Project checkpoint summary into a read-only node/edge DTO for the run UI."""
    if not checkpoint_summary:
        return {"nodes": [], "edges": []}

    order = list(checkpoint_summary.get("asset_order") or [])
    by_key = {
        str(c.get("dagster_asset_key")): c
        for c in (checkpoint_summary.get("checkpoints") or [])
        if c.get("dagster_asset_key")
    }
    if not order:
        order = list(by_key.keys())

    nodes: list[dict[str, Any]] = []
    for key in order:
        cp = by_key.get(key) or {}
        output = cp.get("output") or {}
        nodes.append(
            {
                "key": key,
                "status": cp.get("status") or "missing",
                "output_id": output.get("id"),
                "error": cp.get("error"),
                "partition_key": cp.get("partition_key"),
            }
        )

    edges: list[dict[str, str]] = []
    if parent_edges:
        allowed = set(order)
        for parent, child in parent_edges:
            if parent in allowed and child in allowed:
                edges.append({"source": parent, "target": child})
    else:
        # Default linear chain along GRAPHITI order when parents not supplied.
        for i in range(len(order) - 1):
            edges.append({"source": order[i], "target": order[i + 1]})

    return {"nodes": nodes, "edges": edges}


def _deny(
    reason_code: str,
    *,
    checkpoint_summary: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "allowed": False,
        "reason_code": reason_code,
        "reason_message": REASON_MESSAGES.get(reason_code, reason_code),
        "checkpoint_summary": checkpoint_summary,
    }


__all__ = [
    "REASON_MESSAGES",
    "build_run_graph_nodes",
    "evaluate_graphiti_rerun",
]
