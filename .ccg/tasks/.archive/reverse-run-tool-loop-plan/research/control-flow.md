# Control-flow reverse notes (backend/runtime lens)

## Problem
Copilot tool mode needs a durable multi-round agent loop: LLM decides tools → tools run serially → messages updated → checkpoint → repeat, under worker lease and round budget.

## Kernel boundary
`run_tool_loop` is pure mid-run kernel. Outer `execute_copilot_run` owns: session/run lifecycle, preload evidence, resume vs follow-up choice, one-shot degrade, suggestion compile, completed/interrupted persist.

## DI
`ToolLoopDeps` freezes callables for prompt, tools, slot, persist, lease, parse — enables unit tests to replace entire periphery.

## Success path
fresh/resume init → drain pending batch → for remaining_rounds: lease → slot → generate_with_tools → if tools: append assistant msg, set pending, persist, execute batch; else parse+return → if exhausted: generate tool_choice=none → parse+return.

## Edges
- lease renew/persist false → `RunLeaseLostError`
- bad tool JSON args → `{}`
- budget 0 remaining → wrap-up only
- outer: ToolCallUnsupported / LLM error → one_shot (outside kernel)

## Invariants
1. Assistant tool-call batch completed before next LLM
2. remaining_rounds = max(0, max_rounds - rounds_used)
3. Resume reuses messages; does not rebuild system prompt
4. Seed clears run-scoped counters; keeps packs
