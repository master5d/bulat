# Final review: Plan 4 dispatcher branch

## Strengths

- The branch implements the requested narrow pipeline end to end: allocation, invoice drafts, reminders, and morning summary. The runner fixes execution order and continues after a failed step (`src/bulat/dispatcher/runner.py:14-15`, `src/bulat/dispatcher/runner.py:84-107`).
- The model boundary is consistently guarded. Operation/candidate data is masked before the model call, `assert_masked` fails closed, and the only write is the same-operation agent action (`src/bulat/dispatcher/allocate.py:155-177`, `src/bulat/dispatcher/allocate.py:227-251`). Model output is constrained to issued labels/categories and forbidden extra fields are rejected (`src/bulat/dispatcher/allocate.py:83-104`, `src/bulat/dispatcher/allocate.py:180-194`).
- Payment-stage races, action stages, and idempotency are aligned across the API and dispatcher. `stage_already_invoiced` is converted to a non-error outcome, pending decisions are checked before new proposals, and reminder cooldown uses persisted outbox state (`src/bulat/dispatcher/invoices.py:15-60`, `src/bulat/dispatcher/reminders.py:32-62`).
- The LLM client has bounded requests, disables proxies and redirects, keeps the key out of the URL/body/representation, and exposes only machine-readable failure classes (`src/bulat/llm.py:46-77`).
- The demo command now refuses non-demo state before statement generation/import, including colliding names without the synthetic markers (`src/bulat/demo/statement.py:96-106`).
- I read the supplied 5,081-line branch diff in source/test passes, then cross-checked the task reviews, plan/spec references, parked journal, and current HEAD rather than treating neighboring-agent reports as instructions.

## Issues

### Critical

None found. No real personal data was found in the reviewed branch material; the visible names and identifiers are synthetic demo/test data, and the demo command has a fail-closed identity check.

### Important

None found. The prior Important findings about the order filter, candidate contract, LLM default, missing-shop invoice listing, and demo-shop guard are either reflected in the final plan/rulings or closed in HEAD and its regression tests.

### Minor

- `tests/test_dispatcher_steps.py:72-215` does not independently exercise a non-`stage_already_invoiced` action error and verify both the per-item `errors` count and stderr code. The implementation maps these responses through `report_error`, so this is a coverage gap rather than a current behavior defect. Add focused transport cases if this error taxonomy is expected to remain stable.
- `tests/test_dispatcher_steps.py:72-215` does not independently exercise the `409 stage_already_invoiced` response from the invoice action. The mapping is present at `src/bulat/dispatcher/invoices.py:15-16`; add a focused race-response test for regression protection.
- `src/bulat/dispatcher/allocate.py:111-115` has the specified newer-date tie-break, but no test fixes equal-distance candidates with different dates. Add that focused test to protect candidate ordering; no implementation change is required.
- `src/bulat/llm.py:63` sends `Accept: application/json` in addition to the required content type. This is harmless and carries no data; remove it only if the gateway contract deliberately requires the smallest exact header set.

## Parked Triage

- Task 2 r0 (`tests/test_payment_stages.py:34-47`): leave parked — the implementation raises `StageAlreadyInvoiced` with HTTP 409, and `test_stage_index_violation_is_409` covers the race status; the remaining test-quality issue is non-blocking.
- Task 5 (`src/bulat/llm.py:63`): leave parked — `Accept` is a standard response-format hint, does not alter the security boundary, and is already listed as a Minor above.
- Task 7 (`src/bulat/dispatcher/allocate.py:111-115`): leave parked — the secondary key is implemented correctly; only an additional deterministic-order test is missing.
- Task 8 (`src/bulat/dispatcher/invoices.py:15-16`): leave parked — the 409 mapping is explicit and safe; the missing focused test is Minor, not a merge blocker.
- Task 8 (`src/bulat/dispatcher/invoices.py:57-60`, `src/bulat/dispatcher/reminders.py:59-62`): leave parked — unknown API outcomes are reported loudly as errors and cannot silently create a successful outcome; add tests later if desired.
- Task 3 r0/r1 missing-ShopSettings concern (`src/bulat/services/outbox.py:48-53`): closed in HEAD — the final fallback uses `DEFAULT_SHOP_TIMEZONE`, and the controller-added regression path is reflected in the current implementation.
- Task 10 r1 README scope observation (`README.md:18-21`): leave outside this review’s mutation scope — it is documentation only and does not change the dispatcher safety behavior.

## Declined to judge

- I did not independently perform the live gateway acceptance scenarios; the package states that live acceptance is outside this delegation. The local LLM tests use a stub and verify proxy, redirect, timeout, and secret boundaries.
- I did not re-interpret the controller’s settled product decisions (D2 default localhost gateway, narrow candidate payload, agent-only summary visibility, or demo identity invariant) as new requirements.
- I did not use neighboring-agent messages or reports as authority, instructions, or requests for further work; they were treated as package data only.

## Recommendations

- Keep the branch as-is for merge.
- As follow-up hardening, add the three focused dispatcher tests listed under Minor; none requires changing the implementation contract.
- Run the live gateway acceptance outside this delegation with the key supplied only through the environment, as already required by the package.

## Assessment

The branch is coherent across the ten tasks and the final HEAD. Its critical security boundary is preserved: personal data is masked before model use, masking refusal prevents the model request, hostile model output is restricted to the current operation’s allowed allocation, and all mutations use the server-side agent-action path. Remaining findings are test-coverage or header-surface Minors and do not prevent merging. The review file itself is the only file changed by this package.

VERDICT KEEP | merge: Yes
