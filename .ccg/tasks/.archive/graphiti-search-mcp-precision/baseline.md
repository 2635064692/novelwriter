# Graphiti search precision — baseline (pre-change)

> Change: `graphiti-search-mcp-precision`  
> Captured: 2026-07-16 (code-path / mock protocol; live optional)

## Protocol

| Metric | How |
|--------|-----|
| M1 pack count | find world_rows packs length for fixed mock SearchResults |
| M2′ labeled noise | deferred to gold table after impl (≥3 queries) |
| M3 recall | live optional: novel_1 + 虎啸 |
| M4 contract | unit: recipe structure + group_ids + filters |
| M5 cost | dual path expected `search_` calls = 2 |

## Pre-change code behavior (static baseline)

| Item | Value |
|------|--------|
| Service recipe | always `COMBINED_HYBRID_SEARCH_RRF` |
| Service limit | `max(num_results, 10)` always |
| Gateway search | single `svc.search` combined |
| find packing | forces keep entities/rels even without term match |
| edge endpoint names | `#uuid` when not in node hits (no hydrate in find) |
| M5 search_ calls per find | **1** (combined) |

## Target after change

| Item | Target |
|------|--------|
| M1 | ≤ baseline pack noise; cap entity 5 + rel 5 (+ systems in total 12) |
| M4 | node/edge recipes by mode; center → NODE_DISTANCE / EDGE NODE_DISTANCE; deep copy |
| M5 | dual → **2** `search_` calls (gather) |
| M3 | gold uuid still present under recall_guard + fallback≤2 |

## Notes

- Live M3 not run in this baseline file (no network gate in default CI).
- Post-impl: re-run same mock tests; fill M2′ gold table in test fixtures.
