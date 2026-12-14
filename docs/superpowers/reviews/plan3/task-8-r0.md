# Task 8 review — round 0

## Spec Compliance

- ✅ **Interfaces and transport.** `src/bulat/mcp/client.py:16-53` provides `ApiUnreachable`, `ApiClient`, `Transport`, bearer authorization, JSON decoding, HTTP status propagation, timeout handling, disabled proxies, and disabled redirects. `src/bulat/mcp/server.py:16-49` exposes the required protocol versions and twelve read tools.
- ✅ **MCP protocol.** `src/bulat/mcp/server.py:111-165,191-209` implements initialization fallback, ping, notifications, parse/invalid-request/method/parameter errors, line-oriented stdio, and `tools/call` result shape.
- ✅ **Autonomy boundary.** `src/bulat/mcp/server.py:154-159` forwards action bodies to `/agent/actions/{name}` and routes reads to the API; it does not calculate stages, roles, or “never” policy locally.
- ✅ **Read minimization and argument safety.** `src/bulat/mcp/server.py:168-189` rejects unknown read arguments, requires path arguments, percent-escapes path values, and sends only the declared query arguments. `READ_TOOLS` contains exactly the API-readable paths.
- ✅ **Schema and secret handling.** `src/bulat/mcp/server.py:61-78` lifts `$defs` correctly. `src/bulat/mcp/client.py:21-24,38-53` and `src/bulat/cli.py:104-124` keep the token out of exception text, stdout, and stderr.
- ✅ **CLI contract.** `src/bulat/cli.py:47-53,99-124` implements `bulat mcp`, token-file precedence, the required missing-token exit, URL-scheme rejection, and UTF-8/LF stdio.
- ⚠️ **URL validation is intentionally narrow.** `src/bulat/mcp/client.py:25-29` checks only the scheme. A URL with no host or with query/fragment/user-info is accepted until a later request. This is not a brief failure, but validating a host and rejecting query/fragment/user-info would make the “token only to --api-url” boundary explicit.

## Strengths

- The API remains the authority for stage, role, and never-action enforcement; the MCP layer is a thin adapter.
- Redirects and environment proxies are disabled, preventing the bearer token from being forwarded to an unintended endpoint.
- Path values are escaped as whole components, and API error responses remain structured MCP errors/results without echoing submitted secrets.
- The implementation includes the required `$defs` reference normalization and preserves non-ASCII JSON text.

## Issues

### Critical

None.

### Important

None.

### Minor

- `src/bulat/mcp/client.py:25-29`: `ApiClient` accepts syntactically incomplete or decorated HTTP(S) base URLs (for example, no hostname or a URL carrying query/fragment/user-info). Fix by requiring a non-empty hostname and rejecting `username`, `password`, `query`, and `fragment` before constructing the base URL. This is a hardening improvement, not a demonstrated spec failure.

## Assessment

The changed implementation matches the task brief and keeps decision authority in the HTTP API. The supplied wrapper result reports the full suite green (`370 passed`) and unchanged SBOM. The package-specific acceptance command was attempted in this sandbox but `uv` stopped before test collection with `Access is denied` while initializing its cache; no pytest result was obtained here. No Critical or Important issue was found. The URL validation item is Minor and does not block acceptance.

VERDICT KEEP | spec ✅ | quality Approved
