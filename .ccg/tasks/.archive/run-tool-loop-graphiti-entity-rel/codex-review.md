### Verdict
REJECT

The direction and existing write gate are sound, but the plan is not implementation-ready. Its ID, async, scope, and resume designs remain unresolved.

### Critical gaps (must fix before implement)
- The integer-ID design is incorrectly marked non-blocking. Current graph APIs expose UUID strings via `GraphEntityOut`/`GraphRelationshipOut`; no reusable API-side integer projection exists in `app/schemas.py:499` or `app/api/world.py:182`.
- The cited history describes an obsolete CRC32/Wire1 design and conflicts with current HEAD. It cannot serve as implementation authority without explicitly documenting that divergence.
- Existing Graphiti methods cannot populate the proposed whole-book snapshot: `list_graph_catalog` returns only entities, while `list_graph_edges` requires a center UUID. A bounded global relationship query or clearly different scope semantics is required.
- Graphiti has no defined direct relationship read-by-UUID operation. `_tool_read` cannot reliably resolve a projected relationship integer using the current service surface.
- “Sync boundary bridge” is not safe as proposed. Copilot already runs on an active event loop, and the Graphiti singleton is async. The plan must permit minimal async dependency changes in `tool_loop.py` without changing state-machine semantics.
- Graphiti failure behavior remains “error or empty.” This must be one deterministic contract. An escaped exception currently reaches the generic one-shot fallback in `app/core/copilot/__init__.py:1066`, potentially hiding the failed tool batch.
- Cross-version resume is unresolved. A pending `read` containing an old RDB integer cannot be resolved through Graphiti, contradicting R10 and the pending-batch invariant.
- The plan does not cover all `ScopeSnapshot` consumers. `prompting.py`, `suggestions.py`, `workspace.py`, `tracing.py`, and the initial/final snapshot calls in `app/core/copilot/__init__.py` are affected even if they require only validation rather than modification.

### Protocol / id consistency risks
- A hash-derived integer is not reversible. `_tool_read` needs a durable `type + projected_id → UUID` mapping, especially for relationships.
- The mapping lifetime is undefined across current execution, persisted workspace, interrupted resume, and follow-up workspace seeds.
- The projection must use JSON-safe positive integers—at most 53 bits if evidence reaches JavaScript—and must define collision detection rather than merely testing fixed vectors.
- Relationship `source.id`/`target.id` and `related_targets` must use exactly the same entity projection as entity `source_refs`.
- Old RDB IDs must never accidentally resolve to a Graphiti object with the same projected integer. A version/discriminator or explicit legacy-ref failure policy is required.
- UUIDs must not leak into tool results, evidence JSON, trace output, or public source refs. If UUID maps are added to workspace JSON, the plan must classify that as an internal, backward-compatible workspace extension.
- `open` must continue returning the original integer `source_refs`; current workspace serialization preserves arbitrary refs but provides no UUID mapping in `app/core/copilot/workspace.py:17`.

### Async/sync boundary risks
- `execute_copilot_run` is async and invoked through `asyncio.create_task`; even code before its first `await` executes with a running loop.
- `ToolLoopDeps.load_scope_snapshot` and `dispatch_tool` are synchronous at `app/core/copilot/tool_loop.py:35`. `asyncio.run()` or `run_until_complete()` would fail; blocking `run_coroutine_threadsafe()` against the same loop would deadlock.
- Running the shared async Neo4j driver on a separate thread/loop is an unsafe, untested cross-loop assumption.
- Graph loading is needed in three places: initial preload at `app/core/copilot/__init__.py:977`, tool-driven reload at `app/core/copilot/tool_loop.py:107`, and fresh compile snapshot at `app/core/copilot/__init__.py:1090`.
- The safe minimal design is to make the graph-aware snapshot loader and dispatch dependency awaitable, make `_execute_pending_tool_calls` async, and await it. This changes the IO seam, not the batch ordering, budgets, resume behavior, or state machine.
- Graphiti infrastructure errors should be converted at the adapter boundary into the selected stable tool result. They must not escape into generic one-shot degradation unless product explicitly chooses that behavior.

