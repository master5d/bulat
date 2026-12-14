# Finding Verdicts

- `GET /invoices` can still fail when an outbox row exists and `ShopSettings` is absent — NOT ADDRESSED. `src/bulat/services/outbox.py:45-52` still performs the grouped query and then unconditionally calls `get_shop(s)`, which raises `NotFound` at `src/bulat/services/settings.py:34-38`. The added test `tests/test_outbox.py:134-140` only proves that two creation helpers reject a database with no settings; it does not create an invoice/outbox chain and then remove the settings, nor does it exercise `GET /invoices`. The claimed invariant is therefore not enforced for already-existing rows: `ShopSettings` has no foreign-key relationship from the invoice/order/outbox chain, and no deletion guard is added in the fix diff. Fix by making the invariant real for the whole lifecycle (including preventing settings deletion while dependent records exist) and add a regression test that exercises the actual list endpoint, or define a total no-settings behavior in `last_reminders()` while preserving the single grouped outbox query.

# New Breakage in the Fix Diff

None found. The comment and the two negative assertions do not alter production behavior; the existing one-query grouping in `src/bulat/services/outbox.py:45-46` remains unchanged.

# Out-of-Scope Observations

None.

### Итог раунда

Finding remains open: the proposed creation-path test does not establish the lifecycle invariant needed by `last_reminders()` and does not cover the failing `GET /invoices` state.

VERDICT DROP | GET /invoices всё ещё падает при наличии outbox без ShopSettings
