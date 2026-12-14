# Task 7 review — round 0

## Spec Compliance

⚠️ The requested i18n, string-money parsing/formatting, API client, session/auth flow, role gate, routes, shop-date fallback, block wrapper, fixtures, and error-code coverage are present in the task diff. The implementation also uses per-component ui-kit imports and keeps visible UI text behind `t()`.

❌ The dials 2/2/7 contract forbids appearance, expansion, and movement animations, including custom `transition` classes. The navigation class adds `transition-colors` in `web/src/app/app-shell.tsx:18`, so the delivered UI violates the stated motion contract.

## Strengths

- `web/src/lib/format.ts:7-16` keeps money as decimal strings until conversion to `bigint`, validates excess fractional digits, and preserves the required negative-cent behavior.
- `web/src/api/client.ts:41-73` centralizes `/api/v1`, bearer auth, 204 handling, structured/non-JSON errors, and 401 token clearing.
- `web/src/auth/require-role.tsx:46-81` handles missing sessions, loading/error states, the master placeholder, and forbidden roles with visible text and a logout action.
- `tests/test_web_fixtures.py:19-75` compares fixture shapes against live API responses and rejects empty list shapes.

## Issues

### Critical

None found.

### Important

- `web/src/app/app-shell.tsx:18` — `transition-colors` is a custom transition class on navigation links. This conflicts with the project motion dial 2/2/7, which allows only ui-kit color changes and focus framing and explicitly disallows custom transitions. Remove `transition-colors` from the local class string; retain only non-animated state styling (or use the approved ui-kit primitive behavior if the contract permits it).

### Minor

None found.

## Assessment

The task is substantially implemented and the reported automated checks address the requested scope, but the motion-contract violation is an Important finding. It must be corrected before approval; no code or test weakening is appropriate.

VERDICT DROP | удалить собственный transition-colors в web/src/app/app-shell.tsx:18 и повторить проверку контракта
