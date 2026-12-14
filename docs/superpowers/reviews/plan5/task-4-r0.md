# Review: Task 4, plan 5, round 0

## Spec Compliance

- ❌ **Security headers are not guaranteed on every error response.** The brief requires `SecurityHeadersMiddleware` to add all three headers to every response, including errors. `app.add_middleware(...)` at `src/bulat/api/app.py:16-18` places the custom middleware inside Starlette's outer `ServerErrorMiddleware`; an unhandled exception can therefore produce the outer 500 response without the CSP, `X-Content-Type-Options`, and `Referrer-Policy` headers. The implementation only intercepts response-start messages emitted by the wrapped application (`src/bulat/api/web.py:34-46`). Fix by arranging the security wrapper outside the server-error layer (or otherwise adding the headers to the final error response), and add a regression test that raises an unhandled exception and checks all three headers.
- ✅ The requested `CSP` value, SPA fallback, API JSON 404 behavior, asset path containment/cache policy, and `BULAT_WEB_DIST` validation are implemented in the requested files.
- ✅ The catch-all route is added after the API routes and is a Starlette `Route`, so it does not enter the API route-completeness inventory.

## Strengths

- `src/bulat/api/web.py:53-64` rejects backslashes/NULs and verifies the resolved asset remains under the resolved assets directory before serving it.
- `src/bulat/api/app.py:73-86` preserves API route precedence and only mounts the SPA when a distribution path is supplied.
- `src/bulat/cli.py` validates a configured distribution before importing/starting uvicorn and returns exit code 2 for a missing `index.html`.
- The reported test and SBOM checks provide useful evidence for the covered behavior; the missing unhandled-500 case is the material gap above.

## Issues

### Critical

None.

### Important

1. **Security headers can be absent from unhandled 500 responses** — `src/bulat/api/app.py:16-18`, `src/bulat/api/web.py:34-46`. This violates the explicit “each response, including errors” contract. Move the header application outside the error middleware boundary or make the final error middleware apply the same headers, then cover it with a test. Until fixed, the security-header requirement is not fully compliant.

### Minor

None.

## Assessment

The core serving behavior is coherent and the covered paths are implemented cleanly. However, the missing headers on unhandled 500 responses is an Important specification defect, not merely an untested edge case, because the middleware placement makes the failure structural. The implementation should be corrected and the error-path regression test added before approval.

VERDICT DROP | исправить заголовки на необработанных 500 и добавить регрессионный тест
