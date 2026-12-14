# Final review: plan 3 — decisions and autonomy

## Strengths

- The branch implements one server-side authorization boundary for human routes, agent routes, MCP calls, and decision approval. `src/bulat/api/deps.py:61-85` derives the actor from a bearer token and applies the registry role, while `src/bulat/services/decisions.py:39-60` applies the agent-only, stage, and proposal checks before execution.
- The never boundary is defensive rather than prompt-dependent. `src/bulat/services/autonomy.py:16-26` clamps a stored stage on every read, and `src/bulat/services/decisions.py:51-60` only executes at stage 2; never actions therefore remain proposal-only even when a database stage is forged or input text contains an action.
- Human approval uses the same executor as the agent and human action routes (`src/bulat/autonomy/executors.py:167-188`). The savepoint and decision frame in `src/bulat/services/decisions.py:125-142` preserve the intended rollback and journal provenance on failed approval.
- Journal context is mandatory and redacts password/token hashes (`src/bulat/journal.py:80-130`). The reviewed tests cover all registered actions, both human and agent actors, forged stages, injected commands, and secret absence.
- The task-10 r1 fix is present: `src/bulat/demo/seed.py:271-272` uses the D13 master display name, and `tests/test_demo_seed.py:81-86` checks the exact name and section binding.

## Issues

### Critical

None found. No real personal data or non-demo tax identifiers were found in the reviewed HEAD material; no agent path was found that can execute a never action or a stage-1 action without approval.

### Important

None found.

### Minor

- `src/bulat/services/users.py:101-115` relies on the database unique constraint for a duplicate `worker_id`. Under a concurrent or repeated CLI assignment, the API/CLI can expose a raw integrity failure instead of a stable `worker_taken`/409 or exit-2 error. Catch and translate the unique violation when worker assignment becomes part of the public error contract; it does not block this merge because the current brief does not specify that contract.
- `src/bulat/imports/estimate_table.py:70-79` does not translate `csv.Error` for a CSV field above the parser limit, so malformed input can become HTTP 500 rather than the import’s normal 422 error. Catch the parser error and return the existing row-level import error in a later hardening change; this is bounded input rejection with no observed data mutation.
- `src/bulat/mcp/client.py:28-37` validates only the URL scheme. An empty host or a URL containing userinfo, query, or fragment is accepted until request construction. Require a non-empty hostname and reject those components before storing the base URL; redirects and proxies are already disabled, so this is hardening rather than a demonstrated token leak.
- `tests/test_registry.py:90-100` depends on FastAPI 0.162 internals (`iter_route_contexts` and `original_route`). Keep the loud `len(routes) > 40` guard and revisit the adapter when FastAPI is upgraded.
- `tests/test_journal_completeness.py:39` imports factories and private helpers from `tests/test_never.py`. Move shared fixtures to a neutral helper if either test module needs independent evolution; current coverage is not weakened.

## Parked Triage

- Task 2 duplicate `worker_id` (`src/bulat/services/users.py:101-115`): leave as Minor; the current brief does not define a worker-conflict code and the normal owner CLI path is otherwise covered.
- Task 4 FastAPI route traversal (`tests/test_registry.py:90-100`): leave as Minor; the compatibility guard fails loudly instead of silently losing route coverage.
- Task 5 oversized CSV (`src/bulat/imports/estimate_table.py:70-79`): leave as Minor for this merge; it is an input-error response issue, not a persistence or autonomy-boundary failure.
- Task 7 approval `IntegrityError` (`src/bulat/services/decisions.py:125-142`): leave as Minor; the race can return conflict while the pending decision remains retryable, and the parked behavior is outside the specified `BulatError` failure contract.
- Task 7 missing shop during proposal (`src/bulat/services/decisions.py:63-75`): leave as Minor; installation creates the shop row, so changing the TTL fallback would be a separate product decision.
- Task 8 incomplete `--api-url` validation (`src/bulat/mcp/client.py:28-37`): leave as Minor; the client pins the configured URL, disables proxies, and refuses redirects, while the requested validation is straightforward hardening.
- Task 9 test-helper coupling (`tests/test_journal_completeness.py:39`): leave as Minor; the imported helpers are test-only and the completeness scenarios still execute.
- Controller R19 allocation attribution (`src/bulat/autonomy/executors.py:89-94`): leave; the branch deliberately distinguishes autonomous stage-2 execution from human approval, and the journal reason retains the decision id.
- Controller R20 loopback manual check: leave out of product findings; it is a process artifact and does not alter the branch or establish an external network egress.
- Controller R21 task-10 display-name correction: resolved in HEAD and therefore not parked.
- Controller R22 `X-Bulat-Actor` references: leave; the remaining occurrences are negative tests proving the legacy header is ignored or absent from product/README, not an authentication path.

## Declined to judge

- None. The supplied whole-branch diff, mandatory specification sections, plan, task reviews, parking extract, and relevant HEAD implementation were reviewed. The reported external wrapper runs were treated as evidence supplied in the packet, not as runs performed in this session.

## Recommendations

- Merge the branch as reviewed.
- In the next hardening pass, prioritize stable CLI/API translation for duplicate worker assignment, CSV parser errors, and strict MCP base-URL validation.
- Keep the autonomy and journal completeness tests as release gates; rerun the FastAPI route adapter check when the framework version changes.

## Assessment

The branch satisfies the plan-3 autonomy contract at the reviewed boundaries: human routes and stage management are human-only, agent actions are registry- and stage-gated, never actions cannot rise above stage 1, approval executes through the shared executor with a savepoint, and journal entries carry the effective actor while secret fields are redacted. The remaining findings are Minor robustness and test-maintenance items, all already identified in the parking record; none justifies blocking the merge.

VERDICT KEEP | merge: Yes
