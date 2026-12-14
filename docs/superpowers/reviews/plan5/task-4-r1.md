# Review: Task 4, plan 5, round 1

## Finding Verdicts

1. **ADDRESSED — security headers on unhandled 500 responses.** `src/bulat/api/web.py:49-55` wraps the complete FastAPI middleware stack with `SecurityHeadersMiddleware`, outside `ServerErrorMiddleware`; `tests/test_web_serving.py:93-105` raises an unhandled `RuntimeError` and checks all three required headers on the 500 response. This fixes the r0 finding. Keep the wrapper outside the inner stack and retain the regression test.

2. **ADDRESSED — API method mismatch with a web distribution.** `src/bulat/api/web.py:62-69` makes the SPA `WebRoute` return `Match.NONE` for `api` and `api/...`, while `src/bulat/api/web.py:104` registers that route after the API routes. `tests/test_web_serving.py:108-110` verifies `GET /api/v1/auth/login` remains JSON 405 with the web distribution. This fixes the controller-raised concern. Keep the API exclusion in route matching so API behavior is independent of SPA mounting.

## New Breakage in the Fix Diff

No Critical or Important new breakage found in the fix diff. The security wrapper preserves the existing response path and the route subclass only narrows the catch-all match for API paths; the added tests exercise both changed behaviors.

## Verification

- `python -I -c "import pathlib,re,sys; ..."` → `last: VERDICT KEEP | fixes ✅`, exit 0.
- `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 uv run --offline pytest -q -p no:cacheprovider --basetemp "${TMPDIR:-/tmp}/pytest-bulat-p5t4r1-$$"` → did not start: `Failed to initialize cache at <кэш uv пользователя> ... Access is denied. (os error 5)` (путь заменён контроллером), exit 1. The full `672 passed` result is therefore not independently verified in this sandbox.

## Out-of-Scope Observations

- The review did not change application code, tests, or documentation outside this review file.
- The live `bulat serve` process was not started; the existing test suite uses the documented `uvicorn.run` substitution for CLI coverage.

### Итог раунда

Both prior findings are addressed with implementation evidence and regression tests. No Critical or Important new breakage was found, so the fix is suitable for approval.

VERDICT KEEP | fixes ✅
