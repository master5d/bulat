# Review: Plan 3, Task 2, round 0

## Spec Compliance

- ✅ Required implementation files and `tests/test_users.py` are present in the supplied diff; the change stays within the task's file list.
- ✅ `security.py` implements the specified scrypt serialization, constant-time digest comparison, import-time `DUMMY_HASH`, token prefixes, and SHA-256 token storage.
- ✅ `services/users.py` normalizes and validates logins, enforces the master/section rule, records the required journal actions through `acting`, issues 12-hour human tokens and non-expiring agent tokens, and rejects revoked, expired, deactivated, and password-rotated human tokens.
- ✅ CLI commands implement the requested argument shapes, machine-readable errors, stdin-only passwords, `O_EXCL`/`0o600` token-file creation, and do not print the agent token.
- ✅ Review focus 1 is covered by `resolve_token` and immediate human-token revocation; review focus 5 is covered by token-file output handling and journal redaction.
- ⚠️ `add_user` relies on the database unique constraint for an already-linked `worker_id`; a concurrent duplicate can surface as raw `IntegrityError`. The brief specifies no worker-conflict error, so this is robustness debt rather than a spec failure.

## Strengths

- The unknown-login path performs one verification against `DUMMY_HASH`, preserving the uniform-failure requirement.
- Human-token liveness checks include the exact expiry boundary (`now >= expires_at`) and current user activity.
- Secret material is redacted in journal serialization and the raw agent token is written only to the newly-created file.
- The CLI creates the output file before issuing the database token and removes it on a handled failure, avoiding the ordinary occupied-path orphan-token case.

## Issues

### Critical

None.

### Important

None.

### Minor

- `src/bulat/services/users.py:98` — a duplicate `worker_id` is detected only by the database unique constraint, so the service has no stable machine-code response under a race. If worker assignment becomes part of the public error contract, catch the unique violation and translate it to a dedicated 409 error; no change is required by this task's brief.

## Assessment

The implementation matches the task brief and the supplied test evidence (`294 passed`, with the wrapper also reporting `sbom unchanged`). The remaining item is an out-of-scope robustness improvement and does not block acceptance.

VERDICT KEEP | spec ✅ | quality Approved
