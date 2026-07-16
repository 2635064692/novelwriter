#!/usr/bin/env python3
"""Live Graphiti hybrid search (Neo4j + vector) for a novel group.

Uses project .env (GRAPHITI_NEO4J_* / embedder settings). Read-only against
production group ``novel_{id}`` — does not write the graph.

Usage:
  # from repo root, with .env present
  uv run --no-sync python scripts/graphiti_search_live.py --novel-id 1 --query "虎啸"
  uv run --no-sync python scripts/graphiti_search_live.py -n 1 -q "虎啸 禅杖" --limit 10
  uv run --no-sync python scripts/graphiti_search_live.py -n 1 -q "虎啸" --via gateway
  uv run --no-sync python scripts/graphiti_search_live.py -n 1 -q "虎啸" --json

Optional env:
  COPILOT_GRAPH_LIVE_NOVEL_ID  default novel id if --novel-id omitted
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any


def _load_dotenv(repo_root: Path) -> None:
    env_path = repo_root / ".env"
    if not env_path.is_file():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip("'").strip('"')
        # Do not override already-exported shell env
        os.environ.setdefault(key, value)


def _node_row(n: Any) -> dict[str, Any]:
    if isinstance(n, dict):
        return {
            "uuid": n.get("uuid") or "",
            "name": n.get("name") or "",
            "labels": list(n.get("labels") or []),
            "summary": (n.get("summary") or "")[:200],
        }
    return {
        "uuid": getattr(n, "uuid", "") or "",
        "name": getattr(n, "name", "") or "",
        "labels": list(getattr(n, "labels", None) or []),
        "summary": (getattr(n, "summary", None) or "")[:200],
    }


def _edge_row(e: Any) -> dict[str, Any]:
    if isinstance(e, dict):
        return {
            "uuid": e.get("uuid") or "",
            "name": e.get("name") or "",
            "fact": (e.get("fact") or "")[:240],
            "source_uuid": e.get("source_uuid") or e.get("source_node_uuid") or "",
            "target_uuid": e.get("target_uuid") or e.get("target_node_uuid") or "",
        }
    return {
        "uuid": getattr(e, "uuid", "") or "",
        "name": getattr(e, "name", "") or "",
        "fact": (getattr(e, "fact", None) or "")[:240],
        "source_uuid": getattr(e, "source_node_uuid", "") or "",
        "target_uuid": getattr(e, "target_node_uuid", "") or "",
    }


def _print_human(payload: dict[str, Any]) -> None:
    print(f"group={payload['group_id']}  query={payload['query']!r}  limit={payload['limit']}  via={payload['via']}")
    print(f"nodes={len(payload['nodes'])}  edges={len(payload['edges'])}")
    print("--- nodes ---")
    for i, n in enumerate(payload["nodes"], 1):
        labels = ",".join(n.get("labels") or [])
        print(f"{i:2d}. {n.get('uuid')}  name={n.get('name')!r}  labels=[{labels}]")
        if n.get("summary"):
            print(f"    summary: {n['summary']}")
    print("--- edges ---")
    for i, e in enumerate(payload["edges"], 1):
        print(
            f"{i:2d}. {e.get('uuid')}  "
            f"{e.get('source_uuid')} --[{e.get('name')}]--> {e.get('target_uuid')}"
        )
        if e.get("fact"):
            print(f"    fact: {e['fact']}")


async def _run_service(
    query: str,
    group_id: str,
    limit: int,
    *,
    mode: str = "combined",
    center: str | None = None,
) -> dict[str, Any]:
    from app.config import reload_settings
    from app.core.graphiti.service import GraphitiService

    reload_settings()
    svc = GraphitiService()
    await svc.initialize()
    try:
        sr = await svc.search(
            query=query,
            novel_code=group_id,
            num_results=limit,
            center_node_uuid=center,
            mode=mode,  # type: ignore[arg-type]
        )
        nodes = [_node_row(n) for n in (getattr(sr, "nodes", None) or [])]
        edges = [_edge_row(e) for e in (getattr(sr, "edges", None) or [])]
        return {
            "via": f"GraphitiService.search(mode={mode})",
            "group_id": group_id,
            "query": query,
            "limit": limit,
            "mode": mode,
            "nodes": nodes[:limit],
            "edges": edges[:limit],
        }
    finally:
        await svc.close()


async def _run_gateway(query: str, novel_id: int, limit: int) -> dict[str, Any]:
    from app.config import reload_settings
    from app.core.copilot.graph_read import CopilotGraphReadGateway
    from app.core.graphiti.service import GraphitiService

    reload_settings()
    svc = GraphitiService()
    await svc.initialize()
    try:
        gw = CopilotGraphReadGateway(novel_id, service=svc)
        entity_views, rel_views = await gw.search(query, limit)
        nodes = [
            {
                "uuid": v.id,
                "name": v.name,
                "labels": [v.entity_type] if v.entity_type else [],
                "summary": (v.summary or v.description or "")[:200],
            }
            for v in entity_views
        ]
        edges = [
            {
                "uuid": v.id,
                "name": v.label,
                "fact": (v.description or "")[:240],
                "source_uuid": v.source_id,
                "target_uuid": v.target_id,
            }
            for v in rel_views
        ]
        return {
            "via": "CopilotGraphReadGateway.search",
            "group_id": f"novel_{novel_id}",
            "query": query,
            "limit": limit,
            "nodes": nodes,
            "edges": edges,
        }
    finally:
        await svc.close()


def main(argv: list[str] | None = None) -> int:
    repo_root = Path(__file__).resolve().parents[1]
    _load_dotenv(repo_root)
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))

    parser = argparse.ArgumentParser(
        description="Live Graphiti search: query + novel_id → hybrid BM25+vector results",
    )
    parser.add_argument(
        "-n",
        "--novel-id",
        type=int,
        default=int(os.getenv("COPILOT_GRAPH_LIVE_NOVEL_ID") or "0") or None,
        help="Novel id (group novel_{id}). Default: COPILOT_GRAPH_LIVE_NOVEL_ID or required.",
    )
    parser.add_argument("-q", "--query", required=True, help="Search query (prefer short proper names)")
    parser.add_argument("-l", "--limit", type=int, default=10, help="Max results (default 10)")
    parser.add_argument(
        "--mode",
        choices=("combined", "node", "edge"),
        default="combined",
        help="Service search mode (gateway always dual node+edge)",
    )
    parser.add_argument(
        "--center",
        default=None,
        help="Optional center_node_uuid for distance recipes (service mode)",
    )
    parser.add_argument(
        "--via",
        choices=("service", "gateway"),
        default="service",
        help="service=GraphitiService.search; gateway=CopilotGraphReadGateway.search",
    )
    parser.add_argument("--json", action="store_true", help="Print JSON only")
    args = parser.parse_args(argv)

    if args.novel_id is None:
        parser.error("need --novel-id or env COPILOT_GRAPH_LIVE_NOVEL_ID")

    missing = [
        k
        for k in ("GRAPHITI_NEO4J_URL", "GRAPHITI_NEO4J_USER", "GRAPHITI_NEO4J_PASSWORD")
        if not os.getenv(k)
    ]
    if missing:
        print(f"missing env: {', '.join(missing)} (load .env or export)", file=sys.stderr)
        return 2

    group_id = f"novel_{int(args.novel_id)}"
    query = (args.query or "").strip()
    if not query:
        print("query is empty", file=sys.stderr)
        return 2

    try:
        if args.via == "gateway":
            payload = asyncio.run(_run_gateway(query, int(args.novel_id), int(args.limit)))
        else:
            payload = asyncio.run(
                _run_service(
                    query,
                    group_id,
                    int(args.limit),
                    mode=str(args.mode),
                    center=args.center,
                )
            )
    except Exception as exc:
        print(f"search failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        _print_human(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
