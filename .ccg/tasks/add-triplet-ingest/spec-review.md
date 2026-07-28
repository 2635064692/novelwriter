# Spec Review: add-triplet-ingest

Sessions resumed:
- codex: `019fa33b-624e-7c73-89d4-c120cb470f3f`
- gemini: `4249df0e-5eea-4c53-8455-64ad3df01ffe`

## Gemini (integration / read-path)

- Critical: 0
- Warning: 0
- Info: 0
- Verdict: Hybrid B alignment PASS; MENTIONS/resolved UUID, sort key, valid_at, shared-edge delete, module split OK.

## Codex (logic / correctness)

- Critical: 1
- Warning: 4
- Info: 1
- Verdict: NEEDS_IMPROVEMENT (merge-blocking phantom episode UUID)

### Critical (verified by Lead against graphiti-core source)

1. **Phantom episode UUID in `edge.episodes`**
   - File: `triplet_write.py` `_attach_triplet_provenance` + upstream `Graphiti.add_triplet`
   - Evidence: `add_triplet` calls `resolve_extracted_edge(..., EpisodicNode(temporary), ...)` which does `resolved.episodes.append(episode.uuid)` for an **unsaved** temp episode; bulk write persists that UUID; attach only **appends** real shell UUID.
   - Effect: safe delete never sees empty `episodes` → shared/final edge ghost; re-ingest accumulates phantoms.
   - Fix: on attach, normalize `edge.episodes` to real Episodic UUIDs only, then append shell; add integration/unit coverage.

### Warning

1. delete multi-statement non-transactional
2. Entity(group_id,name) index may be missing
3. aggregate error may leak provider/infra text
4. tests are mock-heavy; no Neo4j integration for duplicate-edge path

### Info

1. `graphiti_delete_result` docstring still says `remove_exist_episode`

## Synthesis

| Severity | Count | Action |
|----------|-------|--------|
| Critical | 1 | MUST fix before archive/merge |
| Warning | 4 | SHOULD fix (txn + docs + error sanitize + optional index/tests) |
| Info | 1 | MAY fix docstring |

Gemini found 0 issues; Codex Critical is backend-only and **independently confirmed** in graphiti-core 0.29.x `add_triplet` + `resolve_extracted_edge`.

## Post-fix Round (user chose option 1)

- Critical: **FIXED** — `_ATTACH_PROVENANCE_QUERY` filters `re.episodes` to real `Episodic` UUIDs then idempotently appends shell.
- Info docstring: **FIXED** — `graphiti_delete_result` names `remove_exist_triplet_episode`.
- Lead retest: **92 passed** (`triplet_*` + resources_live + pipeline).
- Remaining Warning (4): transactional delete, Entity(group_id,name) index, error sanitization, Neo4j integration tests — still SHOULD, not blocking Critical gate.
