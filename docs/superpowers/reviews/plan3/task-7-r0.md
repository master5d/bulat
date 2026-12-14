# Review: task 7, plan 3, round 0

## Spec Compliance

✅ The implementation provides the 14 executors required by the action registry and routes the human and agent paths through the shared executor table (`src/bulat/autonomy/executors.py:167-188`).

✅ The agent path follows D3: authentication/action checks, payload validation, effective stage, disabled-stage refusal, proposal at stage 1 or with `propose=true`, and execution only at stage 2 (`src/bulat/services/decisions.py:39-60`). The stage clamp for “never” actions remains server-side in the existing autonomy service.

✅ Decision approval enforces expiration, row locking, action roles, payload validation, a savepoint for partial-effect rollback, and the approval/failure journal entry (`src/bulat/services/decisions.py:93-142`). The explicit commit after expiry preserves the required `decision_expired` result.

✅ Agent visibility is restricted to the agent’s own proposals, while humans can list all decisions; foreign agent decisions return `NotFound` (`src/bulat/services/decisions.py:151-168`).

✅ The required decision routes, app registration, CLI expiry command, response serialization, and registry route-completeness update are present (`src/bulat/api/routers/decisions.py:15-50`, `src/bulat/api/app.py:60-76`, `src/bulat/cli.py:44-107`).

## Strengths

- The savepoint is scoped around the executor and journal frame, so a `BulatError` rolls back both the domain mutation and its action journal before `decision.fail` is written (`src/bulat/services/decisions.py:134-142`).
- Concurrent approval is serialized with `SELECT ... FOR UPDATE` and a fresh read, yielding `DecisionNotPending` for the loser (`src/bulat/services/decisions.py:97-106`).
- The stored decision timestamps use the supplied `now` consistently, avoiding a database transaction-time mismatch (`src/bulat/services/decisions.py:63-70`).
- Validation responses deliberately retain only location, type, and message, avoiding echoing submitted values (`src/bulat/api/app.py:25-29`).

## Issues

### Critical

None found.

### Important

None found.

### Minor

None found.

## Assessment

The implementation matches the task brief and the review focus. The relevant executor, proposal, expiry, approval, rejection, visibility, role, rollback, and concurrency behavior is covered by the added tests. The supplied wrapper result reports `356 passed in 331.62s` with `sbom unchanged`; this review did not alter source code, tests, or project documentation.

VERDICT KEEP | spec ✅ | quality Approved
