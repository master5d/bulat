# Review: Task 4, Plan 4, round 0

## Spec Compliance

- ✅ `morning_summary(s, on)` is implemented in `src/bulat/services/summary.py:104` with the requested top-level fields and uses the existing `profit_report`, `order_economics_on`, `sections_load`, invoice, and decision services.
- ✅ The route is agent-readable and uses the existing shop-timezone `_today` helper when `on` is omitted (`src/bulat/api/routers/reports.py:49-53`); `/reports/morning` is registered in `AGENT_READABLE` and `get_morning_report` is exposed through MCP (`src/bulat/autonomy/registry.py:84-88`, `src/bulat/mcp/server.py:34-52`).
- ✅ Counts and caps match the brief: active orders and negative forecasts, outstanding issued invoices, overdue invoices sorted by `days_overdue`, live pending decisions capped at five, and seven-day section load (`src/bulat/services/summary.py:54-101`).
- ✅ The response contains only permitted aggregates, numbers, and section names; no worker, rate, time-entry, or counterparty-name fields are assembled (`src/bulat/services/summary.py:106-122`).
- ✅ Agent visibility and live-decision filtering follow the controller rulings through `list_decisions` and `expires_at > now` (`src/bulat/services/summary.py:54-70`); the added tests cover both behaviors (`tests/test_summary.py:105-133`).
- ⚠️ As specified by the controller ruling, missing effective cost coefficients still fail the complete summary with `NoEffectiveRate`; this is an accepted behavior and is not a compliance defect.

## Strengths

- Reuses existing domain calculations instead of duplicating profit, economics, invoice-payment, or load arithmetic.
- Keeps the summary read-only: filtering expired decisions is done in memory and does not transition database state (`src/bulat/services/summary.py:61-65`; `tests/test_summary.py:125-133`).
- The tests cover the brief's empty, tile, capped-list, privacy, route, MCP-count, agent-scope, and expiry cases (`tests/test_summary.py:28-133`, `tests/test_mcp.py:83-98`).

## Issues

### Critical

None.

### Important

None.

### Minor

None.

## Assessment

The implementation matches the task brief and the controller rulings. The review found no Critical or Important issue requiring code or test changes. The only deliberate limitation is the accepted `NoEffectiveRate` behavior documented by the controller; changing it would exceed this task's agreed scope.

Verification: `python -I -c "..."` passed and printed `last: VERDICT KEEP | spec ✅ | quality Approved`. The requested pytest command was attempted with a unique `%TEMP%` basetemp and stopped before collection because `uv` could not open `<uv-cache>` (`Access is denied`, exit 2); no pytest result was claimed from this sandbox.

VERDICT KEEP | spec ✅ | quality Approved
