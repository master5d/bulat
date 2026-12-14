# Task 3 review — round 0

## Spec Compliance

- ⚠️ D7 is implemented in the normal configured-shop path: `reminder.send` is registered and executable, the `outbox` migration/model/routes are present, human-only access is enforced, and `GET /invoices` adds `last_reminder_on`.
- ❌ The `GET /invoices` contract is not total for valid invoice data. When an outbox row exists but `ShopSettings` does not, `last_reminders()` raises `NotFound` instead of returning the invoice with the new field. `ShopSettings` is not a prerequisite of invoice creation.

## Strengths

- The action, executor, human route, agent proposal path, journal entry, and approval result share one implementation (`src/bulat/autonomy/registry.py:61`, `src/bulat/autonomy/executors.py:149-152`, `src/bulat/api/routers/money.py:173-175`).
- The migration matches the requested `0004` lineage and includes the requested foreign key, checks, server defaults, and invoice index (`migrations/versions/0004_outbox.py:10-31`).
- Payload validation and the humans-only outbox reader are clear and appropriately fail closed (`src/bulat/api/schemas.py:215-217`, `src/bulat/api/routers/outbox.py:12-15`).
- Payment-state checks correctly reject draft and fully paid invoices with `invoice_not_open` (`src/bulat/services/outbox.py:21-29`).

## Issues

### Critical

None found.

### Important

- `src/bulat/services/outbox.py:45-50` — `last_reminders()` calls `get_shop(s)` whenever matching outbox rows exist. `get_shop()` raises `NotFound` when row 1 is absent (`src/bulat/services/settings.py:34-38`). Invoice creation itself does not read or require shop settings (`src/bulat/services/invoices.py:64-69`), so a valid database can contain an issued invoice and an outbox reminder without `ShopSettings`. In that state `GET /invoices` fails with 404 instead of returning the invoice and `last_reminder_on`. Fix by defining and applying the no-settings behavior required by the list endpoint (for example, use the configured default timezone when settings are absent, or make shop settings an explicit invariant enforced before these records can exist), and add a regression test covering this state. The fix must preserve the one-query grouping behavior for outbox rows.

### Minor

None found.

## Assessment

The normal configured-shop path is well-factored and covered by the reported green suite, but the important edge case above is a real reachable failure in the new `GET /invoices` behavior. It should be fixed and regression-tested before the controller commits the task.

VERDICT DROP | исправить падение GET /invoices при наличии outbox без ShopSettings
