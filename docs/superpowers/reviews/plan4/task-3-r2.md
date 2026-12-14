# Finding Verdicts

- `GET /invoices` could fail when an outbox row existed after `ShopSettings` was removed — **ADDRESSED**. `src/bulat/services/outbox.py:44-45` still performs one grouped query for the latest outbox row per invoice, while `src/bulat/services/outbox.py:51-53` now reads settings optionally and falls back to `DEFAULT_SHOP_TIMEZONE` when the row is absent. The default is defined once at `src/bulat/db/models.py:56` and reused by the `ShopSettings.timezone` column at `src/bulat/db/models.py:63`. The actual endpoint regression at `tests/test_outbox.py:135-147` creates an invoice and outbox row, deletes the settings row, calls `GET /api/v1/invoices`, and asserts HTTP 200 plus the expected local date. This implements the controller's selected total no-settings behavior without adding a deletion trigger.

### New Breakage in the Fix Diff

None found. The fallback is limited to `last_reminders()` and preserves the existing grouped outbox query (`src/bulat/services/outbox.py:44-45`). The new endpoint regression covers the missing-settings state (`tests/test_outbox.py:140-147`); the shared timezone constant does not change the existing default value (`src/bulat/db/models.py:56,63`).

### Verification

- `python -I -c "..."` → `last: VERDICT KEEP | fixes ✅`, exit 0.
- `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 uv run --offline pytest -q -p no:cacheprovider --basetemp "${TMPDIR:-/tmp}/pytest-bulat-p4t3r2-$$"` → did not start: `uv` failed to initialize `<uv-cache>` with `Access is denied (os error 5)`, exit 1. No `490 passed` result was observed in this sandbox.

### Out-of-Scope Observations

None.

### Итог раунда

The prior finding is addressed by total fallback behavior and a regression test through the real invoice-list endpoint. No Critical or Important breakage was found in the fix diff.

VERDICT KEEP | fixes ✅
