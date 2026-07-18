# history — graphiti-search-mcp-precision

## 2026-07-16 implement (Claude direct)

### Post metrics (mock / unit)

| Metric | Baseline | After | Notes |
|--------|----------|-------|-------|
| M4 recipe | combined only | node/edge/combined + center distance | tests green |
| M4 limit | floor 10 always | node/edge clamp 1–50 no floor; combined floor 10 | |
| M5 dual | 1 search_ | 2 (node+edge) | `test_gateway_search_dual_calls_node_and_edge_modes` |
| M1 forced keepalive | always keep | recall_guard + fallback≤2 | `test_find_recall_guard_*` |
| hydrate | missing | get_entity bulk ≤20 | `test_find_hydrates_edge_endpoint_for_lexical` |

### Tests

- `tests/graphiti/test_graphiti_service.py -k search` + graph_read search cases: **11 passed**
- `tests/copilot/test_graph_read.py`: **29 passed**

### Live M3

- Optional; script supports `--mode` / `--center`. Not run in this session (no network gate).

### Files touched

- `app/core/graphiti/service.py`
- `app/core/copilot/graph_read.py`
- `app/core/copilot/research_tools.py`
- `app/core/copilot/prompting.py`
- `scripts/graphiti_search_live.py`
- tests above + task baseline/history
