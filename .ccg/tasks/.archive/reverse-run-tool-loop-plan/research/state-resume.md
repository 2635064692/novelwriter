# State/resume reverse notes (data/product lens)

## Workspace checkpoint fields
- `messages`: full OpenAI-style chat including assistant.tool_calls + tool results
- `pending_tool_calls`: serialized ToolCall queue (FIFO)
- `tool_journal` → `trace_json` via persist_running_workspace
- `evidence_packs` / `opened_pack_ids` / `snapshot_fingerprint`: research memory
- `tool_call_count` / `round_count`: budgets
- `final_answer_draft`: last raw model text

## Start modes
| Mode | Source | Keeps | Clears |
|------|--------|-------|--------|
| Fresh | empty/seed | seed packs | journal, messages, pending, counters, draft |
| Resume | run.workspace_json with messages | all | none |
| Follow-up | prior completed + seed builder | packs/opened/fingerprint + prior user/assistant msgs | pending, counters, draft, full tool msgs |

`build_follow_up_workspace_seed` docstring: run-scoped vs session-scoped split is intentional product design.

## Lease
`renew_run_lease`: status=running AND lease_owner==worker_id.
`persist_running_workspace`: ownership fail → False; other DB errors → True (continue).
Lease loss tests: preserve interrupted workspace for later resume.

## UX
Resume = crash recovery same research turn.
Follow-up = new user question with memory, new budget.
