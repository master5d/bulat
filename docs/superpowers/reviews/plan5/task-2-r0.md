# Review: Plan 5, Task 2, Round 0

## Spec Compliance

✅ The implementation adds all seven requested human-only GET routes:

- `src/bulat/api/routers/settings.py:67-79` lists legal entities and counterparties with deterministic `name, id` ordering.
- `src/bulat/api/routers/money.py:99-104` lists statements for an existing account with the requested date/creation/id ordering.
- `src/bulat/api/routers/settings.py:97-102` and `src/bulat/api/routers/settings.py:119-124` list piece and pay rates in descending `valid_from` order.
- `src/bulat/api/routers/orders.py:62-70` and `src/bulat/api/routers/orders.py:73-79` list order sections and cost lines with the requested shapes and orderings.

✅ All new GET routes use `HUMAN_READ`; the added tests cover agent rejection and do not add routes to the agent-readable registry (`tests/test_api_lists.py:127-133`).

✅ Parent existence is checked before querying child rows, yielding the required `not_found` response (`src/bulat/api/routers/money.py:101-102`, `src/bulat/api/routers/settings.py:98-99`, `src/bulat/api/routers/settings.py:120-121`, `src/bulat/api/routers/orders.py:64-65`, `src/bulat/api/routers/orders.py:75-76`).

✅ The response fields use the existing `entity()` serializer, preserving ISO dates, UTC timestamps, enum values, and fixed decimal strings (`src/bulat/api/serialize.py:15-37`; calls at `src/bulat/api/routers/money.py:104`, `src/bulat/api/routers/settings.py:68-79`).

## Strengths

- Queries select only rows belonging to the requested parent and use explicit SQL ordering rather than relying on insertion order (`src/bulat/api/routers/money.py:103-104`, `src/bulat/api/routers/orders.py:66-78`).
- The order-section and cost-line tests verify round-tripping through the existing PUT contracts after removing read-only fields (`tests/test_api_lists.py:95-116`).
- The tests cover the requested ordering, response shapes, unknown-parent behavior, and human-only access for every new route (`tests/test_api_lists.py:14-133`).

## Issues

### Critical

None found.

### Important

None found.

### Minor

None found.

## Assessment

The implementation matches the task brief and has focused coverage for the new API contracts. No correctness or quality issue requiring a follow-up was found.

VERDICT KEEP | spec ✅ | quality Approved