### ScopeSnapshot design risks
- `ScopeSnapshot` is currently explicitly modeled with ORM `WorldEntity`, `WorldRelationship`, and attributes at `app/core/copilot/scope.py:63`. “Projection or dual fields” is too ambiguous.
- Define dedicated Copilot graph projections with protocol integer ID plus internal UUID. Do not masquerade them as ORM rows or retain RDB entity/relationship lists as an implicit fallback.
- `prompting.py` expects `status`, aliases, attributes, endpoint IDs, and relationship visibility. Graph catalog currently supplies no aliases or attributes; defaults and semantics must be specified.
- `suggestions.py` resolves apply targets through snapshot integer IDs. Graph projected IDs could produce apparently actionable RDB update actions even though they cannot identify RDB rows. The intended advisory/actionable behavior must be defined.
- Draft governance must remove all RDB entity/relationship reads—not only `_find_from_draft_auditors`. `draft_entities`, `draft_relationships`, preloaded draft evidence, and prompt summaries must all be empty while RDB draft systems remain.
- Focused scope is unresolved: Copilot context currently requires `entity_id: int` at `app/schemas.py:956`, while Atlas graph entities use UUID string IDs. The plan lacks a way to obtain a center UUID without RDB lookup.
- Whole-book entity/relationship scope, focused one-hop scope, and search-result enrichment need separate, explicit loading rules and limits.
- Window-index matching can use graph canonical names, but the current graph catalog does not provide aliases. The plan should not promise alias matching unless the Graphiti query is extended.

### Test plan gaps
- `tests/copilot/test_research_tools.py` currently covers outline parsing only. Most affected RDB behavior lives in `tests/copilot/test_runtime.py:2181`; the plan understates the migration work.
- Add exact shape tests for tool schemas, `find`, `open`, `read`, `load_scope_snapshot`, serialized evidence, and workspace round trips. Assert every exposed entity/relationship ID remains an integer.
- Add projection tests for determinism, JSON-safe bounds, entity/relationship namespaces, collision handling, endpoint consistency, and absence of UUID leakage.
- Add resume tests for projected-ID mappings, pending relationship reads, follow-up seeds, and pre-migration RDB refs.
- Add async tests proving execution on an already-running loop without nested-loop calls or cross-loop driver usage.
- Add Graphiti-empty and Graphiti-unavailable tests for initial preload, refresh, find, read, and multi-tool batches; assert no `WorldEntity`/`WorldRelationship` query occurs.
- Add scope-profile tests for broad, focused, and draft governance paths, including empty entity/relationship drafts and preserved RDB systems.
- Add regression tests that world-row system search, outline, chapter fallback, window index, open, and apply 403 behavior remain unchanged.
- Run the named Appendix B invariant tests, not merely a generic runtime smoke.
- `tasks.md` dependencies are incomplete: implementation testing must depend on every implementation step, and final verification must depend on the full test task.

### Suggested plan.md patches
- Add a “Current code facts” section stating that current Graph HTTP IDs are UUID strings and the July 14 history’s Wire1 integer mapping is obsolete.
- Replace “sync bridge” with an explicit async `CopilotGraphReadGateway`; allow only await-seam changes in `ToolLoopDeps`/`_execute_pending_tool_calls`, with all Appendix B semantics frozen.
- Require a separate projection module rather than adding more responsibilities to the already-large `research_tools.py` or `scope.py`.
- Define `GraphEntityProjection`, `GraphRelationshipProjection`, ID maps, relationship lookup, collision policy, mapping persistence, and legacy-workspace behavior.
- Add a profile matrix: broad bounded catalog, focused one-hop, draft entity/relationship empty, systems RDB, window names Graphiti.
- Specify required Graphiti service additions: bounded relationship catalog or snapshot query, direct node/edge reads, and normalized search-result projection.
- Replace “error or empty” with an error matrix covering empty graph, disabled Graphiti, unavailable Neo4j, malformed result, and partial `scope=all` behavior.
- Expand the internal protocol section into exact request/response tables and explicitly forbid UUID exposure.
- Add affected-file validation for `app/core/copilot/__init__.py`, `prompting.py`, `suggestions.py`, `workspace.py`, and `tracing.py`.
- Replace the test summary with the concrete cases listed above and named Appendix B regression tests.

### Residual questions for product owner (max 5)
1. Does integer-only compatibility apply solely to tool/evidence refs, or must Copilot session `context.entity_id` also remain integer?
2. Must pre-migration interrupted workspaces with RDB refs resume fully, or may they return an explicit `legacy_ref_unsupported` result?
3. When Graphiti is unavailable, should the run continue with empty entity/relationship data, or fail explicitly without one-shot degradation?
4. For whole-book scope, should relationships represent a bounded global catalog or only query/focused one-hop results?
5. While writes are disabled, should entity/relationship suggestions be emitted as non-actionable advice, or continue appearing actionable and fail during apply?
