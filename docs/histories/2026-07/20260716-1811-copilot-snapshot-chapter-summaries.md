# copilot snapshot chapter summaries preload

- Date: 2026-07-16
- Branch: feat/copilot-graphiti-read-source
- Change: Copilot first-turn preload uses recent `chapters.summary` instead of entity name samples.

## Summary

- Added shared SQL loader `app/core/chapter_summary_history.py` (DESC recent non-empty summaries).
- `ScopeSnapshot.chapter_summaries` filled ASC for broad/focused scopes.
- `build_auto_preload` / broad world overview prefer chapter summaries; entities remain available to tools.
- Graphiti `query_history_records` reuses the shared loader.
- Unit + live read tests against app DB (`data/novels.db` default).

## Verification

- `uv run pytest tests/copilot/test_chapter_summary_preload.py tests/copilot/test_chapter_summary_history_live.py tests/graphiti/test_graphiti_writer_context.py tests/copilot/test_research_tools.py -q` → 70 passed
